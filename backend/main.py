"""Servidor FastAPI do KORA: rotas de chat (texto e WebSocket) e frontend estatico."""

import asyncio
import base64
import logging
import re
import uuid
from collections import OrderedDict
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from backend import aparelhos, config, entrada, tela_offline
from backend.brain import (
    acoes,
    agentes,
    briefing,
    busca_semantica,
    cerebros,
    conectores,
    confirmacao,
    historico,
    imagem,
    lembretes,
    llm,
    modelos,
    oferta,
    opcoes,
    painel,
    pesquisa,
    piloto,
    projetos,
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
# Sem o modo piloto nem os agentes locais, nao faz nada.
app.add_middleware(piloto.SoDestePC)
app.include_router(entrada.rotas)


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
    """Exige o header `Authorization: Bearer <token>` quando KORA_ACCESS_TOKEN estiver configurado.

    O token e a senha ou a sessao de um aparelho cadastrado (ver entrada.py).
    """
    entrada.exigir_acesso(authorization)


class Resposta(BaseModel):
    texto: str
    acoes: list[dict] = []
    aviso: str | None = None
    # Pedido que espera o "sim" do usuario (ver confirmacao.py).
    confirmacao: dict | None = None
    # Botoes de resposta: {"itens", "de_terceiros"} (ver opcoes.py).
    opcoes: dict | None = None
    # As paginas de uma pesquisa na web: [{"titulo", "endereco", "site"}] (ver pesquisa.py).
    fontes: list[dict] = []


def _perguntar_ao_cerebro(
    mensagem: str, desconfiar: bool, foto_nova: imagem.Foto | None, falada: bool
) -> Resposta:
    """Pergunta a quem pensa pela KORA agora (ver cerebros.py), com as ferramentas e o historico recente."""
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
    contextos += agentes.contexto()
    if etapas:
        contextos.append(etapas.contexto)
        # O modelo reserva nao faz as etapas, e o contexto leva nomes de notas.
        extras["so_gemini"] = True
    if contextos:
        extras["contexto"] = "\n\n".join(contextos)
    turnos_anteriores = historico.carregar_recentes()
    # O texto dentro de uma foto e de terceiros: gravar algo a partir dela pede o "sim" do usuario.
    # O mesmo vale para uma pesquisa na web ou o resultado de um agente que ainda esta no historico.
    desconfiar = desconfiar or foto is not None or pesquisa.no_historico(turnos_anteriores)
    desconfiar = desconfiar or agentes.no_historico(turnos_anteriores)
    vez = cerebros.da_vez()
    with confirmacao.novo_turno(desconfiar, em_etapas=etapas is not None) as turno:
        turno.falada = falada
        turno.leu_dados = bool(do_assunto)
        try:
            resposta = vez.perguntar(mensagem, tools=tools.do_turno(), historico=turnos_anteriores, **extras)
        except Exception as erro:
            # Os modelos sumiram depois de montar um pedido: ainda da para mostra-lo e perguntar.
            so_falta_o_sim = bool(turno.acoes) and isinstance(erro, llm.NenhumModeloRespondeu)
            if not _acoes_feitas(turno) and not so_falta_o_sim and turno.pesquisa is None:
                if turno.alterou:
                    raise RuntimeError(_juntar(vez.aviso, ERRO_NO_MEIO)) from erro
                raise
            logger.warning("O %s falhou no meio do turno (%s)", vez.nome, type(erro).__name__)
            resposta = None
    if resposta is None or (_acoes_feitas(turno) and getattr(resposta, "sem_ferramentas", False)):
        # O fallback nao sabe o que ja foi feito e poderia negar: o usuario pediria de novo.
        return _contar_o_que_foi_feito(turno, vez)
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
    if pedido and all(acao.nome in (*tools.FERRAMENTAS_DE_ROTINA, *agentes.COM_SIM, *projetos.COM_SIM) for acao in pedido.acoes):
        # O modelo costuma dizer que ja salvou; a pergunta conta tudo.
        texto = ""
    if pedido and not turno.feitas and not lembrados and _so_diz_que_fez(texto):
        texto = ""
    if turno.pesquisa:
        # A pesquisa aparece como veio, e nao recontada. Do modelo, so o resto do pedido, se havia outro.
        texto = _depois_da_pesquisa(turno, texto if len(feitas) > 1 or itens or lembrados else "")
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
        aviso=_juntar(vez.aviso, aviso or (turno.pesquisa.aviso if turno.pesquisa else None)),
        **_da_pesquisa(turno.pesquisa),
        confirmacao=pedido.para_tela() if pedido else None,
        opcoes={"itens": itens, "de_terceiros": turno.tem_texto_de_terceiros} if itens else None,
    )


