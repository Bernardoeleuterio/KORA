"""Quem pensa pela KORA: o Gemini, sempre no site, ou o que o dono escolher no aplicativo do computador.

O cerebro so escreve a resposta e pede ferramentas; quem as executa, e pergunta antes de mudar algo, e a KORA. A
escolha fica em um arquivo deste computador, e o Gemini e a reserva de todos.
"""

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, StrictBool

from backend import config
from backend.brain import cerebro_claude, imagem, llm, modelos, piloto, tools
from backend.brain.cerebro_claude import CerebroFalhou

logger = logging.getLogger("kora.cerebro")


@dataclass(frozen=True)
class Modelo:
    id: str
    nome: str


class Cerebro(Protocol):
    """`perguntar` recebe o mesmo que llm.perguntar e devolve algo com `text` e `automatic_function_calling_history`."""

    id: str
    nome: str
    detalhe: str
    # Quem recebe o que sai deste computador; vazio para o que a KORA ja usa.
    empresa: str
    modelos: tuple[Modelo, ...]

    def indisponivel(self) -> str:
        """Por que nao da para usar, pronto para a tela; vazio se der."""

    def perguntar(self, modelo: str, mensagem: str, **pedido) -> object: ...

    def preparar(self, modelo: str) -> None:
        """Deixa pronto para a proxima mensagem, sem mandar nada para fora."""

    def fechar(self) -> None:
        """Larga o que `preparar` ou `perguntar` deixaram aberto."""


class Gemini:
    id = "gemini"
    nome = "Gemini"
    detalhe = "Grátis, e a reserva dos outros"
    empresa = ""
    modelos: tuple[Modelo, ...] = ()

    def indisponivel(self) -> str:
        return ""

    def perguntar(self, _modelo: str, mensagem: str, **pedido) -> object:
        return llm.perguntar(mensagem, **pedido)

    def preparar(self, _modelo: str) -> None: ...

    def fechar(self) -> None: ...


class Claude:
    id = "claude"
    nome = "Claude"
    detalhe = "Usa o seu plano. Quando mexe nas notas, leva alguns segundos a mais"
    empresa = "a Anthropic"
    # Os apelidos do Claude Code: cada um leva sempre ao modelo mais novo daquele nome.
    modelos = (Modelo("sonnet", "Sonnet"), Modelo("opus", "Opus"), Modelo("haiku", "Haiku"))

    def indisponivel(self) -> str:
        return cerebro_claude.indisponivel()

    def perguntar(self, modelo: str, mensagem: str, **pedido) -> object:
        return cerebro_claude.perguntar(modelo, mensagem, **pedido)

    def preparar(self, modelo: str) -> None:
        cerebro_claude.preparar(modelo, tools.do_turno())

    def fechar(self) -> None:
        cerebro_claude.fechar()


class Antigravity:
    id = "antigravity"
    nome = "Antigravity"
    detalhe = "Usa o seu plano"
    empresa = "o Google"
    modelos: tuple[Modelo, ...] = ()

    def indisponivel(self) -> str:
        return "Em espera: há relatos recentes de contas suspensas por esse tipo de uso. Prefiro não arriscar a sua."

    def perguntar(self, _modelo: str, mensagem: str, **pedido) -> object:
        raise CerebroFalhou(cerebro_claude.NAO_ABRIU)

    def preparar(self, _modelo: str) -> None: ...

    def fechar(self) -> None: ...


GEMINI = Gemini()
# Na ordem da tela.
CEREBROS: dict[str, Cerebro] = {cerebro.id: cerebro for cerebro in (Claude(), Antigravity(), GEMINI)}


def ligado() -> bool:
    return piloto.cerebro_ligado()


# --- A escolha, guardada neste computador ---


@dataclass
class Escolha:
    cerebro: str = GEMINI.id
    modelo: str = ""
    # Os que o dono ja sabe que recebem notas e agenda.
    avisados: list[str] = field(default_factory=list)


_trava = threading.Lock()


