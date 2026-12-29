"""O Claude como cerebro da KORA: o Claude Code oficial deste computador, com o login e o plano do dono, sem chave de API.

Um programa por mensagem, um de cada vez. Ele nasce sem nenhuma ferramenta propria e so pode pedir as da KORA (ver
cerebro_porta.py); se abrir com qualquer outra, e encerrado na hora. A conversa vai inteira em cada mensagem e a
transcricao nao fica guardada no computador. Os ganchos do dono (o Seguranca) continuam valendo: por isso nada de
--restricted, --bare ou --safe-mode aqui.
"""

import json
import logging
import queue
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from google.genai import types

from backend import config
from backend.brain import agentes_programas, llm
from backend.brain.cerebro_porta import NOME, Chamada, Porta

logger = logging.getLogger("kora.cerebro")

LIMITE, DEMORA, CAIU, LOGIN, ESTRANHO, INTRUSA, COBRANCA, OCUPADO, NAO_ABRIU = (
    "limite", "demora", "caiu", "login", "estranho", "intrusa", "cobranca", "ocupado", "nao_abriu",
)  # fmt: skip

# Sem contar o tempo das ferramentas, que e da KORA.
PRAZO = 90
ESPERA_DA_VEZ = 30
MAX_LINHA = 4 * 1024 * 1024
MAX_SAIDA = 32 * 1024 * 1024
MAX_PASSOS = "20"

INSTRUCAO = (
    "As suas unicas ferramentas sao as da KORA. Voce nao tem terminal, arquivos nem internet: nunca diga que usou. "
    "Se uma ferramenta for recusada, conte isso ao usuario e nao diga que fez. O usuario manda um JSON com a conversa "
    "ate aqui e a mensagem de agora: responda so a mensagem de agora, em texto comum, sem JSON."
)

AMBIENTE = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
    "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    # As ferramentas da KORA inteiras desde o comeco, sem a ferramenta de procurar ferramentas.
    "ENABLE_TOOL_SEARCH": "false",
    # A pesquisa na web da KORA passa do minuto que ele espera por padrao.
    "MCP_TOOL_TIMEOUT": "180000",
    # Quem insiste e a KORA, com o Gemini.
    "CLAUDE_CODE_MAX_RETRIES": "1",
}


class CerebroFalhou(Exception):
    """`volta_em`: a hora (epoch) em que o proprio programa disse que o limite volta. `texto`: uma explicacao ja pronta."""

    def __init__(self, motivo: str, volta_em: float | None = None, texto: str = ""):
        super().__init__(motivo)
        self.motivo = motivo
        self.volta_em = volta_em
        self.texto = texto


@dataclass
class Resposta:
    """O mesmo que o resto da KORA le da resposta do Gemini."""

    text: str
    automatic_function_calling_history: list[types.Content] = field(default_factory=list)
    sem_ferramentas: bool = False
    usage_metadata: None = None
    aviso: str = ""


def comando() -> list[str]:
    """O programa, sem executa-lo. Os testes trocam esta funcao por um programa de mentira."""
    return agentes_programas.comando_do("claude", [Path(__file__).resolve().parents[2]])


def indisponivel() -> str:
    if not config.KORA_CEREBRO_CLAUDE:
        return "Pronto, mas desligado: falta o primeiro teste, só com o seu sim."
    try:
        comando()
    except agentes_programas.AgenteRecusado as erro:
        return str(erro)
    return ""


def montar_comando(programa: list[str], modelo: str, pasta: Path) -> list[str]:
    return [
        *programa, "-p",
        "--model", modelo,
        # Conversa, e nao programacao: pensar menos responde antes e gasta menos do plano.
        "--effort", "low",
        "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--system-prompt-file", str(pasta / "instrucao.txt"),
        "--tools", "",
        "--strict-mcp-config", "--mcp-config", str(pasta / "porta.json"),
        "--allowedTools", f"mcp__{NOME}__*",
        "--permission-mode", "dontAsk", "--permission-prompts", "none",
        "--no-session-persistence", "--disable-slash-commands", "--no-chrome",
        "--max-turns", MAX_PASSOS,
    ]  # fmt: skip


def _escrever_pasta(pasta: Path, instrucao: str, porta: Porta) -> None:
    (pasta / "instrucao.txt").write_text(instrucao, encoding="utf-8")
    servidor = {"type": "http", "url": porta.endereco, "headers": {"Authorization": f"Bearer {porta.senha}"}}
    (pasta / "porta.json").write_text(json.dumps({"mcpServers": {NOME: servidor}}), encoding="utf-8")


