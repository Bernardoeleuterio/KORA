"""Esperar o "Ei, Cora" com a janela fechada, sem mandar nem gravar som.

O som vai do microfone ao detector em pedacos, na memoria, os dois neste computador, e cada pedaco some em seguida.
FALTA ESCOLHER O DETECTOR (ver LEIA-ME.md): enquanto PREPARAR for None, nada aqui abre o microfone e a tela mostra a
opcao apagada.
"""

import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

logger = logging.getLogger("kora.ouvido")


class Microfone(Protocol):
    def pedaco(self) -> bytes:
        """Espera e devolve o proximo pedaco de som: ate uns 100 ms, para a escuta parar logo."""

    def fechar(self) -> None:
        """Solta o microfone. Pode ser chamado mais de uma vez."""


class Detector(Protocol):
    def ouviu(self, pedaco: bytes) -> bool:
        """True quando o nome acabou de ser dito. Roda neste computador, sem internet."""


# Abre o microfone e carrega o detector. None: ainda nao escolhido.
PREPARAR: Callable[[], tuple[Microfone, Detector]] | None = None
SEM_DETECTOR = "Ainda não disponível: falta escolher o programa que reconhece o nome aqui no computador."
SEGUNDOS_PARA_SOLTAR = 3
# Sem microfone, ou com outro programa usando: tenta de novo sem insistir.
SEGUNDOS_ATE_TENTAR = 30


def indisponivel() -> str:
    """Por que nao da para ligar, pronto para a tela; vazio se der."""
    return "" if PREPARAR else SEM_DETECTOR


class Ouvido:
    """Escuta em outra linha de execucao entre `ligar` e `desligar`. Ao ouvir o nome, solta o microfone e para."""

    def __init__(self):
        self._linha: threading.Thread | None = None
        self._parar = threading.Event()
        self._chamou = threading.Event()
        self._tentar_depois_de = 0.0

    @property
    def ligado(self) -> bool:
        """O microfone pode estar aberto agora."""
        return self._linha is not None and self._linha.is_alive()

    def pode_ligar(self) -> bool:
        return not indisponivel() and not self.ligado and time.monotonic() >= self._tentar_depois_de

    def ligar(self) -> None:
        if not self.pode_ligar():
            return
        self._parar = threading.Event()
        self._chamou.clear()
        self._linha = threading.Thread(target=self._escutar, args=(self._parar,), daemon=True)
        self._linha.start()

    def desligar(self) -> bool:
        """True se o microfone ja foi solto."""
        self._parar.set()
        if self._linha:
            self._linha.join(SEGUNDOS_PARA_SOLTAR)
        return not self.ligado

    def chamaram(self) -> bool:
        """True uma vez por chamado, e so depois de o microfone ser solto."""
        if self.ligado or not self._chamou.is_set():
            return False
        self._chamou.clear()
        return True

    def _escutar(self, parar: threading.Event) -> None:
        microfone = None
        try:
            microfone, detector = PREPARAR()
            while not parar.is_set():
                if detector.ouviu(microfone.pedaco()):
                    # Desligado no mesmo instante: vale o que o dono pediu por ultimo.
                    if not parar.is_set():
                        self._chamou.set()
                    return
        except Exception as erro:
            # So o tipo: nada do que foi ouvido vai para o registro.
            logger.warning("A escuta do nome parou (%s)", type(erro).__name__)
            self._tentar_depois_de = time.monotonic() + SEGUNDOS_ATE_TENTAR
        finally:
            if microfone:
                microfone.fechar()
