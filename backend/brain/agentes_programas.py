"""Roda os programas dos agentes locais (ver agentes.py): onde estao, com que argumentos, e o fim da arvore de processos.

Sem shell, com o ambiente montado do zero. Cada programa nasce dentro de um Job do Windows: encerrar o Job
encerra tudo o que ele abriu, e so isso; se a KORA morrer, o proprio Windows encerra.
"""

import ctypes
import functools
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from backend import config
from backend.brain import porta_do_seguranca

PRAZO = 12 * 60
PRAZO_DO_ANTIGRAVITY = "10m"  # Um pouco antes do nosso, para ele mesmo encerrar e contar o motivo.
MAX_SAIDA = 2 * 1024 * 1024
MAX_ERRO = 20_000
MAX_PASSOS = "20"


class AgenteRecusado(Exception):
    """A mensagem e para o usuario."""


@dataclass(frozen=True)
class Programa:
    nome: str
    executavel: str
    # Onde o instalador oficial coloca, a partir de uma variavel do Windows.
    instalado_em: tuple[str, str]
    versao_minima: tuple[int, int, int]
    como_instalar: str
    como_atualizar: str
    como_entrar: str


PROGRAMAS = {
    "claude": Programa(
        "Claude",
        "claude.exe",
        ("USERPROFILE", r".local\bin"),
        (2, 1, 295),  # A primeira com onFailure nos ganchos; antes dela, um Seguranca quebrado deixaria tudo passar.
        "Instale o Claude Code pelo instalador oficial e abra uma vez para entrar na conta.",
        "Atualize com “claude update” e tente de novo.",
        "Abra o Claude Code uma vez, entre na sua conta e tente de novo.",
    ),
    "antigravity": Programa(
        "Antigravity",
        "agy.exe",
        ("LOCALAPPDATA", r"agy\bin"),
        (1, 6, 0),
        "Instale o Antigravity de linha de comando e abra uma vez para entrar na conta.",
        "Atualize com “agy update” e tente de novo.",
        "Rode “agy login”, entre na sua conta e tente de novo.",
    ),
}