class _Programa:
    """O programa e tudo o que ele abrir, com cada linha que ele escreve indo para `caixa`; no fim, vai um None."""

    def __init__(self, args: list[str], pasta: Path, entrada: str, caixa: queue.Queue):
        self._caixa = caixa
        self._job = agentes_programas._Job()
        try:
            self._processo = subprocess.Popen(
                args,
                cwd=pasta,
                env=agentes_programas.montar_ambiente(**AMBIENTE, TEMP=str(pasta), TMP=str(pasta)),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=agentes_programas.SEM_JANELA_E_PARADO,
            )
            try:
                self._job.adotar(self._processo)
            except OSError:
                self._processo.kill()
                raise
        except OSError:
            self._job.encerrar()
            raise
        for tarefa, extras in ((self._ler, ()), (self._escrever, (entrada,))):
            threading.Thread(target=tarefa, args=extras, daemon=True).start()

    def _ler(self) -> None:
        total = 0
        while linha := self._processo.stdout.readline(MAX_LINHA):
            total += len(linha)
            if total > MAX_SAIDA:
                break
            self._caixa.put(linha)
        self._caixa.put(None)

    def _escrever(self, entrada: str) -> None:
        try:
            self._processo.stdin.write(entrada.encode("utf-8"))
            self._processo.stdin.close()
        except OSError:
            pass  # O programa terminou sem ler tudo.

    def encerrar(self) -> None:
        self._job.encerrar()
        self._processo.wait(timeout=10)


# So o texto que ele mostra quando o plano acaba ou o login falta; a resposta normal nao passa por aqui.
_LIMITE = re.compile(r"hit your .{0,40}limit|usage limit|spend limit|rate.?limit|credit balance|out of .{0,20}credits")
_LOGIN = re.compile(r"not logged in|/login|authenticat|unauthorized|oauth|api key|sign.?in")


class _Leitura:
    """Entende o que o programa escreve, linha por linha."""

    def __init__(self, porta: Porta):
        self._porta = porta
        self.conferido = False
        self.texto = ""
        self.fim: dict | None = None
        self._volta_em: float | None = None

    def ler(self, linha: bytes) -> None:
        try:
            evento = json.loads(linha)
        except (ValueError, RecursionError) as erro:
            raise CerebroFalhou(ESTRANHO) from erro
        if not isinstance(evento, dict):
            raise CerebroFalhou(ESTRANHO)
        tipo = evento.get("type")
        if tipo == "system" and evento.get("subtype") == "init":
            self._conferir_abertura(evento)
        elif tipo == "assistant":
            self._ler_mensagem(evento)
        elif tipo == "rate_limit_event":
            self._ler_limite(evento.get("rate_limit_info"))
        elif tipo == "result":
            self._ler_fim(evento)

    def _conferir_abertura(self, evento: dict) -> None:
        nomes = evento.get("tools")
        servidores = evento.get("mcp_servers")
        if not isinstance(nomes, list) or not isinstance(servidores, list):
            raise CerebroFalhou(ESTRANHO)
        if evento.get("apiKeySource") not in ("none", "oauth"):
            # Uma chave cobraria por uso, fora do plano.
            raise CerebroFalhou(COBRANCA)
        intrusas = {str(nome) for nome in nomes} - self._porta.nomes
        outros = [s for s in servidores if not isinstance(s, dict) or s.get("name") != NOME]
        if intrusas or outros:
            logger.warning("O Claude abriu com ferramentas de fora: %s", ", ".join(sorted(intrusas)) or "outro servidor")
            raise CerebroFalhou(INTRUSA)
        if [s.get("status") for s in servidores] != ["connected"]:
            raise CerebroFalhou(ESTRANHO)
        self.conferido = True

    def _ler_mensagem(self, evento: dict) -> None:
        mensagem = evento.get("message")
        partes = mensagem.get("content") if isinstance(mensagem, dict) else None
        for parte in partes if isinstance(partes, list) else []:
            if not isinstance(parte, dict):
                continue
            if str(parte.get("type")).endswith("tool_use") and parte.get("name") not in self._porta.nomes:
                raise CerebroFalhou(INTRUSA)
            if parte.get("type") == "text":
                self.texto += str(parte.get("text") or "")

    def _ler_limite(self, dados: object) -> None:
        if not isinstance(dados, dict):
            return
        if isinstance(dados.get("resetsAt"), (int, float)):
            self._volta_em = dados["resetsAt"]
        if dados.get("status") == "rejected":
            # Parar ja: dali em diante ele poderia usar creditos pagos.
            raise CerebroFalhou(LIMITE, self._volta_em)

    def _ler_fim(self, evento: dict) -> None:
        if evento.get("subtype") == "success" and evento.get("is_error") is False:
            if not self.conferido:
                raise CerebroFalhou(ESTRANHO)
            self.texto = str(evento.get("result") or "") or self.texto
            self.fim = evento
            return
        erros = evento.get("errors")
        tudo = " ".join([str(evento.get("result") or ""), *map(str, erros if isinstance(erros, list) else [])]).lower()
        if evento.get("api_error_status") == 429 or _LIMITE.search(tudo):
            raise CerebroFalhou(LIMITE, self._volta_em)
        if evento.get("api_error_status") in (401, 403) or _LOGIN.search(tudo):
            raise CerebroFalhou(LOGIN)
        raise CerebroFalhou(CAIU)

    def antes_da_ferramenta(self) -> str:
        """O texto escrito ate aqui, que sai da resposta: como no Gemini, so vale o que vem depois da ultima ferramenta."""
        texto, self.texto = self.texto, ""
        return texto


