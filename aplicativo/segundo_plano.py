"""As rotas do segundo plano: a escolha do dono, pela tela, e os avisos novos, para o iniciador. So no aplicativo.

Ficam em uma aplicacao separada da KORA: o site nao recebe nem o codigo.
"""

import os
import secrets
import threading
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, StrictBool

from aplicativo import avisos, escolhas, ouvido
from backend import main
from backend.brain import cerebro_claude

ROTA = "/aplicativo/segundo-plano"
ROTA_DOS_AVISOS = f"{ROTA}/avisos"
# So o iniciador, que ligou este processo, sabe: a tela e os outros programas nao pedem os avisos por aqui.
_segredo = os.environ.pop("KORA_APLICATIVO_SEGREDO", "")

app = FastAPI(openapi_url=None)


class Escolha(BaseModel):
    ligado: StrictBool
    ouvir: StrictBool = False


class Janela(BaseModel):
    janela: Literal[avisos.JANELAS]


def _para_tela() -> dict:
    escolhido = escolhas.ler()
    return {"ligado": escolhido.ligado, "ouvir": escolhido.ouvir, "sem_ouvir": ouvido.indisponivel()}


@app.get(ROTA, dependencies=[Depends(main.exigir_token_http)])
def ver() -> dict:
    return _para_tela()


@app.post(ROTA, dependencies=[Depends(main.exigir_token_http)])
def escolher(escolha: Escolha) -> dict:
    """O iniciador ve a mudanca no arquivo, em ate um segundo."""
    if escolha.ouvir and (motivo := ouvido.indisponivel()):
        raise HTTPException(status.HTTP_409_CONFLICT, motivo)
    try:
        escolhas.guardar(escolhas.Escolhas(escolha.ligado, escolha.ligado and escolha.ouvir))
    except OSError as erro:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "Não consegui guardar a escolha neste computador."
        ) from erro
    return _para_tela()


@app.post(ROTA_DOS_AVISOS)
def avisos_novos(situacao: Janela, x_kora_segredo: str = Header(default="")) -> dict:
    if not _segredo or not secrets.compare_digest(x_kora_segredo.encode(), _segredo.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    if situacao.janela == avisos.FECHADA:
        # Sem janela ninguem conversa: o Claude aberto nao espera os 10 minutos parado. Em outra linha, porque
        # fechar espera a resposta em andamento, se houver.
        threading.Thread(target=cerebro_claude.fechar, daemon=True).start()
    return {"avisos": avisos.novos(situacao.janela)}