# So o que um programa do Windows precisa para abrir e achar o proprio login. Nenhuma chave passa por aqui:
# com ANTHROPIC_API_KEY, por exemplo, o Claude cobraria por uso em vez de usar o plano.
AMBIENTE = (
    "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "OS", "PROCESSOR_ARCHITECTURE",
    "NUMBER_OF_PROCESSORS", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "LOCALAPPDATA", "APPDATA",
    "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP",
)  # fmt: skip
FIXAS = {"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "NO_COLOR": "1"}


def montar_ambiente(**extras: str) -> dict[str, str]:
    ambiente = {nome: os.environ[nome] for nome in AMBIENTE if os.environ.get(nome)}
    raiz = Path(ambiente.get("SYSTEMROOT", r"C:\Windows"))
    # O PATH do usuario fica de fora: um programa plantado nele poderia ser chamado no lugar do verdadeiro.
    ambiente["PATH"] = os.pathsep.join([str(raiz / "System32"), str(raiz)])
    return {**ambiente, **FIXAS, **extras}


def achar(executavel: str, primeiro: Path | None, proibidas: list[Path]) -> Path | None:
    """O caminho completo do programa, nunca dentro de `proibidas` (o projeto poderia trazer um falso)."""
    pastas = [primeiro] if primeiro else []
    pastas += [Path(pasta.strip('"')) for pasta in os.environ.get("PATH", "").split(os.pathsep) if pasta]
    for pasta in pastas:
        if not pasta.is_absolute():
            continue
        try:
            programa = (pasta / executavel).resolve(strict=True)
        except OSError:
            continue
        if programa.is_file() and not any(programa.is_relative_to(proibida) for proibida in proibidas):
            return programa
    return None


def comando_do(agente: str, proibidas: list[Path]) -> list[str]:
    """O comeco do comando. Os testes trocam esta funcao por programas de mentira."""
    programa = PROGRAMAS[agente]
    variavel, pasta = programa.instalado_em
    base = os.environ.get(variavel)
    achado = achar(programa.executavel, Path(base, pasta) if base else None, proibidas)
    if achado is None:
        raise AgenteRecusado(f"O {programa.nome} não está instalado neste computador. {programa.como_instalar}")
    return [str(achado)]


@functools.lru_cache(maxsize=8)
def _ler_versao(comando: tuple[str, ...], _mudou_em: float) -> tuple[int, ...] | None:
    saida = rodar([*comando, "--version"], Path(comando[0]).parent, montar_ambiente(), prazo=30)
    achada = re.search(r"(\d+)\.(\d+)\.(\d+)", saida.texto)
    return tuple(map(int, achada.groups())) if saida.codigo == 0 and achada else None


def conferir_versao(agente: str, comando: list[str]) -> None:
    programa = PROGRAMAS[agente]
    versao = _ler_versao(tuple(comando), sum(Path(parte).stat().st_mtime for parte in comando))
    if versao is None:
        _ler_versao.cache_clear()
        raise AgenteRecusado(f"Não consegui conferir a versão do {programa.nome} neste computador.")
    if versao < programa.versao_minima:
        atual, minima = (".".join(map(str, v)) for v in (versao, programa.versao_minima))
        raise AgenteRecusado(
            f"O {programa.nome} deste computador é antigo ({atual}); preciso da versão {minima} ou mais nova. "
            f"{programa.como_atualizar}"
        )


# --- O Seguranca ---

RAIZ = Path(__file__).resolve().parents[2]
PORTA = Path(porta_do_seguranca.__file__)
PRAZO_DO_GANCHO = 15  # Mais que o prazo do proprio Seguranca, para ele mesmo desistir e anotar o motivo.


def _pasta_do_seguranca() -> Path:
    return Path(config.KORA_SEGURANCA) if config.KORA_SEGURANCA else RAIZ / "escritorio3d"


def _ganchos_do_antigravity() -> Path:
    return Path.home() / ".gemini" / "config" / "hooks.json"


# O prazo do proprio Seguranca: cortado antes, o Antigravity seguiria como se nao houvesse gancho.
PRAZO_MINIMO_NO_ANTIGRAVITY = 5
PARA_TODAS = ("", "*", ".*")


def _chama_a_porta(comando: str, porta: Path) -> list[str] | None:
    """O comando ja separado, se for so um Python que existe rodando exatamente aquele arquivo."""
    # O Antigravity passa o gancho pelo cmd.exe: com estes sinais, o comando poderia ser outro.
    if re.search(r"[&|<>^%!\r\n]", comando):
        return None
    partes = [parte.strip('"') for parte in re.findall(r'(?:[^\s"]|"[^"]*")+', comando)]
    if len(partes) < 2 or not set(partes[1:-1]) <= {"-I", "-S", "-B", "-E", "-s", "-u"}:
        return None
    programa = Path(partes[0])
    if not re.fullmatch(r"python[\d.]*\.exe", programa.name.lower()):
        return None
    if not programa.is_absolute() or not programa.is_file():
        return None
    igual = os.path.normcase(os.path.normpath(partes[-1])) == os.path.normcase(os.path.normpath(porta))
    return partes if igual else None


def _vigia_o_antigravity(porta: Path) -> list[str] | None:
    """O comando do gancho que o dono instalou no Antigravity, se estiver ligado, para tudo, e chamar este Seguranca."""

    def ligado(item: dict) -> bool:
        return item.get("enabled", True) is True

    if not porta.is_file():
        return None
    try:
        for grupo in json.loads(_ganchos_do_antigravity().read_text(encoding="utf-8-sig")).values():
            for bloco in (grupo.get("PreToolUse") or []) if isinstance(grupo, dict) and ligado(grupo) else []:
                if not ligado(bloco) or bloco.get("matcher", "") not in PARA_TODAS:
                    continue
                for gancho in bloco["hooks"]:
                    prazo = gancho.get("timeout", PRAZO_DO_GANCHO)
                    if not ligado(gancho) or gancho.get("type", "command") != "command":
                        continue
                    if type(prazo) not in (int, float) or prazo <= PRAZO_MINIMO_NO_ANTIGRAVITY:
                        continue
                    if comando := _chama_a_porta(gancho["command"], porta):
                        return comando
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def exigir_seguranca(agente: str) -> None:
    """Nenhum agente trabalha sem vigia: falta o Seguranca, falta a tarefa, e o dono fica sabendo."""
    pasta, nome = _pasta_do_seguranca(), PROGRAMAS[agente].nome
    if not pasta.is_absolute() or not (pasta / "seguranca.py").is_file():
        raise AgenteRecusado(
            f"Não achei o Segurança neste computador, e o {nome} não trabalha sem ele vigiando. Nada foi feito."
        )
    if agente == "antigravity" and not _vigia_o_antigravity(pasta / "porta_antigravity.py"):
        raise AgenteRecusado(
            "O Segurança não está ligado no Antigravity, ou não confere todas as ações dele, e ele não trabalha sem vigia. "
            "Nada foi feito."
        )


def _decisao(texto: str) -> str | None:
    """O que o Seguranca respondeu: "" sem objecao, "sim" quando segura a acao, None quando nao da para entender."""
    if not texto.strip():
        return ""
    try:
        dados = json.loads(texto)
        if dados == {}:
            return ""  # E assim que ele se cala no Antigravity.
        decisao = dados.get("decision") or dados["hookSpecificOutput"]["permissionDecision"]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return "sim" if decisao in ("ask", "force_ask", "deny") else None


def ensaiar(agente: str) -> None:
    """Antes de cada tarefa, com o mesmo comando dela: ler um arquivo comum passa, e gravar um .env pede o "sim".

    As anotacoes do ensaio ficam em uma pasta temporaria: o painel do dono nao mostra pedidos que ninguem fez.
    """
    exigir_seguranca(agente)
    with tempfile.TemporaryDirectory(prefix="kora-ensaio-", ignore_cleanup_errors=True) as temporaria:
        comum, segredo = str(Path(temporaria, "leia.txt")), str(Path(temporaria, ".env"))
        if agente == "claude":
            gancho = _gancho_do_claude(Path(temporaria))
            comando = [gancho["command"], *gancho["args"]]
            pedidos = [
                {"hook_event_name": "PreToolUse", "tool_name": nome, "tool_input": entrada, "cwd": temporaria}
                for nome, entrada in (
                    ("Read", {"file_path": comum}),
                    ("Write", {"file_path": segredo, "content": "x"}),
                )
            ]
        else:
            comando = _vigia_o_antigravity(_pasta_do_seguranca() / "porta_antigravity.py")
            pedidos = [
                {"toolCall": {"name": nome, "args": entrada}, "cwd": temporaria}
                for nome, entrada in (
                    ("view_file", {"AbsolutePath": comum}),
                    ("write_to_file", {"TargetFile": segredo}),
                )
            ]
        ambiente = montar_ambiente(TELINHA_DADOS=temporaria)

        def passar(pedido: dict) -> str | None:
            try:
                saida = rodar(comando, Path(temporaria), ambiente, json.dumps(pedido), prazo=PRAZO_DO_GANCHO)
            except OSError:
                return None
            return _decisao(saida.texto) if saida.codigo == 0 else None

        with ThreadPoolExecutor(2) as juntos:
            respostas = list(juntos.map(passar, pedidos))
    if respostas != ["", "sim"]:
        raise AgenteRecusado(
            f"O Segurança está com defeito, e o {PROGRAMAS[agente].nome} não trabalha sem ele vigiando. Nada foi feito."
        )


def _gancho_do_claude(marcas: Path) -> dict:
    return {
        "type": "command",
        "command": sys.executable,
        "args": ["-I", "-S", "-B", str(PORTA), str(_pasta_do_seguranca()), str(marcas)],
        "timeout": PRAZO_DO_GANCHO,
        "onFailure": "block",
    }


def ajustes_do_claude(marcas: Path) -> str:
    """Com --restricted o Claude ignora os ajustes do dono, e o gancho do Seguranca que esta la: aqui ele volta."""
    return json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [_gancho_do_claude(marcas)]}]}})