# "Pronto, apaguei o dentista." ou "Posso apagar?" logo antes da pergunta do sistema: uma mentira ou uma pergunta a mais.
_DIZ_QUE_FEZ_OU_PERGUNTA = re.compile(
    r"^(certo|pronto|feito|ok)\W*$|\b(apaguei|removi|exclu[ií]|deletei|cancelei|desmarquei|mudei|alterei|troquei|"
    r"remarquei|editei|atualizei|salvei)\b|\b(apagad|removid|exclu[ií]d|mudad|alterad|remarcad|atualizad)[oa]s?\b|"
    r"\b(posso|confirma|tem certeza|quer que eu)\b[^?]*\?\W*$",
    re.IGNORECASE,
)
MAX_CARACTERES_DE_UM_AVISO = 160


def _so_diz_que_fez(texto: str | None) -> bool:
    """So uma linha curta: em um texto maior pode haver a resposta de outra parte do pedido."""
    texto = (texto or "").strip()
    curto = len(texto) <= MAX_CARACTERES_DE_UM_AVISO and "\n" not in texto
    return curto and _DIZ_QUE_FEZ_OU_PERGUNTA.search(texto) is not None


def _da_pesquisa(resultado: pesquisa.Resultado | None) -> dict:
    return {"fontes": resultado.fontes} if resultado else {}


def _depois_da_pesquisa(turno: confirmacao.Turno, texto: str | None) -> str:
    if (texto or "").strip(" .!").lower() == "pronto":
        # E o que ele escreve quando nao falta nada (ver tools.pesquisar_na_web).
        texto = ""
    return "\n\n---\n\n".join(filter(None, [turno.pesquisa.texto, texto]))


def _juntar(*avisos: str | None) -> str | None:
    return " ".join(filter(None, avisos)) or None


def _acoes_feitas(turno: confirmacao.Turno) -> list[dict]:
    return [acao for feita in turno.feitas for acao in acoes.descrever(*feita)]


def _contar_o_que_foi_feito(turno: confirmacao.Turno, vez: cerebros.Vez) -> Resposta:
    feitas = _acoes_feitas(turno)
    resumo = "; ".join(acao["texto"][0].lower() + acao["texto"][1:] for acao in feitas)
    # Sem nada feito, so ha um pedido esperando o "sim": a pergunta dele basta.
    texto = ""
    if feitas:
        texto = f"Isto já foi feito: {resumo}. O {vez.nome} parou antes de eu terminar a resposta, mas não precisa pedir de novo."
    if turno.pesquisa:
        texto = _depois_da_pesquisa(turno, texto)
        feitas = feitas + acoes.descrever(tools.pesquisar_na_web.__name__, {}, None)
    pedido = confirmacao.concluir_turno(turno)
    return Resposta(
        texto=pedido.perguntar_depois_de(texto) if pedido else texto,
        acoes=feitas,
        aviso=_juntar(vez.aviso, turno.pesquisa.aviso if turno.pesquisa else None),
        **_da_pesquisa(turno.pesquisa),
        confirmacao=pedido.para_tela() if pedido else None,
    )


def _pesquisar(mensagem: str, foto: imagem.Foto | None, falada: bool) -> Resposta:
    """A pesquisa pedida pelo botao: so a mensagem sai daqui, sem passar pelo modelo da conversa."""
    if foto or not mensagem.strip():
        return Resposta(texto=pesquisa.SEM_FOTO if foto else pesquisa.SEM_PERGUNTA)
    resultado = pesquisa.pesquisar(mensagem, falada)
    return Resposta(
        texto=resultado.texto,
        acoes=acoes.descrever(tools.pesquisar_na_web.__name__, {}, None),
        aviso=resultado.aviso,
        **_da_pesquisa(resultado),
    )


def _guardar_resumo() -> Resposta:
    """O toque em "Guardar" no aviso da tela: so monta o pedido, que ainda espera o "sim" (ver oferta.py)."""
    pedido = oferta.montar_pedido()
    if isinstance(pedido, str):
        return Resposta(texto=pedido)
    return Resposta(texto=pedido.pergunta(), confirmacao=pedido.para_tela())


def _depois_do_sim(decisao: confirmacao.Decisao) -> Resposta:
    # So ha resultado de pesquisa aqui se era ela que esperava o "sim".
    feita = next((r for _, _, r in decisao.feitas if isinstance(r, pesquisa.Resultado)), None)
    return Resposta(
        texto=f"{decisao.texto}\n\n{feita.texto}" if feita else decisao.texto,
        acoes=[acao for feita in decisao.feitas for acao in acoes.descrever(*feita)],
        aviso=feita.aviso if feita else None,
        **_da_pesquisa(feita),
        confirmacao=decisao.pedido.para_tela() if decisao.pedido else None,
    )


