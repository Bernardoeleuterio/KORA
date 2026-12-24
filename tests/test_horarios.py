from datetime import date, datetime, timedelta

import pytest

from backend.brain import horarios
from backend.brain.memoria import FUSO_BRASILIA


def _em(texto):
    return horarios.ler_data_hora(f"2026-08-{texto}")


def _evento(inicio, fim, id_="e", ocupa=True):
    return {"id": id_, "titulo": id_, "inicio": f"2026-08-{inicio}", "fim": f"2026-08-{fim}", "ocupa": ocupa}


def _horas(intervalos):
    return [(f"{i:%d %H:%M}", f"{f:%d %H:%M}") for i, f in intervalos]


ONTEM = _em("01T00:00")


@pytest.mark.parametrize(
    ("inicio", "fim", "esperado"),
    [
        ("10T15:00", "10T16:00", True),
        ("10T15:30", "10T15:45", True),
        ("10T14:00", "10T17:00", True),
        ("10T14:30", "10T15:01", True),
        # Encostado, antes e depois.
        ("10T14:00", "10T15:00", False),
        ("10T16:00", "10T17:00", False),
        ("11T15:00", "11T16:00", False),
        # O mesmo horario escrito em UTC.
        ("10T18:00Z", "10T19:00Z", True),
        ("10T15:00Z", "10T16:00Z", False),
    ],
)
def test_conflito_com_evento_das_15h_as_16h(inicio, fim, esperado):
    evento = _evento("10T15:00:00-03:00", "10T16:00:00-03:00")

    assert bool(horarios.conflitos([evento], _em(inicio), _em(fim))) is esperado


@pytest.mark.parametrize(
    "evento",
    [
        _evento("10", "11"),
        _evento("10T15:00", "10T16:00", ocupa=False),
        # Um lembrete sem duracao nao ocupa tempo.
        _evento("10T15:30", "10T15:30"),
    ],
)
def test_o_que_nao_bloqueia(evento):
    assert horarios.conflitos([evento], _em("10T15:00"), _em("10T16:00")) == []


def test_evento_que_atravessa_a_meia_noite_conflita_nos_dois_dias():
    festa = _evento("10T22:00", "11T02:00")

    assert horarios.conflitos([festa], _em("11T01:00"), _em("11T03:00")) == [festa]
    assert horarios.conflitos([festa], _em("10T23:00"), _em("10T23:30")) == [festa]
    assert horarios.conflitos([festa], _em("11T02:00"), _em("11T03:00")) == []


def test_ignora_o_proprio_evento():
    eventos = [_evento("10T15:00", "10T16:00", "a"), _evento("10T15:30", "10T16:30", "b")]

    assert [e["id"] for e in horarios.conflitos(eventos, _em("10T15:30"), _em("10T16:30"), ignorar_id="a")] == ["b"]


def test_dia_inteiro_vale_do_primeiro_ao_ultimo_dia():
    viagem = _evento("10", "12")

    assert horarios.de_dia_inteiro([viagem], _em("11T23:00"), _em("11T23:59")) == [viagem]
    assert horarios.de_dia_inteiro([viagem], _em("12T00:00"), _em("12T01:00")) == []


def test_intervalos_livres_com_eventos_sobrepostos_e_fora_de_ordem():
    eventos = [
        _evento("10T14:00", "10T15:00"),
        _evento("10T09:00", "10T12:00"),
        _evento("10T10:00", "10T11:00"),
        _evento("10T11:30", "10T13:00"),
        _evento("10T21:00", "11T01:00"),
        _evento("09T22:00", "10T08:30"),
    ]

    livres = horarios.intervalos_livres(eventos, _em("10T08:00"), _em("10T22:00"))

    assert _horas(livres) == [("10 08:30", "10 09:00"), ("10 13:00", "10 14:00"), ("10 15:00", "10 21:00")]


def test_intervalos_livres_nos_extremos():
    assert _horas(horarios.intervalos_livres([], _em("10T08:00"), _em("10T09:00"))) == [("10 08:00", "10 09:00")]
    assert horarios.intervalos_livres([_evento("10T07:00", "10T10:00")], _em("10T08:00"), _em("10T09:00")) == []


def test_sugerir_devolve_a_mesma_duracao_no_mesmo_dia():
    eventos = [_evento("10T15:00", "10T16:00"), _evento("10T16:30", "10T18:00")]

    vagas = horarios.sugerir(eventos, _em("10T15:00"), _em("10T16:00"), ONTEM)

    # Os 30 minutos entre os dois eventos nao bastam.
    assert _horas(vagas) == [("10 18:00", "10 19:00"), ("10 19:00", "10 20:00"), ("10 20:00", "10 21:00")]


def test_sugerir_para_as_22h_mas_vai_ate_a_meia_noite_se_o_pedido_ja_era_tarde():
    tarde = [_evento("10T20:00", "10T21:30")]
    assert horarios.sugerir(tarde, _em("10T20:00"), _em("10T21:00"), ONTEM) == []

    noite = [_evento("10T21:30", "10T22:30")]
    vagas = horarios.sugerir(noite, _em("10T21:30"), _em("10T22:30"), ONTEM)
    assert _horas(vagas) == [("10 22:30", "10 23:30")]


