"""Aplicativo da KORA no Windows: liga a KORA deste computador e abre a janela dela. Veja LEIA-ME.md.

O .env so e lido pela propria KORA, no outro processo: aqui nada dele e aberto, mostrado ou guardado.
"""

import hashlib
import http.client
import json
import os
import queue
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

from aplicativo import escolhas, ouvido, windows  # noqa: E402
from aplicativo.bandeja import Bandeja  # noqa: E402

PASTA = escolhas.pasta()
ICONE = RAIZ / "aplicativo" / "kora.ico"
# O mesmo, com uma bola vermelha: o microfone esta ligado.
ICONE_OUVINDO = RAIZ / "aplicativo" / "kora-ouvindo.ico"
# A senha e as permissoes ficam guardadas por endereco, entao a porta e sempre a mesma, se estiver livre.
PORTAS = range(8123, 8133)
LETRA = "K"
SEGUNDOS_PARA_LIGAR = 90
SEGUNDOS_PARA_JANELA = 30
# Da tempo de a KORA terminar uma gravacao no cofre.
SEGUNDOS_PARA_DESLIGAR = 20
SEGUNDOS_ENTRE_AVISOS = 20
# A agenda, as notas e o clima podem demorar.
SEGUNDOS_DE_UM_AVISO = 60
# Sem janela, a KORA religa sozinha uma vez; se cair de novo antes disto, pergunta.
SEGUNDOS_ENTRE_QUEDAS = 10 * 60
# O Windows mostra um de cada vez.
SEGUNDOS_DE_CADA_AVISO = 8
# Sem janela e sem o icone, ninguem saberia que ela esta ligada.
SEGUNDOS_SEM_SINAL = 60
SEM_JANELA = "--sem-janela"
LIGADA = "KORA: ligada também com a janela fechada"
OUVINDO = "KORA: microfone ligado, esperando “Ei, Cora”"
# A tela ve isto no endereco e comeca a conversa por voz (ver tela/segundo-plano.js).
CHAMADA = "#ei-cora"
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
        self.segredo = secrets.token_hex(16)
        self.falta = ""
        self.processo = subprocess.Popen(
            [Path(sys.executable).with_name("python.exe"), "-m", "aplicativo.servidor", str(porta), str(os.getpid())],
            cwd=RAIZ,
            env={
                **os.environ,
                "PORT": str(porta),
                "KORA_APLICATIVO_MARCA": self.marca,
                "KORA_APLICATIVO_SEGREDO": self.segredo,
            },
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

    def avisos(self, janela: str) -> list[dict]:
        """O que mostrar agora (ver avisos.py). Nada, se a KORA nao responder."""
        conexao = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=SEGUNDOS_DE_UM_AVISO)
        cabecalhos = {"Content-Type": "application/json", "X-KORA-Segredo": self.segredo}
        try:
            conexao.request("POST", "/aplicativo/segundo-plano/avisos", json.dumps({"janela": janela}), cabecalhos)
            resposta = conexao.getresponse()
            return json.loads(resposta.read())["avisos"] if resposta.status == 200 else []
        except (OSError, http.client.HTTPException, ValueError):
            return []
        finally:
            conexao.close()

    def desligar(self) -> None:
        windows.dar_sinal(self.sinal)
        try:
            self.processo.wait(SEGUNDOS_PARA_DESLIGAR)
        except subprocess.TimeoutExpired:
            self.processo.kill()
        # O sinal fica dado enquanto alguem o segura: um servidor ligado depois, daqui, encerraria na hora.
        windows.soltar(self.sinal)


def achar_edge() -> Path:
    for pasta in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        edge = Path(os.environ.get(pasta, "")) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_absolute() and edge.is_file():
            return edge
    raise NaoAbriu("Não achei o Microsoft Edge, que desenha a janela da KORA.")


def comando_da_janela(edge: Path, porta: int, perfil: Path, chamada: bool = False) -> list[str]:
    # Aberta pela voz, nao houve clique, e sem isto o Edge calaria a KORA.
    com_som = ["--autoplay-policy=no-user-gesture-required"] if chamada else []
    return [
        str(edge),
        # localhost, e nao 127.0.0.1: o Face ID e a digital so aceitam um nome.
        f"--app=http://localhost:{porta}/{CHAMADA if chamada else ''}",
        f"--user-data-dir={perfil}",
        # Sem isto, o Edge entra sozinho na conta Microsoft do Windows.
        "--disable-features=msImplicitSignin,msEdgeImplicitSignin",
        "--disable-sync",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--window-size=1280,820",
        *com_som,
    ]