def _responder(
    mensagem: str,
    escolha: dict | None = None,
    opcao: dict | None = None,
    foto: imagem.Foto | None = None,
    falada: bool = False,
    pesquisar: bool = False,
    guardar: bool = False,
) -> Resposta:
    """Responde a mensagem e salva os dois turnos.

    `escolha` e o botao de um pedido de confirmacao; `opcao`, o de uma resposta sugerida;
    `pesquisar` faz a pesquisa na web em vez de perguntar ao modelo; `guardar` monta o resumo da conversa.
    """
    pesquisar = pesquisar and escolha is None
    if foto and not pesquisar and not mensagem.strip():
        mensagem = imagem.PERGUNTA_PADRAO
    registro = f"{imagem.MARCA_HISTORICO} {mensagem}" if foto else mensagem
    if pesquisar:
        registro = f"{pesquisa.MARCA_PEDIDO} {registro}"
    # Com a marca, "sim" junto de uma foto nova ou de uma pesquisa nunca confirma um pedido anterior.
    recusou_resumo = opcao is None and oferta.recusou(registro, escolha)
    decisao = confirmacao.decidir(registro, escolha, opcao)
    if decisao.texto is not None:
        resposta = _depois_do_sim(decisao)
    elif pesquisar:
        resposta = _pesquisar(mensagem, foto, falada)
    elif guardar:
        resposta = _guardar_resumo()
    else:
        resposta = _perguntar_ao_cerebro(mensagem, decisao.desconfiar, foto, falada)
    historico.salvar_turno("usuario", registro)
    marca = f"{pesquisa.MARCA_HISTORICO}\n" if resposta.fontes else ""
    historico.salvar_turno("kora", f"{marca}{resposta.texto}")
    if recusou_resumo:
        oferta.dispensar()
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


# Para onde vai o andamento de cada mensagem: a ultima conexao que a pediu.
_telas: dict[str, WebSocket] = {}
# O ultimo texto, para quem reconecta no meio nao ficar sem saber.
_andamentos: dict[str, str] = {}


def _avisar_tela(id_mensagem: str) -> Callable[[str], None]:
    """O andamento de uma pesquisa, que roda em outra thread. Nunca chega depois da resposta."""
    laco = asyncio.get_running_loop()

    async def enviar(texto: str) -> None:
        tarefa = _respostas.get(id_mensagem)
        if tarefa is None or tarefa.done():
            return
        _andamentos[id_mensagem] = texto
        await _enviar_andamento(id_mensagem)

    return lambda texto: asyncio.run_coroutine_threadsafe(enviar(texto), laco)


async def _enviar_andamento(id_mensagem: str) -> None:
    websocket, texto = _telas.get(id_mensagem), _andamentos.get(id_mensagem)
    if websocket is None or texto is None:
        return
    try:
        await websocket.send_json({"tipo": "andamento", "id": id_mensagem, "texto": texto})
    except (WebSocketDisconnect, RuntimeError):
        logger.info("Conexao fechada antes de entregar o andamento")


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
            _telas[id_mensagem] = websocket
            if id_mensagem not in _respostas:
                await _retirar_oferta(websocket)
            with pesquisa.avisando(_avisar_tela(id_mensagem)):
                tarefa = _responder_uma_vez(
                    id_mensagem,
                    dados.get("mensagem", ""),
                    escolha=dados.get("confirmacao"),
                    opcao=dados.get("opcao"),
                    foto=foto,
                    falada=bool(dados.get("falada")),
                    pesquisar=dados.get("pesquisar") is True,
                    guardar=dados.get("guardar_resumo") is True,
                )
            tarefa.add_done_callback(lambda _: _andamentos.pop(id_mensagem, None))
            # So ha um texto aqui se esta conexao pegou a resposta no meio.
            await _enviar_andamento(id_mensagem)
            # shield: fechar esta conexao nao pode cancelar a resposta que a proxima vai buscar.
            resposta = await asyncio.shield(tarefa)
            if dados.get("voz"):
                falas[id_mensagem] = asyncio.current_task()
            await websocket.send_json({"tipo": "resposta", "id": id_mensagem, **resposta.model_dump()})
            if dados.get("voz"):
                texto = pesquisa.sem_citacoes(resposta.texto) if resposta.fontes else resposta.texto
                await _enviar_fala(websocket, id_mensagem, texto)
        except (WebSocketDisconnect, asyncio.CancelledError):
            raise
        except Exception as erro:
            await websocket.send_json({"tipo": "erro", "id": id_mensagem, "mensagem": modelos.explicar(erro)})
    except (WebSocketDisconnect, RuntimeError):
        logger.info("Conexao fechada antes de entregar a resposta")
    finally:
        falas.pop(id_mensagem, None)
        if _telas.get(id_mensagem) is websocket:
            del _telas[id_mensagem]


