"""A KORA ligada pelo aplicativo: so em 127.0.0.1, sem recarregar sozinha, e para quando o iniciador pede ou morre.

Uso (so pelo iniciador.py): python -m aplicativo.servidor PORTA PID_DO_INICIADOR
"""

import os
import sys
import threading

import uvicorn
from starlette.responses import PlainTextResponse

from aplicativo import windows
from backend import main
from backend.brain import piloto

SEGUNDOS_PARA_ENCERRAR = 3


class SoDaTela:
    """Recusa pedido que nao saiu da tela da KORA neste PC, mesmo com o piloto e os agentes desligados."""

    def __init__(self, app, marca: str = ""):
        self.app = app
        self.marca = marca.encode("ascii")

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan" or piloto.pedido_local(scope):
            await self.app(scope, receive, self._marcar(send) if scope.get("path") == "/health" else send)
        elif scope["type"] == "http":
            await PlainTextResponse(piloto.RECUSA, status_code=403)(scope, receive, send)
        else:
            await receive()
            await send({"type": "websocket.close", "code": 1008})

    def _marcar(self, send):
        # O iniciador confere a marca: outro programa na mesma porta nao passa pela KORA.
        async def enviar(mensagem):
            if mensagem["type"] == "http.response.start":
                mensagem["headers"] = [*mensagem.get("headers", []), (b"x-kora-aplicativo", self.marca)]
            await send(mensagem)

        return enviar


def ligar(porta: int, iniciador: int) -> None:
    app = SoDaTela(main.app, os.environ.pop("KORA_APLICATIVO_MARCA", ""))
    servidor = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=porta,
            # O registro de acessos mostraria a senha, que vai no endereco do /ws.
            access_log=False,
            log_level="warning",
            proxy_headers=False,
            timeout_graceful_shutdown=SEGUNDOS_PARA_ENCERRAR,
        )
    )

    def vigiar() -> None:
        windows.esperar_fim(iniciador)
        servidor.should_exit = True

    threading.Thread(target=vigiar, daemon=True).start()
    servidor.run()


if __name__ == "__main__":
    ligar(int(sys.argv[1]), int(sys.argv[2]))