def _ler_escolha() -> Escolha:
    try:
        dados = json.loads(Path(config.KORA_CEREBRO_ARQUIVO).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Escolha()
    except (OSError, ValueError, RecursionError) as erro:
        logger.warning("Nao consegui ler o cerebro escolhido (%s); fica o Gemini", type(erro).__name__)
        return Escolha()
    dados = dados if isinstance(dados, dict) else {}
    lista = dados.get("avisados")
    avisados = [nome for nome in lista if nome in CEREBROS] if isinstance(lista, list) else []
    cerebro, modelo = dados.get("cerebro"), dados.get("modelo")
    if not isinstance(cerebro, str) or not _existe(cerebro, modelo):
        return Escolha(avisados=avisados)
    return Escolha(cerebro, modelo, avisados)


def _existe(cerebro: str, modelo: object) -> bool:
    if cerebro not in CEREBROS:
        return False
    nomes = [m.id for m in CEREBROS[cerebro].modelos]
    return modelo in nomes if nomes else modelo == ""


def _guardar_escolha(escolha: Escolha) -> None:
    arquivo = Path(config.KORA_CEREBRO_ARQUIVO)
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    novo = arquivo.with_suffix(".novo")
    novo.write_text(json.dumps(vars(escolha)), encoding="utf-8")
    os.replace(novo, arquivo)


def _aviso_de_dados(cerebro: Cerebro) -> str:
    if not cerebro.empresa:
        return ""
    return (
        f"Para o {cerebro.nome} responder, isto sai deste computador para {cerebro.empresa}: a nossa conversa recente, a "
        "sua memória e o que ele consultar nas suas notas e na sua agenda. A pasta Pessoal continua fechada para ele.\n"
        "O que já foi enviado não dá para trazer de volta, e cada resposta gasta o limite do seu plano. Você pode voltar "
        "ao Gemini quando quiser."
    )


# --- Descanso: um cerebro que falhou nao atrasa as proximas respostas ---

_FALHAS = {
    cerebro_claude.LIMITE: ("O limite do seu plano no {nome} acabou por enquanto", 30 * 60),
    cerebro_claude.DEMORA: ("O {nome} demorou demais", 2 * 60),
    cerebro_claude.CAIU: ("O {nome} parou no meio", 60),
    cerebro_claude.LOGIN: ("O {nome} está sem login neste computador", 10 * 60),
    cerebro_claude.ESTRANHO: ("O {nome} respondeu de um jeito que não entendi", 60),
    cerebro_claude.INTRUSA: ("O {nome} abriu com ferramentas que não são minhas, e eu o fechei", 60 * 60),
    cerebro_claude.COBRANCA: ("O {nome} ia cobrar por uso, fora do seu plano, e eu o fechei", 60 * 60),
    cerebro_claude.OCUPADO: ("O {nome} ainda está em outra resposta", 0),
    cerebro_claude.NAO_ABRIU: ("Não consegui abrir o {nome} neste computador", 10 * 60),
}
DESCANSO_MAXIMO = 24 * 3600
# id -> (fim, frase). O fim e em time.monotonic.
_descansos: dict[str, tuple[float, str]] = {}


def _descansar(cerebro: Cerebro, erro: CerebroFalhou) -> str:
    """Poe de lado e devolve o que houve, em uma frase sem ponto final."""
    frase, segundos = _FALHAS[erro.motivo]
    frase = erro.texto.rstrip(".") or frase.format(nome=cerebro.nome)
    if erro.volta_em:
        segundos = min(max(erro.volta_em - time.time(), 60), DESCANSO_MAXIMO)
    if segundos:
        _descansos[cerebro.id] = (time.monotonic() + segundos, frase)
    logger.warning("%s nao respondeu: %s; de lado por %d s", cerebro.nome, erro.motivo, segundos)
    return frase


def _descansando(cerebro: Cerebro) -> str:
    fim, frase = _descansos.get(cerebro.id, (0.0, ""))
    return frase if fim > time.monotonic() else ""


# --- A resposta ---


class Vez:
    """Quem responde uma mensagem. Decidido no comeco: trocar de cerebro no meio so vale para a proxima."""

    def __init__(self, cerebro: Cerebro = GEMINI, modelo: str = "", aviso: str = ""):
        self.cerebro = cerebro
        self.modelo = modelo
        # Para a tela, junto da resposta.
        self.aviso = aviso

    @property
    def nome(self) -> str:
        return self.cerebro.nome

    def perguntar(self, mensagem: str, foto: imagem.Foto | None = None, **pedido) -> object:
        if self.cerebro is not GEMINI and foto:
            self._passar_ao_gemini(f"O {self.nome} ainda não vê fotos por aqui")
        if self.cerebro is not GEMINI:
            try:
                resposta = self.cerebro.perguntar(self.modelo, mensagem, **pedido)
            except CerebroFalhou as erro:
                frase = _descansar(self.cerebro, erro)
                if modelos.algo_ja_foi_feito():
                    # O Gemini poderia repetir o que ja rodou: main conta o que foi feito, sem perguntar a ninguem.
                    self.aviso = f"{frase}. Por enquanto, as próximas respostas são do Gemini."
                    raise modelos.NenhumModeloRespondeu(frase) from erro
                self._passar_ao_gemini(frase)
            else:
                self.aviso = getattr(resposta, "aviso", "")
                return resposta
            finally:
                # A resposta pode ter gasto o programa aberto: o proximo ja vai abrindo enquanto o dono le.
                arrumar_em_segundo_plano()
        extras = {"foto": foto} if foto else {}
        try:
            return GEMINI.perguntar("", mensagem, **pedido, **extras)
        except modelos.NenhumModeloRespondeu as erro:
            if not self.aviso:
                raise
            raise type(erro)(f"{self.aviso} {erro}") from erro

    def _passar_ao_gemini(self, frase: str) -> None:
        self.aviso = f"{frase}. Usei o Gemini."
        self.cerebro = GEMINI


def da_vez() -> Vez:
    if not ligado():
        return Vez()
    escolha = _ler_escolha()
    cerebro = CEREBROS[escolha.cerebro]
    if cerebro is GEMINI:
        return Vez()
    if cerebro.empresa and cerebro.id not in escolha.avisados:
        return Vez(aviso=f"Antes de usar o {cerebro.nome}, preciso avisar você de uma coisa: escolha de novo no alto da tela.")
    if motivo := _descansando(cerebro) or cerebro.indisponivel():
        return Vez(aviso=f"{motivo.rstrip('.')}. Usei o Gemini.")
    return Vez(cerebro, escolha.modelo)


# --- O que fica aberto ---


_arrumando = threading.Lock()


def arrumar() -> None:
    """Deixa pronto o cerebro escolhido e fecha os outros. Sem mensagem, nada sai deste computador."""
    # Uma de cada vez, lendo a escolha so aqui dentro: a ultima troca do dono e a que vale.
    with _arrumando:
        vez = da_vez()
        for cerebro in CEREBROS.values():
            if cerebro is not vez.cerebro:
                cerebro.fechar()
        try:
            vez.cerebro.preparar(vez.modelo)
        except Exception as erro:
            # Sem pressa: a proxima mensagem tenta de novo, e ai avisa o dono.
            logger.warning("Nao consegui deixar o %s pronto (%s)", vez.nome, type(erro).__name__)


def arrumar_em_segundo_plano() -> None:
    if ligado():
        threading.Thread(target=arrumar, daemon=True).start()


def ao_abrir() -> None:
    cerebro_claude.limpar_sobras()
    arrumar_em_segundo_plano()


def ao_fechar() -> None:
    cerebro_claude.acabar()


# --- A tela ---


def _para_tela() -> dict:
    escolha = _ler_escolha()
    return {
        "cerebro": escolha.cerebro,
        "modelo": escolha.modelo,
        "cerebros": [
            {
                "id": cerebro.id,
                "nome": cerebro.nome,
                "detalhe": cerebro.detalhe,
                "modelos": [vars(modelo) for modelo in cerebro.modelos],
                "motivo": cerebro.indisponivel(),
                "descanso": _descansando(cerebro),
                "avisar": "" if cerebro.id in escolha.avisados else _aviso_de_dados(cerebro),
            }
            for cerebro in CEREBROS.values()
        ],
    }


class Pedido(BaseModel):
    cerebro: str
    modelo: str = ""
    # O dono leu o aviso de para onde vao as notas.
    ciente: StrictBool = False


rotas = APIRouter()


def _exigir_ligado() -> None:
    if not ligado():
        raise HTTPException(status.HTTP_404_NOT_FOUND)


@rotas.get("/cerebro")
def ver_cerebro() -> dict:
    _exigir_ligado()
    return _para_tela()


@rotas.post("/cerebro")
def escolher_cerebro(pedido: Pedido) -> dict:
    """Vale a partir da proxima mensagem. Nao toca em pedidos que esperam o "sim" (ver confirmacao.py)."""
    _exigir_ligado()
    if not _existe(pedido.cerebro, pedido.modelo):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Não conheço esse cérebro ou esse modelo.")
    cerebro = CEREBROS[pedido.cerebro]
    if motivo := cerebro.indisponivel():
        raise HTTPException(status.HTTP_409_CONFLICT, motivo)
    with _trava:
        avisados = _ler_escolha().avisados
        if cerebro.empresa and cerebro.id not in avisados:
            if not pedido.ciente:
                raise HTTPException(status.HTTP_409_CONFLICT, _aviso_de_dados(cerebro))
            avisados.append(cerebro.id)
        try:
            _guardar_escolha(Escolha(cerebro.id, pedido.modelo, avisados))
        except OSError as erro:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, "Não consegui guardar a escolha neste computador."
            ) from erro
    # Escolher de novo e tentar de novo.
    _descansos.pop(cerebro.id, None)
    arrumar_em_segundo_plano()
    return _para_tela()
