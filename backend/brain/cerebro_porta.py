"""A porta por onde um cerebro de fora pede as ferramentas da KORA: um servidor MCP so deste computador.

Ela vive junto com o programa, mas so age durante um turno (ver `turno`): fora dele, toda chamada e recusada, mesmo
com a senha certa. Quem executa e sempre a KORA, na propria thread do turno: a trava de confirmacao.py depende disso,
porque fora de um turno ela deixaria passar. E so executa o que o programa anunciou naquele mesmo turno: uma chamada
atrasada, de um turno anterior, nao tem anuncio. O programa so recebe o nome, a descricao e o resultado.

Nenhum texto sai daqui com "@" (ver esconder_arroba), e o que volta e desfeito antes de a ferramenta rodar.
"""

import inspect
import json
import logging
import queue
import secrets
import threading
import typing
from collections.abc import Callable, Iterator
from contextlib import contextmanager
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
# O codigo do "@" em JSON. O modelo entende, e nenhum programa procura arquivos por ele.
ARROBA = "\\u0040"
NAO_ATENDE_MAIS = {"error": "Esta resposta ja terminou"}
NAO_ANUNCIADA = {"error": "Esse pedido nao faz parte desta resposta"}


def _trocar(valor: object, de: str, por: str) -> object:
    if isinstance(valor, str):
        return valor.replace(de, por)
    if isinstance(valor, dict):
        return {_trocar(nome, de, por): _trocar(item, de, por) for nome, item in valor.items()}
    if isinstance(valor, list):
        return [_trocar(item, de, por) for item in valor]
    return valor


def esconder_arroba(valor: object) -> object:
    """Para tudo o que vai ao programa: o Claude Code troca "@caminho" pelo conteudo do arquivo, sem passar pela porta.

    Um texto da conversa, da memoria ou de uma nota poderia levar assim qualquer arquivo, ate da pasta Pessoal. A
    documentacao so fala da troca nas mensagens; aqui vale para todos os textos, para nao depender disso.
    """
    return _trocar(valor, "@", ARROBA)


def mostrar_arroba(valor: object) -> object:
    """Para tudo o que volta: se o modelo copiar o codigo, o e-mail e salvo e mostrado com "@"."""
    return _trocar(valor, ARROBA, "@")


@dataclass
class Chamada:
    nome: str
    # Como vieram, para comparar com o anuncio; quem executa usa `para_usar`.
    argumentos: object
    retorno: dict = field(default_factory=lambda: dict(NAO_ATENDE_MAIS))
    pronta: threading.Event = field(default_factory=threading.Event)

    def __post_init__(self) -> None:
        self.para_usar = mostrar_arroba(self.argumentos)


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


def declarar(ferramentas: list[Callable]) -> list[dict]:
    """O que o programa fica sabendo de cada ferramenta."""
    funcoes = [reserva._declarar(f)["function"] for f in ferramentas if len(Porta.nome_la_fora(f.__name__)) <= MAX_NOME]
    return [
        {
            "name": funcao["name"],
            "description": esconder_arroba(funcao["description"] or ""),
            "inputSchema": esconder_arroba(funcao["parameters"]),
            # Sem isto, o Claude Code guardaria em arquivo um resultado maior que 50 mil letras.
            "_meta": {"anthropic/maxResultSizeChars": MAX_RESULTADO},
        }
        for funcao in funcoes
    ]


