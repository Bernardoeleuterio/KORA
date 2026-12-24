from collections import deque
from datetime import datetime

import pytest

from backend.brain import google_agenda


class FakeEventosExecutor:
    def __init__(self, resposta):
        self._resposta = resposta

    def execute(self):
        return self._resposta


class FakeEventos:
    def __init__(self, resposta_list=None):
        self.resposta_list = resposta_list or {"items": []}
        self.chamadas_insert = []
        self.chamadas_delete = []

    def list(self, **kwargs):
        return FakeEventosExecutor(self.resposta_list)

    def insert(self, calendarId, body):
        self.chamadas_insert.append((calendarId, body))
        return FakeEventosExecutor({"id": "evt123", "summary": body["summary"], "start": body["start"], "end": body["end"]})

    def get(self, calendarId, eventId):
        return FakeEventosExecutor({"id": eventId, "summary": "Dentista"})

    def delete(self, calendarId, eventId):
        self.chamadas_delete.append((calendarId, eventId))
        return FakeEventosExecutor(None)


class FakeServico:
    def __init__(self, eventos):
        self._eventos = eventos

    def events(self):
        return self._eventos


def _configurar_credenciais(monkeypatch):
    monkeypatch.setattr(google_agenda.config, "GOOGLE_CLIENT_ID", "id-teste")
    monkeypatch.setattr(google_agenda.config, "GOOGLE_CLIENT_SECRET", "secret-teste")
    monkeypatch.setattr(google_agenda.config, "GOOGLE_REFRESH_TOKEN", "refresh-teste")


def test_listar_eventos_sem_credenciais_configuradas(monkeypatch):
    monkeypatch.setattr(google_agenda.config, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(google_agenda.config, "GOOGLE_CLIENT_SECRET", "")
    monkeypatch.setattr(google_agenda.config, "GOOGLE_REFRESH_TOKEN", "")

    with pytest.raises(google_agenda.GoogleAgendaError):
        google_agenda.listar_eventos()


def test_listar_eventos_formata_resposta_da_api(monkeypatch):
    _configurar_credenciais(monkeypatch)
    eventos_fake = FakeEventos(
        resposta_list={
            "items": [
                {
                    "id": "evt1",
                    "summary": "Reuniao",
                    "start": {"dateTime": "2026-08-05T10:00:00-03:00"},
                    "end": {"dateTime": "2026-08-05T11:00:00-03:00"},
                    "description": "Pauta X",
                    "creator": {"email": "eu@example.com", "self": True},
                    "organizer": {"email": "eu@example.com", "self": True},
                }
            ]
        }
    )
    monkeypatch.setattr(google_agenda, "_servico", lambda: FakeServico(eventos_fake))

    resultado, ha_mais = google_agenda.listar_eventos()

    assert ha_mais is False
    assert resultado == [
        {
            "id": "evt1",
            "titulo": "Reuniao",
            "inicio": "2026-08-05T10:00:00-03:00",
            "fim": "2026-08-05T11:00:00-03:00",
            "descricao": "Pauta X",
            "de_terceiros": False,
        }
    ]


def test_listar_eventos_evento_de_dia_inteiro_usa_data_sem_horario(monkeypatch):
    _configurar_credenciais(monkeypatch)
    eventos_fake = FakeEventos(
        resposta_list={"items": [{"id": "evt2", "summary": "Feriado", "start": {"date": "2026-08-05"}, "end": {"date": "2026-08-06"}}]}
    )
    monkeypatch.setattr(google_agenda, "_servico", lambda: FakeServico(eventos_fake))

    resultado, _ = google_agenda.listar_eventos()

    assert resultado[0]["inicio"] == "2026-08-05"
    assert resultado[0]["fim"] == "2026-08-06"
    assert resultado[0]["descricao"] == ""


def test_listar_eventos_sem_titulo_usa_texto_padrao(monkeypatch):
    _configurar_credenciais(monkeypatch)
    eventos_fake = FakeEventos(
        resposta_list={"items": [{"id": "evt3", "start": {"date": "2026-08-05"}, "end": {"date": "2026-08-06"}}]}
    )
    monkeypatch.setattr(google_agenda, "_servico", lambda: FakeServico(eventos_fake))

    resultado, _ = google_agenda.listar_eventos()

    assert resultado[0]["titulo"] == "(sem titulo)"


class FakeEventosPaginados:
    """Devolve as paginas na ordem e guarda os parametros de cada chamada."""

    def __init__(self, *paginas):
        self.paginas = paginas
        self.chamadas = []

    def list(self, **kwargs):
        self.chamadas.append(kwargs)
        numero = int(kwargs["pageToken"] or 0)
        resposta = {"items": self.paginas[numero]}
        if numero + 1 < len(self.paginas):
            resposta["nextPageToken"] = str(numero + 1)
        return FakeEventosExecutor(resposta)


def _itens(inicio, fim):
    return [
        {"id": str(n), "start": {"date": "2026-08-05"}, "end": {"date": "2026-08-06"}} for n in range(inicio, fim)
    ]


@pytest.mark.parametrize(
    ("paginas", "total", "ha_mais", "chamadas"),
    [
        # Uma pagina vazia no meio nao encerra a lista.
        ([_itens(0, 10), [], _itens(10, 25)], 25, False, 3),
        ([_itens(0, 60), _itens(60, 100)], 100, False, 2),
        ([_itens(0, 60), _itens(60, 100), _itens(100, 101)], 100, True, 2),
        ([_itens(0, 60), _itens(60, 120)], 100, True, 2),
    ],
)
def test_listar_eventos_percorre_as_paginas_ate_o_teto(monkeypatch, paginas, total, ha_mais, chamadas):
    eventos_fake = FakeEventosPaginados(*paginas)
    monkeypatch.setattr(google_agenda, "_servico", lambda: FakeServico(eventos_fake))

    eventos, sobrou = google_agenda.listar_eventos()

    assert [evento["id"] for evento in eventos] == [str(n) for n in range(total)]
    assert sobrou is ha_mais
    assert len(eventos_fake.chamadas) == chamadas
    # Os outros parametros nao podem mudar entre as paginas.
    assert len({(c["timeMin"], c["timeMax"], c["maxResults"]) for c in eventos_fake.chamadas}) == 1


EU = {"email": "eu@example.com", "self": True}
OUTRO = {"email": "outro@example.com"}


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        ({"creator": EU, "organizer": EU}, False),
        ({"creator": OUTRO, "organizer": OUTRO}, True),
        ({"creator": OUTRO, "organizer": EU}, True),
        ({"creator": EU, "organizer": OUTRO}, True),
        ({"creator": EU}, True),
        ({}, True),
        ({"creator": EU, "organizer": EU, "eventType": "fromGmail"}, True),
        ({"creator": EU, "organizer": EU, "guestsCanModify": True}, True),
    ],
)
def test_evento_de_terceiros(campos, esperado):
    assert google_agenda._formatar_evento({**_itens(0, 1)[0], **campos})["de_terceiros"] is esperado


