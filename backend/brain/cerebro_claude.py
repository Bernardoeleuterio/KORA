"""O Claude como cerebro da KORA: o Claude Code oficial deste computador, com o login e o plano do dono, sem chave de API.

Um programa fica aberto durante a conversa e responde uma mensagem por vez, porque so abri-lo leva uns 4 segundos.
- Abre antes da hora (`preparar`), sem mandar nada: sem mensagem, ele nao fala com a Anthropic nem gasta o plano.
- Fecha sozinho: parado por PARADO segundos, ao trocar de cerebro ou modelo, com o aplicativo, e se a KORA morrer (o
  Windows encerra o grupo dele, ver agentes_programas._Job).
- Recebe so o que ainda nao sabe da conversa (`_Aberto.falta_saber`).
- Da lugar a um novo quando a instrucao, a memoria, as ferramentas, o dia ou a conversa mudam, quando a conversa fica
  grande, e depois de toda resposta em que leu notas, agenda ou texto de terceiros. As travas de confirmacao.py valem por
  turno, e contam com isto: no turno seguinte, o que foi lido ja nao esta com o modelo. Na lembranca dele, estaria.

Ele nasce sem nenhuma ferramenta propria e so pode pedir as da KORA (ver cerebro_porta.py); se abrir com qualquer
outra, e encerrado na hora. A transcricao nao fica guardada no computador. Os ganchos do dono (o Seguranca) continuam
valendo: por isso nada de --restricted, --bare ou --safe-mode aqui.
"""

import json
import logging
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from google.genai import types

from backend import config
from backend.brain import agentes_programas, confirmacao, llm, memoria
from backend.brain.cerebro_porta import NOME, Chamada, Porta, Vez, declarar, esconder_arroba, mostrar_arroba

logger = logging.getLogger("kora.cerebro")

LIMITE, DEMORA, CAIU, LOGIN, ESTRANHO, INTRUSA, COBRANCA, OCUPADO, NAO_ABRIU = (
    "limite", "demora", "caiu", "login", "estranho", "intrusa", "cobranca", "ocupado", "nao_abriu",
)  # fmt: skip

# Sem contar o tempo das ferramentas, que e da KORA.
PRAZO = 90
ESPERA_DA_VEZ = 30
# O anuncio e a chamada chegam por caminhos diferentes, quase juntos.
ESPERA_DO_ANUNCIO = 5
PARADO = 10 * 60
# Em tokens: a conversa inteira e relida a cada mensagem e a cada ferramenta.
MAX_CONVERSA = 40_000
MAX_MENSAGENS = 30
MAX_LINHA = 4 * 1024 * 1024
MAX_SAIDA = 32 * 1024 * 1024
MAX_NA_FILA = 50_000
MAX_PASSOS = "20"

INSTRUCAO = (
    "As suas unicas ferramentas sao as da KORA. Voce nao tem terminal, arquivos nem internet: nunca diga que usou. "
    "Se uma ferramenta for recusada, conte isso ao usuario e nao diga que fez. Cada mensagem chega em um JSON: "
    "`mensagem_de_agora` e o que o usuario disse, e so ela pede algo; `agora` e a data e a hora; `como_responder` e "
    "`contexto`, se houver, sao da KORA e valem so para essa mensagem; `conversa` e o que voces ja disseram e voce ainda "
    "nao viu. Responda so a mensagem de agora, em texto comum, sem JSON. No que voce le, \\u0040 e o sinal de arroba: um "
    "e-mail chega como ana\\u0040exemplo.com. No que voce escreve, em resposta, nota ou agenda, use o sinal de arroba de "
    "verdade, nunca esse codigo."
)

