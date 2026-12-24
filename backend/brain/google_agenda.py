"""Integracao com o Google Agenda (Google Calendar API) via OAuth 2.0.

Autenticacao no modelo "installed app": o usuario autoriza uma unica vez,
rodando scripts/autorizar_google_agenda.py (abre o navegador, pede consentimento
e devolve um refresh token). Dali em diante, as chamadas aqui renovam o access
token sozinhas a partir do refresh token guardado em config.py — sem navegador,
mesmo padrao ja usado pelo GITHUB_TOKEN desde a Etapa 14. Conta de servico
(Service Account) nao serve aqui: contas pessoais @gmail.com nao suportam
delegacao de dominio, so contas Google Workspace.
"""

import time
import uuid
from collections import deque
from datetime import datetime, timedelta

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from backend import config

ESCOPOS = ["https://www.googleapis.com/auth/calendar"]
MAX_EVENTOS = 100
# Maior pagina que a API aceita, para a conta de conflitos nao ficar pela metade.
MAX_COMPROMISSOS = 2500

# O que a KORA mudou na agenda, para desfazer.py reverter. So em memoria: some quando o servidor reinicia.
mudancas: deque[dict] = deque(maxlen=20)


class GoogleAgendaError(Exception):
    """Erro de configuracao ou de chamada a API do Google Agenda."""


class ConsultaIncompleta(Exception):
    """Ha mais eventos do que foi possivel ler, entao nao da para afirmar que um horario esta livre."""


def _credenciais() -> Credentials:
    if not (config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET and config.GOOGLE_REFRESH_TOKEN):
        raise GoogleAgendaError(
            "Google Agenda nao configurado: defina GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET e "
            "GOOGLE_REFRESH_TOKEN (veja scripts/autorizar_google_agenda.py)."
        )
    return Credentials(
        token=None,
        refresh_token=config.GOOGLE_REFRESH_TOKEN,
        client_id=config.GOOGLE_CLIENT_ID,
        client_secret=config.GOOGLE_CLIENT_SECRET,
        token_uri="https://oauth2.googleapis.com/token",
        scopes=ESCOPOS,
    )


def _servico():
    return build("calendar", "v3", credentials=_credenciais(), cache_discovery=False)


def anotar_mudanca(antes: dict | None, depois: dict | None, desfaz: str | None = None) -> None:
    """Guarda o item da API antes e depois de uma mudanca: sem `antes`, foi criado; sem `depois`, removido."""
    mudancas.append(
        {
            "referencia": f"evento-{uuid.uuid4().hex[:8]}",
            "quando": time.time(),
            "antes": dict(antes) if antes else None,
            "depois": dict(depois) if depois else None,
            "desfaz": desfaz,
        }
    )


def trocar_id(antigo: str, novo: str) -> None:
    """Um evento apagado voltou como copia: as mudancas anteriores dele passam a valer para a copia."""
    for mudanca in mudancas:
        for item in (mudanca["antes"], mudanca["depois"]):
            if item and item["id"] == antigo:
                item["id"] = novo
                item.pop("attendees", None)


def _de_terceiros(item: dict) -> bool:
    """Diz se outra pessoa pode ter escrito o titulo ou a descricao. Na duvida (campo ausente), sim.

    A API omite `self` quando ele e falso. Evento do Gmail vem do texto de um
    email, e com guestsCanModify qualquer convidado pode editar o evento.
    """
    meu = all((item.get(papel) or {}).get("self") is True for papel in ("creator", "organizer"))
    return not meu or item.get("eventType") == "fromGmail" or bool(item.get("guestsCanModify"))


def _formatar_evento(item: dict) -> dict:
    return {
        "id": item["id"],
        "titulo": item.get("summary", "(sem titulo)"),
        "inicio": item["start"].get("dateTime", item["start"].get("date")),
        "fim": item["end"].get("dateTime", item["end"].get("date")),
        "descricao": item.get("description", ""),
        "de_terceiros": _de_terceiros(item),
    }


def _impedimento(item: dict) -> str | None:
    """Por que o evento nao pode ser mudado por aqui, em uma frase para o usuario; None se pode."""
    if (item.get("organizer") or {}).get("self") is not True:
        return "quem organiza é outra pessoa, então só ela pode mudar"
    if item.get("eventType") in ("fromGmail", "birthday"):
        return "o Google não deixa mudar o horário nem o nome de eventos criados pelo Gmail ou de aniversário"
    if item.get("locked"):
        return "ele está bloqueado para mudanças no Google Agenda"
    if item.get("recurrence"):
        return "esse é o evento que se repete inteiro, e eu só mudo uma ocorrência de cada vez"
    return None


def _detalhar_evento(item: dict) -> dict:
    return {
        **_formatar_evento(item),
        "ocupa": item.get("transparency") != "transparent",
        "repete": "recurringEventId" in item,
        "tem_convidados": any(not convidado.get("self") for convidado in item.get("attendees", [])),
        "impedimento": _impedimento(item),
    }


