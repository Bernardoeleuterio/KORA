"""Fila de modelos: qual responde agora, qual fica de lado e quanto tempo cada um tem.

A ordem e: o modelo pedido, os de config.MODELOS_RESERVA e, se houver OLLAMA_URL,
o modelo local. A cota gratuita do Gemini e por modelo, entao outro modelo do
Gemini costuma responder, com todas as ferramentas, quando a do primeiro acaba.
"""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import httpx
import openai
from google.genai import errors

from backend import config
from backend.brain import confirmacao

logger = logging.getLogger("kora.modelos")

GEMINI, OPENROUTER, OLLAMA = "Gemini", "OpenRouter", "Ollama"

TEMPO_TOTAL = 45
# Tempo guardado para cada um dos proximos da fila (no maximo dois), senao o primeiro a travar gastaria tudo.
TEMPO_POR_RESERVA = 10
# Depois de uma alteracao nao da para trocar de modelo: vale esperar um pouco mais pelo fim da resposta.
TEMPO_PARA_TERMINAR = 10
TEMPO_MINIMO = 1
TEMPO_PARA_CONECTAR = 5

COTA, DEMORA, CONEXAO, SERVIDOR, INEXISTENTE, RECUSA = (
    "cota", "demora", "conexao", "servidor", "inexistente", "recusa",
)  # fmt: skip
DESCANSOS = {COTA: 60, DEMORA: 120, CONEXAO: 15, SERVIDOR: 60, INEXISTENTE: 3600, RECUSA: 600}
# O retry-after da cota diaria costuma vir em segundos, mas ela so volta no dia seguinte.
DESCANSO_COTA_DIARIA = 3600
DESCANSO_MAXIMO = 24 * 3600

EXPLICACOES = {
    COTA: "A cota gratuita do Gemini acabou por enquanto",
    DEMORA: "O Gemini demorou demais para responder",
    CONEXAO: "Não consegui me conectar ao Gemini",
    SERVIDOR: "O Gemini está fora do ar",
    INEXISTENTE: "O modelo do Gemini que eu uso não existe mais",
    RECUSA: "O Gemini recusou o pedido",
}


class NenhumModeloRespondeu(RuntimeError):
    """A mensagem aparece para o usuario e conta o motivo original, nao o do ultimo reserva."""


class GeminiDemorouDemais(NenhumModeloRespondeu):
    """Levantada quando o Gemini nao responde dentro do tempo limite."""


class NaoConfigurado(RuntimeError):
    """Falta a chave ou o endereco do provedor."""


class RespostaVazia(Exception):
    """O provedor disse que deu certo, mas nao mandou resposta."""


# Nao sao TimeoutException nem ConnectError de proposito: o SDK do Gemini
# insistiria no mesmo modelo, e esse tempo e do proximo da fila.
class SemRespostaATempo(httpx.TransportError):
    pass


class SemConexao(httpx.TransportError):
    pass


@dataclass(frozen=True)
class Opcao:
    nome: str
    provedor: str = GEMINI


@dataclass(frozen=True)
class _Descanso:
    fim: float
    motivo: str


_descansos: dict[Opcao, _Descanso] = {}


def fila(principal: str) -> list[Opcao]:
    opcoes = [Opcao(principal)]
    opcoes += [Opcao(nome, OPENROUTER if "/" in nome else GEMINI) for nome in config.MODELOS_RESERVA]
    if config.OLLAMA_URL:
        opcoes.append(Opcao(config.OLLAMA_MODELO, OLLAMA))
    return list(dict.fromkeys(opcoes))


def algo_ja_foi_feito() -> bool:
    """Neste turno ja houve uma alteracao, tentada ou esperando o "sim", ou uma pesquisa: outro modelo poderia repeti-la."""
    turno = confirmacao.turno_atual()
    return turno is not None and (turno.alterou or bool(turno.acoes) or turno.pesquisa is not None)


def _codigo(erro: BaseException) -> int | None:
    if isinstance(erro, errors.APIError):
        return erro.code
    return erro.status_code if isinstance(erro, openai.APIStatusError) else None


