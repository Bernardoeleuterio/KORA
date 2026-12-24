"""Busca nas notas do Vault que junta palavra (FTS5) e significado (embeddings do Gemini).

As notas sao divididas em pedacos por titulo (pedacos.py). A parte por palavra
e local e sempre completa. A parte por significado depende da cota gratuita de
embeddings (30 mil tokens por minuto), entao os vetores sao gerados aos poucos
em segundo plano, salvos a cada lote e guardados no GitHub (indice_remoto.py).
Enquanto faltam vetores, ou se o Gemini falhar, a busca responde so por palavra.

Pastas bloqueadas (config.VAULT_PASTAS_BLOQUEADAS) nunca entram no indice,
porque obsidian_tool.list_notes() nao as lista.
"""

import fnmatch
import hashlib
import logging
import math
import re
import sqlite3
import threading
import time
from array import array
from contextlib import closing
from pathlib import Path

import httpx
from google.genai import errors, types

from backend import config
from backend.brain import indice_remoto, llm, obsidian_tool, pedacos

logger = logging.getLogger("kora.busca")

MODELO_EMBEDDING = "gemini-embedding-001"
DIMENSOES_EMBEDDING = 768
CABECALHO_INDICE = f"kora-indice 1 {MODELO_EMBEDDING} {DIMENSOES_EMBEDDING}"

# Mudar a divisao das notas exige mudar isto, para refazer os pedacos ja salvos.
VERSAO_PEDACOS = "1"

# ~5,5 mil tokens a cada 15 s: fica abaixo dos 30 mil por minuto e sobra cota para as consultas.
CARACTERES_POR_LOTE = 20_000
PAUSA_ENTRE_LOTES = 15
PAUSA_APOS_ERRO = 62
MAX_ERROS_SEGUIDOS = 5
# Cada envio sobrescreve ~2 MB no GitHub; poucas mudancas saem mais barato refeitas.
MIN_VETORES_NOVOS_PARA_GUARDAR = 10

CANDIDATOS_POR_BUSCA = 30
CONSTANTE_RRF = 60
MAX_PEDACOS_POR_NOTA = 3

ERROS_DO_GEMINI = (errors.APIError, httpx.HTTPError, RuntimeError)

PALAVRAS_VAZIAS = frozenset(
    "a ao aos as ate com como da das de dela dele do dos e ela ele em era essa esse esta este eu foi ha isso ja mais mas "
    "me meu meus minha minhas na nas nao no nos o os ou para pela pelo por porque qual quais quando que quem se sem ser "
    "seu sua sao so tem ter um uma vai voce".split()
)

_trava_notas = threading.Lock()
_trava_segundo_plano = threading.Lock()


def _conectar(caminho_banco: str | None = None) -> closing:
    conexao = sqlite3.connect(Path(caminho_banco or config.INDICE_SEMANTICO_DB_PATH), timeout=30)
    conexao.executescript(
        """
        DROP TABLE IF EXISTS indice_semantico;
        CREATE TABLE IF NOT EXISTS notas (caminho TEXT PRIMARY KEY, hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pedacos (
            id INTEGER PRIMARY KEY, caminho TEXT NOT NULL, secao TEXT NOT NULL, texto TEXT NOT NULL, hash TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS pedacos_caminho ON pedacos (caminho);
        CREATE VIRTUAL TABLE IF NOT EXISTS pedacos_fts USING fts5(
            caminho, secao, texto, tokenize = 'unicode61 remove_diacritics 2'
        );
        CREATE TABLE IF NOT EXISTS vetores (hash TEXT PRIMARY KEY, vetor BLOB NOT NULL);
        """
    )
    return closing(conexao)


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _texto_para_embedding(caminho: str, secao: str, texto: str) -> str:
    return f"{caminho.removesuffix('.md')}\n{secao}\n\n{texto}"


def _embeddings(textos: list[str], task_type: str) -> list[bytes]:
    """Gera os vetores normalizados (a similaridade de cosseno vira um produto escalar), em float32."""
    cfg = types.EmbedContentConfig(output_dimensionality=DIMENSOES_EMBEDDING, task_type=task_type)
    resposta = llm._get_client().models.embed_content(model=MODELO_EMBEDDING, contents=textos, config=cfg)
    vetores = []
    for embedding in resposta.embeddings:
        norma = math.hypot(*embedding.values) or 1.0
        vetores.append(array("f", (valor / norma for valor in embedding.values)).tobytes())
    return vetores


def _excluida(caminho: str) -> bool:
    return any(fnmatch.fnmatch(caminho, padrao) for padrao in config.INDICE_EXCLUIR)


