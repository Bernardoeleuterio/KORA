"""Dados dos paineis da tela: agenda de hoje, pastas do Vault e notas alteradas por ultimo.

Nada daqui passa pelo modelo: vai direto do Google Agenda e do Vault para a tela.
"""

import logging
from collections import Counter
from datetime import datetime, timedelta

import git

from backend import config
from backend.brain import busca_semantica, google_agenda, memoria, obsidian_tool

logger = logging.getLogger("kora.painel")

MAX_NOTAS_RECENTES = 4
# Alteracoes de sobra para achar as notas acima, mesmo com varias na mesma nota.
MAX_COMMITS = 80


def _agenda_de_hoje() -> list[dict] | None:
    """Compromissos de hoje, ou None se a agenda nao respondeu (a tela nao pode dizer "dia livre")."""
    inicio = datetime.now(memoria.FUSO_BRASILIA).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        eventos, _ = google_agenda.listar_eventos(inicio, inicio + timedelta(days=1))
    except Exception as erro:
        # So o tipo: a mensagem do Google pode trazer dados da conta.
        logger.warning("Agenda indisponivel para o painel (%s)", type(erro).__name__)
        return None
    # A descricao e o id ficam no servidor: a tela so mostra titulo e horario.
    return [{campo: evento[campo] for campo in ("titulo", "inicio", "fim")} for evento in eventos]


def _notas_visiveis() -> set[str]:
    return {nota for nota in obsidian_tool.list_notes() if not busca_semantica.excluida(nota)}


def _pastas(notas: set[str]) -> list[dict]:
    totais = Counter(nota.split("/")[0] for nota in notas if "/" in nota)
    return [{"nome": nome, "total": total} for nome, total in sorted(totais.items())]


def _notas_recentes(notas: set[str], maximo: int = MAX_NOTAS_RECENTES) -> list[dict]:
    """Pela data do commit: no servidor, todos os arquivos tem a data em que o Vault foi clonado."""
    # quotepath: sem isso o git devolve os acentos do caminho como codigos.
    registro = git.Repo(config.OBSIDIAN_VAULT_PATH).git.execute(
        ["git", "-c", "core.quotepath=off", "log", f"-{MAX_COMMITS}", "--format=@%ct", "--name-only"]
    )
    recentes: dict[str, int] = {}
    quando = 0
    for linha in registro.splitlines():
        if linha.startswith("@") and linha[1:].isdigit():
            quando = int(linha[1:])
        elif linha in notas and linha not in recentes:
            recentes[linha] = quando
            if len(recentes) == maximo:
                break
    return [{"caminho": caminho, "alterada_em": quando} for caminho, quando in recentes.items()]


def montar() -> dict:
    pastas, recentes = [], []
    try:
        notas = _notas_visiveis()
        pastas = _pastas(notas)
        recentes = _notas_recentes(notas)
    except (obsidian_tool.VaultError, OSError, git.GitError) as erro:
        logger.warning("Vault indisponivel para o painel (%s)", type(erro).__name__)
    return {
        "nome": config.NOME_USUARIO,
        "cofre": config.OBSIDIAN_VAULT_NOME,
        "agenda": _agenda_de_hoje(),
        "pastas": pastas,
        "notas": recentes,
    }
