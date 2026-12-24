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


@pytest.mark.parametrize(
    ("texto", "frases"),
    [
        ("", [tts.FALA_SEM_TEXTO]),
        (" \n\n ", [tts.FALA_SEM_TEXTO]),
        ("🎉 👍", [tts.FALA_SEM_TEXTO]),
        ("```python\nx = 1\n```", ["(veja na tela)."]),
        ("Oi!", ["Oi!"]),
        ("Tudo certo! 🎉", ["Tudo certo!"]),
        (
            "Sua reunião com a equipe começa às 14h30. Quer que eu avise a todos os convidados? Posso fazer isso agora!",
            [
                "Sua reunião com a equipe começa às 14h30.",
                "Quer que eu avise a todos os convidados?",
                "Posso fazer isso agora!",
            ],
        ),
        # Frase curta vai junto com a seguinte.
        ("Claro! Sua agenda está livre na parte da manhã.", ["Claro! Sua agenda está livre na parte da manhã."]),
        # Titulo e itens sem ponto ganham um, para nao soarem emendados.
        (
            "## Agenda\n\n- **Dentista** às 14h\n- Mercado\n- Reunião com a equipe de vendas",
            ["Agenda. Dentista às 14h. Mercado. Reunião com a equipe de vendas."],
        ),
        ("1. Abrir o arquivo de configuração\n2. Salvar", ["1. Abrir o arquivo de configuração. 2. Salvar."]),
        ("O texto principal terminou por aqui… Agora vem a segunda parte", [
            "O texto principal terminou por aqui… Agora vem a segunda parte.",
        ]),
    ],
)
def test_dividir_em_frases(texto, frases):
    assert tts.dividir_em_frases(texto) == frases


@pytest.mark.parametrize(
    "frase",
    [
        "A versão 7.4.2 da biblioteca saiu hoje e custa R$ 1.200,50 no total.",
        "O compromisso de amanhã está marcado para 14:30 com o Dr. Paulo e a Sra. Ana.",
        "Leve caneta, caderno, documentos, etc. e chegue quinze minutos antes.",
        "Escolha um nome simples para o projeto novo, p. ex. Aurora ou Horizonte.",
        "O livro que você procurava na estante foi escrito por J. R. R. Tolkien.",
        "Abra o arquivo que fica na pasta principal, main.py ou app.js, e confira.",
        "Eu estava pensando no que você me disse ontem... talvez seja melhor esperar.",
        '"Você já terminou o relatório desta semana?" perguntou ela na reunião.',
    ],
)
def test_dividir_em_frases_nao_corta_no_meio(frase):
    assert tts.dividir_em_frases(frase) == [frase]


def test_dividir_em_frases_corta_em_ponto_seguido_de_maiuscula():
    primeira = "Leve caneta, caderno, documentos, lanche, etc."
    segunda = "Depois me conte como foi."
    assert tts.dividir_em_frases(f"{primeira} {segunda}") == [primeira, segunda]


@pytest.mark.parametrize("texto", ["uma parte da frase comprida, " * 12, "palavra " * 60, "x" * 500, "palavra " * 23])
def test_dividir_em_frases_limita_o_tamanho_sem_perder_texto(texto):
    frases = tts.dividir_em_frases(texto)

    assert len(frases) > 1
    assert all(tts.MINIMO_POR_FRASE <= len(frase) <= tts.MAXIMO_POR_FRASE for frase in frases)
    assert "".join(frases).replace(" ", "").rstrip(".,") == texto.replace(" ", "").rstrip(",")


def test_dividir_em_frases_prefere_cortar_na_virgula():
    assert all(frase.endswith((",", ".")) for frase in tts.dividir_em_frases("uma parte da frase comprida, " * 12))


def test_tirar_silencio_final_corta_so_os_quadros_repetidos_do_fim():
    fala = b"".join(bytes([i]) * tts.BYTES_POR_QUADRO for i in (1, 1, 1, 2, 3))
    silencio = bytes(tts.BYTES_POR_QUADRO)
    ultimo = b"\x09" * tts.BYTES_POR_QUADRO

    assert tts._tirar_silencio_final(fala + silencio * 28 + ultimo) == fala
    assert tts._tirar_silencio_final(fala) == fala
    assert tts._tirar_silencio_final(b"") == b""