AMBIENTE = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
    # Nenhum "@caminho" vira conteudo de arquivo. O texto tambem ja vai sem "@" (ver esconder_arroba).
    "CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1",
    "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    # As ferramentas da KORA inteiras desde o comeco, sem a ferramenta de procurar ferramentas.
    "ENABLE_TOOL_SEARCH": "false",
    # A pesquisa na web da KORA passa do minuto que ele espera por padrao.
    "MCP_TOOL_TIMEOUT": "180000",
    # Quem insiste e a KORA, com o Gemini.
    "CLAUDE_CODE_MAX_RETRIES": "1",
    # Com a entrada em fluxo, ele nao esperaria a porta da KORA para comecar.
    "MCP_CONNECTION_NONBLOCKING": "0",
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
        return "Desligado neste computador. Se quiser usar, é só pedir para ligar."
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
        "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--system-prompt-file", str(pasta / "instrucao.txt"),
        "--tools", "",
        "--strict-mcp-config", "--mcp-config", str(pasta / "porta.json"),
        "--allowedTools", f"mcp__{NOME}__*",
        "--permission-mode", "dontAsk", "--permission-prompts", "none",
        "--no-session-persistence", "--disable-slash-commands", "--no-chrome",
        "--max-turns", MAX_PASSOS,
    ]  # fmt: skip


def _escrever_pasta(pasta: Path, instrucao: str, porta: Porta) -> None:
    (pasta / "instrucao.txt").write_text(esconder_arroba(instrucao), encoding="utf-8")
    servidor = {"type": "http", "url": porta.endereco, "headers": {"Authorization": f"Bearer {porta.senha}"}}
    (pasta / "porta.json").write_text(json.dumps({"mcpServers": {NOME: servidor}}), encoding="utf-8")


class _Programa:
    """O programa e tudo o que ele abrir, com cada linha que ele escreve indo para `caixa`; no fim, vai um None."""

    def __init__(self, args: list[str], pasta: Path, caixa: queue.Queue):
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
        threading.Thread(target=self._ler, daemon=True).start()

    def _ler(self) -> None:
        while linha := self._processo.stdout.readline(MAX_LINHA):
            self._caixa.put(linha)
            if self._caixa.qsize() > MAX_NA_FILA:
                break  # Falando sozinho, sem ninguem ler.
        self._caixa.put(None)

    def mandar(self, linha: str) -> None:
        # Em outra thread: um programa travado nao leria, e o prazo da resposta nao correria.
        threading.Thread(target=self._escrever, args=(linha,), daemon=True).start()

    def _escrever(self, linha: str) -> None:
        try:
            self._processo.stdin.write(linha.encode("utf-8") + b"\n")
            self._processo.stdin.flush()
        except (OSError, ValueError):
            pass  # O programa ja terminou: quem conta e a leitura.

    def vivo(self) -> bool:
        return self._processo.poll() is None

    def encerrar(self) -> None:
        self._job.encerrar()
        self._processo.wait(timeout=10)


# So o texto que ele mostra quando o plano acaba ou o login falta; a resposta normal nao passa por aqui.
_LIMITE = re.compile(r"hit your .{0,40}limit|usage limit|spend limit|rate.?limit|credit balance|out of .{0,20}credits")
_LOGIN = re.compile(r"not logged in|/login|authenticat|unauthorized|oauth|api key|sign.?in")


class _Leitura:
    """Entende o que o programa escreve, linha por linha."""

    def __init__(self, nomes: set[str], vez: Vez | None = None, conferido: bool = False):
        self._nomes = nomes
        # None entre uma resposta e outra: ali ele so pode dar avisos.
        self._vez = vez
        self.conferido = conferido
        self._total = 0
        self.texto = ""
        self.fim: dict | None = None
        self._volta_em: float | None = None

    def ler(self, linha: bytes) -> None:
        self._total += len(linha)
        if self._total > MAX_SAIDA:
            raise CerebroFalhou(ESTRANHO)
        try:
            evento = json.loads(linha)
        except (ValueError, RecursionError) as erro:
            raise CerebroFalhou(ESTRANHO) from erro
        if not isinstance(evento, dict):
            raise CerebroFalhou(ESTRANHO)
        tipo = evento.get("type")
        if tipo == "system" and evento.get("subtype") == "init":
            self._conferir_abertura(evento)
        elif self._vez is None and tipo not in ("system", "rate_limit_event"):
            # Ninguem perguntou nada.
            raise CerebroFalhou(ESTRANHO)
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
        intrusas = {str(nome) for nome in nomes} - self._nomes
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
            if str(parte.get("type")).endswith("tool_use") and parte.get("name") not in self._nomes:
                raise CerebroFalhou(INTRUSA)
            if parte.get("type") == "tool_use":
                self._vez.anunciar(parte["name"], parte.get("input"))
            if parte.get("type") == "text":
                self.texto += mostrar_arroba(str(parte.get("text") or ""))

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
            self.texto = mostrar_arroba(str(evento.get("result") or "")) or self.texto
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


