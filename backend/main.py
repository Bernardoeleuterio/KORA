"""Servidor FastAPI do KORA: rotas de chat (texto e WebSocket) e frontend estatico."""

import asyncio
import base64
import logging
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from backend import config, tela_offline
from backend.brain import (
    acoes,
    briefing,
    busca_semantica,
    conectores,
    confirmacao,
    historico,
    imagem,
    lembretes,
    llm,
    modelos,
    opcoes,
    painel,
    piloto,
    rotinas,
    resumo_do_dia,
    tools,
)
from backend.voice import tts

logger = logging.getLogger("kora.servidor")

DIRETORIO_FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

AVISO_SEM_FERRAMENTAS = "Respondi com o modelo reserva: agora não consigo ver nem mudar suas notas e sua agenda."
AVISO_SO_LEITURA = "Respondi com o modelo reserva: agora só consigo consultar suas notas e sua agenda, sem mudar nada."
AVISO_SEM_FOTO = "O modelo reserva não vê fotos nem consegue mudar suas notas e sua agenda."
ERRO_NO_MEIO = "Parei no meio e não sei se a mudança foi feita. Confira nas notas ou na agenda antes de pedir de novo."
AVISO_SEM_VOZ = "Não consegui gerar a voz desta resposta."
RESPOSTA_VAZIA = "Nao consegui formular uma resposta. Pode perguntar de novo?"

FRASES_SIMULTANEAS = 2


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    # Adianta o indice da busca enquanto o usuario ainda esta escrevendo.
    busca_semantica.atualizar_em_segundo_plano()
    conectores.atualizar_em_segundo_plano()
    yield


app = FastAPI(title="KORA", lifespan=ciclo_de_vida)
# Sem o modo piloto, nao faz nada.
app.add_middleware(piloto.SoDestePC)


class MensagemChat(BaseModel):
    mensagem: str
    # Imagem em base64, sem o prefixo "data:".
    foto: str | None = None
    # O campo `opcoes` da resposta anterior, se a mensagem for uma das opcoes dela.
    opcao: dict | None = None


class RespostaChat(BaseModel):
    resposta: str
    opcoes: dict | None = None


class RespostaBriefing(BaseModel):
    briefing: str
    audio_base64: str | None = None


def exigir_token_http(authorization: str | None = Header(default=None)) -> None:
    """Exige o header `Authorization: Bearer <token>` quando KORA_ACCESS_TOKEN estiver configurado."""
    if not config.KORA_ACCESS_TOKEN:
        return
    if authorization != f"Bearer {config.KORA_ACCESS_TOKEN}":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de acesso invalido ou ausente")


class Resposta(BaseModel):
    texto: str
    acoes: list[dict] = []
    aviso: str | None = None
    # Pedido que espera o "sim" do usuario (ver confirmacao.py).
    confirmacao: dict | None = None
    # Botoes de resposta: {"itens", "de_terceiros"} (ver opcoes.py).
    opcoes: dict | None = None


