"""Desfaz a ultima coisa que a KORA mudou: nota, memoria ou evento da agenda.

Notas e memoria: o registro e o proprio git do Vault, entao sobrevive a tudo.
Desfazer e um commit novo que devolve aquele arquivo ao que era; o historico
nunca e reescrito. O commit guarda no fim qual mudanca desfez (MARCA), e por
isso um segundo "desfaz" vai para a mudanca anterior em vez de refazer a mesma.

Agenda: o registro fica so na memoria do processo (google_agenda.mudancas) e se
perde quando o Render hiberna. Depois disso a "ultima mudanca" que sobra aqui
pode nao ser a ultima de verdade: por isso o que e de antes deste processo so
e desfeito com o "sim" do usuario (ver `antes_do_reinicio`).
"""

import difflib
import logging
import re
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import git
from googleapiclient.errors import HttpError

from backend.brain import busca_semantica, confirmacao, google_agenda, lembretes, memoria, obsidian_tool

logger = logging.getLogger("kora.desfazer")

INICIO_DO_PROCESSO = int(time.time())
MARCA = "Kora-Desfaz"
MAX_COMMITS = 100
MAX_NA_LISTA = 10
MAX_CARACTERES_TRECHO = 100
TENTATIVAS_DE_ENVIO = 3

# Convidados, link da chamada e anexos ficam de fora da copia: recria-los
# chamaria outras pessoas de novo, e o Google nao permite reaproveitar um Meet.
CAMPOS_DO_EVENTO = ("summary", "description", "location", "start", "end", "recurrence")
CAMPOS_COPIADOS = (
    *CAMPOS_DO_EVENTO, "reminders", "colorId", "transparency", "visibility", "extendedProperties", "source",
)  # fmt: skip

_trava = threading.Lock()


class NaoDaParaDesfazer(Exception):
    """Nada foi mudado; a mensagem explica o motivo ao usuario."""


@dataclass
class Mudanca:
    referencia: str
    quando: int
    rotulo: str
    # Nota: (modo, blob) do git. Evento: o item da API. None: nao existia ou deixou de existir.
    antes: tuple[str, str] | dict | None
    depois: tuple[str, str] | dict | None
    caminho: str | None = None
    # Referencia da mudanca que esta aqui desfez.
    desfaz: str | None = None
    # 0: mudanca normal; 1: desfez; 2: refez; e assim por diante.
    nivel: int = 0
    desfeita: bool = False
    impedimento: str | None = None
    # Gravada sozinha, sem o usuario pedir (o aviso de um lembrete): nunca e "a ultima mudanca".
    automatica: bool = False

    def acao(self) -> str:
        return f"{'refazer' if self.nivel % 2 else 'desfazer'} {self.rotulo}"

    def quando_por_extenso(self) -> str:
        return f"{datetime.fromtimestamp(self.quando, memoria.FUSO_BRASILIA):%d/%m/%Y às %H:%M}"


# --- Notas e memoria ---------------------------------------------------------


def _abrir_repo() -> git.Repo | None:
    """O repositorio do Vault, ou None se ele nao estiver configurado ou nao usar git."""
    try:
        repo = git.Repo(obsidian_tool._get_vault_root())
    except (obsidian_tool.VaultError, git.exc.InvalidGitRepositoryError, git.exc.NoSuchPathError):
        return None
    # Um nome de nota com [ ] ou * nao pode valer como padrao de busca.
    repo.git.update_environment(GIT_LITERAL_PATHSPECS="1")
    return repo


def _rebase_parado(repo: git.Repo) -> bool:
    return any((Path(repo.git_dir) / pasta).exists() for pasta in ("rebase-merge", "rebase-apply"))


def _sincronizar(repo: git.Repo) -> None:
    ja_estava_parado = _rebase_parado(repo)
    try:
        obsidian_tool._git_pull_rebase(Path(repo.working_dir))
    except (git.exc.GitError, AttributeError, ValueError) as erro:
        # So o tipo, aqui e nas mensagens: a do git pode trazer a URL com o token.
        logger.warning("Falha ao sincronizar antes de desfazer (%s)", type(erro).__name__)
        if _rebase_parado(repo):
            if not ja_estava_parado:
                repo.git.rebase("--abort")
            motivo = "as notas daqui e as do GitHub estão em conflito"
        elif repo.is_dirty():
            motivo = "há notas alteradas neste computador que ainda não foram salvas no git"
        else:
            motivo = "não consegui sincronizar as notas com o GitHub"
        raise NaoDaParaDesfazer(f"Nada foi desfeito: {motivo}.") from None


