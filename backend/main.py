"""Servidor FastAPI do KORA: rotas de chat (texto e WebSocket) e frontend estatico."""

import asyncio
import base64
import logging
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import config
from backend.brain import acoes, briefing, busca_semantica, confirmacao, historico, imagem, llm, tools
from backend.voice import tts

logger = logging.getLogger("kora.servidor")

DIRETORIO_FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

AVISO_SEM_FERRAMENTAS = "Cota do Gemini esgotada: esta resposta não teve acesso às notas nem à agenda."
AVISO_SEM_FOTO = "Cota do Gemini esgotada: esta resposta não viu a foto e não teve acesso às notas nem à agenda."
RESPOSTA_VAZIA = "Nao consegui formular uma resposta. Pode perguntar de novo?"


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    # Adianta o indice da busca enquanto o usuario ainda esta escrevendo.
    busca_semantica.atualizar_em_segundo_plano()
    yield


app = FastAPI(title="KORA", lifespan=ciclo_de_vida)


class MensagemChat(BaseModel):
    mensagem: str
    # Imagem em base64, sem o prefixo "data:".
    foto: str | None = None


class RespostaChat(BaseModel):
    resposta: str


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


def _perguntar_ao_gemini(mensagem: str, desconfiar: bool, foto_nova: imagem.Foto | None) -> Resposta:
    """Pergunta ao Gemini com as ferramentas e o historico recente."""
    foto = foto_nova or imagem.recente()
    extras = {"foto": foto} if foto else {}
    turnos_anteriores = historico.carregar_recentes()
    # O texto dentro de uma foto e de terceiros: gravar algo a partir dela pede o "sim" do usuario.
    with confirmacao.novo_turno(desconfiar or foto is not None) as turno:
        resposta = llm.perguntar(mensagem, tools=tools.FERRAMENTAS, historico=turnos_anteriores, **extras)
    if foto_nova:
        # So depois da resposta: uma foto que o Gemini recusa nao pode estragar as proximas mensagens.
        imagem.lembrar(foto_nova)
    pedido = confirmacao.concluir_turno(turno)
    texto = pedido.perguntar_depois_de(resposta.text) if pedido else resposta.text
    aviso = None
    if getattr(resposta, "sem_ferramentas", False):
        aviso = AVISO_SEM_FOTO if foto else AVISO_SEM_FERRAMENTAS
    return Resposta(
        # O Gemini pode terminar sem texto depois de usar ferramentas.
        texto=texto or RESPOSTA_VAZIA,
        acoes=acoes.listar(resposta),
        aviso=aviso,
        confirmacao=pedido.para_tela() if pedido else None,
    )


def _responder(mensagem: str, escolha: dict | None = None, foto: imagem.Foto | None = None) -> Resposta:
    """Responde a mensagem e salva os dois turnos. `escolha` e o botao de um pedido de confirmacao."""
    if foto and not mensagem.strip():
        mensagem = imagem.PERGUNTA_PADRAO
    registro = f"{imagem.MARCA_HISTORICO} {mensagem}" if foto else mensagem
    # Com a marca, "sim" junto de uma foto nova nunca confirma um pedido anterior.
    decisao = confirmacao.decidir(registro, escolha)
    if decisao.texto is None:
        resposta = _perguntar_ao_gemini(mensagem, decisao.desconfiar, foto)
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


def _responder_uma_vez(
    id_mensagem: str, mensagem: str, escolha: dict | None = None, foto: imagem.Foto | None = None
) -> asyncio.Task[Resposta]:
    if id_mensagem not in _respostas:
        # Em outra thread: a chamada e bloqueante e pararia o servidor inteiro.
        _respostas[id_mensagem] = asyncio.create_task(run_in_threadpool(_responder, mensagem, escolha, foto))
        while len(_respostas) > MAX_RESPOSTAS_GUARDADAS:
            _respostas.popitem(last=False)
    return _respostas[id_mensagem]


async def _enviar_fala(websocket: WebSocket, texto: str) -> None:
    try:
        audio = await tts.sintetizar(texto)
    except Exception as erro:
        # So o tipo: a mensagem do edge-tts traz a URL inteira do servico.
        logger.warning("Falha ao gerar a fala (%s)", type(erro).__name__)
        await websocket.send_json({"tipo": "aviso", "mensagem": "Não consegui gerar a voz desta resposta."})
        return
    await websocket.send_bytes(audio)


async def _atender(websocket: WebSocket, dados: dict) -> None:
    """Responde uma mensagem do /ws. Se a conexao cair no meio, a resposta continua guardada."""
    id_mensagem = str(dados.get("id") or uuid.uuid4())
    try:
        try:
            if dados.get("foto_perdida") and id_mensagem not in _respostas:
                # A tela recarregou e reenviou so o texto: sem a foto, a resposta seria inventada.
                raise imagem.FotoInvalida(imagem.FOTO_PERDIDA)
            foto = imagem.ler(dados.get("foto"))
            # shield: fechar esta conexao nao pode cancelar a resposta que a proxima vai buscar.
            resposta = await asyncio.shield(
                _responder_uma_vez(id_mensagem, dados.get("mensagem", ""), dados.get("confirmacao"), foto)
            )
            await websocket.send_json({"tipo": "resposta", "id": id_mensagem, **resposta.model_dump()})
            if dados.get("voz"):
                await _enviar_fala(websocket, resposta.texto)
        except (WebSocketDisconnect, asyncio.CancelledError):
            raise
        except Exception as erro:
            await websocket.send_json({"tipo": "erro", "id": id_mensagem, "mensagem": str(erro)})
    except (WebSocketDisconnect, RuntimeError):
        logger.info("Conexao fechada antes de entregar a resposta")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/chat", response_model=RespostaChat, dependencies=[Depends(exigir_token_http)])
def chat(corpo: MensagemChat) -> RespostaChat:
    try:
        foto = imagem.ler(corpo.foto)
        return RespostaChat(resposta=_responder(corpo.mensagem, foto=foto).texto)
    except imagem.FotoInvalida as erro:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(erro)) from erro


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
    """Responde em texto e, se `voz` for pedido, envia o audio depois (em binario).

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
    try:
        while True:
            dados = await websocket.receive_json()
            if dados.get("tipo") == "ping":
                # A tela usa isto para descobrir se a conexao sobreviveu ao celular bloqueado.
                await websocket.send_json({"tipo": "pong"})
                continue
            atendimento = asyncio.create_task(_atender(websocket, dados))
            atendimentos.add(atendimento)
            atendimento.add_done_callback(atendimentos.discard)
    except WebSocketDisconnect:
        pass
    finally:
        for atendimento in atendimentos:
            atendimento.cancel()


app.mount("/", StaticFiles(directory=DIRETORIO_FRONTEND, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=config.PORT, reload=True)