def _recusado_por_mim(item: dict) -> bool:
    return any(
        convidado.get("self") and convidado.get("responseStatus") == "declined"
        for convidado in item.get("attendees", [])
    )


def listar_eventos(
    data_inicio: datetime | None = None, data_fim: datetime | None = None, max_eventos: int = MAX_EVENTOS
) -> tuple[list[dict], bool]:
    """Lista eventos do calendario primario entre data_inicio e data_fim (padrao: proximas 24h).

    O segundo valor diz se ainda ha eventos alem de `max_eventos`.
    """
    inicio = data_inicio or datetime.now().astimezone()
    fim = data_fim or (inicio + timedelta(days=1))
    itens, ha_mais = _buscar_itens(inicio, fim, max_eventos)
    return [_formatar_evento(item) for item in itens], ha_mais


def listar_compromissos(inicio: datetime, fim: datetime) -> list[dict]:
    """Eventos que tocam o periodo, sem os recusados e com o que horarios.py precisa (`ocupa`)."""
    itens, ha_mais = _buscar_itens(inicio, fim, MAX_COMPROMISSOS)
    if ha_mais:
        raise ConsultaIncompleta(f"Mais de {MAX_COMPROMISSOS} eventos no periodo")
    return [_detalhar_evento(item) for item in itens if not _recusado_por_mim(item)]


def _buscar_itens(inicio: datetime, fim: datetime, max_eventos: int) -> tuple[list[dict], bool]:
    servico = _servico()
    itens: list[dict] = []
    proxima_pagina = None
    while True:
        resposta = (
            servico.events()
            .list(
                calendarId="primary",
                timeMin=inicio.isoformat(),
                timeMax=fim.isoformat(),
                maxResults=max_eventos,
                singleEvents=True,
                orderBy="startTime",
                pageToken=proxima_pagina,
            )
            .execute()
        )
        itens += resposta.get("items", [])
        # Uma pagina pode vir incompleta ou vazia mesmo havendo mais: so o token diz que acabou.
        proxima_pagina = resposta.get("nextPageToken")
        if not proxima_pagina or len(itens) >= max_eventos:
            break

    ha_mais = bool(proxima_pagina) or len(itens) > max_eventos
    return itens[:max_eventos], ha_mais


def buscar_evento(evento_id: str) -> dict:
    """Um evento pelo id. Em evento que se repete, o id que listar_eventos devolve e o de uma ocorrencia."""
    item = _servico().events().get(calendarId="primary", eventId=evento_id).execute()
    if item.get("status") == "cancelled":
        # A API ainda devolve evento apagado, e as vezes so com o id.
        raise ValueError("Esse evento ja foi apagado da agenda")
    return _detalhar_evento(item)


def criar_evento(titulo: str, inicio: datetime, fim: datetime, descricao: str = "") -> dict:
    """Cria um evento no calendario primario e retorna o evento criado (com o id gerado)."""
    corpo = {
        "summary": titulo,
        "description": descricao,
        "start": {"dateTime": inicio.isoformat()},
        "end": {"dateTime": fim.isoformat()},
    }
    item = _servico().events().insert(calendarId="primary", body=corpo).execute()
    anotar_mudanca(None, item)
    return _formatar_evento(item)


def _quando(texto: str) -> dict:
    return {"dateTime": texto} if "T" in texto else {"date": texto}


def mudar_evento(evento_id: str, inicio: str, fim: str, titulo: str = "") -> dict:
    """Troca o horario (e o titulo, se dado) e devolve o evento como ficou.

    `inicio` e `fim` no formato que listar_eventos devolve. O patch so altera os
    campos enviados: descricao, local, convidados e avisos ficam como estao. Com
    o id de uma ocorrencia, as outras do evento que se repete nao mudam.
    """
    corpo = {"start": _quando(inicio), "end": _quando(fim)}
    if titulo:
        corpo["summary"] = titulo
    antes = ler_evento(evento_id)
    item = _servico().events().patch(calendarId="primary", eventId=evento_id, body=corpo).execute()
    anotar_mudanca(antes, item)
    return _formatar_evento(item)


def ler_evento(evento_id: str) -> dict | None:
    """O item da API com todos os campos, ou None se nao existir. Um evento apagado pode vir com status "cancelled"."""
    try:
        return _servico().events().get(calendarId="primary", eventId=evento_id).execute()
    except HttpError as erro:
        if erro.resp.status in (404, 410):
            return None
        raise


def remover_evento(evento_id: str) -> None:
    """Remove um evento do calendario primario pelo id."""
    # Lido antes de apagar: depois, o Google so garante o id.
    item = ler_evento(evento_id)
    _servico().events().delete(calendarId="primary", eventId=evento_id).execute()
    if item:
        anotar_mudanca(item, None)