def abrir_janela(porta: int, perfil: Path, chamada: bool = False) -> int:
    antes = windows.janelas_do_perfil(str(perfil))
    subprocess.Popen(comando_da_janela(achar_edge(), porta, perfil, chamada), stderr=subprocess.DEVNULL)
    limite = time.monotonic() + SEGUNDOS_PARA_JANELA
    while time.monotonic() < limite:
        if novas := windows.janelas_do_perfil(str(perfil)) - antes:
            janela = novas.pop()
            windows.marcar(janela, porta)
            windows.identificar(janela, f'"{sys.executable}" "{Path(__file__).resolve()}"', f"{ICONE},0")
            return janela
        time.sleep(0.2)
    raise NaoAbriu("A KORA ligou, mas a janela não abriu. Tente de novo.")


def nome_da_trava(perfil: Path) -> str:
    # Uma trava por pasta: o teste, com outra pasta, nao esbarra no aplicativo em uso.
    return f"KORA-{hashlib.sha256(str(perfil).lower().encode()).hexdigest()[:16]}"


def _reservar_ou_trazer(nome: str, perfil: Path) -> int | None:
    """A trava, se esta e a unica copia. Se nao, traz a janela da outra para a frente e devolve None."""
    limite = time.monotonic() + SEGUNDOS_PARA_LIGAR
    while time.monotonic() < limite:
        if trava := windows.reservar(nome):
            return trava
        if achada := windows.janela_da_kora(str(perfil)):
            windows.trazer(achada[0])
            return None
        # A outra copia esta sem janela, ainda abrindo ou acabando de fechar. Sem janela, ela atende e abre uma.
        windows.chamar(nome)
        time.sleep(0.3)
    return None


