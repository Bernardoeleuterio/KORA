"""Modo piloto: a KORA abre aplicativos e sites e controla a midia do computador onde ela roda.

So existe com KORA_PILOTO=sim, no Windows e fora do Render. Ligado, o servidor
inteiro so atende o proprio computador (ver SoDestePC): o site publicado nao
chega aqui. Abrir algo sempre pede o "sim"; midia e volume, so quando o turno ja
desconfia (ver confirmacao.py). O modelo escolhe um nome da lista do dono, nunca
um caminho, argumento ou comando.
"""

import ctypes
import ipaddress
import os
import re
import subprocess
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from starlette.responses import PlainTextResponse

from backend import config
from backend.brain import confirmacao

DESLIGADO = "O modo piloto esta desligado neste computador"
RECUSA = "Com o modo piloto, os agentes ou os projetos ligados, a KORA so atende neste computador."


def _neste_windows() -> bool:
    # O Render define RENDER sozinho; la, nem uma variavel posta por engano liga isto.
    return sys.platform == "win32" and not os.getenv("RENDER")


def ligado() -> bool:
    return config.KORA_PILOTO and _neste_windows()


def agentes_ligados() -> bool:
    """Aqui, e nao em agentes.py, porque tambem trancam o servidor neste computador."""
    return config.KORA_AGENTES and _neste_windows()


def projetos_ligados() -> bool:
    return config.KORA_PROJETOS and _neste_windows()


# So o aplicativo do computador muda isto (ver aplicativo/servidor.py): o site e o servidor comum nunca.
no_aplicativo = False


def cerebro_ligado() -> bool:
    """Se da para escolher quem pensa pela KORA (ver cerebros.py)."""
    return no_aplicativo and _neste_windows()


def so_neste_pc() -> bool:
    return ligado() or agentes_ligados() or projetos_ligados() or cerebro_ligado()


# --- Quem pode falar com o servidor ---

HOSTS_LOCAIS = {"localhost", "127.0.0.1", "::1"}
# Um proxy ou tunel neste PC chega pelo loopback, mas costuma se anunciar em um destes.
MARCAS_DE_PROXY = ("forwarded", "x-forwarded", "x-real-ip", "x-client-ip", "via", "cf-", "true-client-ip", "tailscale-")
MOLDURAS = {"iframe", "frame", "embed", "object"}


def _eh_loopback(endereco: str) -> bool:
    try:
        ip = ipaddress.ip_address(endereco)
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def _host_e_porta(texto: str) -> tuple[str, int | None] | None:
    try:
        partes = urlsplit(texto)
        return (partes.hostname or "", partes.port)
    except ValueError:
        return None


def pedido_local(scope: dict) -> bool:
    """O pedido saiu deste computador, sem intermediario e, se veio do navegador, da propria tela da KORA?"""
    if not scope.get("client") or not _eh_loopback(scope["client"][0]):
        return False
    cabecalhos: dict[str, list[str]] = {}
    for nome, valor in scope["headers"]:
        cabecalhos.setdefault(nome.decode("latin-1").lower(), []).append(valor.decode("latin-1"))
    if any(nome.startswith(MARCAS_DE_PROXY) for nome in cabecalhos):
        return False
    # O Host barra um dominio de fora que aponte para 127.0.0.1.
    hosts = cabecalhos.get("host", [])
    host = _host_e_porta(f"//{hosts[0]}") if len(hosts) == 1 else None
    if host is None or host[0] not in HOSTS_LOCAIS:
        return False
    # O navegador sempre manda a origem no WebSocket, e a pagina nao consegue muda-la.
    origens = cabecalhos.get("origin", [])
    if scope["type"] == "websocket" and not origens:
        return False
    if any(not origem.startswith(("http://", "https://")) or _host_e_porta(origem) != host for origem in origens):
        return False
    # Dentro de outro site, um clique poderia ser induzido a apertar o "sim".
    return not MOLDURAS.intersection(cabecalhos.get("sec-fetch-dest", []))