def _perguntar_ao_gemini(
    mensagem: str, desconfiar: bool, foto_nova: imagem.Foto | None, falada: bool
) -> Resposta:
    """Pergunta ao Gemini com as ferramentas e o historico recente."""
    foto = foto_nova or imagem.recente()
    extras = {"foto": foto} if foto else {}
    if falada:
        extras["falada"] = True
    etapas = rotinas.preparar(mensagem)
    if etapas and etapas.resposta:
        itens = etapas.opcoes[: opcoes.MAX_OPCOES]
        return Resposta(texto=etapas.resposta, opcoes={"itens": itens, "de_terceiros": False} if itens else None)
    rotina = etapas.rotina if etapas else None
    # Chamar a rotina "modo estudo" nao e falar do assunto estudo.
    do_assunto = [] if rotina else lembretes.para_mensagem(mensagem)
    contextos = [lembretes.contexto(do_assunto)] if do_assunto else []
    if etapas:
        contextos.append(etapas.contexto)
        # O modelo reserva nao faz as etapas, e o contexto leva nomes de notas.
        extras["so_gemini"] = True
    if contextos:
        extras["contexto"] = "\n\n".join(contextos)
    turnos_anteriores = historico.carregar_recentes()
    # O texto dentro de uma foto e de terceiros: gravar algo a partir dela pede o "sim" do usuario.
    with confirmacao.novo_turno(desconfiar or foto is not None, em_etapas=etapas is not None) as turno:
        try:
            resposta = llm.perguntar(mensagem, tools=tools.do_turno(), historico=turnos_anteriores, **extras)
        except Exception as erro:
            # Os modelos sumiram depois de montar um pedido: ainda da para mostra-lo e perguntar.
            so_falta_o_sim = bool(turno.acoes) and isinstance(erro, llm.NenhumModeloRespondeu)
            if not _acoes_feitas(turno) and not so_falta_o_sim:
                if turno.alterou:
                    raise RuntimeError(ERRO_NO_MEIO) from erro
                raise
            logger.warning("O Gemini falhou no meio do turno (%s)", type(erro).__name__)
            resposta = None
    if resposta is None or (_acoes_feitas(turno) and getattr(resposta, "sem_ferramentas", False)):
        # O fallback nao sabe o que ja foi feito e poderia negar: o usuario pediria de novo.
        return _contar_o_que_foi_feito(turno)
    if foto_nova:
        # So depois da resposta: uma foto que o Gemini recusa nao pode estragar as proximas mensagens.
        imagem.lembrar(foto_nova)
    pedido = confirmacao.concluir_turno(turno)
    texto, itens = opcoes.ler(resposta)
    feitas = acoes.listar(resposta)
    etapas_sem_gemini = etapas is not None and getattr(resposta, "sem_ferramentas", False)
    if etapas_sem_gemini:
        texto = rotinas.SEM_FERRAMENTAS.format(nome=rotina.nome) if rotina else rotinas.ETAPAS_SEM_FERRAMENTAS
        itens = []
    elif etapas and not texto:
        texto = rotinas.sem_final(feitas)
    if rotina and not etapas_sem_gemini:
        feitas.insert(0, acoes.chamou_rotina(rotina.nome))
    lembrados = []
    if texto and do_assunto:
        texto, lembrados = lembretes.completar_resposta(texto, do_assunto)
    if pedido and all(acao.nome in tools.FERRAMENTAS_DE_ROTINA for acao in pedido.acoes):
        # O modelo costuma dizer que ja salvou; a pergunta conta tudo.
        texto = ""
    if pedido:
        # Uma pergunta por vez: so a da confirmacao aparece.
        texto, itens = pedido.perguntar_depois_de(texto), []
    aviso = None
    if getattr(resposta, "sem_ferramentas", False) and not etapas_sem_gemini:
        aviso = AVISO_SO_LEITURA if getattr(resposta, "le_notas", False) else AVISO_SEM_FERRAMENTAS
        if foto:
            aviso = AVISO_SEM_FOTO
    return Resposta(
        # O Gemini pode terminar sem texto depois de usar ferramentas.
        texto=texto or RESPOSTA_VAZIA,
        acoes=feitas + [acoes.lembrou(lembrete.texto) for lembrete in lembrados],
        aviso=aviso,
        confirmacao=pedido.para_tela() if pedido else None,
        opcoes={"itens": itens, "de_terceiros": turno.tem_texto_de_terceiros} if itens else None,
    )


def _acoes_feitas(turno: confirmacao.Turno) -> list[dict]:
    return [acao for feita in turno.feitas for acao in acoes.descrever(*feita)]