def classificar(erro: BaseException) -> str | None:
    """O motivo para tentar outro modelo; None se o erro for do proprio pedido ou da chave."""
    if isinstance(erro, openai.APIConnectionError) and isinstance(erro.__cause__, httpx.TransportError):
        erro = erro.__cause__
    if isinstance(erro, (httpx.ConnectTimeout, SemConexao)):
        return CONEXAO
    if isinstance(erro, (httpx.TimeoutException, SemRespostaATempo, openai.APITimeoutError)):
        return DEMORA
    if isinstance(erro, (httpx.TransportError, openai.APIConnectionError)):
        return CONEXAO
    if isinstance(erro, RespostaVazia):
        return SERVIDOR
    codigo = _codigo(erro)
    if codigo is None:
        return None
    if codigo >= 500:
        return SERVIDOR
    return {404: INEXISTENTE, 408: DEMORA, 429: COTA}.get(codigo)


def _segundos(texto: object) -> float:
    try:
        return max(0.0, float(str(texto).removesuffix("s")))
    except ValueError:
        return 0.0


def _tempo_de_descanso(erro: BaseException, motivo: str) -> float:
    cabecalhos = getattr(getattr(erro, "response", None), "headers", None) or {}
    pedido = _segundos(cabecalhos.get("retry-after"))
    padrao = DESCANSOS[motivo]
    corpo = getattr(erro, "details", None)
    corpo = corpo.get("error", corpo) if isinstance(corpo, dict) else {}
    detalhes = corpo.get("details") if isinstance(corpo, dict) else None
    for detalhe in detalhes if isinstance(detalhes, list) else []:
        if not isinstance(detalhe, dict):
            continue
        pedido = max(pedido, _segundos(detalhe.get("retryDelay")))
        if any("PerDay" in str(violacao) for violacao in detalhe.get("violations") or []):
            padrao = DESCANSO_COTA_DIARIA
    if motivo == COTA and pedido and padrao != DESCANSO_COTA_DIARIA:
        padrao = 0
    return min(max(pedido, padrao), DESCANSO_MAXIMO)


class Rodada:
    """As tentativas de responder uma mensagem."""

    def __init__(self, opcoes: list[Opcao], tempo: float = TEMPO_TOTAL):
        self.fim = time.monotonic() + tempo
        self._opcoes = opcoes
        self._tentadas: set[Opcao] = set()
        self._sem_configuracao: set[Opcao] = set()
        self._fora: set[str] = set()
        self._chaves_recusadas: set[str] = set()
        # Por que cada modelo nao respondeu, inclusive os que ja estavam de lado.
        self._motivos = {opcao: _descansos[opcao].motivo for opcao in opcoes if self._descansando(opcao)}

    @staticmethod
    def _descansando(opcao: Opcao) -> bool:
        descanso = _descansos.get(opcao)
        return descanso is not None and descanso.fim > time.monotonic()

    def _disponiveis(self) -> list[Opcao]:
        usadas = self._tentadas | self._sem_configuracao
        return [
            opcao
            for opcao in self._opcoes
            if opcao not in usadas and opcao.provedor not in self._fora and not self._descansando(opcao)
        ]

    def proxima(self) -> Opcao | None:
        if self.fim - time.monotonic() < TEMPO_MINIMO:
            return None
        disponiveis = self._disponiveis()
        if disponiveis:
            opcao = disponiveis[0]
        elif not self._tentadas:
            # Todos de lado: melhor arriscar o que volta primeiro do que nem tentar.
            de_lado = [opcao for opcao in self._opcoes if opcao not in self._sem_configuracao]
            if not de_lado:
                return None
            opcao = min(de_lado, key=lambda opcao: _descansos[opcao].fim)
        else:
            return None
        self._tentadas.add(opcao)
        return opcao

    def prazo(self):
        """O tempo da opcao que `proxima` acabou de dar."""
        restante = self.fim - time.monotonic()
        seguintes = sum(
            1 for opcao in self._disponiveis() if opcao.provedor != OPENROUTER or config.OPENROUTER_API_KEY
        )
        limite = max(TEMPO_POR_RESERVA, restante - TEMPO_POR_RESERVA * min(seguintes, 2))
        return prazo(self.fim, limite)

    def nao_configurada(self, opcao: Opcao) -> None:
        self._tentadas.discard(opcao)
        self._sem_configuracao.add(opcao)

    def respondeu(self, opcao: Opcao) -> None:
        _descansos.pop(opcao, None)

    def falhou(self, opcao: Opcao, erro: Exception) -> bool:
        """Anota a falha e poe o modelo de lado. False se o erro deve ir direto para o usuario."""
        motivo = classificar(erro)
        if motivo is None:
            if opcao.provedor == GEMINI and not self._motivos:
                return False
            motivo = RECUSA
            if _codigo(erro) in (401, 403):
                self._chaves_recusadas.add(opcao.provedor)
        self._motivos[opcao] = motivo
        segundos = _tempo_de_descanso(erro, motivo)
        _descansos[opcao] = _Descanso(time.monotonic() + segundos, motivo)
        if motivo == CONEXAO:
            # O outro modelo do mesmo provedor fica no mesmo endereco.
            self._fora.add(opcao.provedor)
        # Sem o texto do erro: ele pode repetir trechos da conversa.
        logger.warning(
            "%s (%s) nao respondeu: %s, %s %s; de lado por %d s",
            opcao.provedor, opcao.nome, motivo, type(erro).__name__, _codigo(erro) or "", segundos,
        )  # fmt: skip
        return True

    def erro_final(self) -> NenhumModeloRespondeu:
        original = next((opcao for opcao in self._opcoes if opcao in self._motivos), None)
        motivo = self._motivos.get(original, SERVIDOR)
        texto = EXPLICACOES[motivo]
        if any(opcao.provedor != GEMINI for opcao in self._motivos):
            texto += ", e o modelo reserva também não respondeu"
        texto += ". Tente de novo daqui a pouco."
        if OPENROUTER in self._chaves_recusadas:
            texto += " O OpenRouter recusou a chave: confira a OPENROUTER_API_KEY."
        return (GeminiDemorouDemais if motivo == DEMORA else NenhumModeloRespondeu)(texto)


