"""O que avisar no Windows com o segundo plano ligado: compromisso chegando, agente que terminou e resumo da manha.

O iniciador pergunta de tempos em tempos (ver segundo_plano.py) e mostra. Aqui so se le: nada e gravado nas notas nem
na agenda, nada responde a um pedido que espera o "sim", e nenhum modelo e chamado. O aviso pode aparecer na tela
bloqueada: por isso nunca leva titulo, nome de projeto nem conteudo.
"""

import hashlib
import logging
import threading
import time
from datetime import datetime, timedelta

from aplicativo import escolhas
from backend.brain import agentes, horarios, memoria, resumo_do_dia, silencio

logger = logging.getLogger("kora.avisos")

# Como a janela esta, dito pelo iniciador.
FECHADA, ABERTA, NA_FRENTE = "fechada", "aberta", "na-frente"
JANELAS = (FECHADA, ABERTA, NA_FRENTE)

ANTES = timedelta(minutes=10)
ARQUIVO = "avisos-feitos.json"
ESPERA_SEM_AGENDA = 2 * 60
ESPERA_SEM_RESUMO = 5 * 60
# Depois disto, o resumo sai mesmo faltando uma parte: o cartao diz qual.
TENTATIVAS_DO_RESUMO = 3

_trava = threading.Lock()
# chave -> ate quando lembrar, em segundos desde 1970. No disco, para nao repetir se a KORA reiniciar.
_feitos: dict[str, float] | None = None
_ultima_agenda: tuple[object, list[dict]] = (None, [])
_sem_agenda_ate = 0.0
_resumo_depois_de = 0.0
_tentativas_do_resumo = 0


def _aviso(titulo: str, texto: str) -> dict:
    return {"titulo": titulo, "texto": texto}


def _codigo(chave: str) -> str:
    # No disco fica isto, e nao o titulo do compromisso.
    return hashlib.sha256(chave.encode()).hexdigest()[:32]


def _ja_foi(chave: str) -> bool:
    global _feitos
    if _feitos is None:
        guardados = escolhas.ler_json(ARQUIVO).items()
        _feitos = {codigo: float(ate) for codigo, ate in guardados if isinstance(ate, int | float)}
    return _codigo(chave) in _feitos


def _reservar(chave: str, lembrar_ate: datetime, agora: datetime) -> bool:
    """True so na primeira vez."""
    global _feitos
    if _ja_foi(chave):
        return False
    _feitos = {codigo: ate for codigo, ate in _feitos.items() if ate > agora.timestamp()}
    _feitos[_codigo(chave)] = lembrar_ate.timestamp()
    try:
        escolhas.guardar_json(ARQUIVO, _feitos)
    except OSError as erro:
        logger.warning("Nao guardei os avisos ja dados (%s); valem ate a KORA fechar", type(erro).__name__)
    return True


def _agenda(agora: datetime) -> list[dict]:
    """Os compromissos de hoje. Se a agenda falhar, valem os ultimos que chegaram, e ela descansa um pouco."""
    global _ultima_agenda, _sem_agenda_ate
    hoje = agora.date()
    if time.monotonic() >= _sem_agenda_ate:
        compromissos = resumo_do_dia.compromissos_de(hoje)
        if compromissos is None:
            _sem_agenda_ate = time.monotonic() + ESPERA_SEM_AGENDA
        else:
            _ultima_agenda = (hoje, compromissos)
    return _ultima_agenda[1] if _ultima_agenda[0] == hoje else []


def _de_compromissos(agora: datetime) -> list[dict]:
    chegando = []
    for evento in _agenda(agora):
        inicio = horarios.limites(evento)[0]
        if horarios.dia_inteiro(evento) or not timedelta(0) < inicio - agora <= ANTES:
            continue
        if _reservar(f"compromisso {inicio.timestamp()} {evento['titulo']}", inicio, agora):
            chegando.append(inicio)
    if not chegando:
        return []
    # Um aviso so: no Windows, o segundo tomaria o lugar do primeiro.
    horas = " e às ".join(sorted({f"{inicio:%H:%M}" for inicio in chegando}))
    if len(chegando) == 1:
        return [_aviso(f"Compromisso às {horas}", "Abra a KORA para ver qual é.")]
    return [_aviso(f"{len(chegando)} compromissos chegando", f"Às {horas}. Abra a KORA para ver quais são.")]


def _de_agente(agora: datetime, janela: str, noite: bool) -> list[dict]:
    fim = agentes.fim_da_ultima()
    if fim is None or _ja_foi(chave := f"agente {fim[0]}"):
        return []
    # Com a janela na frente, ele ja esta vendo; cancelada, foi ele quem parou.
    sem_aviso = janela == NA_FRENTE or fim[1] == agentes.CANCELADA
    if not sem_aviso and (noite or _pediu_silencio()):
        return []
    _reservar(chave, agora + timedelta(days=1), agora)
    if sem_aviso:
        return []
    if fim[1] == agentes.TERMINOU:
        return [_aviso("O agente terminou", "Abra a KORA para ver o resultado.")]
    return [_aviso("O agente parou com um problema", "Abra a KORA para ver o que houve.")]


def _de_resumo(agora: datetime, janela: str, noite: bool) -> list[dict]:
    global _resumo_depois_de, _tentativas_do_resumo
    if noite or agora.hour >= resumo_do_dia.FIM_DA_MANHA:
        _tentativas_do_resumo = 0
        return []
    chave, lembrar_ate = f"resumo {agora.date()}", agora + timedelta(days=1)
    if _ja_foi(chave):
        return []
    if janela != FECHADA:
        # O cartao do dia ja aparece na propria tela.
        _reservar(chave, lembrar_ate, agora)
        return []
    if time.monotonic() < _resumo_depois_de or _pediu_silencio():
        return []
    # Fica guardado por alguns minutos (ver resumo_do_dia.py), e a janela abre com ele pronto.
    resumo = resumo_do_dia.montar(agora)
    _tentativas_do_resumo += 1
    vazio = all(resumo[parte] is None for parte in ("compromissos", "pendencias", "clima"))
    if vazio or (resumo["faltou"] and _tentativas_do_resumo < TENTATIVAS_DO_RESUMO):
        _resumo_depois_de = time.monotonic() + ESPERA_SEM_RESUMO
        return []
    _reservar(chave, lembrar_ate, agora)
    return [_aviso("Bom dia", "Seu resumo da manhã está pronto. Clique para abrir.")]


def _pediu_silencio() -> bool:
    """O silencio que ele pediu a KORA por um tempo. Compromisso avisa mesmo assim: perder a hora e pior."""
    return silencio.ativo_ate() is not None


def novos(janela: str, agora: datetime | None = None) -> list[dict]:
    """Os avisos que ainda nao foram dados, para mostrar ja: [{"titulo", "texto"}]."""
    global _resumo_depois_de
    agora = (agora or datetime.now(memoria.FUSO_BRASILIA)).astimezone(memoria.FUSO_BRASILIA)
    with _trava:
        if not escolhas.ler().ligado:
            return []
        noite = escolhas.em_silencio(agora)
        # O resumo vem primeiro: e o que demora e pode falhar, e os outros so sao marcados como dados depois dele.
        try:
            resumo = _de_resumo(agora, janela, noite)
        except Exception as erro:
            logger.warning("Nao consegui montar o resumo (%s); tento de novo depois", type(erro).__name__)
            _resumo_depois_de, resumo = time.monotonic() + ESPERA_SEM_RESUMO, []
        compromissos = [] if noite else _de_compromissos(agora)
        return compromissos + _de_agente(agora, janela, noite) + resumo
