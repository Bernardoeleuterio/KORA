"""Contas de horario da agenda: conflitos, horarios livres e mudanca de horario.

Nada aqui chama a rede nem olha o relogio. Os eventos chegam no formato de
google_agenda.listar_compromissos: `inicio` e `fim` como a API manda (data e
hora com fuso, ou so a data em evento de dia inteiro) e `ocupa` dizendo se o
evento bloqueia o horario. O fim nunca faz parte do evento, entao um que
termina as 15h nao conflita com outro que comeca as 15h.
"""

from datetime import date, datetime, time, timedelta

from backend.brain.memoria import FUSO_BRASILIA

Intervalo = tuple[datetime, datetime]

UM_DIA = timedelta(days=1)
# Ate que horas a KORA sugere outro horario, se o pedido ja nao passava disso.
FIM_DO_DIA_UTIL = time(22)
MAX_SUGESTOES = 3


class HorarioInvalido(ValueError):
    """A mudanca pedida nao faz sentido. A mensagem e mostrada ao usuario."""


def ler_data_hora(texto: str) -> datetime:
    """Sem fuso no texto, vale o horario de Brasilia (o servidor roda em UTC)."""
    data_hora = datetime.fromisoformat(texto)
    return data_hora if data_hora.tzinfo else data_hora.replace(tzinfo=FUSO_BRASILIA)


def meia_noite(dia: date) -> datetime:
    return datetime.combine(dia, time(), FUSO_BRASILIA)


def dia_seguinte(momento: datetime) -> datetime:
    return meia_noite(momento.astimezone(FUSO_BRASILIA).date() + UM_DIA)


def dia_inteiro(evento: dict) -> bool:
    return "T" not in evento["inicio"]


def limites(evento: dict) -> Intervalo:
    inicio, fim = (ler_data_hora(evento[campo]).astimezone(FUSO_BRASILIA) for campo in ("inicio", "fim"))
    return inicio, fim


def _bloqueia(evento: dict) -> bool:
    return evento["ocupa"] and not dia_inteiro(evento)


def _coincide(evento: dict, inicio: datetime, fim: datetime) -> bool:
    comeco, termino = limites(evento)
    return max(comeco, inicio) < min(termino, fim)


def conflitos(eventos: list[dict], inicio: datetime, fim: datetime, ignorar_id: str = "") -> list[dict]:
    return [e for e in eventos if e["id"] != ignorar_id and _bloqueia(e) and _coincide(e, inicio, fim)]


def de_dia_inteiro(eventos: list[dict], inicio: datetime, fim: datetime, ignorar_id: str = "") -> list[dict]:
    return [e for e in eventos if e["id"] != ignorar_id and dia_inteiro(e) and _coincide(e, inicio, fim)]


def intervalos_livres(eventos: list[dict], inicio: datetime, fim: datetime) -> list[Intervalo]:
    """O que sobra entre `inicio` e `fim`; os eventos podem vir fora de ordem e sobrepostos."""
    livres = []
    livre_desde = inicio
    for comeco, termino in sorted(limites(e) for e in conflitos(eventos, inicio, fim)):
        if comeco > livre_desde:
            livres.append((livre_desde, comeco))
        livre_desde = max(livre_desde, termino)
    if livre_desde < fim:
        livres.append((livre_desde, fim))
    return livres


