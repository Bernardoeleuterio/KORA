"""A porta por onde um cerebro de fora pede as ferramentas da KORA: um servidor MCP so deste computador, que vive so uma resposta.

Quem executa e sempre a KORA, na propria thread do turno: a trava de confirmacao.py depende disso, porque fora de
um turno ela deixaria passar. O programa so recebe o nome, a descricao e o resultado de cada ferramenta.
"""

import inspect
import json
import logging
import queue
import secrets
import threading
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from google.genai import types
from pydantic import TypeAdapter, ValidationError

from backend import config
from backend.brain import confirmacao, reserva

logger = logging.getLogger("kora.cerebro")

NOME = "kora"
VERSOES = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX_PEDIDO = 2 * 1024 * 1024
# Cortar uma nota faria o cerebro salva-la de volta sem o fim: maior que isto, vira erro.
MAX_RESULTADO = 200_000
MAX_NOME = 64
MAX_CHAMADAS = 25
MIN_SEGREDO = 8
NAO_ATENDE_MAIS = {"error": "Esta resposta ja terminou"}


@dataclass
class Chamada:
    nome: str
    argumentos: object
    retorno: dict = field(default_factory=lambda: dict(NAO_ATENDE_MAIS))
    pronta: threading.Event = field(default_factory=threading.Event)


def _sem_segredos(texto: str) -> str:
    """O erro do Git, por exemplo, pode trazer o endereco com a chave."""
    for nome, valor in vars(config).items():
        if nome.endswith(("_KEY", "_TOKEN", "_SECRET")) and isinstance(valor, str) and len(valor) >= MIN_SEGREDO:
            texto = texto.replace(valor, "[chave]")
    return texto


def _conferir(ferramenta: Callable, argumentos: object) -> dict:
    """Sem conversao: "false" em texto valeria como verdadeiro, e poderia autorizar um conflito na agenda."""
    if not isinstance(argumentos, dict):
        raise ValueError("Os argumentos precisam ser um objeto")
    inspect.signature(ferramenta).bind(**argumentos)
    tipos = typing.get_type_hints(ferramenta)
    for nome, valor in argumentos.items():
        try:
            TypeAdapter(tipos.get(nome, typing.Any)).validate_python(valor, strict=True)
        except ValidationError as erro:
            raise ValueError(f"O argumento {nome} esta com o tipo errado") from erro
    return argumentos