def _contar_o_que_foi_feito(turno: confirmacao.Turno) -> Resposta:
    feitas = _acoes_feitas(turno)
    resumo = "; ".join(acao["texto"][0].lower() + acao["texto"][1:] for acao in feitas)
    # Sem nada feito, so ha um pedido esperando o "sim": a pergunta dele basta.
    texto = ""
    if feitas:
        texto = f"Isto já foi feito: {resumo}. O Gemini parou antes de eu terminar a resposta, mas não precisa pedir de novo."
    pedido = confirmacao.concluir_turno(turno)
    return Resposta(
        texto=pedido.perguntar_depois_de(texto) if pedido else texto,
        acoes=feitas,
        confirmacao=pedido.para_tela() if pedido else None,
    )


def _responder(
    mensagem: str,
    escolha: dict | None = None,
    opcao: dict | None = None,
    foto: imagem.Foto | None = None,
    falada: bool = False,
) -> Resposta:
    """Responde a mensagem e salva os dois turnos.

    `escolha` e o botao de um pedido de confirmacao; `opcao`, o de uma resposta sugerida.
    """
    if foto and not mensagem.strip():
        mensagem = imagem.PERGUNTA_PADRAO
    registro = f"{imagem.MARCA_HISTORICO} {mensagem}" if foto else mensagem
    # Com a marca, "sim" junto de uma foto nova nunca confirma um pedido anterior.
    decisao = confirmacao.decidir(registro, escolha, opcao)
    if decisao.texto is None:
        resposta = _perguntar_ao_gemini(mensagem, decisao.desconfiar, foto, falada)
    else:
        resposta = Resposta(
            texto=decisao.texto,
            acoes=[acao for feita in decisao.feitas for acao in acoes.descrever(*feita)],
            confirmacao=decisao.pedido.para_tela() if decisao.pedido else None,
        )
    historico.salvar_turno("usuario", registro)
    historico.salvar_turno("kora", resposta.texto)
    return resposta


# Respostas recentes por id da mensagem. Se a conexao cair, a tela reenvia a
# mesma mensagem com o mesmo id e recebe a resposta ja feita (ou em andamento),
# em vez de a KORA repetir a acao (ex: criar o evento duas vezes).
# ID_SERVIDOR muda quando o servidor reinicia e perde essa lista: ai a tela
# nao reenvia sozinha.
MAX_RESPOSTAS_GUARDADAS = 50
ID_SERVIDOR = uuid.uuid4().hex
_respostas: OrderedDict[str, asyncio.Task[Resposta]] = OrderedDict()


def _responder_uma_vez(id_mensagem: str, mensagem: str, **extras) -> asyncio.Task[Resposta]:
    """`extras` sao os outros parametros de `_responder`."""
    if id_mensagem not in _respostas:
        # Em outra thread: a chamada e bloqueante e pararia o servidor inteiro.
        _respostas[id_mensagem] = asyncio.create_task(run_in_threadpool(_responder, mensagem, **extras))
        while len(_respostas) > MAX_RESPOSTAS_GUARDADAS:
            _respostas.popitem(last=False)
    return _respostas[id_mensagem]


async def _enviar_fala(websocket: WebSocket, id_mensagem: str, texto: str) -> None:
    """Envia a fala frase por frase, em ordem, para a tela comecar a tocar logo na primeira."""
    vagas = asyncio.Semaphore(FRASES_SIMULTANEAS)

    async def gerar(frase: str) -> bytes:
        async with vagas:
            return await tts.sintetizar_frase(frase)

    frases = tts.dividir_em_frases(texto)
    geracoes = [asyncio.create_task(gerar(frase)) for frase in frases]
    try:
        for ordem, geracao in enumerate(geracoes):
            fala = {
                "tipo": "fala",
                "id": id_mensagem,
                "ordem": ordem,
                "fim": ordem == len(geracoes) - 1,
                # A tela mostra a frase enquanto ela toca.
                "texto": frases[ordem],
            }
            # wait: se este atendimento for cancelado, `await geracao` cancelaria so ela
            # primeiro e abriria vaga para mais uma frase comecar a toa.
            await asyncio.wait([geracao])
            try:
                audio = geracao.result()
            except Exception as erro:
                # So o tipo: a mensagem do edge-tts traz a URL inteira do servico.
                logger.warning("Falha ao gerar a fala (%s)", type(erro).__name__)
                await websocket.send_json({"tipo": "aviso", "mensagem": AVISO_SEM_VOZ})
                # Sem audio, mas com o fim: a tela nao fica esperando o resto.
                await websocket.send_json({**fala, "fim": True, "audio": ""})
                return
            await websocket.send_json({**fala, "audio": base64.b64encode(audio).decode("ascii")})
    finally:
        for geracao in geracoes:
            geracao.cancel()
        await asyncio.gather(*geracoes, return_exceptions=True)


