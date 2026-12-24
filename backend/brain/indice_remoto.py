"""Guarda os vetores da busca em um branch separado do repositorio do Vault.

O disco do Render nao e persistente e o plano gratuito do Gemini limita os
embeddings por minuto: sem isso, cada cold start levaria minutos refazendo o
indice. O branch tem sempre um unico commit (sobrescrito, sem historico), nao
aparece no Obsidian e nao mexe na copia de trabalho. Vao so hashes e vetores,
sem o texto das notas.
"""

import logging
import tempfile
from pathlib import Path

import git

from backend import config
from backend.brain import obsidian_tool

logger = logging.getLogger("kora.indice")

ARQUIVO = "vetores.bin"
REF_LOCAL = "refs/kora/indice"
TAMANHO_HASH = 32


def _repo(vault_path: str | None) -> git.Repo | None:
    """Repositorio do Vault, ou None se guardar o indice estiver desligado ou nao for possivel."""
    branch = config.INDICE_BRANCH
    if not branch:
        return None
    try:
        repo = git.Repo(obsidian_tool._get_vault_root(vault_path))
        # O envio sobrescreve o branch: nunca pode ser o das notas.
        if branch in {"main", "master", repo.active_branch.name}:
            logger.error("INDICE_BRANCH=%s e um branch de notas; indice nao sera guardado", branch)
            return None
        return repo
    except (obsidian_tool.VaultError, git.exc.GitError, TypeError):
        return None


def carregar(cabecalho: str, tamanho_vetor: int, vault_path: str | None = None) -> dict[str, bytes]:
    """Baixa os vetores guardados; {} se nao houver ou se forem de outro modelo (`cabecalho` diferente)."""
    repo = _repo(vault_path)
    if repo is None:
        return {}
    try:
        repo.git.fetch("origin", f"+refs/heads/{config.INDICE_BRANCH}:{REF_LOCAL}")
        dados = repo.commit(REF_LOCAL).tree[ARQUIVO].data_stream.read()
    except (git.exc.GitError, KeyError, ValueError):
        logger.info("Nenhum indice guardado em %s", config.INDICE_BRANCH)
        return {}

    primeira_linha, _, corpo = dados.partition(b"\n")
    registro = TAMANHO_HASH + tamanho_vetor
    if primeira_linha != cabecalho.encode() or len(corpo) % registro:
        return {}
    return {
        corpo[i : i + TAMANHO_HASH].hex(): corpo[i + TAMANHO_HASH : i + registro] for i in range(0, len(corpo), registro)
    }


def guardar(cabecalho: str, vetores: dict[str, bytes], vault_path: str | None = None) -> bool:
    """Sobrescreve o branch do indice com `vetores`. Falha em silencio (log): a busca funciona sem isso."""
    repo = _repo(vault_path)
    if repo is None or not vetores:
        return False
    corpo = b"".join(bytes.fromhex(hash_) + vetor for hash_, vetor in sorted(vetores.items()))
    try:
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / ARQUIVO
            arquivo.write_bytes(cabecalho.encode() + b"\n" + corpo)
            blob = repo.git.hash_object("-w", "--no-filters", str(arquivo))
        arvore = repo.git.mktree(istream=_entrada(f"100644 blob {blob}\t{ARQUIVO}\n"))
        commit = repo.git.commit_tree(arvore, "-m", "indice da busca da KORA (gerado automaticamente)")
        repo.git.push("origin", f"+{commit}:refs/heads/{config.INDICE_BRANCH}")
    except git.exc.GitError as erro:
        # Sem a mensagem do erro: ela pode conter a URL com o token.
        logger.warning("Nao consegui guardar o indice (%s)", type(erro).__name__)
        return False
    logger.info("Indice guardado: %d vetores", len(vetores))
    return True


def _entrada(texto: str):
    arquivo = tempfile.TemporaryFile()
    arquivo.write(texto.encode())
    arquivo.seek(0)
    return arquivo
