"""Previsao do tempo de hoje pela Open-Meteo: gratuita para uso nao comercial, sem chave.

A licenca (CC BY 4.0) pede um link para https://open-meteo.com/ ao lado dos dados: ele fica no cartao da tela.
As coordenadas so existem em variavel de ambiente. Nunca vao para o log, nem dentro da mensagem de um erro.
"""

from datetime import date

import httpx

from backend import config

URL = "https://api.open-meteo.com/v1/forecast"
TEMPO_LIMITE = 4.0

# Codigos WMO que a Open-Meteo devolve em weather_code: o tempo mais severo do dia.
_FRASES = {
    "Céu aberto": (0, 1),
    "Sol entre nuvens": (2,),
    "Céu nublado": (3,),
    "Neblina em parte do dia": (45, 48),
    "Garoa em algum momento": (51, 53, 55, 56, 57),
    "Chuva em algum momento": (61, 63, 65, 66, 67, 80, 81, 82),
    "Neve em algum momento": (71, 73, 75, 77, 85, 86),
    "Pode ter temporal": (95, 96, 97, 99),
}
_FRASE_POR_CODIGO = {codigo: frase for frase, codigos in _FRASES.items() for codigo in codigos}


def configurado() -> bool:
    return bool(config.KORA_CLIMA_LATITUDE and config.KORA_CLIMA_LONGITUDE)


def _coordenada(texto: str, limite: int) -> float:
    try:
        valor = float(texto.replace(",", "."))
    except ValueError:
        valor = None
    if valor is None or not -limite <= valor <= limite:
        # Sem o valor na mensagem (e sem o erro original, que o traz).
        raise ValueError("Coordenada do clima invalida") from None
    # Uma casa decimal da uns 11 km: basta para a previsao e nao diz onde a pessoa mora.
    return round(valor, 1)


def de_hoje(dia: date) -> dict:
    """{"minima", "maxima", "chuva", "frase"}, em graus Celsius e %; `chuva` e None se nao houver previsao dela."""
    resposta = httpx.get(
        URL,
        params={
            "latitude": _coordenada(config.KORA_CLIMA_LATITUDE, 90),
            "longitude": _coordenada(config.KORA_CLIMA_LONGITUDE, 180),
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "America/Sao_Paulo",
            "forecast_days": 1,
        },
        timeout=TEMPO_LIMITE,
    )
    resposta.raise_for_status()
    previsao = resposta.json()["daily"]
    if previsao["time"][0] != dia.isoformat():
        raise ValueError("A previsao recebida nao e a de hoje")
    chuva = previsao["precipitation_probability_max"][0]
    return {
        "minima": round(previsao["temperature_2m_min"][0]),
        "maxima": round(previsao["temperature_2m_max"][0]),
        "chuva": None if chuva is None else round(chuva),
        "frase": _FRASE_POR_CODIGO.get(previsao["weather_code"][0], ""),
    }