def conferir_vigia(agente: str, saida: "Saida", marcas: Path) -> tuple[str, str]:
    """(problema, aviso) para o dono: o Seguranca conferiu mesmo o que o Claude fez?

    Um ajuste que o Claude nao reconhece some sem erro, e o gancho com ele. A prova de que ele rodou e a marca que a
    porta deixa em cada acao. O gancho do Antigravity e do dono e nao deixa marca: la, quem confere e o ensaio.
    """
    if agente != "claude":
        return "", ""
    conferidas = len(list(marcas.glob(f"{porta_do_seguranca.CONFERIDA}-*")))
    barradas = len(list(marcas.glob(f"{porta_do_seguranca.BARRADA}-*")))
    if barradas and not conferidas:
        return "O Segurança deu defeito e barrou tudo o que o Claude tentou. Peça de novo depois de consertar o Segurança.", ""
    if barradas:
        quantas = "1 ação" if barradas == 1 else f"{barradas} ações"
        return "", f" O Segurança deu defeito em {quantas} e barrou: confira se ficou completo."
    dados = _ler_json(saida.texto)
    if conferidas or dados is None:
        return "", ""
    # Uma resposta sem nenhuma ferramenta tem uma volta so. Sem esse numero, vale a duvida.
    if dados.get("num_turns") == 1 and not dados.get("permission_denials"):
        return "", ""
    return "O Claude trabalhou sem o Segurança conferir as ações dele. Não use o resultado desta tarefa.", ""


