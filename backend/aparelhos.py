"""Os aparelhos que entram na KORA com Face ID, digital ou PIN (ver entrada.py).

De cada um ficam o id, a chave PUBLICA, um apelido e o contador de usos. Vao para
um branch proprio do repositorio do Vault, com um unico commit sempre
sobrescrito, como em brain/silencio.py: nao aparecem nas notas nem para as
ferramentas do Gemini, que so veem os arquivos da copia de trabalho.

A lista e assinada com uma chave que sai da senha da KORA. Quem conseguir
escrever nesse branch sem saber a senha nao consegue por um aparelho seu. O que
ainda consegue: apagar a lista (a senha continua entrando) ou por de volta uma
lista antiga, com um aparelho ja removido, que passaria a valer quando o
servidor reiniciar. Trocar a senha anula todas as listas antigas.
"""

import hashlib
import hmac
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import git

from backend.brain import indice_remoto, obsidian_tool
from backend.brain.silencio import SEM_ESPERA

logger = logging.getLogger("kora.aparelhos")

BRANCH = "kora-aparelhos"
REF_LOCAL = "refs/kora/aparelhos"
ARQUIVO = "aparelhos.json"
MAX_APARELHOS = 20
# Com o git fora do ar, nem todo pedido precisa tentar de novo nem esperar os outros.
DESCANSO_S = 10
MAX_ESPERA_S = 10
THREAD_DO_CONTADOR = "contador-do-aparelho"
ERROS = (git.exc.GitError, obsidian_tool.VaultError, ValueError, KeyError, TypeError, OSError)


class Indisponivel(Exception):
    """Nao deu para ler ou gravar a lista."""


@dataclass(frozen=True)
class Aparelho:
    credencial: str  # base64url, como o navegador manda
    chave: str  # publica, em base64url
    apelido: str
    contador: int

    @property
    def id(self) -> str:
        """Como a tela e as sessoes o chamam, sem mostrar a credencial."""
        return hashlib.sha256(self.credencial.encode()).hexdigest()[:32]


@dataclass(frozen=True)
class Lista:
    versao: int = 0
    itens: dict[str, Aparelho] = field(default_factory=dict)  # por credencial

    def por_id(self, id_aparelho: str) -> Aparelho | None:
        return next((aparelho for aparelho in self.itens.values() if aparelho.id == id_aparelho), None)


_trava = threading.Lock()
# So para a troca da lista na memoria: nunca fica presa esperando a rede.
_trava_memoria = threading.Lock()
# So e trocada inteira: quem le nao precisa da trava, que fica presa durante o envio.
_lista: Lista | None = None
_tentar_depois = 0.0


def _repo() -> git.Repo:
    repo = git.Repo(obsidian_tool._get_vault_root())
    if repo.active_branch.name == BRANCH:
        # O envio sobrescreve o branch: nunca pode ser o das notas.
        raise ValueError(f"{BRANCH} e o branch das notas")
    repo.git.update_environment(**SEM_ESPERA)
    return repo


def _assinar(corpo: bytes, chave: bytes) -> str:
    return hmac.new(chave, corpo, hashlib.sha256).hexdigest()


def _ler(dados: bytes, chave: bytes) -> Lista:
    assinatura, _, corpo = dados.partition(b"\n")
    if not hmac.compare_digest(assinatura, _assinar(corpo, chave).encode()):
        logger.warning("A lista de aparelhos nao foi assinada com a senha atual e foi ignorada")
        return Lista()
    guardada = json.loads(corpo)
    aparelhos = [Aparelho(**item) for item in guardada["aparelhos"]]
    return Lista(int(guardada["versao"]), {aparelho.credencial: aparelho for aparelho in aparelhos})


def _escrever(lista: Lista, chave: bytes) -> bytes:
    corpo = json.dumps({"versao": lista.versao, "aparelhos": [vars(a) for a in lista.itens.values()]}).encode()
    return _assinar(corpo, chave).encode() + b"\n" + corpo


def _baixar(repo: git.Repo, chave: bytes) -> tuple[Lista, str]:
    """A lista guardada e o commit dela; "" se ainda nao ha nenhuma."""
    if not repo.git.ls_remote("origin", f"refs/heads/{BRANCH}"):
        return Lista(), ""
    # Sem gravar o FETCH_HEAD, que um pull em outra thread pode estar usando.
    repo.git.fetch("--no-write-fetch-head", "origin", f"+refs/heads/{BRANCH}:{REF_LOCAL}")
    commit = repo.commit(REF_LOCAL)
    try:
        return _ler(commit.tree[ARQUIVO].data_stream.read(), chave), commit.hexsha
    except (KeyError, ValueError, TypeError, AttributeError):
        # Estragada, nao fora do ar: a proxima gravacao conserta.
        logger.warning("A lista de aparelhos guardada esta ilegivel e foi ignorada")
        return Lista(), commit.hexsha


