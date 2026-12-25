"""Previsao do tempo de hoje pela Open-Meteo: gratuita para uso nao comercial, sem chave.

A licenca (CC BY 4.0) pede um link para https://open-meteo.com/ ao lado dos dados: ele fica no cartao da tela.
As coordenadas so existem em variavel de ambiente. Nunca vao para o log, nem dentro da mensagem de um erro.

A Open-Meteo limita os pedidos por endereco, e o Render divide o dele com muitos outros sites. Quando ela recusa
o servidor, a tela busca a mesma previsao direto (ver `endereco`) e devolve para ser conferida aqui.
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


def _parametros() -> dict:
    return {
        "latitude": _coordenada(config.KORA_CLIMA_LATITUDE, 90),
        "longitude": _coordenada(config.KORA_CLIMA_LONGITUDE, 180),
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "America/Sao_Paulo",
        "forecast_days": 1,
    }


def endereco() -> str | None:
    """Para a tela buscar a previsao. Leva as coordenadas arredondadas: so vai para quem tem o token."""
    try:
        return str(httpx.URL(URL, params=_parametros())) if configurado() else None
    except ValueError:
        return None


def _numero(valor: object, minimo: int, maximo: int) -> int:
    # A comparacao tambem recusa NaN e infinito.
    if isinstance(valor, bool) or not isinstance(valor, int | float) or not minimo <= valor <= maximo:
        raise ValueError("Previsao com um numero invalido")
    return round(valor)


def interpretar(corpo: dict, dia: date) -> dict:
    """{"minima", "maxima", "chuva", "frase"}, em graus Celsius e %; `chuva` e None se nao houver previsao dela."""
    try:
        previsao = {campo: valores[0] for campo, valores in corpo["daily"].items()}
        if previsao["time"] != dia.isoformat():
            raise ValueError("A previsao recebida nao e a de hoje")
        chuva, codigo = previsao["precipitation_probability_max"], previsao["weather_code"]
        return {
            "minima": _numero(previsao["temperature_2m_min"], -90, 60),
            "maxima": _numero(previsao["temperature_2m_max"], -90, 60),
            "chuva": None if chuva is None else _numero(chuva, 0, 100),
            "frase": _FRASE_POR_CODIGO.get(codigo, "") if isinstance(codigo, int) else "",
        }
    except (KeyError, IndexError, TypeError, AttributeError) as erro:
        raise ValueError("Previsao em um formato inesperado") from erro


def de_hoje(dia: date) -> dict:
    resposta = httpx.get(URL, params=_parametros(), timeout=TEMPO_LIMITE)
    resposta.raise_for_status()
    return interpretar(resposta.json(), dia)
