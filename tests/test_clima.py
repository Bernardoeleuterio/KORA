from datetime import date

import httpx
import pytest

from backend import config
from backend.brain import clima

DIA = date(2026, 8, 10)


def _previsao(**troca):
    return {
        "time": ["2026-08-10"],
        "weather_code": [63],
        "temperature_2m_max": [27.6],
        "temperature_2m_min": [18.2],
        "precipitation_probability_max": [80],
        **troca,
    }


@pytest.fixture
def pedidos(monkeypatch):
    monkeypatch.setattr(config, "KORA_CLIMA_LATITUDE", "-10.1234")
    monkeypatch.setattr(config, "KORA_CLIMA_LONGITUDE", "-20,5678")
    feitos = []

    def responder(corpo, status=200):
        def get(url, params, timeout):
            feitos.append((url, params, timeout))
            return httpx.Response(status, json=corpo, request=httpx.Request("GET", url))

        monkeypatch.setattr(clima.httpx, "get", get)
        return feitos

    return responder


def test_clima_arredonda_as_coordenadas_e_le_so_o_necessario(pedidos):
    feitos = pedidos({"daily": _previsao()})

    assert clima.de_hoje(DIA) == {"minima": 18, "maxima": 28, "chuva": 80, "frase": "Chuva em algum momento"}
    _, params, timeout = feitos[0]
    assert (params["latitude"], params["longitude"], params["forecast_days"]) == (-10.1, -20.6, 1)
    assert timeout == clima.TEMPO_LIMITE


def test_clima_sem_chance_de_chuva_e_codigo_desconhecido(pedidos):
    pedidos({"daily": _previsao(precipitation_probability_max=[None], weather_code=[None])})

    assert clima.de_hoje(DIA) == {"minima": 18, "maxima": 28, "chuva": None, "frase": ""}


@pytest.mark.parametrize(
    ("corpo", "status"),
    [
        ({"daily": _previsao(time=["2026-08-09"])}, 200),
        ({"daily": _previsao(temperature_2m_max=[None])}, 200),
        ({"error": True, "reason": "x"}, 400),
        ({}, 200),
    ],
)
def test_clima_com_resposta_ruim_da_erro_em_vez_de_inventar(pedidos, corpo, status):
    pedidos(corpo, status)

    with pytest.raises(Exception):
        clima.de_hoje(DIA)


@pytest.mark.parametrize("valor", ["abc", "nan", "inf", "95"])
def test_coordenada_invalida_nao_aparece_no_erro(monkeypatch, valor):
    monkeypatch.setattr(config, "KORA_CLIMA_LATITUDE", valor)
    monkeypatch.setattr(config, "KORA_CLIMA_LONGITUDE", "1")
    monkeypatch.setattr(clima.httpx, "get", lambda *a, **k: pytest.fail("nao deveria pedir"))

    with pytest.raises(ValueError) as erro:
        clima.de_hoje(DIA)
    assert str(erro.value) == "Coordenada do clima invalida"
    assert erro.value.__suppress_context__


def test_clima_so_vale_com_as_duas_coordenadas(monkeypatch):
    monkeypatch.setattr(config, "KORA_CLIMA_LATITUDE", "1")
    monkeypatch.setattr(config, "KORA_CLIMA_LONGITUDE", "")
    assert not clima.configurado()
