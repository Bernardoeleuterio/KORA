"""Oferece guardar o resumo da conversa (conversas.py) quando o usuario para de usar ou volta depois.

Oferecer nao chama o modelo: quem decide sao os horarios do historico. O toque
em "Guardar" monta o resumo, e gravar ainda depende do "sim" de sempre (ver
confirmacao.py). A unica coisa anotada e ate que horario a conversa ja foi
guardada ou dispensada, no mesmo banco do historico: se o servidor perde um,
perde o outro, e nao ha o que oferecer.
"""

import json
import logging
import threading
import time
from datetime import UTC, datetime

from starlette.websockets import WebSocketState

from backend.brain import agentes, confirmacao, conversas, historico, imagem, llm, pesquisa

logger = logging.getLogger("kora.oferta")

# Quanto tempo parado ate oferecer. Abaixo de 15 minutos: e quando o Render gratis desliga e leva o historico.
PARADA_SEGUNDOS = 12 * 60
# Ao abrir a pagina, so se ele ficou fora pelo menos isto: recarregar no meio da conversa nao conta.
AUSENCIA_SEGUNDOS = 5 * 60
# Uma pausa deste tamanho separa uma conversa da outra.
CONVERSA_NOVA_SEGUNDOS = 3 * 60 * 60
MIN_FALAS = 4
MIN_PALAVRAS = 3
ESPERA_OCUPADA_SEGUNDOS = 60
MAX_TURNOS = 200

GUARDADA = "resumo_guardado"
DISPENSADA = "resumo_dispensado"

# O texto que o botao envia; nao conta como fala da conversa.
PEDIDO_DA_TELA = "Guardar um resumo desta conversa"
SEM_CONVERSA = (
    "Não achei o que resumir: ou esta conversa já foi resolvida em outra tela, ou o servidor desligou e ela se perdeu."
)
SEM_RESUMO = "Não consegui montar o resumo agora, e nada foi guardado. Tente de novo mais tarde."

INSTRUCAO = (
    "Voce e a KORA, assistente pessoal do Bernardo. Resuma a conversa do JSON chamando guardar_conversa uma vez, em "
    f"portugues, so com o que foi dito. {conversas.AVISO_DADOS}"
)

_trava = threading.Lock()
# A conexao que esta com o aviso na tela: duas telas abertas nao oferecem a mesma conversa.
_dona = None


def _agora() -> datetime:
    return datetime.now(UTC)


def _quando(turno: dict) -> datetime:
    return datetime.fromisoformat(turno["criado_em"])


def _sem_resumo() -> list[dict]:
    """Os turnos da ultima conversa que ainda nao foram guardados; nenhum se ele a dispensou."""
    turnos = historico.carregar_com_horario(MAX_TURNOS)
    inicio = len(turnos) - 1
    while inicio > 0 and (_quando(turnos[inicio]) - _quando(turnos[inicio - 1])).total_seconds() < CONVERSA_NOVA_SEGUNDOS:
        inicio -= 1
    conversa = turnos[max(inicio, 0) :]
    dispensada, guardada = historico.ler_marca(DISPENSADA), historico.ler_marca(GUARDADA)
    if not conversa or (dispensada and dispensada >= _quando(conversa[0])):
        return []
    return [turno for turno in conversa if guardada is None or _quando(turno) > guardada]


def _e_fala(turno: dict) -> bool:
    if turno["papel"] != "usuario" or turno["conteudo"] == PEDIDO_DA_TELA:
        return False
    texto = turno["conteudo"].removeprefix(imagem.MARCA_HISTORICO).strip().removeprefix(pesquisa.MARCA_PEDIDO)
    frase = confirmacao._normalizar(texto)
    return len(frase.split()) >= MIN_PALAVRAS and frase not in confirmacao.CONFIRMACOES | confirmacao.RECUSAS