async def _retirar_oferta(desta: WebSocket) -> None:
    """Tira o aviso de guardar a conversa da outra tela em que ele estiver; `desta` tira o dela sozinha."""
    tela = oferta.retirar()
    if tela is None or tela is desta:
        return
    try:
        await tela.send_json({"tipo": "oferta", "oferecer": False})
    except (WebSocketDisconnect, RuntimeError):
        logger.info("A tela do aviso ja tinha fechado")


async def _tratar_oferta(websocket: WebSocket, dados: dict, _: dict[str, asyncio.Task]) -> None:
    """O aviso de guardar a conversa: a tela pergunta se deve mostrar, ou conta que ele nao quis."""
    try:
        if dados["tipo"] == "dispensar_oferta":
            await run_in_threadpool(oferta.dispensar, str(dados.get("ate")))
            await _retirar_oferta(websocket)
            return
        respondendo = any(not tarefa.done() for tarefa in _respostas.values())
        resposta = await run_in_threadpool(oferta.avaliar, dados.get("motivo"), websocket, respondendo)
        await websocket.send_json({"tipo": "oferta", **resposta})
    except (WebSocketDisconnect, RuntimeError):
        logger.info("Conexao fechada antes de responder sobre o aviso")
    except Exception as erro:
        # Um aviso a menos nao pode atrapalhar a conversa.
        logger.warning("Nao consegui conferir se ha conversa sem resumo (%s)", type(erro).__name__)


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


# O resto e mensagem da conversa.
_ATENDENTES = {"ouvir_resumo": _falar_resumo, "oferta": _tratar_oferta, "dispensar_oferta": _tratar_oferta}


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
    texto = resposta.texto
    if resposta.confirmacao:
        # Aqui nao ha o quadro do pedido: o "sim" precisa vir depois de ler tudo.
        detalhes = [d for acao in resposta.confirmacao["acoes"] for d in acao["detalhes"]]
        texto += "".join(f"\n\n{detalhe['rotulo']}: {detalhe['valor']}" for detalhe in detalhes)
    if resposta.fontes:
        linhas = (f"{n}. {fonte['site']}: {fonte['endereco']}" for n, fonte in enumerate(resposta.fontes, 1))
        texto += "\n\nFontes:\n" + "\n".join(linhas)
    return RespostaChat(resposta=texto, opcoes=resposta.opcoes)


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

    # O handshake do WebSocket precisa ser aceito antes de fechar com um
    # codigo especifico; fechar antes do accept() produz um encerramento
    # anormal (1006) em vez do codigo 1008 esperado pelo frontend.
    try:
        # Em outra thread: a primeira sessao depois de o servidor ligar le os aparelhos no git.
        liberado = await run_in_threadpool(entrada.liberado, token)
    except aparelhos.Indisponivel:
        # A tela so apaga o que guardou com 1008; com este, tenta de novo.
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return
    if not liberado:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    ola = {"tipo": "ola", "servidor": ID_SERVIDOR, "pesquisa": pesquisa.disponivel()}
    ola["oferta_apos"] = oferta.PARADA_SEGUNDOS
    if agentes.ligado():
        ola["agentes"] = True
    await websocket.send_json(ola)
    atendimentos: set[asyncio.Task[None]] = set()
    falas: dict[str, asyncio.Task] = {}
    try:
        while True:
            dados = await websocket.receive_json()
            # De novo: a sessao pode ter vencido, ou o aparelho ter sido removido, com a tela aberta.
            if not entrada.liberado(token):
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
                break
            if dados.get("tipo") == "ping":
                # A tela usa isto para descobrir se a conexao sobreviveu ao celular bloqueado.
                await websocket.send_json({"tipo": "pong"})
                continue
            if dados.get("tipo") == "calar":
                if fala := falas.get(str(dados.get("id"))):
                    fala.cancel()
                continue
            atender = _ATENDENTES.get(dados.get("tipo"), _atender)
            atendimento = asyncio.create_task(atender(websocket, dados, falas))
            atendimentos.add(atendimento)
            atendimento.add_done_callback(atendimentos.discard)
    except WebSocketDisconnect:
        pass
    finally:
        for atendimento in atendimentos:
            atendimento.cancel()


app.include_router(agentes.rotas, dependencies=[Depends(exigir_token_http)])
app.include_router(cerebros.rotas, dependencies=[Depends(exigir_token_http)])


@app.get("/sw.js", include_in_schema=False)
def service_worker() -> Response:
    return Response(tela_offline.montar(DIRETORIO_FRONTEND), media_type="text/javascript", headers=tela_offline.CABECALHOS)


app.mount("/", tela_offline.ArquivosDaTela(directory=DIRETORIO_FRONTEND, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    endereco = "127.0.0.1" if piloto.so_neste_pc() else "0.0.0.0"
    uvicorn.run("backend.main:app", host=endereco, port=config.PORT, reload=True)
