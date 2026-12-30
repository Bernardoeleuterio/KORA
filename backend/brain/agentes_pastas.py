"""As pastas em que os agentes locais podem trabalhar (ver agentes.py), a copia de cada tarefa e o que mudou nela.

O agente so recebe uma copia. Os dados do git da copia ficam fora dela: se ele mexesse na configuracao do
git, um comando da KORA poderia acabar rodando um programa escolhido por ele.
"""

import os
import re
import shutil
from collections.abc import Callable
from fnmatch import fnmatch
from pathlib import Path

from backend import config
from backend.brain import piloto
from backend.brain.agentes_programas import AgenteRecusado, Saida, achar, limpar, montar_ambiente, rodar

RAIZ_DA_KORA = Path(__file__).resolve().parents[2]
MAX_ITENS = 50_000
MAX_COPIA_SEM_GIT = 200 * 1024 * 1024
MAX_ARQUIVOS = 50
MAX_DIFF = 20_000
PRAZO_DO_GIT = 180

# Geradas por ferramentas: enormes, e nao vao para a copia de um projeto sem git.
PESADAS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache", ".pytest_cache"}
CREDENCIAIS = (
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.kdbx", "id_rsa*", "id_dsa*", "id_ecdsa*",
    "id_ed25519*", ".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials", "credentials", "credentials.json",
    "*credentials*.json", "client_secret*.json", "service-account*.json", "service_account*.json",
    "serviceaccount*.json", ".pgpass", "token.json", "token.pickle",
    "secrets.json", "secrets.toml", "secrets.y*ml", "conectores.json",
)  # fmt: skip
SO_MODELO = (".env.example", ".env.sample", ".env.template", ".env.exemplo", "*.pub")
PASTAS_DE_CREDENCIAL = {".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker"}
# Com estes, o Antigravity poderia rodar programas trazidos pelo proprio projeto.
AUTOMATICOS_DO_ANTIGRAVITY = ("hooks.json", "mcp_config.json", "mcp.json", "plugins.json", "plugins")


def pastas() -> dict[str, tuple[str, str]]:
    """O que o dono liberou: apelido simplificado -> (apelido, caminho)."""
    pares = {}
    for item in config.KORA_AGENTES_PASTAS.split(";"):
        nome, _, caminho = item.partition("=")
        if nome.strip() and caminho.strip():
            pares[piloto._simples(nome)] = (nome.strip(), caminho.strip().strip('"'))
    return pares


def _pasta_do_usuario() -> Path:
    return Path.home().resolve()


def pasta_das_copias() -> Path:
    base = config.KORA_AGENTES_COPIAS or os.path.join(os.environ.get("LOCALAPPDATA", ""), "KORA", "agentes")
    if not os.path.isabs(base):
        raise AgenteRecusado("A pasta das cópias dos agentes precisa ter o caminho completo.")
    return Path(base).resolve()


def _se_misturam(uma: Path, outra: Path) -> bool:
    return uma.is_relative_to(outra) or outra.is_relative_to(uma)


def _conferir_lugar(pasta: Path) -> None:
    if pasta.parent == pasta:
        raise AgenteRecusado("Não uso um disco inteiro como projeto: escolha a pasta de um projeto.")
    if _se_misturam(pasta, RAIZ_DA_KORA):
        raise AgenteRecusado("Essa é a pasta da própria KORA, que está em uso: agentes não mexem nela.")
    if config.OBSIDIAN_VAULT_PATH and _se_misturam(pasta, Path(config.OBSIDIAN_VAULT_PATH).resolve()):
        raise AgenteRecusado("Essa pasta tem o seu cofre do Obsidian: agentes não entram nele.")
    usuario = _pasta_do_usuario()
    if usuario.is_relative_to(pasta):
        raise AgenteRecusado("Não uso a sua pasta de usuário inteira: escolha a pasta de um projeto.")
    if pasta.is_relative_to(usuario):
        primeira = pasta.relative_to(usuario).parts[0].lower()
        if primeira == "appdata" or primeira.startswith("."):
            raise AgenteRecusado("Essa pasta guarda dados de programas, e não um projeto.")
    for variavel in ("SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA"):
        if os.environ.get(variavel) and _se_misturam(pasta, Path(os.environ[variavel]).resolve()):
            raise AgenteRecusado("Essa pasta é do Windows ou dos programas instalados.")
    if _se_misturam(pasta, pasta_das_copias()):
        raise AgenteRecusado("Essa pasta é a das cópias dos agentes.")


def _eh_credencial(nome: str) -> bool:
    nome = nome.lower()
    return any(fnmatch(nome, p) for p in CREDENCIAIS) and not any(fnmatch(nome, p) for p in SO_MODELO)