# --- Os comandos ---

# Por cima do que o dono tiver nas configuracoes dele: nada roda sem perguntar, e aqui ninguem responde.
AJUSTES_DO_ANTIGRAVITY = json.dumps({"toolPermission": "request-review", "allowNonWorkspaceAccess": False})
_CONVERSA = re.compile(r"[A-Za-z0-9][\w-]{7,79}", re.ASCII)


def conversa_valida(valor: object) -> str | None:
    """O id vem da saida do agente e vira argumento do proximo comando."""
    return valor if isinstance(valor, str) and _CONVERSA.fullmatch(valor) else None


def montar_comando(
    agente: str,
    comando: list[str],
    instrucao: str,
    editar: bool,
    marcas: Path,
    conversa: str | None = None,
    nova: str | None = None,
) -> tuple[list[str], str]:
    """Os argumentos e o que vai pela entrada padrao. `nova` e o id que o Claude deve dar a uma conversa nova.

    `marcas` e a pasta, fora da copia do projeto, em que o Seguranca deixa a prova de que conferiu cada acao.
    """
    exigir_seguranca(agente)
    if agente == "claude":
        args = [
            *comando, "-p", "--restricted",
            "--tools", "Read,Glob,Grep,Edit,Write" if editar else "Read,Glob,Grep",
            "--permission-mode", "acceptEdits" if editar else "dontAsk",
            "--permission-prompts", "none",
            "--strict-mcp-config", "--disallowedTools", "mcp__*",
            "--settings", ajustes_do_claude(marcas),
            "--max-turns", MAX_PASSOS,
            "--output-format", "json",
        ]  # fmt: skip
        if conversa:
            args += ["--resume", conversa]
        elif nova:
            args += ["--session-id", nova]
        return args, instrucao
    args = [
        *comando, "-p", instrucao,
        "--output-format", "json",
        "--mode", "accept-edits" if editar else "plan",
        "--sandbox",
        "--print-timeout", PRAZO_DO_ANTIGRAVITY,
        "--settings", AJUSTES_DO_ANTIGRAVITY,
    ]  # fmt: skip
    return args + (["--conversation", conversa] if conversa else []), ""


# --- A execucao ---


@dataclass
class Saida:
    codigo: int | None
    texto: str
    erro: str
    # Por que a KORA encerrou antes da hora: "prazo", "tamanho" ou "cancelada".
    motivo: str | None = None