def test_criar_evento_envia_corpo_correto_e_retorna_evento_criado(monkeypatch):
    _configurar_credenciais(monkeypatch)
    eventos_fake = FakeEventos()
    monkeypatch.setattr(google_agenda, "_servico", lambda: FakeServico(eventos_fake))

    resultado = google_agenda.criar_evento(
        "Dentista", datetime(2026, 8, 10, 14, 0), datetime(2026, 8, 10, 15, 0), "Consulta de rotina"
    )

    calendar_id, corpo = eventos_fake.chamadas_insert[0]
    assert calendar_id == "primary"
    assert corpo["summary"] == "Dentista"
    assert corpo["description"] == "Consulta de rotina"
    assert corpo["start"]["dateTime"] == datetime(2026, 8, 10, 14, 0).isoformat()
    assert corpo["end"]["dateTime"] == datetime(2026, 8, 10, 15, 0).isoformat()
    assert resultado["id"] == "evt123"
    assert resultado["titulo"] == "Dentista"


def test_remover_evento_chama_delete_com_id_correto_e_guarda_o_evento_para_desfazer(monkeypatch):
    _configurar_credenciais(monkeypatch)
    monkeypatch.setattr(google_agenda, "mudancas", deque())
    eventos_fake = FakeEventos()
    monkeypatch.setattr(google_agenda, "_servico", lambda: FakeServico(eventos_fake))

    google_agenda.remover_evento("evt123")

    assert eventos_fake.chamadas_delete == [("primary", "evt123")]
    [mudanca] = google_agenda.mudancas
    assert (mudanca["antes"], mudanca["depois"]) == ({"id": "evt123", "summary": "Dentista"}, None)


def test_remover_evento_que_o_google_recusa_apagar_nao_fica_anotado(monkeypatch):
    eventos_fake = FakeEventos()
    eventos_fake.delete = lambda **_: (_ for _ in ()).throw(RuntimeError("recusado"))
    monkeypatch.setattr(google_agenda, "_servico", lambda: FakeServico(eventos_fake))
    monkeypatch.setattr(google_agenda, "mudancas", deque())

    with pytest.raises(RuntimeError):
        google_agenda.remover_evento("evt123")
    assert not google_agenda.mudancas


def test_criar_evento_sem_credenciais_configuradas(monkeypatch):
    monkeypatch.setattr(google_agenda.config, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(google_agenda.config, "GOOGLE_CLIENT_SECRET", "")
    monkeypatch.setattr(google_agenda.config, "GOOGLE_REFRESH_TOKEN", "")

    with pytest.raises(google_agenda.GoogleAgendaError):
        google_agenda.criar_evento("Dentista", datetime(2026, 8, 10, 14, 0), datetime(2026, 8, 10, 15, 0))