async def _atender(websocket: WebSocket, dados: dict, falas: dict[str, asyncio.Task]) -> None:
    """Responde uma mensagem do /ws. Se a conexao cair no meio, a resposta continua guardada.

    Entra em `falas` so quando a resposta ja esta indo para a tela: dali em
    diante "calar" pode cancelar o atendimento sem perder a resposta.
    """
    id_mensagem = str(dados.get("id") or uuid.uuid4())
    try:
        try:
            if dados.get("foto_perdida") and id_mensagem not in _respostas:
                # A tela recarregou e reenviou so o texto: sem a foto, a resposta seria inventada.
                raise imagem.FotoInvalida(imagem.FOTO_PERDIDA)
            foto = imagem.ler(dados.get("foto"))
            # shield: fechar esta conexao nao pode cancelar a resposta que a proxima vai buscar.
            resposta = await asyncio.shield(
                _responder_uma_vez(
                    id_mensagem,
                    dados.get("mensagem", ""),
                    escolha=dados.get("confirmacao"),
                    opcao=dados.get("opcao"),
                    foto=foto,
                    falada=bool(dados.get("falada")),
                )
            )
            if dados.get("voz"):
                falas[id_mensagem] = asyncio.current_task()
            await websocket.send_json({"tipo": "resposta", "id": id_mensagem, **resposta.model_dump()})
            if dados.get("voz"):
                await _enviar_fala(websocket, id_mensagem, resposta.texto)
        except (WebSocketDisconnect, asyncio.CancelledError):
            raise
        except Exception as erro:
            await websocket.send_json({"tipo": "erro", "id": id_mensagem, "mensagem": modelos.explicar(erro)})
    except (WebSocketDisconnect, RuntimeError):
        logger.info("Conexao fechada antes de entregar a resposta")
    finally:
        falas.pop(id_mensagem, None)


async def _falar_resumo(websocket: WebSocket, dados: dict, falas: dict[str, asyncio.Task]) -> None:
    """Manda so a fala do resumo do dia: o texto ja esta no cartao da tela, e nada entra no historico."""
    id_mensagem = str(dados.get("id") or uuid.uuid4())
    falas[id_mensagem] = asyncio.current_task()
    try:
        texto = await run_in_threadpool(resumo_do_dia.texto_falado)
        await _enviar_fala(websocket, id_mensagem, texto)
    except (WebSocketDisconnect, RuntimeError):
        logger.info("Conexao fechada antes de entregar o resumo do dia")
    except Exception as erro:
        logger.warning("Falha ao montar a fala do resumo (%s)", type(erro).__name__)
        await websocket.send_json({"tipo": "aviso", "mensagem": AVISO_SEM_VOZ})
        await websocket.send_json({"tipo": "fala", "id": id_mensagem, "ordem": 0, "fim": True, "texto": "", "audio": ""})
    finally:
        falas.pop(id_mensagem, None)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/chat", response_model=RespostaChat, dependencies=[Depends(exigir_token_http)])
def chat(corpo: MensagemChat) -> RespostaChat:
    try:
        foto = imagem.ler(corpo.foto)
        resposta = _responder(corpo.mensagem, opcao=corpo.opcao, foto=foto)
    except imagem.FotoInvalida as erro:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(erro)) from erro
    return RespostaChat(resposta=resposta.texto, opcoes=resposta.opcoes)


