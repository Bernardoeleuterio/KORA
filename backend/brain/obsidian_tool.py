"""Leitura, escrita e sincronizacao via Git de notas do Vault do Obsidian."""

import fnmatch
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import git

from backend import config


# Todo commit da KORA sai com este autor, tambem quando ela roda no computador do
# usuario: e assim que desfazer.py separa o que ela gravou do que ele escreveu.
AUTOR_KORA = git.Actor("KORA", "kora@localhost")

# Duas escritas ao mesmo tempo disputariam o Git: ha gravacoes em segundo plano (ver lembretes.py).
_trava_escrita = threading.Lock()
MAX_ESPERA_ESCRITA = 60


class VaultError(Exception):
    """Erro de configuracao ou tentativa de acesso fora do Vault."""


@contextmanager
def escrevendo() -> Iterator[None]:
    """Uma escrita por vez no Vault. Nao e reentrante: transform_note ja passa por aqui."""
    if not _trava_escrita.acquire(timeout=MAX_ESPERA_ESCRITA):
        raise VaultError("Outra gravacao no Vault ainda nao terminou")
    try:
        yield
    finally:
        _trava_escrita.release()


def _get_vault_root(vault_path: str | None = None) -> Path:
    root = vault_path or config.OBSIDIAN_VAULT_PATH
    if not root:
        raise VaultError("OBSIDIAN_VAULT_PATH nao configurado")
    return Path(root).resolve()


def _pasta_bloqueada(relative_path: str) -> bool:
    partes = Path(relative_path.replace("\\", "/")).parts
    # Sem diferenciar maiusculas: no Windows, "pessoal" abre a pasta "Pessoal".
    bloqueadas = {pasta.casefold() for pasta in config.VAULT_PASTAS_BLOQUEADAS}
    return bool(partes) and partes[0].casefold() in bloqueadas


def _resolve_path(relative_path: str, vault_path: str | None = None) -> tuple[Path, Path]:
    root = _get_vault_root(vault_path)
    if _pasta_bloqueada(relative_path):
        raise VaultError(f"Pasta bloqueada para o assistente: {relative_path}")
    target = (root / relative_path.replace("\\", "/")).resolve()
    if target != root and root not in target.parents:
        raise VaultError(f"Caminho fora do Vault: {relative_path}")
    # De novo, com o caminho ja resolvido: "Projetos/../Pessoal/x.md" comeca em uma pasta liberada.
    if _pasta_bloqueada(target.relative_to(root).as_posix()):
        raise VaultError(f"Pasta bloqueada para o assistente: {relative_path}")
    return root, target


def read_note(relative_path: str, vault_path: str | None = None) -> str:
    """Le o conteudo de uma nota Markdown existente no Vault."""
    _, target = _resolve_path(relative_path, vault_path)
    if not target.is_file():
        raise FileNotFoundError(f"Nota nao encontrada: {relative_path}")
    return target.read_text(encoding="utf-8")


def list_notes(subfolder: str = "", vault_path: str | None = None) -> list[str]:
    """Lista, recursivamente, os caminhos relativos de todas as notas .md a partir de subfolder.

    Notas dentro de pastas bloqueadas (`config.VAULT_PASTAS_BLOQUEADAS`) nunca
    aparecem no resultado, mesmo em uma listagem recursiva a partir da raiz.
    """
    root, target = _resolve_path(subfolder, vault_path)
    if not target.is_dir():
        raise FileNotFoundError(f"Pasta nao encontrada: {subfolder}")
    notas = (p.relative_to(root).as_posix() for p in target.rglob("*.md"))
    return sorted(nota for nota in notas if not _pasta_bloqueada(nota))


def list_folder(subfolder: str = "", vault_path: str | None = None) -> dict:
    """Lista os arquivos e subpastas imediatos de uma pasta do Vault.

    Subpastas bloqueadas (`config.VAULT_PASTAS_BLOQUEADAS`) nunca aparecem
    na listagem, mesmo que a pasta atual nao esteja bloqueada.
    """
    _, target = _resolve_path(subfolder, vault_path)
    if not target.is_dir():
        raise FileNotFoundError(f"Pasta nao encontrada: {subfolder}")
    entradas = list(target.iterdir())
    return {
        "pastas": sorted(
            p.name
            for p in entradas
            if p.is_dir() and not p.name.startswith(".") and p.name not in config.VAULT_PASTAS_BLOQUEADAS
        ),
        "arquivos": sorted(p.name for p in entradas if p.is_file() and not p.name.startswith(".")),
    }


def buscar_por_nome(termo: str, vault_path: str | None = None) -> list[str]:
    """Busca notas cujo caminho/nome de arquivo combina com o termo (estilo glob, sem diferenciar maiusculas/minusculas).

    Se o termo nao tiver curingas (*, ?, [), ele e tratado como uma
    substring (equivalente a `*termo*`), para nao exigir do chamador o
    caminho ou o nome exato da nota.
    """
    padrao = termo if any(caractere in termo for caractere in "*?[") else f"*{termo}*"
    padrao = padrao.lower()
    return sorted(nota for nota in list_notes(vault_path=vault_path) if fnmatch.fnmatch(nota.lower(), padrao))


def buscar_por_conteudo(termo: str, vault_path: str | None = None) -> list[dict]:
    """Busca notas cujo conteudo contem o termo (sem diferenciar maiusculas/minusculas).

    Retorna, para cada nota encontrada, o caminho, o numero da linha e o
    trecho da primeira ocorrencia do termo.
    """
    termo_lower = termo.lower()
    resultados = []
    for caminho_relativo in list_notes(vault_path=vault_path):
        conteudo = read_note(caminho_relativo, vault_path=vault_path)
        for numero_linha, linha in enumerate(conteudo.splitlines(), start=1):
            if termo_lower in linha.lower():
                resultados.append(
                    {"caminho": caminho_relativo, "linha": numero_linha, "trecho": linha.strip()}
                )
                break
    return resultados


def _git_pull_rebase(root: Path) -> None:
    repo = git.Repo(root)
    repo.remotes.origin.pull(rebase=True)


def _git_commit_and_push(root: Path, target: Path, message: str) -> None:
    repo = git.Repo(root)
    repo.index.add([str(target)])
    repo.index.commit(message, author=AUTOR_KORA)
    repo.remotes.origin.push()


def write_note(
    relative_path: str,
    content: str,
    commit_message: str | None = None,
    vault_path: str | None = None,
) -> Path:
    """Cria ou edita uma nota e sincroniza a alteracao via Git (pull --rebase, add, commit, push)."""
    return transform_note(relative_path, lambda _: content, commit_message, vault_path)


def transform_note(
    relative_path: str,
    transformar: Callable[[str], str],
    commit_message: str | None = None,
    vault_path: str | None = None,
) -> Path:
    """Como write_note, mas calcula o conteudo novo a partir do atual ("" se a nota nao existir).

    A leitura acontece depois do pull, para nao sobrescrever uma edicao feita
    em outro aparelho.
    """
    root, target = _resolve_path(relative_path, vault_path)
    with escrevendo():
        _git_pull_rebase(root)

        ja_existia = target.is_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        atual = target.read_text(encoding="utf-8") if ja_existia else ""
        target.write_text(transformar(atual), encoding="utf-8")

        acao = "atualiza" if ja_existia else "cria"
        mensagem = commit_message or f"docs: {acao} nota {relative_path}"
        _git_commit_and_push(root, target, mensagem)
    return target