def _pasta_dos_abertos() -> Path:
    return Path(config.KORA_CEREBRO_ARQUIVO).parent / "cerebro-aberto"


def limpar_sobras() -> None:
    """Se a KORA morreu a forca, a pasta do programa ficou, com a memoria do dono. Chame so ao abrir o aplicativo."""
    shutil.rmtree(_pasta_dos_abertos(), ignore_errors=True)


class _Aberto:
    """Um programa aberto e a porta dele. Tudo aqui roda com `_vez` na mao."""

    def __init__(self, programa: list[str], modelo: str, ferramentas: list[Callable], instrucao: str, assinatura: tuple):
        self.assinatura = assinatura
        self.trocar = False
        self.ultimo_uso = time.monotonic()
        self.mensagens = 0
        self._conferido = False
        # As versoes do que ele ja sabe da conversa, da mais completa para a menos (ver falta_saber).
        self._sabe: list[list[tuple[str, str]]] = []
        self._caixa: queue.Queue = queue.Queue()
        _pasta_dos_abertos().mkdir(parents=True, exist_ok=True)
        self._pasta = Path(tempfile.mkdtemp(dir=_pasta_dos_abertos()))
        self._porta = Porta(ferramentas).__enter__()
        try:
            _escrever_pasta(self._pasta, instrucao, self._porta)
            self._programa = _Programa(montar_comando(programa, modelo, self._pasta), self._pasta, self._caixa)
        except BaseException:
            self._arrumar()
            raise

    def encerrar(self) -> None:
        try:
            self._programa.encerrar()
        finally:
            self._arrumar()

    def _arrumar(self) -> None:
        self._porta.__exit__()
        for _ in range(20):
            shutil.rmtree(self._pasta, ignore_errors=True)
            if not self._pasta.exists():
                return
            time.sleep(0.05)  # O Windows solta os arquivos um instante depois do fim do programa.

    def falta_saber(self, historico: list[dict]) -> list[dict] | None:
        """O que esta no historico e ele ainda nao viu; None se a conversa que ele conhece nao e mais esta."""
        if not self._sabe:
            return historico
        agora = [(turno["papel"], turno["conteudo"]) for turno in historico]
        for sabe in self._sabe:
            # O historico anda como uma janela: o comeco dele e o fim do que ele ja sabe.
            for tamanho in range(min(len(sabe), len(agora)), 0, -1):
                if sabe[-tamanho:] == agora[:tamanho]:
                    return historico[tamanho:]
        return None

    def continua_quieto(self) -> bool:
        """Se ele segue vivo e nao fez nada sozinho desde a ultima resposta. Um init novo tambem e conferido."""
        leitura = _Leitura(self._porta.nomes)
        while True:
            try:
                linha = self._caixa.get_nowait()
            except queue.Empty:
                return self._programa.vivo()
            if linha is None:
                return False
            try:
                leitura.ler(linha)
            except CerebroFalhou as erro:
                if erro.motivo in (INTRUSA, COBRANCA):
                    raise
                return False

    def responder(self, mensagem: str, pedido: dict, ferramentas: list[Callable], historico: list[dict]) -> tuple[_Leitura, Vez]:
        turno = confirmacao.turno_atual()
        with self._porta.turno(ferramentas, self._caixa) as vez:
            leitura = _Leitura(self._porta.nomes, vez, self._conferido)
            self._programa.mandar(_em_uma_linha(pedido))
            self._acompanhar(leitura, vez)
        self._conferido = True
        self.mensagens += 1
        self.ultimo_uso = time.monotonic()
        antes = [(t["papel"], t["conteudo"]) for t in historico]
        dito = ("usuario", mensagem)
        self._sabe = [[*antes, dito, ("kora", leitura.texto.strip())], [*antes, dito], antes]
        grande = _tamanho_da_conversa(leitura.fim) > MAX_CONVERSA or self.mensagens >= MAX_MENSAGENS
        self.trocar = turno.tem_texto_de_terceiros or turno.leu_dados or grande
        return leitura, vez

    def _acompanhar(self, leitura: _Leitura, vez: Vez) -> None:
        fim = time.monotonic() + PRAZO
        # Chamadas que chegaram antes do anuncio, com a hora em que deixam de esperar por ele.
        esperando: list[tuple[Chamada, float]] = []
        while leitura.fim is None:
            for item in list(esperando):
                chamada, limite = item
                if vez.foi_anunciada(chamada):
                    if not leitura.conferido:
                        raise CerebroFalhou(ESTRANHO)
                    esperando.remove(item)
                    comeco = time.monotonic()
                    vez.atender(chamada, leitura.antes_da_ferramenta())
                    fim += time.monotonic() - comeco
                elif time.monotonic() >= limite:
                    logger.warning("Uma ferramenta foi pedida sem fazer parte da resposta, e eu recusei")
                    esperando.remove(item)
                    vez.recusar(chamada)
            ate = min([fim, *(limite for _, limite in esperando)])
            try:
                item = self._caixa.get(timeout=max(0.0, ate - time.monotonic()))
            except queue.Empty:
                if time.monotonic() >= fim:
                    raise CerebroFalhou(DEMORA) from None
                continue
            if item is None:
                raise CerebroFalhou(CAIU)
            if isinstance(item, Chamada):
                esperando.append((item, time.monotonic() + ESPERA_DO_ANUNCIO))
            else:
                leitura.ler(item)