class Porta:
    """Use com `with`, dentro do turno. As chamadas chegam em `caixa`; quem tem o turno responde com `atender`."""

    def __init__(self, ferramentas: list[Callable], caixa: queue.Queue):
        if confirmacao.turno_atual() is None:
            raise RuntimeError("As ferramentas da KORA so funcionam dentro de uma conversa")
        self._por_nome = {f.__name__: f for f in ferramentas if len(self.nome_la_fora(f.__name__)) <= MAX_NOME}
        self._caixa = caixa
        self._feitas: dict[str, Chamada] = {}
        self._trava = threading.Lock()
        self._aberta = True
        self.senha = secrets.token_urlsafe(32)
        # O que foi usado, no formato do Gemini (ver acoes.listar e opcoes.ler).
        self.consultas: list[types.Content] = []

    @staticmethod
    def nome_la_fora(nome: str) -> str:
        return f"mcp__{NOME}__{nome}"

    @property
    def nomes(self) -> set[str]:
        return {self.nome_la_fora(nome) for nome in self._por_nome}

    @property
    def endereco(self) -> str:
        return f"http://127.0.0.1:{self._servidor.server_port}/mcp"

    def __enter__(self) -> "Porta":
        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), _atendente(self))
        self._servidor.daemon_threads = True
        threading.Thread(target=self._servidor.serve_forever, args=(0.1,), daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        with self._trava:
            self._aberta = False
            for chamada in self._feitas.values():
                chamada.pronta.set()
        self._servidor.shutdown()
        self._servidor.server_close()

    # --- Na thread do turno ---

    def atender(self, chamada: Chamada, texto_antes: str = "") -> None:
        """Executa a ferramenta. `texto_antes` e o que o cerebro escreveu antes de pedir."""
        chamada.retorno = self._executar(chamada)
        # So as que existem viram historico: o nome vem do programa.
        if chamada.nome in self._por_nome:
            argumentos = chamada.argumentos if isinstance(chamada.argumentos, dict) else {}
            pedido = types.Part(function_call=types.FunctionCall(name=chamada.nome, args=argumentos))
            volta = types.Part(function_response=types.FunctionResponse(name=chamada.nome, response=chamada.retorno))
            antes = [types.Part(text=texto_antes)] if texto_antes else []
            self.consultas += [
                types.Content(role="model", parts=[*antes, pedido]),
                types.Content(role="user", parts=[volta]),
            ]
        chamada.pronta.set()

    def _executar(self, chamada: Chamada) -> dict:
        ferramenta = self._por_nome.get(chamada.nome)
        if ferramenta is None:
            return {"error": "Essa ferramenta nao existe na KORA"}
        if confirmacao.turno_atual() is None:
            return dict(NAO_ATENDE_MAIS)
        if len(self._feitas) > MAX_CHAMADAS:
            return {"error": "Ferramentas demais em uma resposta so: responda com o que ja tem"}
        try:
            return {"result": ferramenta(**_conferir(ferramenta, chamada.argumentos))}
        except Exception as erro:
            logger.warning("A ferramenta %s deu erro (%s)", chamada.nome, type(erro).__name__)
            return {"error": str(erro)}

    # --- Nas threads do servidor ---

    def _pedir(self, id_do_pedido: object, nome: object, argumentos: object) -> dict:
        # Se a conexao cair, o programa repete o mesmo pedido: ele recebe o resultado, sem executar de novo.
        marca = json.dumps([id_do_pedido, nome, argumentos], sort_keys=True)
        with self._trava:
            if not self._aberta:
                return dict(NAO_ATENDE_MAIS)
            chamada = self._feitas.get(marca)
            if chamada is None:
                chamada = self._feitas[marca] = Chamada(str(nome), argumentos)
                self._caixa.put(chamada)
        chamada.pronta.wait()
        return chamada.retorno

    def responder(self, pedido: dict) -> dict | None:
        """Um pedido do MCP. None para os avisos, que nao tem resposta."""
        if "id" not in pedido:
            return None
        parametros = pedido.get("params") if isinstance(pedido.get("params"), dict) else {}
        metodo = pedido.get("method")
        if metodo == "initialize":
            versao = parametros.get("protocolVersion")
            resultado = {
                "protocolVersion": versao if versao in VERSOES else VERSOES[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": NOME, "version": "1"},
            }
        elif metodo == "tools/list":
            resultado = {"tools": [self._declarar(ferramenta) for ferramenta in self._por_nome.values()]}
        elif metodo == "tools/call":
            retorno = self._pedir(pedido["id"], parametros.get("name"), parametros.get("arguments") or {})
            texto = _sem_segredos(json.dumps(retorno, ensure_ascii=False, default=str))
            if len(texto) > MAX_RESULTADO:
                retorno = {"error": "Resultado grande demais. Peca uma parte menor, com ler_secao_da_nota, por exemplo"}
                texto = json.dumps(retorno)
            resultado = {"content": [{"type": "text", "text": texto}], "isError": "error" in retorno}
        elif metodo == "ping":
            resultado = {}
        else:
            erro = {"code": -32601, "message": "Metodo desconhecido"}
            return {"jsonrpc": "2.0", "id": pedido["id"], "error": erro}
        return {"jsonrpc": "2.0", "id": pedido["id"], "result": resultado}

    @staticmethod
    def _declarar(ferramenta: Callable) -> dict:
        funcao = reserva._declarar(ferramenta)["function"]
        return {
            "name": funcao["name"],
            "description": funcao["description"] or "",
            "inputSchema": funcao["parameters"],
            # Sem isto, o Claude Code guardaria em arquivo um resultado maior que 50 mil letras.
            "_meta": {"anthropic/maxResultSizeChars": MAX_RESULTADO},
        }


def _atendente(porta: Porta) -> type[BaseHTTPRequestHandler]:
    class Atendente(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        # Uma conexao parada nao segura a thread para sempre.
        timeout = 300

        def do_POST(self) -> None:
            tamanho = self.headers.get("Content-Length", "")
            if not self._pode() or not tamanho.isdigit() or int(tamanho) > MAX_PEDIDO:
                self.close_connection = True
                self._mandar(403)
                return
            try:
                pedido = json.loads(self.rfile.read(int(tamanho)))
                resposta = porta.responder(pedido) if isinstance(pedido, dict) else None
            except (ValueError, RecursionError):
                self._mandar(400)
                return
            self._mandar(200 if resposta else 202, resposta)

        def do_GET(self) -> None:
            self._mandar(405)

        do_DELETE = do_GET

        def _pode(self) -> bool:
            # Uma pagina aberta no navegador mandaria a origem dela, e um dominio de fora, outro Host.
            certo = f"Bearer {porta.senha}".encode()
            recebido = self.headers.get("Authorization", "").encode("utf-8", "replace")
            aqui = self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
            return aqui and self.path == "/mcp" and "Origin" not in self.headers and secrets.compare_digest(recebido, certo)

        def _mandar(self, codigo: int, corpo: dict | None = None) -> None:
            dados = json.dumps(corpo).encode() if corpo else b""
            self.send_response(codigo)
            if dados:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except OSError:
                self.close_connection = True  # O programa fechou antes de ler a resposta.

        def log_message(self, *_) -> None:
            pass

    return Atendente
