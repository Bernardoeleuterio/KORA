"""As rotas do segundo plano: a escolha do dono, pela tela, e os avisos novos, para o iniciador. So no aplicativo.

Ficam em uma aplicacao separada da KORA: o site nao recebe nem o codigo.
"""

import os
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, StrictBool

from aplicativo import avisos, escolhas
from backend import main

ROTA = "/aplicativo/segundo-plano"
ROTA_DOS_AVISOS = f"{ROTA}/avisos"
# So o iniciador, que ligou este processo, sabe: a tela e os outros programas nao pedem os avisos por aqui.
_segredo = os.environ.pop("KORA_APLICATIVO_SEGREDO", "")

app = FastAPI(openapi_url=None)


class Escolha(BaseModel):
    ligado: StrictBool


class Janela(BaseModel):
    janela: Literal[avisos.JANELAS]


def _para_tela() -> dict:
    return {"ligado": escolhas.ler().ligado}


@app.get(ROTA, dependencies=[Depends(main.exigir_token_http)])
def ver() -> dict:
    return _para_tela()


@app.post(ROTA, dependencies=[Depends(main.exigir_token_http)])
def escolher(escolha: Escolha) -> dict:
    """O iniciador ve a mudanca no arquivo, em ate um segundo."""
    try:
        escolhas.guardar(escolhas.Escolhas(escolha.ligado))
    except OSError as erro:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "Não consegui guardar a escolha neste computador."
        ) from erro
    return _para_tela()


@app.post(ROTA_DOS_AVISOS)
def avisos_novos(situacao: Janela, x_kora_segredo: str = Header(default="")) -> dict:
    if not _segredo or not secrets.compare_digest(x_kora_segredo.encode(), _segredo.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    return {"avisos": avisos.novos(situacao.janela)}