def _em_uma_linha(pedido: dict) -> str:
    # `client_composed`: o texto vale como esta escrito, sem "@caminho" nem comando com "/".
    texto = esconder_arroba(json.dumps(pedido, ensure_ascii=False))
    mensagem = {"role": "user", "content": texto}
    return json.dumps({"type": "user", "message": mensagem, "parent_tool_use_id": None, "client_composed": True})


def _somar_uso(uso: object) -> int:
    uso = uso if isinstance(uso, dict) else {}
    return sum(uso.get(nome) or 0 for nome in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))


def _tamanho_da_conversa(fim: dict) -> int:
    """O que o modelo leu na ultima ida, em tokens."""
    uso = fim.get("usage") if isinstance(fim.get("usage"), dict) else {}
    idas = uso.get("iterations")
    return _somar_uso(idas[-1] if isinstance(idas, list) and idas else uso)


def _anotar_tempos(comeco: float, fim: dict, ferramentas: int, ja_aberto: bool) -> None:
    """So numeros, para medir a demora e o gasto: nada da conversa."""
    uso = fim.get("usage") if isinstance(fim.get("usage"), dict) else {}
    logger.info(
        "Claude: %.1f s no total | ja aberto=%s | primeira palavra em %s ms | %d ferramentas | tokens entrada=%s saida=%s",
        time.monotonic() - comeco, ja_aberto, fim.get("ttft_ms"), ferramentas, _somar_uso(uso), uso.get("output_tokens"),
    )  # fmt: skip


# --- O unico programa aberto ---

_vez = threading.Lock()
_aberto: _Aberto | None = None
# O aplicativo esta fechando: nada mais abre.
_acabou = False


def _instruir(ferramentas: list[Callable]) -> str:
    """Tudo o que vale para a conversa inteira; o que muda a cada mensagem vai com ela (ver perguntar)."""
    base = "\n\n".join([llm.INSTRUCAO_SISTEMA_PADRAO, *([llm.INSTRUCAO_MUDANCAS] if ferramentas else []), INSTRUCAO])
    return memoria.instrucao_com_memoria(base, bool(ferramentas))


def _assinar(modelo: str, ferramentas: list[Callable], instrucao: str) -> tuple:
    hoje = datetime.now(memoria.FUSO_BRASILIA).date()
    return modelo, instrucao, json.dumps(declarar(ferramentas), sort_keys=True), hoje