def arredondar_para_cima(momento: datetime, minutos: int = 15) -> datetime:
    """Evita sugerir "as 14h07" quando a conta comeca em agora."""
    hora_cheia = momento.replace(minute=0, second=0, microsecond=0)
    passo = timedelta(minutes=minutos)
    return hora_cheia - ((hora_cheia - momento) // passo) * passo


def sugerir(
    eventos: list[dict], inicio: datetime, fim: datetime, agora: datetime, ignorar_id: str = ""
) -> list[Intervalo]:
    """Proximos horarios livres com a mesma duracao, do horario pedido ate o fim daquele dia."""
    eventos = [e for e in eventos if e["id"] != ignorar_id]
    dia = inicio.astimezone(FUSO_BRASILIA).date()
    limite = datetime.combine(dia, FIM_DO_DIA_UTIL, FUSO_BRASILIA)
    if fim > limite:
        limite = meia_noite(dia + UM_DIA)
    desde = max(inicio, arredondar_para_cima(agora))
    duracao = fim - inicio
    vagas = []
    for comeco, termino in intervalos_livres(eventos, desde, limite) if desde < limite else []:
        while comeco + duracao <= termino and len(vagas) < MAX_SUGESTOES:
            vagas.append((comeco, comeco + duracao))
            comeco += duracao
    return vagas


def livres_por_dia(
    eventos: list[dict],
    primeiro: date,
    ultimo: date,
    janela: tuple[timedelta, timedelta],
    duracao: timedelta,
    agora: datetime,
) -> list[tuple[date, list[Intervalo]]]:
    """Horarios livres de cada dia dentro da janela (distancias da meia-noite), sem nada no passado."""
    dias = []
    desde = arredondar_para_cima(agora)
    dia = primeiro
    while dia <= ultimo:
        abre, fecha = max(meia_noite(dia) + janela[0], desde), meia_noite(dia) + janela[1]
        if abre < fecha:
            livres = intervalos_livres(eventos, abre, fecha)
            dias.append((dia, [(comeco, fim) for comeco, fim in livres if fim - comeco >= duracao]))
        dia += UM_DIA
    return dias


def _ler_dia(texto: str) -> date | None:
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return None


def novo_horario(evento: dict, novo_inicio: str = "", novo_fim: str = "") -> tuple[str, str]:
    """Inicio e fim depois da mudanca, no formato da API. O que nao foi dado se mantem, inclusive a duracao."""
    inicio, fim = limites(evento)
    if not novo_inicio and not novo_fim:
        return evento["inicio"], evento["fim"]

    if dia_inteiro(evento):
        # "2026-08-10T00:00:00" tambem quer dizer o dia 10.
        dia = _ler_dia((novo_inicio or evento["inicio"]).removesuffix("T00:00:00"))
        ultimo = _ler_dia(novo_fim.removesuffix("T00:00:00"))
        termino = dia + (fim - inicio) if dia else None
        # O modelo pode mandar o ultimo dia do evento ou o dia seguinte, que e como a API guarda.
        if termino is None or (novo_fim and ultimo not in (termino, termino - UM_DIA)):
            raise HorarioInvalido("ele é de dia inteiro, e nesse caso só consigo mudar o dia, mantendo a duração")
        return dia.isoformat(), termino.isoformat()

    dia = _ler_dia(novo_inicio)
    if dia:
        comeco = datetime.combine(dia, inicio.timetz())
    else:
        comeco = ler_data_hora(novo_inicio) if novo_inicio else inicio
    if _ler_dia(novo_fim):
        raise HorarioInvalido("faltou a hora em que ele termina")
    termino = ler_data_hora(novo_fim) if novo_fim else comeco + (fim - inicio)
    if termino <= comeco:
        raise HorarioInvalido("o fim precisa ser depois do início")
    return comeco.isoformat(), termino.isoformat()


def data_hora_por_extenso(texto: str) -> str:
    data_hora = ler_data_hora(texto)
    fuso = "" if data_hora.utcoffset() == FUSO_BRASILIA.utcoffset(None) else f", UTC{data_hora:%z}"
    return f"{data_hora:%d/%m/%Y às %H:%M}{fuso}"


def data_do_evento(texto: str) -> str:
    # Evento de dia inteiro vem so com a data.
    return data_hora_por_extenso(texto) if "T" in texto else f"{datetime.fromisoformat(texto):%d/%m/%Y}"


def periodo_por_extenso(evento: dict) -> str:
    inicio, fim = evento["inicio"], evento["fim"]
    if dia_inteiro(evento):
        # O fim que a API guarda e o dia seguinte ao ultimo.
        fim = (date.fromisoformat(fim) - UM_DIA).isoformat()
    return data_do_evento(inicio) if inicio == fim else f"{data_do_evento(inicio)} até {data_do_evento(fim)}"


def hora_falada(momento: datetime) -> str:
    local = momento.astimezone(FUSO_BRASILIA)
    return f"{local.hour}h{local:%M}" if local.minute else f"{local.hour}h"


def periodo_falado(inicio: datetime, fim: datetime, dia: date) -> str:
    """ "das 15h às 16h", com as datas se algum dos lados cair fora de `dia`."""
    comeco, termino = inicio.astimezone(FUSO_BRASILIA), fim.astimezone(FUSO_BRASILIA)
    if comeco.date() == termino.date() == dia:
        return f"das {hora_falada(inicio)} às {hora_falada(fim)}"
    return f"de {comeco:%d/%m} às {hora_falada(inicio)} até {termino:%d/%m} às {hora_falada(fim)}"
