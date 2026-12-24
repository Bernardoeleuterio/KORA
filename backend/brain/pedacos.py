"""Divisao de notas Markdown em pedacos por titulo, para a busca, e leitura de uma secao so.

O modelo de embedding ignora o que passa de ~2.048 tokens: um vetor por nota
inteira deixava o fim das notas grandes fora da busca.
"""

import re
from dataclasses import dataclass

MAX_CARACTERES = 1800
SOBREPOSICAO = 200
# Abaixo disso (sem contar titulos) o trecho e so esqueleto, ex: secoes vazias do modelo do Diario.
MIN_CARACTERES_UTEIS = 20

SEPARADOR = " > "

_TITULO = re.compile(r"(#{1,6})\s+(.+?)\s*#*\s*$")
_CERCA = re.compile(r"\s*(```|~~~)")
_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)


@dataclass(frozen=True)
class Secao:
    """Um titulo e o texto ate o proximo titulo de qualquer nivel. `trilha` inclui os titulos acima dele."""

    nivel: int
    trilha: tuple[str, ...]
    texto: str


@dataclass(frozen=True)
class Pedaco:
    secao: str
    texto: str


def _secoes(conteudo: str) -> list[Secao]:
    secoes = []
    pilha: list[tuple[int, str]] = []
    linhas: list[str] = []
    dentro_de_codigo = False

    def fechar() -> None:
        texto = "\n".join(linhas).strip("\n")
        if texto.strip():
            nivel = pilha[-1][0] if pilha else 0
            secoes.append(Secao(nivel, tuple(titulo for _, titulo in pilha), texto))
        linhas.clear()

    for linha in _FRONTMATTER.sub("", conteudo).split("\n"):
        if _CERCA.match(linha):
            dentro_de_codigo = not dentro_de_codigo
        titulo = None if dentro_de_codigo else _TITULO.match(linha)
        if titulo:
            fechar()
            nivel = len(titulo[1])
            while pilha and pilha[-1][0] >= nivel:
                pilha.pop()
            pilha.append((nivel, titulo[2]))
        linhas.append(linha)
    fechar()
    return secoes


def _cortar(texto: str) -> list[str]:
    """Corta um texto longo em linhas inteiras, repetindo o fim de um pedaco no comeco do proximo."""
    linhas = []
    for linha in texto.split("\n"):
        while len(linha) > MAX_CARACTERES - SOBREPOSICAO:
            corte = linha.rfind(" ", 1, MAX_CARACTERES - SOBREPOSICAO)
            corte = corte if corte > 0 else MAX_CARACTERES - SOBREPOSICAO
            linhas.append(linha[:corte])
            linha = linha[corte:].lstrip()
        linhas.append(linha)

    partes = []
    atual: list[str] = []
    for linha in linhas:
        if atual and len("\n".join([*atual, linha])) > MAX_CARACTERES:
            partes.append("\n".join(atual))
            repetidas: list[str] = []
            while atual and len("\n".join([atual[-1], *repetidas])) <= SOBREPOSICAO:
                repetidas.insert(0, atual.pop())
            atual = repetidas
            if len("\n".join([*atual, linha])) > MAX_CARACTERES:
                atual = []
        atual.append(linha)
    partes.append("\n".join(atual))
    return partes


def _tem_conteudo(texto: str) -> bool:
    corpo = [linha for linha in texto.split("\n") if not _TITULO.match(linha)]
    return len(re.sub(r"[\W_]+", "", "".join(corpo))) >= MIN_CARACTERES_UTEIS


def dividir(conteudo: str) -> list[Pedaco]:
    """Divide a nota por titulo; subsecoes curtas de uma mesma secao `##` ficam juntas."""
    grupos: list[tuple[tuple[str, ...], Secao, str]] = []
    pais: list[tuple[int, str]] = []
    for secao in _secoes(conteudo):
        while pais and pais[-1][0] >= secao.nivel:
            pais.pop()
        if secao.trilha:
            pais.append((secao.nivel, secao.trilha[-1]))
        chave = tuple(titulo for nivel, titulo in pais if nivel <= 2)
        if grupos and grupos[-1][0] == chave and len(grupos[-1][2]) + len(secao.texto) + 2 <= MAX_CARACTERES:
            grupos[-1] = (chave, grupos[-1][1], f"{grupos[-1][2]}\n\n{secao.texto}")
        else:
            grupos.append((chave, secao, secao.texto))

    return [
        Pedaco(SEPARADOR.join(primeira.trilha), parte)
        for _, primeira, texto in grupos
        for parte in (_cortar(texto) if len(texto) > MAX_CARACTERES else [texto])
        if _tem_conteudo(parte)
    ]


def ler_secao(conteudo: str, titulo: str) -> str | None:
    """Retorna a secao com esse titulo, incluindo as subsecoes, ou None se ela nao existir.

    Aceita a trilha completa ("Etapa 19 > Checklist"), o titulo exato ou parte dele.
    """
    secoes = _secoes(conteudo)
    alvo = titulo.strip().lstrip("#").strip().lower()
    if not alvo:
        return None
    criterios = (
        lambda s: SEPARADOR.join(s.trilha).lower() == alvo,
        lambda s: s.trilha[-1].lower() == alvo,
        lambda s: alvo in s.trilha[-1].lower(),
    )
    for criterio in criterios:
        for i, secao in enumerate(secoes):
            if secao.trilha and criterio(secao):
                fim = next((j for j in range(i + 1, len(secoes)) if secoes[j].nivel <= secao.nivel), len(secoes))
                return "\n\n".join(s.texto for s in secoes[i:fim])
    return None


def listar_titulos(conteudo: str) -> list[str]:
    return [SEPARADOR.join(s.trilha) for s in _secoes(conteudo) if s.trilha]