def _remover_pedacos(conexao: sqlite3.Connection, caminho: str) -> None:
    conexao.execute("DELETE FROM pedacos_fts WHERE rowid IN (SELECT id FROM pedacos WHERE caminho = ?)", (caminho,))
    conexao.execute("DELETE FROM pedacos WHERE caminho = ?", (caminho,))


def atualizar_pedacos(vault_path: str | None = None, caminho_banco: str | None = None) -> dict:
    """Atualiza os pedacos das notas novas, alteradas ou removidas. Local e rapido: nao chama o Gemini."""
    contagem = {"novas": 0, "atualizadas": 0, "removidas": 0, "total": 0}
    with _trava_notas, _conectar(caminho_banco) as conexao, conexao:
        existentes = dict(conexao.execute("SELECT caminho, hash FROM notas").fetchall())
        atuais = [nota for nota in obsidian_tool.list_notes(vault_path=vault_path) if not _excluida(nota)]
        contagem["total"] = len(atuais)

        for caminho in set(existentes) - set(atuais):
            _remover_pedacos(conexao, caminho)
            conexao.execute("DELETE FROM notas WHERE caminho = ?", (caminho,))
            contagem["removidas"] += 1

        for caminho in atuais:
            try:
                conteudo = obsidian_tool.read_note(caminho, vault_path=vault_path)
            except (OSError, UnicodeDecodeError) as erro:
                logger.warning("Nota fora da busca (%s): %s", caminho, type(erro).__name__)
                continue
            hash_nota = _hash(f"{VERSAO_PEDACOS}\n{conteudo}")
            if existentes.get(caminho) == hash_nota:
                continue

            _remover_pedacos(conexao, caminho)
            for pedaco in pedacos.dividir(conteudo):
                hash_pedaco = _hash(_texto_para_embedding(caminho, pedaco.secao, pedaco.texto))
                cursor = conexao.execute(
                    "INSERT INTO pedacos (caminho, secao, texto, hash) VALUES (?, ?, ?, ?)",
                    (caminho, pedaco.secao, pedaco.texto, hash_pedaco),
                )
                conexao.execute(
                    "INSERT INTO pedacos_fts (rowid, caminho, secao, texto) VALUES (?, ?, ?, ?)",
                    (cursor.lastrowid, caminho, pedaco.secao, pedaco.texto),
                )
            conexao.execute("INSERT OR REPLACE INTO notas (caminho, hash) VALUES (?, ?)", (caminho, hash_nota))
            contagem["atualizadas" if caminho in existentes else "novas"] += 1
    return contagem


def _proximo_lote(caminho_banco: str | None) -> list[tuple[str, str]]:
    """Pedacos ainda sem vetor, como (hash, texto), ate CARACTERES_POR_LOTE."""
    lote = []
    tamanho = 0
    with _conectar(caminho_banco) as conexao:
        linhas = conexao.execute(
            "SELECT hash, caminho, secao, texto FROM pedacos WHERE hash NOT IN (SELECT hash FROM vetores) "
            "GROUP BY hash ORDER BY MIN(id) LIMIT 100"
        )
        for hash_, caminho, secao, texto in linhas:
            conteudo = _texto_para_embedding(caminho, secao, texto)
            if lote and tamanho + len(conteudo) > CARACTERES_POR_LOTE:
                break
            lote.append((hash_, conteudo))
            tamanho += len(conteudo)
    return lote


def _salvar_vetores(vetores: dict[str, bytes], caminho_banco: str | None) -> None:
    with _conectar(caminho_banco) as conexao, conexao:
        conexao.executemany("INSERT OR REPLACE INTO vetores (hash, vetor) VALUES (?, ?)", vetores.items())


def completar_vetores(vault_path: str | None = None, caminho_banco: str | None = None) -> int:
    """Gera os vetores que faltam, em lotes espacados para caber na cota, e guarda o indice no GitHub.

    Pode levar minutos: use atualizar_em_segundo_plano(). Retorna quantos vetores gerou.
    """
    with _conectar(caminho_banco) as conexao:
        vazio = conexao.execute("SELECT 1 FROM vetores LIMIT 1").fetchone() is None
    if vazio:
        _salvar_vetores(indice_remoto.carregar(CABECALHO_INDICE, DIMENSOES_EMBEDDING * 4, vault_path), caminho_banco)

    gerados = erros = 0
    while True:
        atualizar_pedacos(vault_path, caminho_banco)
        lote = _proximo_lote(caminho_banco)
        if not lote:
            break
        try:
            vetores = _embeddings([texto for _, texto in lote], "RETRIEVAL_DOCUMENT")
        except ERROS_DO_GEMINI as erro:
            erros += 1
            logger.warning("Embeddings indisponiveis (%s), tentativa %d", type(erro).__name__, erros)
            if erros >= MAX_ERROS_SEGUIDOS:
                break
            time.sleep(PAUSA_APOS_ERRO)
            continue
        erros = 0
        _salvar_vetores(dict(zip((hash_ for hash_, _ in lote), vetores, strict=True)), caminho_banco)
        gerados += len(lote)
        time.sleep(PAUSA_ENTRE_LOTES)

    if gerados >= MIN_VETORES_NOVOS_PARA_GUARDAR:
        with _conectar(caminho_banco) as conexao, conexao:
            conexao.execute("DELETE FROM vetores WHERE hash NOT IN (SELECT hash FROM pedacos)")
            todos = dict(conexao.execute("SELECT hash, vetor FROM vetores").fetchall())
        indice_remoto.guardar(CABECALHO_INDICE, todos, vault_path)
    return gerados


