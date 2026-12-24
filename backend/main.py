"""Servidor FastAPI do KORA: rotas de chat (texto e WebSocket) e frontend estatico."""

import base64
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import config
from backend.brain import briefing, busca_semantica, historico, llm, tools
from backend.voice import tts

DIRETORIO_FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

RESPOSTA_VAZIA = "Nao consegui formular uma resposta. Pode perguntar de novo?"


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    # Adianta o indice da busca enquanto o usuario ainda esta escrevendo.
    busca_semantica.atualizar_em_segundo_plano()
    yield


app = FastAPI(title="KORA", lifespan=ciclo_de_vida)


class MensagemChat(BaseModel):
    mensagem: str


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


def _responder(mensagem: str) -> str:
    """Pergunta ao Gemini com as ferramentas e o historico recente, e salva os dois turnos."""
    turnos_anteriores = historico.carregar_recentes()
    resposta = llm.perguntar(mensagem, tools=tools.FERRAMENTAS, historico=turnos_anteriores)
    # O Gemini pode terminar sem texto depois de usar ferramentas.
    texto = resposta.text or RESPOSTA_VAZIA
    historico.salvar_turno("usuario", mensagem)
    historico.salvar_turno("kora", texto)
    return texto


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/chat", response_model=RespostaChat, dependencies=[Depends(exigir_token_http)])
def chat(corpo: MensagemChat) -> RespostaChat:
    return RespostaChat(resposta=_responder(corpo.mensagem))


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

    Sem streaming desde a Etapa 20: a resposta vai em um unico `pedaco`, porque
    o streaming nao funciona junto com as ferramentas (ver llm.perguntar_stream).
    """
    await websocket.accept()

    if config.KORA_ACCESS_TOKEN and token != config.KORA_ACCESS_TOKEN:
        # O handshake do WebSocket precisa ser aceito antes de fechar com um
        # codigo especifico; fechar antes do accept() produz um encerramento
        # anormal (1006) em vez do codigo 1008 esperado pelo frontend.
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    try:
        while True:
            dados = await websocket.receive_json()
            mensagem = dados.get("mensagem", "")
            voz = bool(dados.get("voz", False))
            try:
                # Em outra thread: a chamada e bloqueante e pararia o servidor inteiro.
                resposta = await run_in_threadpool(_responder, mensagem)
                await websocket.send_json({"tipo": "pedaco", "texto": resposta})
                await websocket.send_json({"tipo": "fim"})

                if voz:
                    audio = await tts.sintetizar(resposta)
                    await websocket.send_bytes(audio)
            except Exception as erro:
                await websocket.send_json({"tipo": "erro", "mensagem": str(erro)})
    except WebSocketDisconnect:
        pass


app.mount("/", StaticFiles(directory=DIRETORIO_FRONTEND, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=config.PORT, reload=True)