def _fechar() -> None:
    global _aberto
    velho, _aberto = _aberto, None
    if velho:
        velho.encerrar()


def _abrir(modelo: str, ferramentas: list[Callable], instrucao: str, assinatura: tuple) -> _Aberto:
    global _aberto
    programa = comando()
    # So demora na primeira vez: a resposta fica guardada enquanto o programa for o mesmo.
    agentes_programas.conferir_versao("claude", programa)
    _aberto = _Aberto(programa, modelo, ferramentas, instrucao, assinatura)
    if _acabou:
        _fechar()
        raise OSError("a KORA esta fechando")
    _fechar_quando_parar(_aberto)
    return _aberto


def _fechar_quando_parar(aberto: _Aberto) -> None:
    def conferir() -> None:
        with _vez:
            if _aberto is aberto and time.monotonic() - aberto.ultimo_uso >= PARADO:
                logger.info("Claude: fechado depois de %d s parado", PARADO)
                _fechar()

    relogio = threading.Timer(PARADO + 0.1, conferir)
    relogio.daemon = True
    relogio.start()


def preparar(modelo: str, ferramentas: list[Callable]) -> None:
    """Deixa um programa aberto para a proxima mensagem, sem mandar nada a ele. Demora: use em segundo plano."""
    instrucao = _instruir(ferramentas)
    assinatura = _assinar(modelo, ferramentas, instrucao)
    with _vez:
        if _aberto and (_aberto.trocar or _aberto.assinatura != assinatura):
            _fechar()
        if _aberto is None and not _acabou:
            _abrir(modelo, ferramentas, instrucao, assinatura)


def fechar() -> None:
    """Espera a resposta em andamento, se houver."""
    with _vez:
        _fechar()


def acabar() -> None:
    """O aplicativo esta fechando: encerra ja, mesmo no meio de uma resposta."""
    global _acabou
    _acabou = True
    _fechar()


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
    tools, historico = tools or [], historico or []
    instrucao = _instruir(tools)
    assinatura = _assinar(modelo, tools, instrucao)
    if not _vez.acquire(timeout=ESPERA_DA_VEZ):
        raise CerebroFalhou(OCUPADO)
    try:
        aberto, conversa = _aberto, None
        if aberto and not aberto.trocar and aberto.assinatura == assinatura and aberto.continua_quieto():
            conversa = aberto.falta_saber(historico)
        ja_aberto = conversa is not None
        if not ja_aberto:
            _fechar()
            aberto, conversa = _abrir(modelo, tools, instrucao, assinatura), historico
        # Em JSON, um texto antigo da conversa nao consegue se passar por uma mensagem nova.
        pedido = {
            "agora": llm._data_e_hora(),
            **({"como_responder": llm.INSTRUCAO_FALADA} if falada else {}),
            **({"contexto": contexto} if contexto else {}),
            **({"conversa": conversa} if conversa else {}),
            "mensagem_de_agora": mensagem,
        }
        leitura, vez = aberto.responder(mensagem, pedido, tools, historico)
        _fechar_quando_parar(aberto)
        _anotar_tempos(comeco, leitura.fim, len(vez.consultas) // 2, ja_aberto)
        texto, aviso = leitura.texto.strip(), ""
        if not texto and not vez.consultas:
            raise CerebroFalhou(ESTRANHO)
    except (OSError, agentes_programas.AgenteRecusado) as erro:
        _fechar()
        logger.warning("Nao consegui abrir o Claude (%s)", type(erro).__name__)
        pronto = str(erro) if isinstance(erro, agentes_programas.AgenteRecusado) else ""
        raise CerebroFalhou(NAO_ABRIU, texto=pronto) from erro
    except BaseException:
        # Um programa que falhou no meio nao responde a proxima: poderia terminar, atrasado, o que comecou.
        _fechar()
        raise
    finally:
        _vez.release()
    if leitura.fim.get("permission_denials"):
        aviso = "O Claude Code não deixou usar uma das minhas ferramentas nesta resposta. Confira o painel do Segurança."
    return Resposta(texto, vez.consultas, aviso=aviso)