class Aplicativo:
    """A KORA ligada: o servidor, a janela, quando ha uma, e o icone perto do relogio, com o segundo plano ligado."""

    def __init__(self, nome: str, perfil: Path):
        self.perfil = perfil
        self.chamado = windows.criar_chamado(nome)
        self.servidor: Servidor | None = None
        self.janela: int | None = None
        self.bandeja: Bandeja | None = None
        self.ouvido = ouvido.Ouvido()
        self.mostra_ouvindo = False
        self.avisos: queue.SimpleQueue[dict] = queue.SimpleQueue()
        self.situacao = "fechada"
        self.fim = threading.Event()
        self.queda: float | None = None
        self.contou_que_ficou = False
        self.proximo_aviso = 0.0
        self.sem_sinal_desde: float | None = None
        self.abriu_sozinha = False

    def rodar(self, com_janela: bool = True) -> None:
        sobra = windows.janela_da_kora(str(self.perfil))
        try:
            # O iniciador anterior caiu e deixou a janela: ela volta a funcionar se a porta dela estiver livre.
            aproveitar = sobra and _livre(sobra[1])
            porta = sobra[1] if aproveitar else escolher_porta()
            if sobra and not aproveitar:
                windows.fechar(sobra[0])
            self.servidor = Servidor(porta)
            self.servidor.esperar()
            if aproveitar and windows.aberta(sobra[0]):
                self.janela = sobra[0]
            if com_janela:
                self._mostrar_janela()
            threading.Thread(target=self._buscar_avisos, daemon=True).start()
            windows.acompanhar(LETRA, self.abrir, self.a_cada_segundo)
        finally:
            self.fim.set()
            # Com o microfone preso, o icone vermelho fica: o fim do processo solta os dois.
            if self.ouvido.desligar() and self.bandeja:
                self.bandeja.fechar()
            if self.servidor:
                self.servidor.desligar()
            windows.soltar(self.chamado)

    # --- A janela ---

    def _mostrar_janela(self, chamada: bool = False) -> None:
        # A janela tem o microfone dela: os dois nunca ficam abertos juntos.
        if not self._parar_de_ouvir():
            raise NaoAbriu("O microfone ainda não foi solto. Tente de novo; se repetir, feche a KORA pelo ícone.")
        if not self.janela or not windows.aberta(self.janela):
            self.janela = abrir_janela(self.servidor.porta, self.perfil, chamada)
        windows.trazer(self.janela)

    def abrir(self, chamada: bool = False) -> None:
        """Pelo atalho, pelo teclado, pelo icone ou por um aviso. Se nao der, a KORA continua ligada."""
        try:
            self._mostrar_janela(chamada)
        except NaoAbriu as erro:
            windows.avisar(str(erro))

    def _ver_janela(self) -> None:
        if self.janela and not windows.aberta(self.janela):
            self.janela = None
        if not self.janela:
            self.situacao = "fechada"
        else:
            self.situacao = "na-frente" if windows.na_frente(self.janela) else "aberta"

    # --- O dia a dia ---

    def a_cada_segundo(self) -> bool:
        """False encerra a KORA: sem janela, ela so continua se o dono escolheu isso."""
        tinha_janela = self.janela is not None
        self._ver_janela()
        escolhido = escolhas.ler()
        ligado = escolhido.ligado
        if self.fim.is_set() or not (self.janela or ligado):
            return False
        self._arrumar_icone(ligado)
        if not self.servidor.vivo() and not self._religar():
            return False
        if windows.chamaram(self.chamado):
            self.abrir()
        elif tinha_janela and not self.janela:
            self._contar_que_ficou()
        if self.ouvido.chamaram():
            self.abrir(chamada=True)
        if not self._conferir_sinal(ligado):
            return False
        self._arrumar_escuta(escolhido.ouvir and not self.janela)
        self._mostrar_avisos()
        return True

    def _religar(self) -> bool:
        agora = time.monotonic()
        caiu_ha_pouco = self.queda is not None and agora - self.queda < SEGUNDOS_ENTRE_QUEDAS
        self.queda = agora
        if self.janela or caiu_ha_pouco:
            if not windows.avisar("A KORA parou de funcionar. Quer ligar de novo?", pergunta=True):
                if self.janela:
                    windows.fechar(self.janela)
                return False
        # Na mesma porta: a janela aberta se conecta de novo sozinha.
        self.servidor = Servidor(self.servidor.porta)
        self.servidor.esperar()
        return True

    # --- O icone perto do relogio e os avisos ---

    def _arrumar_icone(self, ligado: bool) -> None:
        if ligado and not self.bandeja:
            self.bandeja = Bandeja(ICONE, LIGADA, self.abrir, self._itens())
        elif ligado:
            self.bandeja.garantir()
        else:
            # O que ainda nao foi mostrado ficaria velho ate ele religar.
            while not self.avisos.empty():
                self.avisos.get()
            # O icone so sai com o microfone solto; se nao soltou, tenta de novo no segundo seguinte.
            if self.bandeja and self._parar_de_ouvir():
                self.bandeja.fechar()
                self.bandeja = None

    def _conferir_sinal(self, ligado: bool) -> bool:
        """Sem janela e sem icone por tempo demais, abre a janela, uma vez so.

        False, e a KORA encerra, se nem isso der ou se o dono fechar essa janela com o icone ainda recusado.
        """
        if not ligado or self.bandeja.posto:
            # A regra recomeca.
            self.sem_sinal_desde, self.abriu_sozinha = None, False
            return True
        if self.janela:
            self.sem_sinal_desde = None
            return True
        if self.abriu_sozinha:
            return False
        agora = time.monotonic()
        if self.sem_sinal_desde is None:
            self.sem_sinal_desde = agora
        if agora - self.sem_sinal_desde < SEGUNDOS_SEM_SINAL:
            return True
        self.sem_sinal_desde = None
        try:
            self._mostrar_janela()
        except NaoAbriu as erro:
            windows.avisar(f"Não consegui mostrar o ícone nem a janela, e vou fechar a KORA. {erro}")
            return False
        self.abriu_sozinha = True
        return True

    def _itens(self) -> list:
        parar = [("Parar de ouvir “Ei, Cora”", self.desligar_escuta)] if self.mostra_ouvindo else []
        return [
            ("Abrir a KORA", self.abrir),
            *parar,
            None,
            ("Desligar os avisos e o segundo plano", self.desligar_segundo_plano),
            ("Fechar a KORA", self.fechar),
        ]

    def _arrumar_escuta(self, ouvir: bool) -> None:
        # Sem o icone posto nao ha sinal: nao escuta, e para se ja escutava.
        if not (ouvir and self.bandeja and self.bandeja.posto):
            self._parar_de_ouvir()
        elif self.ouvido.pode_ligar():
            # O sinal vem antes do microfone: se o Windows nao mostrar o icone, ela nao ouve.
            if self._mostrar_ouvindo(True):
                self.ouvido.ligar()
        elif not self.ouvido.ligado:
            self._parar_de_ouvir()

    def _parar_de_ouvir(self) -> bool:
        """True se o microfone esta solto."""
        # O sinal some depois dele: enquanto o microfone nao for solto, o sinal fica.
        soltou = self.ouvido.desligar()
        if soltou and self.mostra_ouvindo:
            self._mostrar_ouvindo(False)
        return soltou

    def _mostrar_ouvindo(self, ouvindo: bool) -> bool:
        if not self.bandeja:
            return False
        self.mostra_ouvindo = ouvindo
        mostrou = self.bandeja.mudar(OUVINDO, ICONE_OUVINDO) if ouvindo else self.bandeja.mudar(LIGADA, ICONE)
        self.bandeja.itens = self._itens()
        return mostrou

    def desligar_escuta(self) -> None:
        self._parar_de_ouvir()
        # Se ele acabou de desligar tudo pela tela, continua desligado.
        self._guardar(escolhas.Escolhas(ligado=escolhas.ler().ligado))

    def desligar_segundo_plano(self) -> None:
        """Sem janela, isto tambem encerra a KORA, no segundo seguinte."""
        self._guardar(escolhas.Escolhas())

    def _guardar(self, novas: escolhas.Escolhas) -> None:
        try:
            escolhas.guardar(novas)
        except OSError:
            windows.avisar("Não consegui guardar a escolha. Vou fechar a KORA para ela não ficar ligada.")
            self.fechar()

    def fechar(self) -> None:
        if self.janela:
            windows.fechar(self.janela)
        self.fim.set()

    def _contar_que_ficou(self) -> None:
        if not self.contou_que_ficou and not escolhas.em_silencio():
            self.contou_que_ficou = True
            self.bandeja.avisar("Continuo ligada", "Estou no ícone perto do relógio. Por ele você me abre ou desliga.")

    def _mostrar_avisos(self) -> None:
        if not self.bandeja or not self.bandeja.posto or self.avisos.empty() or time.monotonic() < self.proximo_aviso:
            return
        aviso = self.avisos.get()
        self.bandeja.avisar(aviso["titulo"], aviso["texto"])
        self.proximo_aviso = time.monotonic() + SEGUNDOS_DE_CADA_AVISO

    def _buscar_avisos(self) -> None:
        while not self.fim.wait(SEGUNDOS_ENTRE_AVISOS):
            if escolhas.ler().ligado:
                for aviso in self.servidor.avisos(self.situacao):
                    self.avisos.put(aviso)


def rodar(pasta: Path = PASTA, sem_janela: bool = False) -> None:
    os.environ["KORA_APLICATIVO_PASTA"] = str(pasta)
    # E como o Windows a liga (ver atalhos.ps1): sem a escolha do dono, ela nao fica escondida gastando memoria.
    if sem_janela and not escolhas.ler().ligado:
        return
    perfil = pasta / "janela"
    try:
        perfil.mkdir(parents=True, exist_ok=True)
        nome = nome_da_trava(perfil)
        if windows.reservar(nome) if sem_janela else _reservar_ou_trazer(nome, perfil):
            Aplicativo(nome, perfil).rodar(com_janela=not sem_janela)
    except NaoAbriu as erro:
        windows.avisar(str(erro))
    except Exception as erro:  # noqa: BLE001 - sem terminal, uma falha sem aviso pareceria que nada aconteceu.
        windows.avisar(f"A KORA não abriu por um erro inesperado ({type(erro).__name__}).")


if __name__ == "__main__":
    rodar(sem_janela=SEM_JANELA in sys.argv[1:])