def explicar(erro: Exception) -> str:
    """O texto do erro para a tela. Os erros que a KORA escreve ja estao prontos."""
    if not isinstance(erro, errors.APIError):
        return str(erro)
    if erro.code in (401, 403) or "api key" in str(erro.message).lower():
        return f"O Gemini recusou a chave de acesso (erro {erro.code}): confira a GEMINI_API_KEY."
    return f"O Gemini recusou o pedido (erro {erro.code}): {erro.message}"


@dataclass(frozen=True)
class _Prazo:
    fim: float
    limite: float


# As chamadas HTTP rodam na mesma thread da pergunta, entao cada resposta tem o proprio prazo.
_prazo: ContextVar[_Prazo | None] = ContextVar("prazo", default=None)


@contextmanager
def prazo(fim: float, limite: float) -> Iterator[None]:
    ficha = _prazo.set(_Prazo(fim, limite))
    try:
        yield
    finally:
        _prazo.reset(ficha)


@contextmanager
def no_maximo(limite: float) -> Iterator[None]:
    """Aperta o prazo atual, se houver um."""
    atual = _prazo.get()
    if atual is None:
        yield
        return
    with prazo(atual.fim, min(atual.limite, limite)):
        yield


class Transporte(httpx.BaseTransport):
    """Faz cada envio caber no prazo da resposta. Uma pergunta com ferramentas sao varios envios."""

    def __init__(self, transporte: httpx.BaseTransport | None = None):
        self._transporte = transporte or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        atual = _prazo.get()
        if atual is None:
            return self._transporte.handle_request(request)
        restante = atual.fim - time.monotonic()
        if algo_ja_foi_feito():
            restante = max(restante, TEMPO_PARA_TERMINAR)
        if restante < TEMPO_MINIMO:
            raise SemRespostaATempo("O tempo desta resposta acabou", request=request)
        limite = min(restante, atual.limite)
        tempos = request.extensions.get("timeout") or {}
        tempos = {nome: min(tempos.get(nome) or limite, limite) for nome in ("connect", "read", "write", "pool")}
        tempos["connect"] = min(tempos["connect"], TEMPO_PARA_CONECTAR)
        request.extensions = {**request.extensions, "timeout": tempos}
        try:
            return self._transporte.handle_request(request)
        except (httpx.ConnectTimeout, httpx.ConnectError) as erro:
            raise SemConexao(str(erro), request=request) from erro
        except httpx.TimeoutException as erro:
            raise SemRespostaATempo(str(erro), request=request) from erro

    def close(self) -> None:
        self._transporte.close()