class Vez:
    """O que vale so durante uma resposta. Chega em `caixa`; a thread do turno responde com `atender`."""

    def __init__(self, turno: confirmacao.Turno, ferramentas: list[Callable], caixa: queue.Queue):
        self._turno = turno
        self._por_nome = {f.__name__: f for f in ferramentas if len(Porta.nome_la_fora(f.__name__)) <= MAX_NOME}
        self.caixa = caixa
        self.feitas: dict[str, Chamada] = {}
        self._anunciadas: list[tuple[object, object]] = []
        # O que foi usado, no formato do Gemini (ver acoes.listar e opcoes.ler).
        self.consultas: list[types.Content] = []

    def anunciar(self, nome: str, argumentos: object) -> None:
        """O programa escreveu, neste turno, que vai usar esta ferramenta."""
        self._anunciadas.append((nome, argumentos or {}))

    def foi_anunciada(self, chamada: Chamada) -> bool:
        return (Porta.nome_la_fora(chamada.nome), chamada.argumentos) in self._anunciadas

    def atender(self, chamada: Chamada, texto_antes: str = "") -> None:
        """Executa a ferramenta. `texto_antes` e o que o cerebro escreveu antes de pedir."""
        chamada.retorno = self._executar(chamada)
        # So as que existem viram historico: o nome vem do programa.
        if chamada.nome in self._por_nome:
            argumentos = chamada.para_usar if isinstance(chamada.para_usar, dict) else {}
            pedido = types.Part(function_call=types.FunctionCall(name=chamada.nome, args=argumentos))
            volta = types.Part(function_response=types.FunctionResponse(name=chamada.nome, response=chamada.retorno))
            antes = [types.Part(text=texto_antes)] if texto_antes else []
            self.consultas += [
                types.Content(role="model", parts=[*antes, pedido]),
                types.Content(role="user", parts=[volta]),
            ]
        chamada.pronta.set()

    @staticmethod
    def recusar(chamada: Chamada) -> None:
        chamada.retorno = dict(NAO_ANUNCIADA)
        chamada.pronta.set()

    def _executar(self, chamada: Chamada) -> dict:
        if confirmacao.turno_atual() is not self._turno:
            return dict(NAO_ATENDE_MAIS)
        if not self.foi_anunciada(chamada):
            return dict(NAO_ANUNCIADA)
        # Cada anuncio vale uma execucao.
        self._anunciadas.remove((Porta.nome_la_fora(chamada.nome), chamada.argumentos))
        ferramenta = self._por_nome.get(chamada.nome)
        if ferramenta is None:
            return {"error": "Essa ferramenta nao existe na KORA"}
        if len(self.feitas) > MAX_CHAMADAS:
            return {"error": "Ferramentas demais em uma resposta so: responda com o que ja tem"}
        try:
            return {"result": ferramenta(**_conferir(ferramenta, chamada.para_usar))}
        except Exception as erro:
            logger.warning("A ferramenta %s deu erro (%s)", chamada.nome, type(erro).__name__)
            return {"error": str(erro)}


class Porta:
    """Use com `with`, enquanto o programa estiver aberto. A senha nasce e morre com ela."""

    def __init__(self, ferramentas: list[Callable]):
        self.declaracoes = declarar(ferramentas)
        self._trava = threading.Lock()
        self._vez: Vez | None = None
        self.senha = secrets.token_urlsafe(32)

    @staticmethod
    def nome_la_fora(nome: str) -> str:
        return f"mcp__{NOME}__{nome}"

    @property
    def nomes(self) -> set[str]:
        return {self.nome_la_fora(declaracao["name"]) for declaracao in self.declaracoes}

    @property
    def endereco(self) -> str:
        return f"http://127.0.0.1:{self._servidor.server_port}/mcp"

    def __enter__(self) -> "Porta":
        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), _atendente(self))
        self._servidor.daemon_threads = True
        threading.Thread(target=self._servidor.serve_forever, args=(0.1,), daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()

    @contextmanager
    def turno(self, ferramentas: list[Callable], caixa: queue.Queue) -> Iterator[Vez]:
        """Deixa a porta agir ate o fim do bloco. So dentro de um turno da KORA, e um de cada vez."""
        turno = confirmacao.turno_atual()
        if turno is None:
            raise RuntimeError("As ferramentas da KORA so funcionam dentro de uma conversa")
        vez = Vez(turno, ferramentas, caixa)
        with self._trava:
            if self._vez is not None:
                raise RuntimeError("A porta ja esta em outra resposta")
            self._vez = vez
        try:
            yield vez
        finally:
            with self._trava:
                self._vez = None
                for chamada in vez.feitas.values():
                    chamada.pronta.set()

    # --- Nas threads do servidor ---

    def _pedir(self, id_do_pedido: object, nome: object, argumentos: object) -> dict:
        # Se a conexao cair, o programa repete o mesmo pedido: ele recebe o resultado, sem executar de novo.
        marca = json.dumps([id_do_pedido, nome, argumentos], sort_keys=True)
        with self._trava:
            vez = self._vez
            if vez is None:
                logger.warning("Uma ferramenta foi pedida fora de uma resposta, e eu recusei")
                return dict(NAO_ATENDE_MAIS)
            chamada = vez.feitas.get(marca)
            if chamada is None:
                chamada = vez.feitas[marca] = Chamada(str(nome), argumentos)
                vez.caixa.put(chamada)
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
            resultado = {"tools": self.declaracoes}
        elif metodo == "tools/call":
            retorno = self._pedir(pedido["id"], parametros.get("name"), parametros.get("arguments") or {})
            texto = esconder_arroba(_sem_segredos(json.dumps(retorno, ensure_ascii=False, default=str)))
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