def _conferir_conteudo(pasta: Path, pular: set[str]) -> None:
    """Recusa credenciais, o cofre com outro nome e atalhos que levam para fora."""
    pendentes, itens = [pasta], 0
    while pendentes:
        try:
            entradas = list(os.scandir(pendentes.pop()))
        except OSError as erro:
            raise AgenteRecusado("Não consegui conferir a pasta do projeto inteira.") from erro
        for entrada in entradas:
            itens += 1
            if itens > MAX_ITENS:
                raise AgenteRecusado("Essa pasta é grande demais para eu conferir com segurança.")
            nome = entrada.name.lower()
            if entrada.is_symlink() or entrada.is_junction():
                if not Path(entrada.path).resolve().is_relative_to(pasta):
                    raise AgenteRecusado("Essa pasta tem um atalho que leva para fora dela.")
                continue
            if nome == ".obsidian":
                raise AgenteRecusado("Essa pasta tem um cofre do Obsidian: agentes não entram nele.")
            if entrada.is_dir():
                if nome in PASTAS_DE_CREDENCIAL:
                    raise AgenteRecusado("Essa pasta guarda senhas ou chaves, então nenhum agente entra nela.")
                if nome not in pular:
                    pendentes.append(Path(entrada.path))
            elif _eh_credencial(nome):
                raise AgenteRecusado(
                    "Essa pasta tem um arquivo de senhas ou chaves (como o .env), então nenhum agente entra nela."
                )


def escolher(apelido: str) -> tuple[str, Path]:
    lista = pastas()
    nomes = ", ".join(nome for nome, _ in lista.values())
    if not lista:
        raise AgenteRecusado("Nenhum projeto foi liberado para os agentes ainda (KORA_AGENTES_PASTAS).")
    chave = piloto._simples(apelido)
    if not chave and len(lista) == 1:
        chave = next(iter(lista))
    if chave not in lista:
        raise AgenteRecusado(f"Preciso saber em qual projeto. Os que posso usar: {nomes}.")
    nome, caminho = lista[chave]
    # Letra de unidade: nada de pasta de rede nem de caminho relativo.
    if not re.match(r"[A-Za-z]:[\\/]", caminho):
        raise AgenteRecusado(f"O caminho do projeto {nome} precisa ser completo, começando pela letra do disco.")
    try:
        pasta = Path(caminho).resolve(strict=True)
    except OSError as erro:
        raise AgenteRecusado(f"A pasta do projeto {nome} não foi encontrada neste computador.") from erro
    if not pasta.is_dir() or not re.match(r"[A-Za-z]:\\", str(pasta)):
        raise AgenteRecusado(f"A pasta do projeto {nome} não foi encontrada neste computador.")
    _conferir_lugar(pasta)
    return nome, pasta


def usa_git(pasta: Path) -> bool:
    # So a propria pasta: a copia de uma subpasta traria o repositorio inteiro junto.
    return (pasta / ".git").exists()


def conferir(apelido: str, editar: bool) -> tuple[str, Path]:
    nome, pasta = escolher(apelido)
    if editar and not usa_git(pasta):
        raise AgenteRecusado(f"O projeto {nome} não usa git: nele, um agente só pode ler.")
    _conferir_conteudo(pasta, PESADAS)
    return nome, pasta


# --- git ---