def _ocupada() -> bool:
    tarefa = agentes._ultima
    esperando = any(pedido.expira_em > time.monotonic() for pedido in list(confirmacao._pedidos.values()))
    return esperando or (tarefa is not None and tarefa.andando)


def _aberta(tela) -> bool:
    return WebSocketState.DISCONNECTED not in (tela.client_state, tela.application_state)


def avaliar(motivo: str, tela, respondendo: bool = False) -> dict:
    """Diz se `tela` deve mostrar o aviso. `em`, se vier, e daqui a quantos segundos vale perguntar de novo.

    `motivo`: "parada", "abertura" ou "conferir" (o aviso ja esta na tela e a conexao voltou).
    """
    global _dona
    turnos = _sem_resumo()
    if sum(map(_e_fala, turnos)) < MIN_FALAS:
        return {"oferecer": False}
    if respondendo or _ocupada():
        return {"oferecer": False, "em": ESPERA_OCUPADA_SEGUNDOS}
    parada = (_agora() - _quando(turnos[-1])).total_seconds()
    if parada < (PARADA_SEGUNDOS if motivo == "parada" else min(AUSENCIA_SEGUNDOS, PARADA_SEGUNDOS)):
        return {"oferecer": False, "em": max(1, round(PARADA_SEGUNDOS - parada))}
    with _trava:
        if _dona is not None and _dona is not tela and _aberta(_dona):
            return {"oferecer": False}
        _dona = tela
    return {"oferecer": True, "ate": turnos[-1]["criado_em"]}


def retirar():
    """A conversa andou ou foi resolvida. Devolve a tela que estava com o aviso, para ela o tirar."""
    global _dona
    with _trava:
        tela, _dona = _dona, None
    return tela if tela is not None and _aberta(tela) else None


def dispensar(ate: str | None = None) -> None:
    """Ele nao quer guardar: nao oferece de novo ate comecar outra conversa. `ate` e o que veio em `avaliar`."""
    turnos = historico.carregar_com_horario(MAX_TURNOS)
    # So vale um horario do historico: a tela pode ter guardado o de antes de o servidor perder tudo.
    turno = next((t for t in reversed(turnos) if ate is None or t["criado_em"] == ate), None)
    if turno:
        historico.marcar(DISPENSADA, _quando(turno))


def recusou(registro: str, escolha: dict | None) -> bool:
    """Se a mensagem e um "nao" ao pedido de guardar o resumo. Pergunte antes de confirmacao.decidir, que o consome."""
    pedidos = list(confirmacao._pedidos.values())
    if escolha is None:
        negou = confirmacao._normalizar(registro) in confirmacao.RECUSAS
    else:
        negou = escolha.get("aceita") is not True
        pedidos = [pedido for pedido in pedidos if pedido.id == escolha.get("id")]
    return negou and any(acao.nome == conversas.GUARDAR for pedido in pedidos for acao in pedido.acoes)


def montar_pedido() -> confirmacao.Pedido | str:
    """Depois do toque em "Guardar": o pedido de confirmacao com o resumo pronto, ou o motivo de nao haver um."""
    turnos = _sem_resumo()
    if not any(map(_e_fala, turnos)):
        return SEM_CONVERSA
    mensagens = json.dumps(conversas.recortar(turnos), ensure_ascii=False)
    with confirmacao.novo_turno(desconfiar=True) as turno, conversas.no_dia_de(_quando(turnos[-1])):
        try:
            # So esta ferramenta: a conversa pode citar uma pagina ou um convite.
            llm.perguntar(
                f"{PEDIDO_DA_TELA}:\n{mensagens}",
                tools=[conversas.guardar_conversa],
                system_instruction=INSTRUCAO,
                so_gemini=True,
            )
        except llm.NenhumModeloRespondeu:
            if not turno.acoes:
                raise
    # Um resumo so, mesmo que o modelo tenha mandado dois.
    del turno.acoes[1:]
    return confirmacao.concluir_turno(turno) or SEM_RESUMO
