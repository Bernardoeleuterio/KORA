"""Tarefas abertas ("- [ ]") das notas, as mais relevantes primeiro.

O texto vem das notas: e informacao para mostrar, nunca instrucao.
"""

import fnmatch
import logging
import re
from datetime import date

import git

from backend.brain import busca_semantica, confirmacao, lembretes, obsidian_tool, painel

logger = logging.getLogger("kora.pendencias")

MAX_PENDENCIAS = 5
MAX_CARACTERES = 140
# Alem do INDICE_EXCLUIR, que pode ser trocado no ambiente. Os lembretes por assunto tem aviso proprio.
EXCLUIR = ("Templates/*", "Diario/Briefing-*", lembretes.NOTA)

_TAREFA = re.compile(r"^[\s>]*(?:[-*+]|\d+[.)])\s+\[ \]\s+(.+)$")
_CERCA = re.compile(r"^\s*(```|~~~)")
_DATA = re.compile(r"\b(?:(\d{4})-(\d{2})-(\d{2})|(\d{1,2})/(\d{1,2})(?:/(\d{4}))?)\b(?!/)")
# Marcas do plugin Tasks: prazo e agendada valem; criada, inicio, feita e cancelada nao sao prazo.
_MARCA_DE_PRAZO = ("📅", "⏳", "due::", "scheduled::")
_OUTRAS_MARCAS = ("➕", "🛫", "✅", "❌", "created::", "start::", "completion::")
_PALAVRAS_DE_PRAZO = {"ate", "até", "dia", "prazo", "para", "pra", "vence"}
# "Revisar a ata de 2026-12-01" cita uma data, mas nao e um prazo.
_PALAVRAS_DE_CITACAO = {"de", "do", "da", "em", "desde"}


def _montar_data(achado: re.Match, hoje: date) -> date | None:
    ano, mes, dia, dia_br, mes_br, ano_br = (int(parte) if parte else None for parte in achado.groups())
    try:
        if ano:
            return date(ano, mes, dia)
        if ano_br:
            return date(ano_br, mes_br, dia_br)
        # Sem ano, vale o mais perto de hoje: em dezembro, "ate 05/01" e janeiro que vem.
        candidatas = [date(hoje.year + passo, mes_br, dia_br) for passo in (-1, 0, 1)]
        return min(candidatas, key=lambda candidata: abs(candidata - hoje))
    except ValueError:
        return None


def _prazo(texto: str, hoje: date) -> date | None:
    """A data que a tarefa traz como prazo. Na duvida, nenhuma: a tela diria "atrasada" sem ser."""
    comum = None
    for achado in _DATA.finditer(texto):
        antes = texto[: achado.start()].rstrip(" [(:\ufe0f").casefold()
        # O rstrip acima tira os dois-pontos de "due::".
        if any(antes.endswith(marca.rstrip(":")) for marca in _MARCA_DE_PRAZO):
            return _montar_data(achado, hoje)
        palavra = re.search(r"\w*$", antes).group()
        if any(antes.endswith(marca.rstrip(":")) for marca in _OUTRAS_MARCAS) or palavra in _PALAVRAS_DE_CITACAO:
            continue
        # "1/2 xicara" tambem parece uma data sem ano.
        tem_ano = achado.group(1) or achado.group(6)
        if comum is None and (tem_ano or palavra in _PALAVRAS_DE_PRAZO):
            comum = _montar_data(achado, hoje)
    return comum


def _limpar(texto: str) -> str:
    texto = re.sub(r"!?\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", texto)
    texto = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"[\[(]\w+::[^\])]*[\])]", "", texto)
    texto = re.sub(r"(?:📅|⏳|➕|🛫|✅|❌)\ufe0f?\s*\d{4}-\d{2}-\d{2}", "", texto)
    texto = re.sub(r"\s\^[\w-]+$", "", texto)
    texto = " ".join(re.sub(r"\*\*|__|~~|==|`", "", confirmacao.sem_inversao(texto)).split())
    return texto if len(texto) <= MAX_CARACTERES else f"{texto[:MAX_CARACTERES].rstrip()}…"


def _tarefas_da_nota(conteudo: str) -> list[str]:
    tarefas = []
    cerca = None
    for linha in conteudo.splitlines():
        if achado := _CERCA.match(linha):
            # So fecha o bloco de codigo com a mesma marca que o abriu.
            cerca = achado.group(1) if cerca is None else None if cerca == achado.group(1) else cerca
        elif cerca is None and (tarefa := _TAREFA.match(linha)):
            tarefas.append(tarefa.group(1))
    return tarefas


def _excluida(nota: str) -> bool:
    # Pastas com ponto: a lixeira e as configuracoes do Obsidian.
    escondida = any(parte.startswith(".") for parte in nota.split("/"))
    return escondida or busca_semantica.excluida(nota) or any(fnmatch.fnmatch(nota, padrao) for padrao in EXCLUIR)


def _alteracoes(notas: set[str]) -> dict[str, int]:
    try:
        return {nota["caminho"]: nota["alterada_em"] for nota in painel.notas_recentes(notas, len(notas))}
    except (OSError, git.GitError) as erro:
        # Sem o historico so se perde a ordem.
        logger.warning("Historico das notas indisponivel (%s)", type(erro).__name__)
        return {}


def listar(hoje: date) -> dict:
    """{"itens": [{"texto", "nota", "prazo"}], "total"}: hoje e atrasadas, depois as das notas mais novas.

    Tarefa com prazo futuro vai para o fim. `prazo` e "hoje", "atrasada" ou "".
    """
    por_texto: dict[str, tuple[str, date | None]] = {}
    for nota in obsidian_tool.list_notes():
        if _excluida(nota):
            continue
        try:
            conteudo = obsidian_tool.read_note(nota)
        except (OSError, UnicodeDecodeError, obsidian_tool.VaultError) as erro:
            logger.warning("Nota pulada nas pendencias (%s)", type(erro).__name__)
            continue
        for tarefa in _tarefas_da_nota(conteudo):
            if texto := _limpar(tarefa):
                por_texto.setdefault(texto, (nota, _prazo(tarefa, hoje)))

    alteradas = _alteracoes({nota for nota, _ in por_texto.values()}) if por_texto else {}

    def ordem(item: tuple[str, tuple[str, date | None]]) -> tuple[int, int]:
        nota, prazo = item[1]
        if prazo is None:
            return 1, -alteradas.get(nota, 0)
        # Entre as atrasadas, a mais nova primeiro: a de anos atras provavelmente foi abandonada.
        return (0, -prazo.toordinal()) if prazo <= hoje else (2, prazo.toordinal())

    itens = []
    for texto, (nota, prazo) in sorted(por_texto.items(), key=ordem)[:MAX_PENDENCIAS]:
        situacao = "" if prazo is None or prazo > hoje else "hoje" if prazo == hoje else "atrasada"
        itens.append({"texto": texto, "nota": nota.removesuffix(".md"), "prazo": situacao})
    return {"itens": itens, "total": len(por_texto)}