def test_sugerir_nao_oferece_horario_que_ja_passou():
    eventos = [_evento("10T09:00", "10T10:00")]

    vagas = horarios.sugerir(eventos, _em("10T09:00"), _em("10T10:00"), _em("10T18:52"))
    assert _horas(vagas)[0] == ("10 19:00", "10 20:00")
    assert horarios.sugerir(eventos, _em("10T09:00"), _em("10T10:00"), _em("11T08:00")) == []


def test_sugerir_ao_mover_conta_o_proprio_lugar_como_livre():
    eventos = [_evento("10T15:00", "10T16:00", "outro"), _evento("10T16:00", "10T17:00", "este")]

    vagas = horarios.sugerir(eventos, _em("10T15:00"), _em("10T16:00"), ONTEM, ignorar_id="este")
    assert _horas(vagas)[0] == ("10 16:00", "10 17:00")


@pytest.mark.parametrize(
    ("agora", "esperado"), [("14:00", "14:00"), ("14:00:01", "14:15"), ("14:07", "14:15"), ("23:50", "00:00")]
)
def test_arredondar_para_cima(agora, esperado):
    assert f"{horarios.arredondar_para_cima(_em(f'10T{agora}')):%H:%M}" == esperado


def test_livres_por_dia_vira_o_dia_e_respeita_janela_duracao_e_agora():
    eventos = [_evento("10T21:00", "11T09:00"), _evento("11T10:00", "11T21:30"), _evento("12", "13")]
    janela = (timedelta(hours=8), timedelta(hours=22))

    dias = horarios.livres_por_dia(
        eventos, date(2026, 8, 9), date(2026, 8, 12), janela, timedelta(hours=1), _em("10T18:10")
    )

    assert [(dia.day, _horas(livres)) for dia, livres in dias] == [
        (10, [("10 18:15", "10 21:00")]),
        (11, [("11 09:00", "11 10:00")]),
        (12, [("12 08:00", "12 22:00")]),
    ]


def test_livres_por_dia_mostra_evento_de_outro_fuso_no_horario_de_brasilia():
    dias = horarios.livres_por_dia(
        [_evento("10T12:00:00Z", "10T13:00:00Z")],
        date(2026, 8, 10),
        date(2026, 8, 10),
        (timedelta(hours=8), timedelta(hours=11)),
        timedelta(minutes=30),
        ONTEM,
    )
    assert _horas(dias[0][1]) == [("10 08:00", "10 09:00"), ("10 10:00", "10 11:00")]


COM_HORA = _evento("10T14:00:00-03:00", "10T15:30:00-03:00")
VIAGEM = _evento("10", "13")


@pytest.mark.parametrize(
    ("evento", "novo_inicio", "novo_fim", "esperado"),
    [
        (COM_HORA, "2026-08-11T16:00:00", "", ("2026-08-11T16:00:00-03:00", "2026-08-11T17:30:00-03:00")),
        (COM_HORA, "2026-08-11", "", ("2026-08-11T14:00:00-03:00", "2026-08-11T15:30:00-03:00")),
        (COM_HORA, "2026-08-10T23:00:00", "", ("2026-08-10T23:00:00-03:00", "2026-08-11T00:30:00-03:00")),
        (COM_HORA, "", "2026-08-10T17:00:00", ("2026-08-10T14:00:00-03:00", "2026-08-10T17:00:00-03:00")),
        (COM_HORA, "", "", ("2026-08-10T14:00:00-03:00", "2026-08-10T15:30:00-03:00")),
        (VIAGEM, "2026-08-20", "", ("2026-08-20", "2026-08-23")),
        (VIAGEM, "2026-08-20T00:00:00", "", ("2026-08-20", "2026-08-23")),
        (VIAGEM, "2026-08-20", "2026-08-22", ("2026-08-20", "2026-08-23")),
        (VIAGEM, "2026-08-20", "2026-08-23", ("2026-08-20", "2026-08-23")),
        (VIAGEM, "", "", ("2026-08-10", "2026-08-13")),
    ],
)
def test_novo_horario(evento, novo_inicio, novo_fim, esperado):
    assert horarios.novo_horario(evento, novo_inicio, novo_fim) == esperado


@pytest.mark.parametrize(
    ("evento", "novo_inicio", "novo_fim"),
    [
        (COM_HORA, "2026-08-11T16:00:00", "2026-08-11T15:00:00"),
        (COM_HORA, "2026-08-11T16:00:00", "2026-08-11T16:00:00"),
        (COM_HORA, "2026-08-11", "2026-08-12"),
        (VIAGEM, "2026-08-20T15:00:00", ""),
        (VIAGEM, "2026-08-20", "2026-08-25"),
        (VIAGEM, "", "2026-08-10T18:00:00"),
    ],
)
def test_novo_horario_sem_sentido(evento, novo_inicio, novo_fim):
    with pytest.raises(horarios.HorarioInvalido):
        horarios.novo_horario(evento, novo_inicio, novo_fim)


def test_textos():
    dia = date(2026, 8, 10)
    assert horarios.periodo_falado(_em("10T15:00"), _em("10T16:30"), dia) == "das 15h às 16h30"
    assert horarios.periodo_falado(_em("10T22:00"), _em("11T02:00"), dia) == "de 10/08 às 22h até 11/08 às 2h"
    assert horarios.periodo_por_extenso(VIAGEM) == "10/08/2026 até 12/08/2026"
    assert horarios.periodo_por_extenso(_evento("10", "11")) == "10/08/2026"
    assert horarios.ler_data_hora("2026-08-10T15:00") == datetime(2026, 8, 10, 15, tzinfo=FUSO_BRASILIA)