_COMMIT = re.compile(r"\x01([0-9a-f]{40,64})\x02(\d+)\x02([^\x02]*)\x02([^\x02]*)\x02")
_ARQUIVO = re.compile(r":(\d{6}) (\d{6}) ([0-9a-f]+) ([0-9a-f]+) [A-Z]\d*\0([^\0]+)")


def _mudancas_nas_notas(repo: git.Repo | None) -> list[Mudanca]:
    """Commits da KORA nas notas, do mais novo ao mais antigo."""
    if repo is None:
        return []
    try:
        saida = repo.git.log(
            "HEAD", "-z", "--raw", "--no-abbrev", "--no-renames", "--no-merges", f"--max-count={MAX_COMMITS}",
            "--fixed-strings", f"--author=<{obsidian_tool.AUTOR_KORA.email}>",
            f"--format=%x01%H%x02%at%x02%s%x02%(trailers:key={MARCA},valueonly)%x02",
        )  # fmt: skip
    except git.exc.GitCommandError:
        # Repositorio ainda sem nenhum commit.
        return []

    mudancas = []
    # Depois do split, cada commit ocupa 4 grupos mais o trecho com os arquivos.
    partes = _COMMIT.split(saida)[1:]
    for sha, quando, assunto, marca, resto in zip(*(partes[i::5] for i in range(5)), strict=True):
        arquivos = _ARQUIVO.findall(resto)
        if not arquivos or any(obsidian_tool._pasta_bloqueada(caminho) for *_, caminho in arquivos):
            continue
        modo_antes, modo_depois, blob_antes, blob_depois, caminho = arquivos[0]
        antes = (modo_antes, blob_antes) if int(modo_antes) else None
        depois = (modo_depois, blob_depois) if int(modo_depois) else None
        verbo = "criação" if antes is None else "exclusão" if depois is None else "edição"
        rotulo = f"a {verbo} da nota {caminho.removesuffix('.md')}"
        if assunto.startswith(memoria.PREFIXO_COMMIT):
            rotulo = "a anotação na memória"
        mudancas.append(
            Mudanca(
                referencia=f"nota-{sha[:12]}",
                quando=int(quando),
                rotulo=rotulo,
                antes=antes,
                depois=depois,
                caminho=caminho,
                desfaz=f"nota-{marca.strip()[:12]}" if marca.strip() else None,
                automatica=assunto == lembretes.MENSAGEM_AVISO,
                impedimento="essa gravação mexeu em mais de um arquivo" if len(arquivos) > 1 else None,
            )
        )
    return mudancas


def _conferir_nota(repo: git.Repo, mudanca: Mudanca) -> None:
    caminho = mudanca.caminho
    linha = repo.git.ls_tree("HEAD", "--", caminho)
    modo, _, blob = linha.partition("\t")[0].split() if linha else (None, None, None)
    atual = (modo, blob) if linha else None
    if atual == mudanca.depois and not repo.git.status("--porcelain", "--", caminho):
        return
    nome = caminho.removesuffix(".md")
    da_nota = [m for m in _ligar(_mudancas_nas_notas(repo)) if m.caminho == caminho]
    mais_novas = da_nota[: [m.referencia for m in da_nota].index(mudanca.referencia)]
    if any(m.automatica for m in mais_novas):
        raise NaoDaParaDesfazer("Não desfiz: esse lembrete já foi avisado depois da mudança. Dá para cancelar o lembrete.")
    if any(not m.desfeita and not m.desfaz for m in mais_novas):
        raise NaoDaParaDesfazer(
            f"Não desfiz: eu mesma fiz outra mudança mais recente na nota {nome}. É preciso desfazer aquela primeiro."
        )
    raise NaoDaParaDesfazer(
        f"Não desfiz: a nota {nome} foi alterada fora da KORA depois da minha mudança, e desfazer apagaria essa edição."
    )


def _criar_commit(repo: git.Repo, mudanca: Mudanca) -> str:
    """Cria o commit sem mexer no branch nem no index: se o envio falhar, nada mudou aqui."""
    autor = obsidian_tool.AUTOR_KORA
    with tempfile.TemporaryDirectory() as pasta:
        with repo.git.custom_environment(GIT_INDEX_FILE=str(Path(pasta) / "index")):
            repo.git.read_tree("HEAD")
            if mudanca.antes:
                modo, blob = mudanca.antes
                repo.git.update_index("--add", "--cacheinfo", f"{modo},{blob},{mudanca.caminho}")
            else:
                repo.git.update_index("--force-remove", "--", mudanca.caminho)
            arvore = repo.git.write_tree()
    alvo = repo.git.rev_parse(mudanca.referencia.removeprefix("nota-"))
    with repo.git.custom_environment(
        GIT_AUTHOR_NAME=autor.name,
        GIT_AUTHOR_EMAIL=autor.email,
        GIT_COMMITTER_NAME=autor.name,
        GIT_COMMITTER_EMAIL=autor.email,
    ):
        return repo.git.commit_tree(
            arvore, "-p", "HEAD", "-m", f"revert: kora vai {mudanca.acao()}", "-m", f"{MARCA}: {alvo}"
        )