def _conversar(args: list[str], pasta: Path, entrada: str, porta: Porta, caixa: queue.Queue) -> _Leitura:
    leitura = _Leitura(porta)
    fim = time.monotonic() + PRAZO
    programa = _Programa(args, pasta, entrada, caixa)
    try:
        while leitura.fim is None:
            try:
                item = caixa.get(timeout=max(0.0, fim - time.monotonic()))
            except queue.Empty:
                raise CerebroFalhou(DEMORA) from None
            if item is None:
                raise CerebroFalhou(CAIU)
            if isinstance(item, Chamada):
                if not leitura.conferido:
                    raise CerebroFalhou(ESTRANHO)
                comeco = time.monotonic()
                porta.atender(item, leitura.antes_da_ferramenta())
                fim += time.monotonic() - comeco
            else:
                leitura.ler(item)
        return leitura
    finally:
        programa.encerrar()


def _anotar_tempos(comeco: float, fim: dict, ferramentas: int) -> None:
    """So numeros, para medir a demora e o gasto: nada da conversa."""
    uso = fim.get("usage") if isinstance(fim.get("usage"), dict) else {}
    entrada = sum(uso.get(f"{nome}input_tokens") or 0 for nome in ("", "cache_creation_", "cache_read_"))
    logger.info(
        "Claude: %.1f s no total | primeira palavra em %s ms | %d ferramentas | tokens entrada=%s saida=%s",
        time.monotonic() - comeco, fim.get("ttft_ms"), ferramentas, entrada, uso.get("output_tokens"),
    )  # fmt: skip


_vez = threading.Lock()


def perguntar(
    modelo: str,
    mensagem: str,
    tools: list[Callable] | None = None,
    historico: list[dict] | None = None,
    falada: bool = False,
    contexto: str = "",
    so_gemini: bool = False,
) -> Resposta:
    """Como llm.perguntar, e so dentro de um turno. `so_gemini` pede todas as ferramentas, e aqui elas estao."""
    comeco = time.monotonic()
    llm.uso.registrar_chamada()
    instrucao = llm._resolver_instrucao(llm.INSTRUCAO_SISTEMA_PADRAO, bool(tools), falada)
    instrucao = llm._com_contexto(f"{instrucao}\n\n{INSTRUCAO}", contexto)
    # Em JSON, um texto antigo da conversa nao consegue se passar por uma mensagem nova.
    entrada = json.dumps({"conversa": historico or [], "mensagem_de_agora": mensagem}, ensure_ascii=False)
    if not _vez.acquire(timeout=ESPERA_DA_VEZ):
        raise CerebroFalhou(OCUPADO)
    try:
        caixa: queue.Queue = queue.Queue()
        with (
            tempfile.TemporaryDirectory(prefix="kora-cerebro-", ignore_cleanup_errors=True) as nome,
            Porta(tools or [], caixa) as porta,
        ):
            pasta = Path(nome)
            programa = comando()
            agentes_programas.conferir_versao("claude", programa)
            _escrever_pasta(pasta, instrucao, porta)
            leitura = _conversar(montar_comando(programa, modelo, pasta), pasta, entrada, porta, caixa)
    except (OSError, agentes_programas.AgenteRecusado) as erro:
        logger.warning("Nao consegui abrir o Claude (%s)", type(erro).__name__)
        pronto = str(erro) if isinstance(erro, agentes_programas.AgenteRecusado) else ""
        raise CerebroFalhou(NAO_ABRIU, texto=pronto) from erro
    finally:
        _vez.release()
    _anotar_tempos(comeco, leitura.fim, len(porta.consultas) // 2)
    texto, aviso = leitura.texto.strip(), ""
    if not texto and not porta.consultas:
        raise CerebroFalhou(ESTRANHO)
    if leitura.fim.get("permission_denials"):
        aviso = "O Claude Code não deixou usar uma das minhas ferramentas nesta resposta. Confira o painel do Segurança."
    return Resposta(texto, porta.consultas, aviso=aviso)