def _enviar(repo: git.Repo, lista: Lista, chave: bytes, anterior: str) -> None:
    blob = repo.git.hash_object("-w", "--stdin", istream=indice_remoto._entrada(_escrever(lista, chave).decode()))
    arvore = repo.git.mktree(istream=indice_remoto._entrada(f"100644 blob {blob}\t{ARQUIVO}\n"))
    commit = repo.git.commit_tree(arvore, "-m", "aparelhos da KORA (gerado automaticamente)")
    # So sobrescreve o que acabou de ler: durante uma publicacao ha dois servidores por um instante.
    repo.git.push(f"--force-with-lease=refs/heads/{BRANCH}:{anterior}", "origin", f"{commit}:refs/heads/{BRANCH}")


def _falhou(o_que: str, erro: Exception) -> Indisponivel:
    # Sem a mensagem do erro: ela pode conter a URL com o token.
    logger.warning("Nao consegui %s a lista de aparelhos (%s)", o_que, type(erro).__name__)
    return Indisponivel()


def listar(chave: bytes) -> Lista:
    """Le o repositorio remoto uma vez por processo; dali em diante, so a memoria, sem esperar ninguem."""
    global _lista, _tentar_depois
    if _lista is not None:
        return _lista
    if not _trava.acquire(timeout=MAX_ESPERA_S):
        raise Indisponivel
    try:
        if _lista is None:
            if time.monotonic() < _tentar_depois:
                raise Indisponivel
            try:
                _lista, _ = _baixar(_repo(), chave)
            except ERROS as erro:
                _tentar_depois = time.monotonic() + DESCANSO_S
                raise _falhou("ler", erro) from None
        return _lista
    finally:
        _trava.release()


def _com_contadores(itens: dict[str, Aparelho]) -> dict[str, Aparelho]:
    """Os mesmos aparelhos, com o maior contador que este processo ja viu de cada um."""
    vistos = _lista.itens if _lista else {}
    return {
        credencial: replace(aparelho, contador=max(aparelho.contador, vistos.get(credencial, aparelho).contador))
        for credencial, aparelho in itens.items()
    }


def _alterar(chave: bytes, mudar: Callable[[dict[str, Aparelho]], None]) -> None:
    """So muda a memoria depois que o repositorio remoto aceitou."""
    global _lista
    if not _trava.acquire(timeout=MAX_ESPERA_S):
        raise Indisponivel
    try:
        repo = _repo()
        guardada, commit = _baixar(repo, chave)
        if _lista is not None and _lista.versao > guardada.versao:
            # Voltaram o branch para tras: o que este processo sabe e mais novo.
            guardada = _lista
        itens = _com_contadores(guardada.itens)
        mudar(itens)
        nova = Lista(guardada.versao + 1, itens)
        _enviar(repo, nova, chave, commit)
        with _trava_memoria:
            _lista = replace(nova, itens=_com_contadores(itens))
    except ERROS as erro:
        raise _falhou("gravar", erro) from None
    finally:
        _trava.release()


def adicionar(aparelho: Aparelho, chave: bytes) -> None:
    def mudar(itens: dict[str, Aparelho]) -> None:
        if len(itens) >= MAX_APARELHOS:
            raise ValueError("aparelhos demais")
        itens[aparelho.credencial] = aparelho

    _alterar(chave, mudar)


def remover(id_aparelho: str, chave: bytes) -> None:
    def mudar(itens: dict[str, Aparelho]) -> None:
        for credencial in [c for c, aparelho in itens.items() if aparelho.id == id_aparelho]:
            del itens[credencial]

    _alterar(chave, mudar)


def contar_uso(credencial: str, contador: int, chave: bytes) -> None:
    """Vale ja na memoria; o envio vai em outra thread, para nao atrasar a entrada."""
    global _lista
    with _trava_memoria:
        if _lista is None or credencial not in _lista.itens:
            return
        usado = replace(_lista.itens[credencial], contador=contador)
        _lista = replace(_lista, itens={**_lista.itens, credencial: usado})

    def enviar() -> None:
        try:
            _alterar(chave, lambda itens: None)
        except Indisponivel:
            # Sem o contador novo, so se perde uma pista de chave copiada.
            pass

    threading.Thread(target=enviar, name=THREAD_DO_CONTADOR, daemon=True).start()