@contextmanager
def _vez_de_escrever() -> Iterator[None]:
    try:
        with obsidian_tool.escrevendo():
            yield
    except obsidian_tool.VaultError:
        raise NaoDaParaDesfazer("Nada foi desfeito: ainda estou salvando outra nota. Tente de novo em instantes.") from None


def _desfazer_nota(referencia: str) -> dict:
    repo = _abrir_repo()
    if repo is None:
        raise NaoDaParaDesfazer("Nada foi desfeito: as notas não estão em um repositório git.")
    for _ in range(TENTATIVAS_DE_ENVIO):
        _sincronizar(repo)
        mudanca = _achar(referencia, repo)
        _conferir_nota(repo, mudanca)
        commit = _criar_commit(repo, mudanca)
        branch = repo.active_branch
        destino = branch.tracking_branch().remote_head if branch.tracking_branch() else branch.name
        try:
            repo.git.push("origin", f"{commit}:refs/heads/{destino}")
        except git.exc.GitCommandError as erro:
            # Alguem enviou outra mudanca entre o pull e o push: sincroniza e confere tudo de novo.
            logger.warning("Envio recusado ao desfazer (%s)", type(erro).__name__)
            continue
        try:
            repo.git.merge("--ff-only", commit)
        except git.exc.GitCommandError as erro:
            logger.warning("Desfeito no GitHub; a copia local fica para o proximo pull (%s)", type(erro).__name__)
        busca_semantica.atualizar_em_segundo_plano()
        return _resultado(mudanca)
    raise NaoDaParaDesfazer("Nada foi desfeito: não consegui enviar a mudança para o GitHub.")


def _trecho(repo: git.Repo, mudanca: Mudanca) -> str:
    """Uma linha do que a mudanca acrescentou, para diferenciar duas edicoes da mesma nota."""
    textos = [repo.git.cat_file("blob", lado[1]) if lado else "" for lado in (mudanca.antes, mudanca.depois)]
    linhas = [linha[2:].strip() for linha in difflib.ndiff(*(t.splitlines() for t in textos)) if linha[:2] == "+ "]
    # A primeira anotacao cria a nota de memoria inteira; o que foi anotado e o item da lista.
    if mudanca.rotulo == "a anotação na memória":
        linhas = [linha for linha in linhas if re.match(r"- \d{4}-", linha)]
    linha = next(filter(None, linhas), "")
    return f"{linha[:MAX_CARACTERES_TRECHO]}…" if len(linha) > MAX_CARACTERES_TRECHO else linha


# --- Agenda ------------------------------------------------------------------


@contextmanager
def _erros_do_google() -> Iterator[None]:
    try:
        yield
    except HttpError as erro:
        raise NaoDaParaDesfazer(
            f"O Google Agenda recusou o pedido (HTTP {erro.resp.status}). Confira a agenda antes de tentar de novo."
        ) from None


def _mudancas_na_agenda() -> list[Mudanca]:
    mudancas = []
    for registro in reversed(list(google_agenda.mudancas)):
        antes, depois = registro["antes"], registro["depois"]
        verbo = "criação do" if antes is None else "remoção do" if depois is None else "mudança no"
        titulo = confirmacao.nome_curto((depois or antes).get("summary") or "(sem título)")
        mudancas.append(
            Mudanca(
                referencia=registro["referencia"],
                quando=int(registro["quando"]),
                rotulo=f"a {verbo} evento {titulo}",
                antes=antes,
                depois=depois,
                desfaz=registro["desfaz"],
            )
        )
    return mudancas


def _momento(ponta: dict | None) -> datetime | str | None:
    # O mesmo horario pode voltar da API escrito em outro fuso.
    texto = (ponta or {}).get("dateTime")
    return datetime.fromisoformat(texto) if texto else (ponta or {}).get("date")


def _conteudo(item: dict) -> dict:
    conteudo = {campo: item.get(campo) or None for campo in CAMPOS_DO_EVENTO}
    conteudo |= {ponta: _momento(item.get(ponta)) for ponta in ("start", "end")}
    conteudo["convidados"] = sorted(
        convidado.get("email", "") for convidado in item.get("attendees", []) if not convidado.get("self")
    )
    return conteudo


