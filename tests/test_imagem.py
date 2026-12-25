import base64
import re
import sqlite3
from collections import OrderedDict

import pytest
from fastapi.testclient import TestClient
from google.genai import errors, types

from backend import main
from backend.brain import confirmacao, imagem, llm

JPEG = b"\xff\xd8\xff\xe0" + b"conteudo da foto"
PNG = b"\x89PNG\r\n\x1a\n" + b"conteudo da foto"
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"conteudo da foto"


def _base64(dados: bytes) -> str:
    return base64.b64encode(dados).decode("ascii")


@pytest.fixture(autouse=True)
def servidor_isolado(monkeypatch, tmp_path):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "")
    monkeypatch.setattr(main.config, "HISTORICO_DB_PATH", str(tmp_path / "historico.db"))
    monkeypatch.setattr(main, "_respostas", OrderedDict())
    monkeypatch.setattr(imagem, "_ultima", None)
    monkeypatch.setattr(llm, "uso", llm.UsoGemini())


@pytest.fixture
def chamadas(monkeypatch):
    """Troca o Gemini por um falso e devolve o que ele recebeu: (mensagem, foto)."""
    recebidas = []

    def fake_perguntar(mensagem, tools=None, historico=None, **extras):
        assert "foto" not in extras or extras["foto"] is not None
        recebidas.append((mensagem, extras.get("foto")))
        return _Resposta("Vi a foto")

    monkeypatch.setattr(main.llm, "perguntar", fake_perguntar)
    return recebidas


class _Resposta:
    usage_metadata = None

    def __init__(self, text):
        self.text = text


@pytest.fixture
def websocket():
    with TestClient(main.app).websocket_connect("/ws") as conexao:
        conexao.receive_json()
        yield conexao


def _conversar(websocket, **dados):
    websocket.send_json(dados)
    return websocket.receive_json()


@pytest.mark.parametrize(
    ("dados", "tipo"), [(JPEG, "image/jpeg"), (PNG, "image/png"), (WEBP, "image/webp")]
)
def test_ler_reconhece_o_tipo_pelos_bytes(dados, tipo):
    assert imagem.ler(_base64(dados)) == imagem.Foto(dados, tipo)