class SoDestePC:
    """Middleware: com o piloto ou os agentes ligados, recusa tudo que nao veio do proprio computador."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket") or not so_neste_pc() or pedido_local(scope):
            await self.app(scope, receive, send)
        elif scope["type"] == "http":
            await PlainTextResponse(RECUSA, status_code=403)(scope, receive, send)
        else:
            await receive()
            await send({"type": "websocket.close", "code": 1008})


# --- Aplicativos ---

APLICATIVOS_PADRAO = (
    ("Bloco de Notas", r"${SystemRoot}\System32\notepad.exe"),
    ("Calculadora", r"${SystemRoot}\System32\calc.exe"),
)
# Mesmo que o dono ponha na lista: daqui daria para fazer qualquer coisa no computador.
PROIBIDOS = (
    "cmd", "powershell", "powershell_ise", "pwsh", "wt", "windowsterminal", "openconsole", "conhost", "bash", "wsl",
    "git-bash", "git-cmd", "mintty", "regedit", "regedt32", "reg", "mmc", "wscript", "cscript", "mshta", "rundll32",
    "regsvr32", "msiexec", "schtasks", "shutdown", "python", "pythonw", "py", "pyw", "node",
)  # fmt: skip
_PROIBIDO_NO_ATALHO = re.compile(
    rf"(?<![a-z0-9_-])(?:{'|'.join(map(re.escape, PROIBIDOS))})\.exe|windowsterminal|\.(?:bat|cmd|ps1|vbs|msc|reg)\b"
)
# O programa aberto nao recebe as chaves do .env, que ficam no ambiente da KORA.
AMBIENTE_DO_APLICATIVO = {
    "ALLUSERSPROFILE", "APPDATA", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "COMPUTERNAME", "COMSPEC", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "NUMBER_OF_PROCESSORS", "ONEDRIVE", "OS",
    "PATH", "PATHEXT", "PROCESSOR_ARCHITECTURE", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "PUBLIC", "SESSIONNAME", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "USERDOMAIN", "USERNAME", "USERPROFILE",
    "WINDIR",
}  # fmt: skip


def _simples(nome: str) -> str:
    decomposto = unicodedata.normalize("NFD", nome.casefold())
    return " ".join("".join(letra for letra in decomposto if not unicodedata.combining(letra)).split())


def aplicativos() -> dict[str, tuple[str, str]]:
    """A lista fechada: nome simplificado -> (nome, caminho)."""
    pares = list(APLICATIVOS_PADRAO)
    for item in config.KORA_PILOTO_APPS.split(";"):
        nome, _, caminho = item.partition("=")
        if nome.strip() and caminho.strip():
            pares.append((nome.strip(), caminho.strip().strip('"')))
    return {_simples(nome): (nome, caminho) for nome, caminho in pares}


def _conferir_programa(nome: str, caminho: str) -> Path:
    # So ${SystemRoot}: o .env ja troca as outras variaveis.
    texto = caminho.replace("${SystemRoot}", os.environ.get("SystemRoot", r"C:\Windows"))
    programa = Path(texto)
    # Letra de unidade: nada de pasta de rede nem de caminho relativo.
    if not re.match(r"[A-Za-z]:[\\/]", texto) or programa.suffix.lower() not in (".exe", ".lnk"):
        raise ValueError(f"O caminho de {nome} na lista precisa ser completo e terminar em .exe ou .lnk")
    if not programa.is_file():
        raise ValueError(f"O arquivo de {nome} nao foi encontrado neste computador")
    if programa.suffix.lower() == ".lnk":
        # Os textos do atalho sao ANSI ou UTF-16: sem os zeros, os dois se leem igual.
        dentro = programa.read_bytes().replace(b"\0", b"").decode("latin-1").lower()
        proibido = _PROIBIDO_NO_ATALHO.search(dentro) is not None
    else:
        proibido = any(p.stem.lower() in PROIBIDOS for p in (programa, programa.resolve()))
    if proibido:
        raise ValueError(f"{nome} nao pode ser aberto: terminais e ferramentas do sistema ficam de fora")
    return programa


def _escolher(nome: str) -> tuple[str, Path]:
    lista = aplicativos()
    if _simples(nome) not in lista:
        raise ValueError(f"Esse aplicativo nao esta na lista. Os que posso abrir: {', '.join(n for n, _ in lista.values())}")
    escolhido, caminho = lista[_simples(nome)]
    return escolhido, _conferir_programa(escolhido, caminho)


def _iniciar(programa: Path) -> None:
    if programa.suffix.lower() == ".lnk":
        os.startfile(str(programa))
        return
    ambiente = {nome: valor for nome, valor in os.environ.items() if nome.upper() in AMBIENTE_DO_APLICATIVO}
    subprocess.Popen(
        [str(programa)],
        cwd=programa.parent,
        env=ambiente,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# --- Sites ---

MAX_ENDERECO = 2000
# Menor que o corte da pergunta: um dominio longo esconderia o final, que e o que vale.
MAX_DOMINIO = 100
_DOMINIO = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z](?:[a-z0-9-]*[a-z0-9])")


def _conferir_endereco(endereco: str) -> tuple[str, str]:
    """O endereco como vai ser aberto e o dominio dele, que vai para a pergunta."""
    endereco = endereco.strip()
    if len(endereco) > MAX_ENDERECO or not endereco.isprintable():
        raise ValueError("Endereco longo demais ou com caracteres invisiveis")
    try:
        partes = urlsplit(endereco)
        porta = partes.port
        # Letras de outros alfabetos que imitam as nossas aparecem como xn--.
        dominio = (partes.hostname or "").encode("idna").decode("ascii").lower()
    except ValueError as erro:
        raise ValueError("Endereco invalido") from erro
    if partes.scheme not in ("http", "https"):
        raise ValueError("So abro enderecos completos que comecam com http:// ou https://")
    if "@" in partes.netloc:
        raise ValueError("Nao abro endereco com usuario ou senha")
    if len(dominio) > MAX_DOMINIO or not _DOMINIO.fullmatch(dominio):
        raise ValueError("Nao abro esse endereco: ele precisa ter um dominio comum, como exemplo.com")
    onde = f"{dominio}:{porta}" if porta else dominio

    def limpar(texto: str) -> str:
        # Aspas e espacos poderiam virar argumentos do navegador.
        return quote(re.sub(r"%(?![0-9A-Fa-f]{2})", "%25", texto), safe="%/:?@!$&'()*+,;=-._~")

    return urlunsplit((partes.scheme, onde, *map(limpar, partes[2:]))), onde


def _mandar_ao_navegador(endereco: str) -> None:
    os.startfile(endereco)


# --- Midia ---

VOLUME = ("aumentar_volume", "diminuir_volume")
MAX_PASSOS_DE_VOLUME = 10
# Tecla do Windows, o que a pergunta diz e o que aparece como feito.
COMANDOS = {
    "tocar_pausar": (0xB3, "tocar ou pausar a mídia", "Apertou tocar/pausar"),
    "proxima": (0xB0, "ir para a próxima faixa", "Pulou para a próxima faixa"),
    "anterior": (0xB1, "voltar para a faixa anterior", "Voltou para a faixa anterior"),
    "aumentar_volume": (0xAF, "aumentar o volume", "Aumentou o volume"),
    "diminuir_volume": (0xAE, "diminuir o volume", "Diminuiu o volume"),
    "mudo": (0xAD, "ligar ou desligar o mudo", "Ligou ou desligou o mudo"),
}


def _apertar(tecla: int, vezes: int) -> None:
    for _ in range(vezes):
        ctypes.windll.user32.keybd_event(tecla, 0, 1, 0)  # 1: tecla estendida
        ctypes.windll.user32.keybd_event(tecla, 0, 1 | 2, 0)  # 2: solta


# --- Ferramentas ---


def _exigir_ligado() -> None:
    if not ligado():
        raise RuntimeError(DESLIGADO)


def _sempre_com_sim(ferramenta: Callable, argumento: str) -> dict:
    _exigir_ligado()
    if confirmacao.turno_atual() is None:
        # Sem um turno, a trava nao teria a quem perguntar e executaria direto.
        raise RuntimeError("Abrir algo no computador precisa da confirmacao do usuario")
    confirmacao.exigir_neste_turno()
    resultado = ferramenta(argumento)
    if resultado.get("situacao") == confirmacao.AGUARDANDO:
        resultado["aviso"] = (
            "Nada foi aberto ainda: abrir algo no computador sempre precisa do sim do usuario. "
            "O sistema ja vai mostrar o pedido e perguntar a ele. Nao diga que abriu e nao tente de novo."
        )
    return resultado


def _detalhe(rotulo: str, valor: str) -> dict:
    return {"rotulo": rotulo, "valor": confirmacao.sem_inversao(valor)}


def _descrever_aplicativo(nome: str) -> dict:
    nome, programa = _escolher(nome)
    return {
        "resumo": f"abrir o aplicativo “{confirmacao.nome_curto(nome)}” neste computador",
        "titulo": "Abrir aplicativo neste computador",
        "detalhes": [_detalhe("Aplicativo", nome), _detalhe("Arquivo", programa.name)],
    }


@confirmacao.exige_confirmacao(_descrever_aplicativo)
def _abrir_aplicativo(nome: str) -> dict:
    _exigir_ligado()
    nome, programa = _escolher(nome)
    _iniciar(programa)
    return {"feito": f"Abriu {nome}"}


def abrir_aplicativo(nome: str) -> dict:
    """Abre um aplicativo no computador do usuario. So os da lista dele; se nao estiver nela, o erro diz quais ha.

    Args:
        nome: so o nome do aplicativo, como o usuario falou, ex: "calculadora".
    """
    return _sempre_com_sim(_abrir_aplicativo, nome)


def _descrever_site(endereco: str) -> dict:
    endereco, dominio = _conferir_endereco(endereco)
    return {
        "resumo": f"abrir o site “{dominio}” no navegador",
        "titulo": "Abrir site no navegador",
        "detalhes": [_detalhe("Site", dominio), _detalhe("Endereço", endereco)],
    }


@confirmacao.exige_confirmacao(_descrever_site)
def _abrir_site(endereco: str) -> dict:
    _exigir_ligado()
    endereco, dominio = _conferir_endereco(endereco)
    _mandar_ao_navegador(endereco)
    return {"feito": f"Abriu o site {dominio}"}


def abrir_site(endereco: str) -> dict:
    """Abre um site no navegador do computador do usuario. Nao le a pagina. Use so quando ele pedir para abrir.

    Args:
        endereco: endereco completo, ex: "https://www.youtube.com".
    """
    return _sempre_com_sim(_abrir_site, endereco)


def _conferir_comando(comando: str, passos: int) -> int:
    if comando not in COMANDOS:
        raise ValueError(f"Comando desconhecido. Use um destes: {', '.join(COMANDOS)}")
    return max(1, min(int(passos), MAX_PASSOS_DE_VOLUME)) if comando in VOLUME else 1


def _descrever_midia(comando: str, passos: int) -> dict:
    vezes = _conferir_comando(comando, passos)
    resumo = COMANDOS[comando][1]
    detalhes = [_detalhe("Comando", resumo)]
    if comando in VOLUME:
        detalhes.append(_detalhe("Quanto", f"cerca de {vezes * 2}%"))
    return {"resumo": resumo, "titulo": "Controlar a mídia deste computador", "detalhes": detalhes}


@confirmacao.exige_confirmacao(_descrever_midia)
def controlar_midia(comando: str, passos: int = 3) -> dict:
    """Controla a musica, o video e o volume do computador do usuario, como as teclas de midia do teclado.

    Nao da para saber o que esta tocando nem o volume atual: conte que mandou o comando, sem garantir o efeito.

    Args:
        comando: "tocar_pausar" (alterna), "proxima", "anterior", "aumentar_volume", "diminuir_volume" ou "mudo" (alterna).
        passos: so para o volume, de 1 a 10; cada passo muda cerca de 2%.
    """
    _exigir_ligado()
    vezes = _conferir_comando(comando, passos)
    tecla, _, feito = COMANDOS[comando]
    _apertar(tecla, vezes)
    return {"feito": feito}


# Como cada uma aparece na tela depois de feita (ver acoes.py).
ICONES = {"_abrir_aplicativo": "🚀", "_abrir_site": "🌐", "controlar_midia": "🎵"}


def ferramentas() -> list[Callable]:
    """O que o modelo recebe: nada, se o piloto estiver desligado."""
    return [abrir_aplicativo, abrir_site, controlar_midia] if ligado() else []