def _conferir_evento(mudanca: Mudanca) -> dict | None:
    """O evento como esta agora (None se foi apagado), se ainda estiver como a KORA deixou."""
    atual = google_agenda.ler_evento((mudanca.depois or mudanca.antes)["id"])
    if atual and atual.get("status") == "cancelled":
        atual = None
    if mudanca.depois is None:
        if atual:
            raise NaoDaParaDesfazer("Não desfiz: esse evento já está de volta na agenda.")
        return None
    if atual is None:
        raise NaoDaParaDesfazer("Não desfiz: esse evento já não está mais na agenda.")
    if _conteudo(atual) != _conteudo(mudanca.depois):
        raise NaoDaParaDesfazer("Não desfiz: esse evento foi alterado depois da minha mudança.")
    return atual


def _restaurar(item: dict) -> tuple[dict, str]:
    """Traz de volta um evento apagado. Devolve o evento e o que se perdeu, se algo se perdeu."""
    copia = {campo: item[campo] for campo in CAMPOS_COPIADOS if campo in item}
    # Do convite de outra pessoa, so a presenca na minha agenda e minha para mudar.
    corpo = {} if google_agenda._de_terceiros(item) else copia
    eventos = google_agenda._servico().events()
    # O evento apagado fica na lixeira do Google por um tempo: reativa-lo mantem o id, a serie, os convidados e o Meet.
    try:
        reativado = eventos.patch(
            calendarId="primary", eventId=item["id"], body={**corpo, "status": "confirmed"}, sendUpdates="none"
        ).execute()
        if reativado.get("status") == "confirmed":
            return reativado, ""
    except HttpError as erro:
        # Com erro do servidor nao da para saber se reativou, e a copia poderia duplicar o evento.
        if erro.resp.status >= 500 or erro.resp.status in (401, 429):
            raise
        logger.info("Evento nao pode ser reativado (HTTP %s); criando uma copia", erro.resp.status)

    perdas = {
        "sem os convidados": _conteudo(item)["convidados"],
        "sem o link da chamada": item.get("conferenceData") or item.get("hangoutLink"),
        "sem os anexos": item.get("attachments"),
        "separado da série": item.get("recurringEventId"),
        "sem ligação com o convite original": (item.get("organizer") or {}).get("self") is not True,
    }
    novo = eventos.insert(calendarId="primary", body=copia, sendUpdates="none").execute()
    google_agenda.trocar_id(item["id"], novo["id"])
    return novo, ", ".join(perda for perda, houve in perdas.items() if houve)


def _voltar_campos(antes: dict, atual: dict) -> dict:
    corpo = {}
    era, esta = _conteudo(antes), _conteudo(atual)
    for campo in CAMPOS_DO_EVENTO:
        if era[campo] != esta[campo]:
            corpo[campo] = antes.get(campo)
    for ponta in {"start", "end"} & corpo.keys():
        # O patch junta os campos: sem os nulos, um evento de dia inteiro ficaria com data e com hora.
        corpo[ponta] = {"date": None, "dateTime": None, "timeZone": None, **antes[ponta]}
    return (
        google_agenda._servico()
        .events()
        .patch(calendarId="primary", eventId=atual["id"], body=corpo, sendUpdates="none")
        .execute()
    )


def _desfazer_evento(referencia: str) -> dict:
    mudanca = _achar(referencia, None)
    atual, perdas, novo = _conferir_evento(mudanca), "", None
    if mudanca.depois is None:
        novo, perdas = _restaurar(mudanca.antes)
    elif mudanca.antes is None:
        google_agenda._servico().events().delete(calendarId="primary", eventId=atual["id"]).execute()
    else:
        novo = _voltar_campos(mudanca.antes, atual)
    google_agenda.anotar_mudanca(atual, novo, desfaz=referencia)
    return _resultado(mudanca, perdas)


# --- Uso pelas ferramentas ---------------------------------------------------


def _resultado(mudanca: Mudanca, perdas: str = "") -> dict:
    verbo = "Refez" if mudanca.nivel % 2 else "Desfez"
    return {
        "feito": f"{verbo} {mudanca.rotulo}{f' ({perdas})' if perdas else ''}",
        "nota": mudanca.caminho if mudanca.antes else None,
    }