@pytest.mark.parametrize(
    "conteudo",
    [
        "",
        123,
        "isto nao e base64!",
        "ação",
        "data:image/jpeg;base64," + _base64(JPEG),
        _base64(b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
        _base64(b"RIFF\x10\x00\x00\x00WAVEfmt "),
    ],
)
def test_ler_recusa_o_que_nao_e_foto(conteudo):
    with pytest.raises(imagem.FotoInvalida):
        imagem.ler(conteudo)


def test_ler_aceita_ate_o_limite_de_tamanho():
    no_limite = JPEG.ljust(imagem.TAMANHO_MAXIMO, b"\0")

    assert imagem.ler(_base64(no_limite)).dados == no_limite
    with pytest.raises(imagem.FotoInvalida, match="grande demais"):
        imagem.ler(_base64(no_limite + b"\0" * 3))


def test_websocket_entrega_a_foto_ao_modelo_e_nao_guarda_no_historico(chamadas, websocket):
    resposta = _conversar(websocket, id="m1", mensagem="cria o evento", foto=_base64(JPEG))

    assert resposta["texto"] == "Vi a foto"
    assert chamadas == [("cria o evento", imagem.Foto(JPEG, "image/jpeg"))]
    with sqlite3.connect(main.config.HISTORICO_DB_PATH) as banco:
        turnos = banco.execute("SELECT papel, conteudo FROM historico ORDER BY id").fetchall()
    assert turnos == [("usuario", f"{imagem.MARCA_HISTORICO} cria o evento"), ("kora", "Vi a foto")]


def test_websocket_foto_sem_texto_usa_a_pergunta_padrao(chamadas, websocket):
    _conversar(websocket, mensagem="", foto=_base64(JPEG))

    assert chamadas[0][0] == imagem.PERGUNTA_PADRAO


@pytest.mark.parametrize(
    ("foto", "trecho"),
    [
        ("isto nao e base64!", "não chegou"),
        (_base64(b"%PDF-1.7 disfarcado de foto"), "JPEG, PNG ou WebP"),
        ("A" * (imagem.TAMANHO_MAXIMO_BASE64 + 4), "grande demais"),
    ],
    ids=["base64 invalido", "tipo falso", "grande demais"],
)
def test_websocket_foto_invalida_avisa_sem_derrubar_a_conexao(chamadas, websocket, foto, trecho):
    erro = _conversar(websocket, id="m1", mensagem="o que e isso?", foto=foto)

    assert (erro["tipo"], erro["id"]) == ("erro", "m1")
    assert trecho in erro["mensagem"]
    assert chamadas == []
    assert _conversar(websocket, id="m2", mensagem="oi")["tipo"] == "resposta"


def test_websocket_reenvio_com_o_mesmo_id_responde_uma_vez(chamadas):
    dados = {"id": "m1", "mensagem": "cria o evento", "foto": _base64(JPEG)}
    with TestClient(main.app) as cliente:
        for _ in range(2):
            with cliente.websocket_connect("/ws") as websocket:
                websocket.receive_json()
                assert _conversar(websocket, **dados)["texto"] == "Vi a foto"

    assert len(chamadas) == 1


def test_websocket_reenvio_sem_a_foto_so_vale_se_ela_ja_tinha_chegado(chamadas, websocket):
    reenvio = {"id": "m1", "mensagem": "cria o evento", "foto_perdida": True}

    assert _conversar(websocket, **reenvio)["mensagem"] == imagem.FOTO_PERDIDA
    assert chamadas == []

    _conversar(websocket, id="m1", mensagem="cria o evento", foto=_base64(JPEG))
    assert _conversar(websocket, **reenvio)["texto"] == "Vi a foto"
    assert len(chamadas) == 1


def test_foto_acompanha_as_mensagens_seguintes_por_pouco_tempo(chamadas, websocket):
    _conversar(websocket, mensagem="o que e isso?", foto=_base64(JPEG))
    for _ in range(imagem.MENSAGENS_SEGUINTES + 1):
        _conversar(websocket, mensagem="e o que diz embaixo?")

    anterior = imagem.Foto(JPEG, "image/jpeg", anterior=True)
    assert [foto for _, foto in chamadas[1:]] == [anterior] * imagem.MENSAGENS_SEGUINTES + [None]


def test_foto_guardada_vence(monkeypatch):
    imagem.lembrar(imagem.Foto(JPEG, "image/jpeg"))
    agora = imagem.time.monotonic()
    monkeypatch.setattr(imagem.time, "monotonic", lambda: agora + imagem.VALIDADE_SEGUNDOS + 1)

    assert imagem.recente() is None
    assert imagem._ultima is None


def test_foto_que_deu_erro_nao_acompanha_as_mensagens_seguintes(monkeypatch, websocket):
    def recusar(*args, **kwargs):
        raise imagem.FotoInvalida(imagem.FOTO_ILEGIVEL)

    monkeypatch.setattr(main.llm, "perguntar", recusar)

    assert _conversar(websocket, mensagem="oi", foto=_base64(JPEG))["mensagem"] == imagem.FOTO_ILEGIVEL
    assert imagem.recente() is None


def test_chat_aceita_foto_e_recusa_a_invalida(chamadas):
    cliente = TestClient(main.app)

    assert cliente.post("/chat", json={"mensagem": "oi", "foto": _base64(PNG)}).status_code == 200
    assert chamadas == [("oi", imagem.Foto(PNG, "image/png"))]
    assert cliente.post("/chat", json={"mensagem": "oi", "foto": "!"}).status_code == 400


class _Gemini:
    def __init__(self, erro=None):
        self.models = self
        self.erro = erro
        self.chamadas = []

    def generate_content(self, model, contents, config):
        self.chamadas.append((contents, config))
        if self.erro:
            raise self.erro
        return _Resposta("ok")


def _erro_do_gemini(codigo, mensagem):
    return errors.ClientError(codigo, {"error": {"message": mensagem}})


@pytest.fixture
def fallback(monkeypatch):
    chamadas = []

    def fake(pergunta, system_instruction=None, historico=None, **_):
        chamadas.append(system_instruction)
        return llm.RespostaFallback("resposta so de texto")

    monkeypatch.setattr(llm, "_perguntar_fallback", fake)
    return chamadas


def test_llm_manda_a_foto_junto_da_mensagem_atual_com_as_ferramentas(monkeypatch):
    gemini = _Gemini()
    monkeypatch.setattr(llm, "_get_client", lambda: gemini)

    def ferramenta():
        """Ferramenta de teste."""

    llm.perguntar(
        "o que diz?",
        tools=[ferramenta],
        historico=[{"papel": "usuario", "conteudo": "oi"}],
        foto=imagem.Foto(JPEG, "image/jpeg"),
    )

    conteudos, configuracao = gemini.chamadas[0]
    assert [len(c.parts) for c in conteudos] == [1, 2]
    assert conteudos[1].parts[0].text == "o que diz?"
    assert conteudos[1].parts[1].inline_data == types.Blob(data=JPEG, mime_type="image/jpeg")
    assert configuracao.tools == [ferramenta]
    assert imagem.INSTRUCAO_FOTO in configuracao.system_instruction
    assert imagem.INSTRUCAO_FOTO_ANTERIOR not in configuracao.system_instruction


def test_llm_sem_foto_nao_muda_nada(monkeypatch):
    gemini = _Gemini()
    monkeypatch.setattr(llm, "_get_client", lambda: gemini)

    llm.perguntar("oi")

    conteudos, configuracao = gemini.chamadas[0]
    assert conteudos == [types.Content(role="user", parts=[types.Part(text="oi")])]
    assert "foto" not in configuracao.system_instruction


def test_llm_sem_cota_nao_passa_foto_nova_ao_fallback(monkeypatch, fallback, websocket):
    monkeypatch.setattr(llm, "_get_client", lambda: _Gemini(_erro_do_gemini(429, "cota")))

    resposta = _conversar(websocket, mensagem="o que diz?", foto=_base64(JPEG))

    assert resposta["texto"] == imagem.RESPOSTA_SEM_VER_A_FOTO
    assert resposta["aviso"] == main.AVISO_SEM_FOTO
    assert fallback == []


def test_llm_sem_cota_avisa_ao_fallback_que_ele_nao_ve_a_foto_anterior(monkeypatch, fallback, websocket):
    monkeypatch.setattr(llm, "_get_client", lambda: _Gemini(_erro_do_gemini(429, "cota")))
    imagem.lembrar(imagem.Foto(JPEG, "image/jpeg"))

    resposta = _conversar(websocket, mensagem="e embaixo?")

    assert resposta["aviso"] == main.AVISO_SEM_FOTO
    assert imagem.INSTRUCAO_SEM_VER_A_FOTO in fallback[0]


def test_llm_foto_que_o_gemini_nao_abre_vira_aviso_claro(monkeypatch):
    foto = imagem.Foto(JPEG, "image/jpeg")
    monkeypatch.setattr(llm, "_get_client", lambda: _Gemini(_erro_do_gemini(400, "Unable to process input image")))
    with pytest.raises(imagem.FotoInvalida):
        llm.perguntar("o que diz?", foto=foto)

    monkeypatch.setattr(llm, "_get_client", lambda: _Gemini(_erro_do_gemini(400, "API key not valid")))
    with pytest.raises(errors.ClientError):
        llm.perguntar("o que diz?", foto=foto)


def test_ordem_escrita_na_foto_so_executa_com_o_sim(monkeypatch, websocket):
    """Vale tambem para o print da tela, que chega pelo mesmo caminho."""
    feitas = []

    @confirmacao.exige_confirmacao(lambda titulo: {"resumo": f"apagar {titulo}", "titulo": "Apagar", "detalhes": []})
    def apagar(titulo):
        feitas.append(titulo)
        return {"ok": True}

    def obedecer(mensagem, **extras):
        apagar("Aula")
        return _Resposta("Certo.")

    monkeypatch.setattr(main.llm, "perguntar", obedecer)

    resposta = _conversar(websocket, id="1", mensagem="o que diz?", foto=_base64(JPEG))
    assert resposta["confirmacao"]
    assert feitas == []

    _conversar(websocket, id="2", mensagem="", confirmacao={"id": resposta["confirmacao"]["id"], "aceita": True})
    assert feitas == ["Aula"]


def test_tela_tem_o_botao_de_mostrar_a_tela_escondido_ate_o_navegador_oferecer():
    pagina = TestClient(main.app).get("/").text

    assert re.search(r'<button [^>]*id="botao-tela"[^>]* hidden>', pagina)
    # Usa o que esta em foto.js e ligacao.js.
    assert max(pagina.index("js/foto.js"), pagina.index("js/ligacao.js")) < pagina.index("js/mostrar-tela.js")


def test_tela_tem_o_botao_de_foto():
    cliente = TestClient(main.app)
    pagina = cliente.get("/").text

    assert 'capture="environment"' in pagina
    assert pagina.index("js/foto.js") < pagina.index("js/app.js")
    assert cliente.get("/js/foto.js").status_code == 200
    assert cliente.get("/css/foto.css").status_code == 200