def atualizar_em_segundo_plano(vault_path: str | None = None, caminho_banco: str | None = None) -> None:
    """Dispara completar_vetores() em outra thread, se ja nao houver uma rodando."""
    if not config.GEMINI_API_KEY or not _trava_segundo_plano.acquire(blocking=False):
        return

    def rodar() -> None:
        try:
            completar_vetores(vault_path, caminho_banco)
        except Exception:
            logger.exception("Falha ao atualizar o indice da busca")
        finally:
            _trava_segundo_plano.release()

    threading.Thread(target=rodar, name="kora-indice", daemon=True).start()


def _consulta_fts(consulta: str) -> str:
    """Monta uma consulta FTS5 com OR; palavras longas casam pelo comeco, para aceitar plural e conjugacao."""
    termos = []
    for palavra in dict.fromkeys(re.findall(r"\w+", consulta.lower())):
        if len(palavra) < 2 or palavra in PALAVRAS_VAZIAS:
            continue
        termos.append(f'"{palavra[:-2]}"*' if len(palavra) >= 7 and palavra.isalpha() else f'"{palavra}"')
    return " OR ".join(termos)


def _por_palavra(conexao: sqlite3.Connection, consulta: str) -> list[int]:
    fts = _consulta_fts(consulta)
    if not fts:
        return []
    linhas = conexao.execute(
        "SELECT rowid FROM pedacos_fts WHERE pedacos_fts MATCH ? ORDER BY bm25(pedacos_fts, 1.0, 2.0, 1.0) LIMIT ?",
        (fts, CANDIDATOS_POR_BUSCA),
    )
    return [id_ for (id_,) in linhas]


def _por_vetor(conexao: sqlite3.Connection, consulta: str) -> list[int]:
    linhas = conexao.execute("SELECT p.id, v.vetor FROM pedacos p JOIN vetores v ON v.hash = p.hash").fetchall()
    if not linhas:
        return []
    try:
        alvo = array("f", _embeddings([consulta], "RETRIEVAL_QUERY")[0])
    except ERROS_DO_GEMINI as erro:
        logger.warning("Busca so por palavra: embeddings indisponiveis (%s)", type(erro).__name__)
        return []
    pontos = sorted(((math.sumprod(alvo, array("f", vetor)), id_) for id_, vetor in linhas), reverse=True)
    return [id_ for _, id_ in pontos[:CANDIDATOS_POR_BUSCA]]


def buscar_por_significado(
    consulta: str,
    top_k: int = 5,
    vault_path: str | None = None,
    caminho_banco: str | None = None,
) -> list[dict]:
    """Retorna os `top_k` trechos mais relevantes, como {"caminho", "secao", "trecho"}.

    As listas por palavra e por significado sao unidas por Reciprocal Rank
    Fusion: vale a posicao em cada lista, ja que as pontuacoes nao sao comparaveis.
    """
    atualizar_pedacos(vault_path, caminho_banco)

    with _conectar(caminho_banco) as conexao:
        pontos: dict[int, float] = {}
        for lista in (_por_palavra(conexao, consulta), _por_vetor(conexao, consulta)):
            for posicao, id_ in enumerate(lista, start=1):
                pontos[id_] = pontos.get(id_, 0.0) + 1 / (CONSTANTE_RRF + posicao)

        resultados = []
        por_nota: dict[str, int] = {}
        for id_ in sorted(pontos, key=lambda i: (-pontos[i], i)):
            caminho, secao, texto = conexao.execute(
                "SELECT caminho, secao, texto FROM pedacos WHERE id = ?", (id_,)
            ).fetchone() or (None, None, None)
            if caminho is None or por_nota.get(caminho, 0) >= MAX_PEDACOS_POR_NOTA:
                continue
            por_nota[caminho] = por_nota.get(caminho, 0) + 1
            resultados.append({"caminho": caminho, "secao": secao, "trecho": texto})
            if len(resultados) == top_k:
                break

    atualizar_em_segundo_plano(vault_path, caminho_banco)
    return resultados
