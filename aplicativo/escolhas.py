"""O que o dono escolheu para a KORA fazer com a janela fechada, guardado so neste PC. Tudo comeca desligado.

O iniciador e o servidor usam este arquivo: aqui nada do backend e importado, porque ele leria o .env.
"""

import json
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

ARQUIVO = "segundo-plano.json"
# O silencio da noite, igual ao dos avisos da tela (ver frontend/js/avisos.js).
FIM_DO_SILENCIO, COMECO_DO_SILENCIO = 7, 22
BRASILIA = timezone(timedelta(hours=-3))
TENTATIVAS = 5


def pasta() -> Path:
    """Os dados do aplicativo neste PC. O iniciador muda por esta variavel, e o servidor a recebe junto."""
    escolhida = os.environ.get("KORA_APLICATIVO_PASTA", "")
    return Path(escolhida) if escolhida else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "KORA"


@dataclass
class Escolhas:
    # Continuar ligada, com avisos, depois que a janela fecha.
    ligado: bool = False
    # Esperar o "Ei, Cora" com a janela fechada (ver ouvido.py). So vale com `ligado`.
    ouvir: bool = False


def _insistir(tarefa: Callable):
    """O Windows recusa por um instante o arquivo que o outro processo esta trocando."""
    for tentativa in range(TENTATIVAS):
        try:
            return tarefa()
        except PermissionError:
            if tentativa == TENTATIVAS - 1:
                raise
            time.sleep(0.05)


def ler_json(nome: str) -> dict:
    """Vazio se nao existe ou nao da para entender: na duvida, desligado."""
    try:
        dados = json.loads(_insistir(lambda: (pasta() / nome).read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError):
        return {}
    return dados if isinstance(dados, dict) else {}


def guardar_json(nome: str, dados: dict) -> None:
    destino = pasta() / nome
    destino.parent.mkdir(parents=True, exist_ok=True)
    novo = destino.with_name(f"{nome}.{os.getpid()}.novo")
    novo.write_text(json.dumps(dados), encoding="utf-8")
    _insistir(lambda: os.replace(novo, destino))


def ler() -> Escolhas:
    dados = ler_json(ARQUIVO)
    ligado = dados.get("ligado") is True
    return Escolhas(ligado, ligado and dados.get("ouvir") is True)


def guardar(escolhas: Escolhas) -> None:
    guardar_json(ARQUIVO, asdict(escolhas))


def em_silencio(agora: datetime | None = None) -> bool:
    hora = (agora or datetime.now(BRASILIA)).astimezone(BRASILIA).hour
    return hora < FIM_DO_SILENCIO or hora >= COMECO_DO_SILENCIO