@app.get("/painel", dependencies=[Depends(exigir_token_http)])
def dados_do_painel() -> dict:
    """Agenda de hoje, pastas do Vault e notas recentes, para os paineis em volta da conversa."""
    return painel.montar()


@app.get("/resumo-do-dia", dependencies=[Depends(exigir_token_http)])
def resumo_de_hoje() -> dict:
    """Compromissos, pendencias e clima de hoje, para o cartao da tela. So le: nao grava no Vault nem chama o Gemini."""
    return resumo_do_dia.para_a_tela()


@app.post("/resumo-do-dia/clima", dependencies=[Depends(exigir_token_http)])
def clima_da_tela(corpo: dict) -> dict:
    """A previsao que a tela buscou porque o servidor nao conseguiu; devolve o resumo ja com ela."""
    try:
        resumo_do_dia.guardar_clima(corpo)
    except ValueError as erro:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(erro)) from erro
    return resumo_do_dia.para_a_tela()


@app.post("/agente/briefing", response_model=RespostaBriefing, dependencies=[Depends(exigir_token_http)])
async def agente_briefing(voz: bool = False) -> RespostaBriefing:
    """Gera o briefing diario (le o Diario recente, resume via Gemini, salva no Vault).

    Pensado para ser chamado por um agendador externo (Etapa 18) — o Render
    free tier hiberna e nao roda cron interno de forma confiavel sozinho.
    Com `?voz=true`, sintetiza o audio do texto ja gerado (Etapa 12) e retorna
    junto em base64.
    """
    texto = briefing.gerar_briefing()
    audio_base64 = None
    if voz:
        audio = await tts.sintetizar(texto)
        audio_base64 = base64.b64encode(audio).decode("ascii")
    return RespostaBriefing(briefing=texto, audio_base64=audio_base64)


@app.websocket("/ws")
async def chat_websocket(websocket: WebSocket, token: str | None = Query(default=None)) -> None:
    """Responde em texto e, se `voz` for pedido, envia o audio depois, frase por frase.

    Sem streaming desde a Etapa 20: a resposta chega inteira, porque o
    streaming nao funciona junto com as ferramentas (ver llm.perguntar_stream).
    """
    await websocket.accept()

    if config.KORA_ACCESS_TOKEN and token != config.KORA_ACCESS_TOKEN:
        # O handshake do WebSocket precisa ser aceito antes de fechar com um
        # codigo especifico; fechar antes do accept() produz um encerramento
        # anormal (1006) em vez do codigo 1008 esperado pelo frontend.
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.send_json({"tipo": "ola", "servidor": ID_SERVIDOR})
    atendimentos: set[asyncio.Task[None]] = set()
    falas: dict[str, asyncio.Task] = {}
    try:
        while True:
            dados = await websocket.receive_json()
            if dados.get("tipo") == "ping":
                # A tela usa isto para descobrir se a conexao sobreviveu ao celular bloqueado.
                await websocket.send_json({"tipo": "pong"})
                continue
            if dados.get("tipo") == "calar":
                if fala := falas.get(str(dados.get("id"))):
                    fala.cancel()
                continue
            atender = _falar_resumo if dados.get("tipo") == "ouvir_resumo" else _atender
            atendimento = asyncio.create_task(atender(websocket, dados, falas))
            atendimentos.add(atendimento)
            atendimento.add_done_callback(atendimentos.discard)
    except WebSocketDisconnect:
        pass
    finally:
        for atendimento in atendimentos:
            atendimento.cancel()


@app.get("/sw.js", include_in_schema=False)
def service_worker() -> Response:
    return Response(tela_offline.montar(DIRETORIO_FRONTEND), media_type="text/javascript", headers=tela_offline.CABECALHOS)


app.mount("/", tela_offline.ArquivosDaTela(directory=DIRETORIO_FRONTEND, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    endereco = "127.0.0.1" if piloto.ligado() else "0.0.0.0"
    uvicorn.run("backend.main:app", host=endereco, port=config.PORT, reload=True)
