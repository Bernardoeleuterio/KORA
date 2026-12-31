"""A KORA ligada pelo aplicativo: so em 127.0.0.1, sem recarregar sozinha, e para quando o iniciador pede ou morre.

Uso (so pelo iniciador.py): python -m aplicativo.servidor PORTA PID_DO_INICIADOR
"""

import os
import sys
import threading
from pathlib import Path

import uvicorn
from starlette.responses import FileResponse, HTMLResponse, PlainTextResponse

from aplicativo import segundo_plano, windows
from backend import main, tela_offline
from backend.brain import cerebros, piloto

SEGUNDOS_PARA_ENCERRAR = 3

# O escritorio 3D, outro programa deste PC (o mesmo endereco esta em tela/escritorio.js).
ESCRITORIO = "http://127.0.0.1:8050"
TELA = Path(__file__).parent / "tela"
# O que so o aplicativo tem: o escritorio, a escolha do cerebro e o que fazer com a janela fechada.
PARTES = ("escritorio", "cerebro", "segundo-plano")
DA_TELA = {
    f"/aplicativo/{parte}.{fim}": tipo for parte in PARTES for fim, tipo in (("js", "text/javascript"), ("css", "text/css"))
}
MARCAS = {
    "</head>": "".join(f'    <link rel="stylesheet" href="/aplicativo/{parte}.css" />\n' for parte in PARTES) + "</head>",
    "</body>": "".join(f'    <script src="/aplicativo/{parte}.js"></script>\n' for parte in PARTES) + "</body>",
}


class ComPartesDoAplicativo:
    """Poe na tela o que so o aplicativo tem, e atende as rotas do segundo plano. Fica aqui, e nao em frontend/, para o site nao mudar em nada."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        app = self.app
        if scope["type"] == "http" and scope["path"] in (segundo_plano.ROTA, segundo_plano.ROTA_DOS_AVISOS):
            app = segundo_plano.app
        elif scope["type"] == "http" and scope["method"] == "GET":
            if scope["path"] in ("/", "/index.html"):
                # A unica pagina que pode aparecer dentro da KORA.
                so_ele = {"Content-Security-Policy": f"frame-src {ESCRITORIO}"}
                app = HTMLResponse(self._pagina(), headers={**tela_offline.CABECALHOS, **so_ele})
            elif scope["path"] in DA_TELA:
                tipo = DA_TELA[scope["path"]]
                app = FileResponse(TELA / Path(scope["path"]).name, media_type=tipo, headers=tela_offline.CABECALHOS)
        await app(scope, receive, send)

    def _pagina(self) -> str:
        pagina = (main.DIRETORIO_FRONTEND / "index.html").read_text(encoding="utf-8")
        for marca, com_as_partes in MARCAS.items():
            pagina = pagina.replace(marca, com_as_partes)
        return pagina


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
    piloto.no_aplicativo = True
    app = SoDaTela(ComPartesDoAplicativo(main.app), os.environ.pop("KORA_APLICATIVO_MARCA", ""))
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
    cerebros.ao_abrir()
    try:
        servidor.run()
    finally:
        cerebros.ao_fechar()


if __name__ == "__main__":
    ligar(int(sys.argv[1]), int(sys.argv[2]))