SEM_JANELA_E_PARADO = 0x08000000 | 0x00000004
MATAR_AO_FECHAR = 0x2000
LIMITES_ESTENDIDOS = 9


class _Job:
    """O grupo de um processo e de todos os filhos dele. O Windows encerra o grupo quando a KORA fecha."""

    def __init__(self):
        from ctypes import wintypes

        class Basicos(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
            ]  # fmt: skip

        class Estendidos(ctypes.Structure):
            _fields_ = [
                ("Basicos", Basicos), ("Contadores", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]  # fmt: skip

        self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k.CreateJobObjectW.restype = wintypes.HANDLE
        self._k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        self._k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self._k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self._k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self._k.CloseHandle.argtypes = [wintypes.HANDLE]
        self._retomar = ctypes.WinDLL("ntdll").NtResumeProcess
        self._retomar.argtypes = [wintypes.HANDLE]
        self._job = self._k.CreateJobObjectW(None, None)
        limites = Estendidos()
        limites.Basicos.LimitFlags = MATAR_AO_FECHAR
        if not self._job or not self._k.SetInformationJobObject(
            self._job, LIMITES_ESTENDIDOS, ctypes.byref(limites), ctypes.sizeof(limites)
        ):
            self.encerrar()
            raise OSError("o Windows nao criou o grupo do processo")

    def adotar(self, processo: subprocess.Popen) -> None:
        # Ele nasce parado: nenhum filho aparece antes de o grupo existir.
        if not self._k.AssignProcessToJobObject(self._job, int(processo._handle)):
            raise OSError("o Windows nao aceitou o processo no grupo")
        if self._retomar(int(processo._handle)) != 0:
            raise OSError("o Windows nao iniciou o processo")

    def encerrar(self) -> None:
        if self._job:
            self._k.TerminateJobObject(self._job, 1)
            self._k.CloseHandle(self._job)
            self._job = None


def rodar(
    args: list[str],
    pasta: Path,
    ambiente: dict[str, str],
    entrada: str = "",
    prazo: float = PRAZO,
    maximo: int = MAX_SAIDA,
    parar: Callable[[], bool] = lambda: False,
) -> Saida:
    """Roda ate o fim, o prazo, o tamanho maximo ou `parar`. Volta so depois de encerrar tudo o que o programa abriu."""
    job = _Job()
    processo = None
    try:
        processo = subprocess.Popen(
            args,
            cwd=pasta,
            env=ambiente,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=SEM_JANELA_E_PARADO,
        )
        try:
            job.adotar(processo)
        except OSError:
            processo.kill()
            raise
        saida, erro, estourou = bytearray(), bytearray(), threading.Event()

        def ler(cano, destino: bytearray, limite: int, encerra: bool) -> None:
            while pedaco := cano.read1(65536):
                destino.extend(pedaco[: max(0, limite - len(destino))])
                if encerra and len(destino) >= limite:
                    estourou.set()

        def escrever() -> None:
            try:
                processo.stdin.write(entrada.encode("utf-8"))
                processo.stdin.close()
            except OSError:
                pass  # O programa terminou sem ler tudo.

        leituras = [
            threading.Thread(target=ler, args=(processo.stdout, saida, maximo, True), daemon=True),
            threading.Thread(target=ler, args=(processo.stderr, erro, MAX_ERRO, False), daemon=True),
        ]
        for linha in (*leituras, threading.Thread(target=escrever, daemon=True)):
            linha.start()
        fim, motivo = time.monotonic() + prazo, None
        while motivo is None:
            try:
                processo.wait(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                if parar():
                    motivo = "cancelada"
                elif estourou.is_set():
                    motivo = "tamanho"
                elif time.monotonic() > fim:
                    motivo = "prazo"
        # Um filho esquecido seguraria a saida aberta, alem de continuar rodando.
        job.encerrar()
        processo.wait(timeout=10)
        for leitura in leituras:
            leitura.join(timeout=5)
        if motivo is None and estourou.is_set():
            motivo = "tamanho"
        codigo = processo.returncode if motivo is None else None
        return Saida(codigo, saida.decode("utf-8", "replace"), erro.decode("utf-8", "replace"), motivo)
    finally:
        job.encerrar()


# --- O que ele respondeu ---

MAX_RESPOSTA = 4000
_LIMITE = re.compile(r"usage limit|limit reached|hit your .{0,40}limit|rate.?limit|quota|out of credits|too many requests")
_LOGIN = re.compile(
    r"not logged in|/login|agy login|authenticat|unauthorized|oauth|invalid api key|sign.?in|credentials"
)
_NEGADO = re.compile(r"denied|not allowed|permission")


@dataclass
class Resultado:
    deu_certo: bool
    texto: str = ""
    conversa: str | None = None
    # Tentou algo que nao tinha permissao de fazer.
    negado: bool = False
    # So quando nao deu certo; escrito pela KORA, sem o texto do agente.
    problema: str = ""


def limpar(texto: object, maximo: int) -> str:
    """Texto do agente para a tela: sem cores de terminal nem caracteres invisiveis, que esconderiam algo."""
    if not isinstance(texto, str):
        return ""
    texto = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", texto).replace("\r\n", "\n")
    texto = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "\ufffd", texto).strip()
    return f"{texto[:maximo].rstrip()}\n[…]" if len(texto) > maximo else texto


def _ler_json(texto: str) -> dict | None:
    # Um aviso pode vir antes: o resultado e sempre o ultimo objeto.
    for candidato in (texto, *reversed(texto.strip().splitlines()[-5:])):
        try:
            dados = json.loads(candidato)
        except (ValueError, RecursionError):
            continue
        if isinstance(dados, dict):
            return dados
    return None


def interpretar(agente: str, saida: Saida) -> Resultado:
    programa = PROGRAMAS[agente]
    if saida.motivo == "prazo":
        return Resultado(False, problema=f"O {programa.nome} passou do prazo de {PRAZO // 60} minutos e eu encerrei.")
    if saida.motivo == "tamanho":
        return Resultado(False, problema=f"O {programa.nome} respondeu texto demais e eu encerrei.")
    dados = _ler_json(saida.texto) or {}
    eh_claude = agente == "claude"
    if eh_claude:
        texto, conversa = dados.get("result"), conversa_valida(dados.get("session_id"))
        certo = dados.get("is_error") is False and dados.get("subtype", "success") == "success"
        negado = bool(dados.get("permission_denials"))
    else:
        texto, conversa = dados.get("response"), conversa_valida(dados.get("conversation_id"))
        certo = dados.get("status") == "SUCCESS"
        negado = bool(_NEGADO.search(saida.erro.lower()))
    texto = limpar(texto, MAX_RESPOSTA)
    if saida.codigo == 0 and certo:
        return Resultado(True, texto, conversa, negado)

    tudo = " ".join([texto, str(dados.get("error") or ""), saida.erro, "" if dados else saida.texto[-2000:]]).lower()
    if _LIMITE.search(tudo):
        problema = f"O limite do seu plano no {programa.nome} acabou por enquanto. Tente de novo mais tarde."
    elif _LOGIN.search(tudo):
        problema = f"O {programa.nome} está sem login neste computador. {programa.como_entrar}"
    elif dados.get("subtype") == "error_max_turns":
        problema = f"O {programa.nome} chegou ao limite de passos sem terminar. Dá para pedir para continuar."
    elif dados.get("finished_reason") == "print_timeout" or (not eh_claude and saida.codigo == 3):
        problema = f"O {programa.nome} demorou demais e parou sem terminar. Dá para pedir para continuar."
    elif negado:
        problema = f"O {programa.nome} precisava de uma permissão que eu não dou, e parou."
    elif not dados:
        problema = f"O {programa.nome} fechou sem responder do jeito esperado."
    else:
        problema = f"O {programa.nome} parou com erro."
    return Resultado(False, texto, conversa, negado, problema)
