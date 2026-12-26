"""Aplicativo da KORA no Windows: liga a KORA deste computador e abre a janela dela. Veja LEIA-ME.md.

O .env so e lido pela propria KORA, no outro processo: aqui nada dele e aberto, mostrado ou guardado.
"""

import hashlib
import http.client
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from aplicativo import windows  # noqa: E402

PASTA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "KORA"
ICONE = RAIZ / "aplicativo" / "kora.ico"
# A senha e as permissoes ficam guardadas por endereco, entao a porta e sempre a mesma, se estiver livre.
PORTAS = range(8123, 8133)
LETRA = "K"
SEGUNDOS_PARA_LIGAR = 90
SEGUNDOS_PARA_JANELA = 30
# Da tempo de a KORA terminar uma gravacao no cofre.
SEGUNDOS_PARA_DESLIGAR = 20
FALTA_MODULO = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")


class NaoAbriu(Exception):
    """O motivo, pronto para mostrar ao dono."""


def _livre(porta: int) -> bool:
    # O navegador tambem tenta localhost em ::1: ali nao pode haver outro programa.
    try:
        with socket.create_connection(("::1", porta), timeout=0.5):
            return False
    except OSError:
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tomada:
        tomada.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            tomada.bind(("127.0.0.1", porta))
        except OSError:
            return False
    return True


def escolher_porta() -> int:
    for porta in PORTAS:
        if _livre(porta):
            return porta
    raise NaoAbriu("Todas as portas que a KORA usa estão ocupadas. Reinicie o computador e tente de novo.")


class Servidor:
    """A KORA rodando em outro processo, sem janela."""

    def __init__(self, porta: int):
        self.porta = porta
        self.sinal = windows.criar_sinal(os.getpid())
        self.marca = secrets.token_hex(16)
        self.falta = ""
        self.processo = subprocess.Popen(
            [Path(sys.executable).with_name("python.exe"), "-m", "aplicativo.servidor", str(porta), str(os.getpid())],
            cwd=RAIZ,
            env={**os.environ, "PORT": str(porta), "KORA_APLICATIVO_MARCA": self.marca},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.leitura = threading.Thread(target=self._ler_erros, daemon=True)
        self.leitura.start()

    def _ler_erros(self) -> None:
        # So o nome de uma biblioteca que falta e aproveitado: o resto poderia ter dado pessoal, e e jogado fora.
        for linha in self.processo.stderr:
            if achado := FALTA_MODULO.match(linha):
                self.falta = achado[1]

    def vivo(self) -> bool:
        return self.processo.poll() is None

    def _respondeu(self) -> bool:
        conexao = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=2)
        try:
            conexao.request("GET", "/health")
            resposta = conexao.getresponse()
            return resposta.status == 200 and resposta.getheader("X-KORA-Aplicativo") == self.marca
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conexao.close()

    def esperar(self) -> None:
        limite = time.monotonic() + SEGUNDOS_PARA_LIGAR
        while time.monotonic() < limite:
            if not self.vivo():
                self.leitura.join(2)
                if self.falta:
                    raise NaoAbriu(f"A KORA não ligou: falta a biblioteca {self.falta} neste computador.")
                raise NaoAbriu("A KORA não ligou. Tente de novo; se continuar, peça ajuda ao Programador.")
            if self._respondeu():
                return
            time.sleep(0.3)
        raise NaoAbriu("A KORA demorou demais para ligar. Tente de novo daqui a pouco.")

    def desligar(self) -> None:
        windows.dar_sinal(self.sinal)
        try:
            self.processo.wait(SEGUNDOS_PARA_DESLIGAR)
        except subprocess.TimeoutExpired:
            self.processo.kill()


def achar_edge() -> Path:
    for pasta in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        edge = Path(os.environ.get(pasta, "")) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_absolute() and edge.is_file():
            return edge
    raise NaoAbriu("Não achei o Microsoft Edge, que desenha a janela da KORA.")


