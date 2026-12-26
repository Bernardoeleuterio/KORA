"""Silencia os lembretes por assunto (lembretes.py) por um tempo.

Guarda um horario so: ate quando. Ele fica em um branch proprio do repositorio
do Vault, com um unico commit sempre sobrescrito, como o indice da busca (ver
indice_remoto.py). Assim nao se perde quando o servidor hiberna, que e o normal
durante uma hora de estudo, e nao vira historico nas notas. O fim nao precisa
de nenhuma acao: passado o horario, os lembretes voltam sozinhos.

Na duvida (sem rede, sem git), vale como nao silenciado: um lembrete a mais
incomoda menos do que um que nunca volta.
"""

import logging
import threading
from datetime import datetime, timedelta

import git

from backend.brain import memoria, obsidian_tool

logger = logging.getLogger("kora.silencio")

BRANCH = "kora-silencio"
REF_LOCAL = "refs/kora/silencio"
MAX_MINUTOS = 24 * 60
# Sem isto, uma rede parada seguraria a resposta da KORA.
SEM_ESPERA = {"GIT_HTTP_LOW_SPEED_LIMIT": "1", "GIT_HTTP_LOW_SPEED_TIME": "5", "GIT_TERMINAL_PROMPT": "0"}

_trava = threading.Lock()
_lido = False
_ate: datetime | None = None


def _agora() -> datetime:
    return datetime.now(memoria.FUSO_BRASILIA)


def _repo() -> git.Repo:
    repo = git.Repo(obsidian_tool._get_vault_root())
    if repo.active_branch.name == BRANCH:
        # O envio sobrescreve o branch: nunca pode ser o das notas.
        raise ValueError(f"{BRANCH} e o branch das notas")
    repo.git.update_environment(**SEM_ESPERA)
    return repo


def _baixar() -> datetime | None:
    repo = _repo()
    if not repo.git.ls_remote("origin", f"refs/heads/{BRANCH}"):
        return None
    # Sem gravar o FETCH_HEAD, que um pull em outra thread pode estar usando.
    repo.git.fetch("--no-write-fetch-head", "origin", f"+refs/heads/{BRANCH}:{REF_LOCAL}")
    try:
        return datetime.fromisoformat(str(repo.commit(REF_LOCAL).message).strip())
    except ValueError:
        return None


def _guardar(ate: datetime) -> bool:
    try:
        repo = _repo()
        # A arvore vazia: o horario vai na mensagem do commit.
        arvore = repo.git.hash_object("-w", "-t", "tree", "--stdin")
        commit = repo.git.commit_tree(arvore, "-m", ate.isoformat(timespec="seconds"))
        repo.git.push("origin", f"+{commit}:refs/heads/{BRANCH}")
        return True
    except (git.exc.GitError, obsidian_tool.VaultError, ValueError, TypeError) as erro:
        # Sem a mensagem do erro: ela pode conter a URL com o token.
        logger.warning("Nao consegui guardar o silencio dos lembretes (%s)", type(erro).__name__)
        return False


def ativo_ate() -> datetime | None:
    """Ate quando os lembretes estao silenciados, ou None. Le o Vault remoto uma vez por processo."""
    global _lido, _ate
    with _trava:
        if not _lido:
            try:
                _ate = _baixar()
                _lido = True
            except (git.exc.GitError, obsidian_tool.VaultError, ValueError, TypeError) as erro:
                logger.warning("Nao consegui ler o silencio dos lembretes (%s)", type(erro).__name__)
                return None
        agora = _agora()
        # Alem do maximo so pode ser engano ou relogio errado.
        if _ate is None or _ate.tzinfo is None or not agora < _ate <= agora + timedelta(minutes=MAX_MINUTOS):
            return None
        return _ate


def _por_extenso(minutos: int) -> str:
    horas, resto = divmod(minutos, 60)
    partes = []
    if horas:
        partes.append(f"{horas} hora{'s' if horas > 1 else ''}")
    if resto:
        partes.append(f"{resto} minuto{'s' if resto > 1 else ''}")
    return " e ".join(partes)


def _validar(minutos: int) -> int:
    minutos = int(minutos)
    if not 0 <= minutos <= MAX_MINUTOS:
        raise ValueError(f"Da para silenciar por no maximo 24 horas ({MAX_MINUTOS} minutos)")
    return minutos


def descrever(minutos: int) -> dict:
    """O pedido de confirmacao (ver confirmacao.py)."""
    minutos = _validar(minutos)
    if not minutos:
        return {
            "resumo": "voltar os lembretes",
            "titulo": "Voltar os lembretes por assunto",
            "detalhes": [],
            "explicacao": "voltar_lembretes",
        }
    return {
        "resumo": f"silenciar os lembretes por {_por_extenso(minutos)}",
        "titulo": "Silenciar os lembretes por assunto",
        "detalhes": [{"rotulo": "Por", "valor": f"{_por_extenso(minutos)}, a partir do seu “sim”"}],
    }


def silenciar(minutos: int) -> dict:
    """Silencia por `minutos` a partir de agora; 0 volta os lembretes."""
    global _lido, _ate
    minutos = _validar(minutos)
    ate = _agora() + timedelta(minutes=minutos)
    with _trava:
        # Vale ja neste processo, mesmo que o envio falhe.
        _lido, _ate = True, ate
        guardado = _guardar(ate)
    resultado = {"silenciados_ate": f"{ate:%d/%m às %H:%M}"} if minutos else {"situacao": "os lembretes voltaram"}
    if not guardado:
        resultado["aviso"] = (
            "Nao consegui guardar isso fora do servidor: se ele reiniciar, vale o que estava antes. Diga isso ao usuario."
        )
    return resultado