def _git(args: list[str], pasta: Path, proibidas: list[Path], **extras) -> Saida:
    base = os.environ.get("PROGRAMFILES")
    programa = achar("git.exe", Path(base, "Git", "cmd") if base else None, proibidas)
    if programa is None:
        raise AgenteRecusado("O git não está instalado neste computador.")
    ambiente = montar_ambiente(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_ALLOW_PROTOCOL="file",
    )
    seguro = ["-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "core.quotePath=false"]
    return rodar([str(programa), *seguro, *args], pasta, ambiente, prazo=PRAZO_DO_GIT, **extras)


class Copia:
    """A pasta em que o agente trabalha. `base/arquivos` e dele; `base/git` e so da KORA."""

    def __init__(self, base: Path, tem_git: bool):
        self.base = base
        self.pasta = base / "arquivos"
        self.dados_do_git = base / "git"
        self.tem_git = tem_git
        self._ligacao = b""

    def _git(self, *args: str, **extras) -> Saida:
        fixos = [f"--git-dir={self.dados_do_git}", f"--work-tree={self.pasta}"]
        return _git([*fixos, *args], self.pasta, [self.base], **extras)

    def criar(self, original: Path, identificador: str, parar: Callable[[], bool]) -> None:
        self.base.mkdir(parents=True)
        if self.tem_git:
            self._clonar(original, identificador, parar)
        else:
            self._copiar(original)
        # O que esta guardado no git pode ter uma credencial que a pasta de hoje nao mostra.
        _conferir_conteudo(self.pasta, {".git"})

    def _clonar(self, original: Path, identificador: str, parar: Callable[[], bool]) -> None:
        # Sem atalhos do sistema de arquivos e sem reaproveitar os arquivos do original.
        args = [
            "clone", "--quiet", "--no-local", "--depth=1", "--single-branch", "--no-tags", "--no-recurse-submodules",
            "--template=", "-c", "core.symlinks=false", "-c", "core.autocrlf=false", "-c", "core.longpaths=true",
            f"--separate-git-dir={self.dados_do_git}", str(original), str(self.pasta),
        ]  # fmt: skip
        if _git(args, self.base, [original, self.base], parar=parar).codigo != 0:
            raise AgenteRecusado("Não consegui fazer a cópia do projeto para o agente.")
        if self._git("rev-parse", "--verify", "HEAD").codigo != 0:
            raise AgenteRecusado("Esse projeto ainda não tem nenhuma versão salva no git, então não dá para copiar.")
        # Sem o endereco do original, nem um push feito nesta copia chegaria a ele.
        for passo in (("checkout", "--quiet", "-b", f"agente/{identificador}"), ("remote", "remove", "origin")):
            if self._git(*passo).codigo != 0:
                raise AgenteRecusado("Não consegui preparar a cópia do projeto para o agente.")
        self._ligacao = (self.pasta / ".git").read_bytes()

    def _copiar(self, original: Path) -> None:
        total = 0

        def ignorar(pasta: str, nomes: list[str]) -> set[str]:
            nonlocal total
            fora = set()
            for nome in nomes:
                caminho = Path(pasta, nome)
                if nome.lower() in PESADAS or caminho.is_symlink() or caminho.is_junction():
                    fora.add(nome)
                elif caminho.is_file():
                    total += caminho.stat().st_size
            if total > MAX_COPIA_SEM_GIT:
                raise AgenteRecusado("Esse projeto é grande demais para copiar.")
            return fora

        try:
            shutil.copytree(original, self.pasta, ignore=ignorar)
        except (OSError, shutil.Error) as erro:
            raise AgenteRecusado("Não consegui fazer a cópia do projeto para o agente.") from erro

    def conferir_antes_de(self, agente: str) -> None:
        if not self.pasta.is_dir():
            raise AgenteRecusado("A cópia dessa tarefa não existe mais. Peça a tarefa de novo.")
        automaticos = self.pasta / ".agents"
        if agente == "antigravity" and any((automaticos / nome).exists() for nome in AUTOMATICOS_DO_ANTIGRAVITY):
            raise AgenteRecusado("Esse projeto traz programas automáticos do Antigravity (.agents), então não abro nele.")

    def mudancas(self) -> tuple[list[dict], int, str]:
        """(arquivos mudados, quantos ficaram de fora da lista, diff cortado). Tudo em relacao ao projeto original."""
        if not self.tem_git:
            return [], 0, ""
        ligacao = self.pasta / ".git"
        if ligacao.is_dir() or ligacao.is_symlink() or not ligacao.is_file() or ligacao.read_bytes() != self._ligacao:
            raise AgenteRecusado("O agente mexeu nos dados do git da cópia, então não confio na lista de mudanças.")
        if any(ligacao != outra for outra in self.pasta.rglob(".git")):
            raise AgenteRecusado("O agente criou outro repositório dentro da cópia, então não confio na lista de mudanças.")
        estado = self._git(
            "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", "--ignored=matching",
            "--ignore-submodules=all",
        )  # fmt: skip
        if estado.codigo != 0:
            raise AgenteRecusado("Não consegui ler o que mudou na cópia.")
        tipos = {"?": "novo", "A": "novo", "D": "apagado", "!": "novo, fora do git"}
        arquivos = [
            {"nome": limpar(linha[3:], 300), "tipo": next((tipos[m] for m in linha[:2] if m in tipos), "mudado")}
            for linha in estado.texto.split("\0")
            if len(linha) > 3
        ]
        if not arquivos:
            return [], 0, ""
        # So anota os nomes novos no git da copia, para eles aparecerem no diff.
        self._git("add", "--intent-to-add", "--all")
        diff = self._git(
            "diff", "HEAD", "--no-color", "--ignore-cr-at-eol", "--no-ext-diff", "--no-textconv", "--no-renames",
            "--ignore-submodules=all", maximo=MAX_DIFF * 4,
        )  # fmt: skip
        return arquivos[:MAX_ARQUIVOS], max(0, len(arquivos) - MAX_ARQUIVOS), limpar(diff.texto, MAX_DIFF)