def comando_da_janela(edge: Path, porta: int, perfil: Path) -> list[str]:
    return [
        str(edge),
        # localhost, e nao 127.0.0.1: o Face ID e a digital so aceitam um nome.
        f"--app=http://localhost:{porta}/",
        f"--user-data-dir={perfil}",
        # Sem isto, o Edge entra sozinho na conta Microsoft do Windows.
        "--disable-features=msImplicitSignin,msEdgeImplicitSignin",
        "--disable-sync",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--window-size=1280,820",
    ]


def abrir_janela(porta: int, perfil: Path) -> int:
    antes = windows.janelas_do_perfil(str(perfil))
    subprocess.Popen(comando_da_janela(achar_edge(), porta, perfil), stderr=subprocess.DEVNULL)
    limite = time.monotonic() + SEGUNDOS_PARA_JANELA
    while time.monotonic() < limite:
        if novas := windows.janelas_do_perfil(str(perfil)) - antes:
            janela = novas.pop()
            windows.marcar(janela, porta)
            windows.identificar(janela, f'"{sys.executable}" "{Path(__file__).resolve()}"', f"{ICONE},0")
            return janela
        time.sleep(0.2)
    raise NaoAbriu("A KORA ligou, mas a janela não abriu. Tente de novo.")


def _reservar_ou_trazer(nome: str, perfil: Path) -> int | None:
    """A trava, se esta e a unica copia. Se nao, traz a janela da outra para a frente e devolve None."""
    limite = time.monotonic() + SEGUNDOS_PARA_LIGAR
    while time.monotonic() < limite:
        if trava := windows.reservar(nome):
            return trava
        if achada := windows.janela_da_kora(str(perfil)):
            windows.trazer(achada[0])
            return None
        # A outra copia ainda esta abrindo ou acabando de fechar.
        time.sleep(0.3)
    return None


def _com_a_janela(perfil: Path) -> None:
    servidor = None
    sobra = windows.janela_da_kora(str(perfil))
    try:
        # O iniciador anterior caiu e deixou a janela: ela volta a funcionar se a porta dela estiver livre.
        aproveitar = sobra and _livre(sobra[1])
        porta = sobra[1] if aproveitar else escolher_porta()
        if sobra and not aproveitar:
            windows.fechar(sobra[0])
        servidor = Servidor(porta)
        servidor.esperar()
        janela = sobra[0] if aproveitar and windows.aberta(sobra[0]) else abrir_janela(porta, perfil)
        windows.trazer(janela)

        def conferir() -> bool:
            nonlocal servidor
            if not windows.aberta(janela):
                return False
            if not servidor.vivo():
                if not windows.avisar("A KORA parou de funcionar. Quer ligar de novo?", pergunta=True):
                    windows.fechar(janela)
                    return False
                # Na mesma porta: a janela aberta se conecta de novo sozinha.
                servidor = Servidor(porta)
                servidor.esperar()
            return True

        windows.acompanhar(LETRA, lambda: windows.trazer(janela), conferir)
    finally:
        if servidor:
            servidor.desligar()


def rodar(pasta: Path = PASTA) -> None:
    perfil = pasta / "janela"
    try:
        perfil.mkdir(parents=True, exist_ok=True)
        # Uma trava por pasta: o teste, com outra pasta, nao esbarra no aplicativo em uso.
        nome = f"KORA-{hashlib.sha256(str(perfil).lower().encode()).hexdigest()[:16]}"
        if _reservar_ou_trazer(nome, perfil):
            _com_a_janela(perfil)
    except NaoAbriu as erro:
        windows.avisar(str(erro))
    except Exception as erro:  # noqa: BLE001 - sem terminal, uma falha sem aviso pareceria que nada aconteceu.
        windows.avisar(f"A KORA não abriu por um erro inesperado ({type(erro).__name__}).")


if __name__ == "__main__":
    rodar()
