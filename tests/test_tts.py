import asyncio

import pytest

from backend.voice import tts


class FakeCommunicate:
    def __init__(self, texto, voz):
        self.texto = texto
        self.voz = voz

    async def stream(self):
        yield {"type": "audio", "data": b"abc"}
        yield {"type": "SentenceBoundary", "data": b"ignorar"}
        yield {"type": "audio", "data": b"def"}


def test_sintetizar_concatena_apenas_chunks_de_audio(monkeypatch):
    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeCommunicate)

    audio = asyncio.run(tts.sintetizar("ola, eu sou a kora"))

    assert audio == b"abcdef"


def test_sintetizar_usa_voz_informada(monkeypatch):
    instancias = []

    class FakeCommunicateRegistrado(FakeCommunicate):
        def __init__(self, texto, voz):
            super().__init__(texto, voz)
            instancias.append((texto, voz))

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeCommunicateRegistrado)

    asyncio.run(tts.sintetizar("oi", voz="pt-BR-AntonioNeural"))

    assert instancias == [("oi", "pt-BR-AntonioNeural")]


def test_sintetizar_usa_voz_padrao_por_padrao(monkeypatch):
    instancias = []

    class FakeCommunicateRegistrado(FakeCommunicate):
        def __init__(self, texto, voz):
            super().__init__(texto, voz)
            instancias.append((texto, voz))

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeCommunicateRegistrado)

    asyncio.run(tts.sintetizar("oi"))

    assert instancias == [("oi", tts.VOZ_PADRAO)]


@pytest.mark.parametrize(
    ("markdown", "fala"),
    [
        ("## Agenda\n\n- **Dentista** as 14h\n- `ler_nota`", "Agenda\n\nDentista as 14h\nler_nota"),
        ("Veja [a nota](https://exemplo.com/x) agora", "Veja a nota agora"),
        ("Antes\n```mermaid\ngraph TD\n```\ndepois", "Antes\n (veja na tela) \ndepois"),
        ("2 * 3 = 6 e 5 - 2 = 3", "2 * 3 = 6 e 5 - 2 = 3"),
        ("arquivo nome_da_nota e *enfase*", "arquivo nome_da_nota e enfase"),
    ],
)
def test_limpar_para_fala_tira_a_marcacao(markdown, fala):
    assert tts.limpar_para_fala(markdown) == fala