def _ligar(mudancas: list[Mudanca]) -> list[Mudanca]:
    """Marca o que ja foi desfeito. Recebe da mais nova para a mais antiga."""
    desfeitas = set()
    for mudanca in mudancas:
        mudanca.desfeita = mudanca.referencia in desfeitas
        if mudanca.desfaz and not mudanca.desfeita:
            desfeitas.add(mudanca.desfaz)
    por_referencia = {}
    for mudanca in reversed(mudancas):
        por_referencia[mudanca.referencia] = mudanca
        if mudanca.desfaz:
            original = por_referencia.get(mudanca.desfaz)
            mudanca.nivel = original.nivel + 1 if original else 1
            mudanca.rotulo = original.rotulo if original else mudanca.rotulo
    return mudancas


def _todas(repo: git.Repo | None) -> list[Mudanca]:
    juntas = _ligar(_mudancas_na_agenda()) + _ligar(_mudancas_nas_notas(repo))
    return sorted(juntas, key=lambda mudanca: mudanca.quando, reverse=True)


def _aviso_da_agenda() -> str:
    desde = datetime.fromtimestamp(INICIO_DO_PROCESSO, memoria.FUSO_BRASILIA)
    return (
        f"Da agenda, só me lembro do que mudei desde {desde:%d/%m às %H:%M}, quando o servidor ligou. "
        "Nas notas, vejo também o que é mais antigo."
    )


def _repo_atualizado() -> git.Repo | None:
    repo = _abrir_repo()
    if repo is not None:
        try:
            with _vez_de_escrever():
                _sincronizar(repo)
        except NaoDaParaDesfazer:
            # Ainda da para listar e para desfazer um evento; a nota tenta de novo e explica o motivo.
            pass
    return repo


def listar() -> tuple[list[dict], list[Mudanca]]:
    """As ultimas mudancas da KORA prontas para o modelo, e as mesmas como Mudanca."""
    repo = _repo_atualizado()
    mudancas = [mudanca for mudanca in _todas(repo) if not mudanca.automatica][:MAX_NA_LISTA]
    itens = []
    for mudanca in mudancas:
        texto = mudanca.rotulo
        if mudanca.nivel:
            texto = f"{'desfez' if mudanca.nivel % 2 else 'refez'} {texto}"
        elif mudanca.caminho and not mudanca.impedimento:
            trecho = _trecho(repo, mudanca)
            texto += f": {trecho}" if trecho else ""
        itens.append(
            {
                "referencia": mudanca.referencia,
                "quando": mudanca.quando_por_extenso(),
                "mudanca": texto,
                "ja_desfeita": mudanca.desfeita,
            }
        )
    return [{"aviso": _aviso_da_agenda()}, *itens], mudancas


def _achar(referencia: str, repo: git.Repo | None) -> Mudanca:
    mudanca = next((m for m in _todas(repo) if m.referencia == referencia.strip()), None)
    if mudanca is None:
        raise NaoDaParaDesfazer(f"Não achei essa mudança. {_aviso_da_agenda()}")
    if mudanca.desfeita:
        raise NaoDaParaDesfazer("Essa mudança já foi desfeita. Para refazer, use a referência de quando ela foi desfeita.")
    if mudanca.impedimento:
        raise NaoDaParaDesfazer(f"Não desfiz {mudanca.rotulo}: {mudanca.impedimento}.")
    return mudanca


def conferir(referencia: str) -> Mudanca:
    """A mudanca da referencia, se a nota ou o evento ainda estiver como a KORA deixou."""
    repo = _abrir_repo()
    mudanca = _achar(referencia, repo)
    if mudanca.caminho:
        _conferir_nota(repo, mudanca)
    else:
        with _erros_do_google():
            _conferir_evento(mudanca)
    return mudanca


def escolher(referencia: str = "") -> Mudanca:
    """A mudanca pedida ou, sem referencia, a ultima que ainda vale (um desfazer nunca e escolhido sozinho)."""
    repo = _repo_atualizado()
    if not referencia.strip():
        ultima = next((m for m in _todas(repo) if not (m.desfaz or m.desfeita or m.automatica)), None)
        if ultima is None:
            raise NaoDaParaDesfazer(f"Não achei nenhuma mudança minha para desfazer. {_aviso_da_agenda()}")
        referencia = ultima.referencia
    return _achar(referencia, repo)


def antes_do_reinicio(mudanca: Mudanca) -> bool:
    """Diz se depois desta pode ter havido uma mudanca na agenda que se perdeu quando o servidor desligou."""
    return mudanca.quando < INICIO_DO_PROCESSO


def desfazer(referencia: str) -> dict:
    """Desfaz a mudanca e devolve {"feito", "nota"}. Levanta NaoDaParaDesfazer, com o motivo, se nada mudou."""
    with _trava:
        if referencia.startswith("nota-"):
            with _vez_de_escrever():
                return _desfazer_nota(referencia)
        with _erros_do_google():
            return _desfazer_evento(referencia)
