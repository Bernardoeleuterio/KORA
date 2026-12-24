import threading
from collections import OrderedDict

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import main
from backend.brain import llm


class FakeResponse:
    def __init__(self, text):
        self.text = text


def _fake_perguntar(monkeypatch, texto):
    monkeypatch.setattr(main.llm, "perguntar", lambda mensagem, tools=None, historico=None: FakeResponse(texto))


@pytest.fixture(autouse=True)
def sem_token_de_acesso_por_padrao(monkeypatch):
    """Torna os testes independentes do KORA_ACCESS_TOKEN configurado no .env real."""
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "")


@pytest.fixture(autouse=True)
def banco_de_historico_isolado(monkeypatch, tmp_path):
    """Evita que os testes leiam/escrevam no banco de historico real do projeto."""
    monkeypatch.setattr(main.config, "HISTORICO_DB_PATH", str(tmp_path / "teste_historico.db"))


@pytest.fixture(autouse=True)
def sem_respostas_guardadas(monkeypatch):
    monkeypatch.setattr(main, "_respostas", OrderedDict())


def test_health():
    cliente = TestClient(main.app)

    resposta = cliente.get("/health")

    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok"}


def test_chat_retorna_resposta_do_gemini(monkeypatch):
    chamadas = []

    def fake_perguntar(mensagem, tools=None, historico=None):
        chamadas.append((mensagem, tools, historico))
        return FakeResponse("resposta de teste")

    monkeypatch.setattr(main.llm, "perguntar", fake_perguntar)

    cliente = TestClient(main.app)
    resposta = cliente.post("/chat", json={"mensagem": "ola kora"})

    assert resposta.status_code == 200
    assert resposta.json() == {"resposta": "resposta de teste", "opcoes": None}
    assert chamadas == [("ola kora", main.tools.FERRAMENTAS, [])]

    turnos_salvos = main.historico.carregar_recentes()
    assert turnos_salvos == [
        {"papel": "usuario", "conteudo": "ola kora"},
        {"papel": "kora", "conteudo": "resposta de teste"},
    ]


def test_chat_valida_corpo_da_requisicao():
    cliente = TestClient(main.app)

    resposta = cliente.post("/chat", json={})

    assert resposta.status_code == 422


def test_frontend_index_e_arquivos_estaticos_servidos():
    cliente = TestClient(main.app)

    pagina = cliente.get("/")
    assert pagina.status_code == 200
    assert "KORA" in pagina.text

    script = cliente.get("/js/app.js")
    assert script.status_code == 200
    assert "WebSocket" in script.text
    assert "webkitSpeechRecognition" in script.text
    assert "botao-voz" in script.text
    assert "kora_token" in script.text

    visualizador = cliente.get("/js/visualizer.js")
    assert visualizador.status_code == 200
    assert "OrbeVisualizer" in visualizador.text

    estilos = cliente.get("/css/styles.css")
    assert estilos.status_code == 200
    assert "--cor-neon" in estilos.text

    assert "manifest.json" in pagina.text
    manifesto = cliente.get("/manifest.json")
    assert manifesto.status_code == 200
    assert manifesto.json()["name"] == "KORA"
    assert manifesto.json()["display"] == "standalone"

    service_worker = cliente.get("/sw.js")
    assert service_worker.status_code == 200
    assert "addEventListener" in service_worker.text

    icone = cliente.get("/icons/icon-192.png")
    assert icone.status_code == 200
    assert icone.headers["content-type"] == "image/png"


def _conversar(websocket, mensagem="oi", **extras):
    websocket.send_json({"mensagem": mensagem, **extras})
    return websocket.receive_json()


def test_websocket_responde_com_as_ferramentas(monkeypatch):
    chamadas = []

    def fake_perguntar(mensagem, tools=None, historico=None):
        chamadas.append((mensagem, tools, historico))
        return FakeResponse("Ola mundo")

    monkeypatch.setattr(main.llm, "perguntar", fake_perguntar)

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        assert websocket.receive_json() == {"tipo": "ola", "servidor": main.ID_SERVIDOR}
        resposta = _conversar(websocket, id="m1")

    assert chamadas == [("oi", main.tools.FERRAMENTAS, [])]
    assert resposta == {"tipo": "resposta", "id": "m1", "texto": "Ola mundo", "acoes": [], "aviso": None, "confirmacao": None, "opcoes": None}
    assert main.historico.carregar_recentes() == [
        {"papel": "usuario", "conteudo": "oi"},
        {"papel": "kora", "conteudo": "Ola mundo"},
    ]


def test_websocket_resposta_sem_texto_vira_aviso(monkeypatch):
    _fake_perguntar(monkeypatch, None)

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        assert _conversar(websocket)["texto"] == main.RESPOSTA_VAZIA


def test_websocket_avisa_quando_a_resposta_nao_teve_ferramentas(monkeypatch):
    resposta = FakeResponse("Ola")
    resposta.sem_ferramentas = True
    monkeypatch.setattr(main.llm, "perguntar", lambda *args, **kwargs: resposta)

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        assert _conversar(websocket)["aviso"] == main.AVISO_SEM_FERRAMENTAS


def test_websocket_avisa_erro_sem_derrubar_a_conexao(monkeypatch):
    def fake_perguntar_com_erro(mensagem, tools=None, historico=None):
        raise RuntimeError("cota da API excedida")

    monkeypatch.setattr(main.llm, "perguntar", fake_perguntar_com_erro)

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        assert _conversar(websocket, id="m1") == {"tipo": "erro", "id": "m1", "mensagem": "cota da API excedida"}

        _fake_perguntar(monkeypatch, "tudo bem agora")
        assert _conversar(websocket, "oi de novo")["texto"] == "tudo bem agora"


def test_websocket_reenvio_apos_queda_nao_repete_a_acao(monkeypatch):
    chamadas = []
    liberar = threading.Event()

    def fake_perguntar(mensagem, tools=None, historico=None):
        chamadas.append(mensagem)
        assert liberar.wait(10)
        return FakeResponse("Evento criado")

    monkeypatch.setattr(main.llm, "perguntar", fake_perguntar)

    with TestClient(main.app) as cliente:
        with cliente.websocket_connect("/ws") as websocket:
            websocket.receive_json()
            websocket.send_json({"id": "m1", "mensagem": "crie o evento"})
            websocket.send_json({"tipo": "ping"})
            # O servidor continua atendendo enquanto a resposta esta a caminho.
            assert websocket.receive_json() == {"tipo": "pong"}

        with cliente.websocket_connect("/ws") as websocket:
            websocket.receive_json()
            websocket.send_json({"id": "m1", "mensagem": "crie o evento"})
            liberar.set()
            assert websocket.receive_json()["texto"] == "Evento criado"

    assert chamadas == ["crie o evento"]


def test_websocket_envia_audio_quando_voz_e_pedida(monkeypatch):
    _fake_perguntar(monkeypatch, "Ola mundo")
    chamadas_tts = []

    async def fake_sintetizar(texto):
        chamadas_tts.append(texto)
        return b"audio-fake"

    monkeypatch.setattr(main.tts, "sintetizar", fake_sintetizar)

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        assert _conversar(websocket, voz=True)["texto"] == "Ola mundo"
        assert websocket.receive_bytes() == b"audio-fake"

    assert chamadas_tts == ["Ola mundo"]


def test_websocket_falha_na_voz_nao_perde_a_resposta_nem_mostra_erro_tecnico(monkeypatch):
    _fake_perguntar(monkeypatch, "Ola")

    async def fake_sintetizar(texto):
        raise RuntimeError("403, url='wss://servico/interno'")

    monkeypatch.setattr(main.tts, "sintetizar", fake_sintetizar)

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        assert _conversar(websocket, voz=True)["texto"] == "Ola"
        aviso = websocket.receive_json()

    assert aviso == {"tipo": "aviso", "mensagem": "Não consegui gerar a voz desta resposta."}


def test_websocket_nao_sintetiza_audio_sem_pedido_de_voz(monkeypatch):
    _fake_perguntar(monkeypatch, "Ola")

    async def tts_nao_deveria_ser_chamado(texto):
        raise AssertionError("tts.sintetizar nao deveria ser chamado quando voz nao foi pedida")

    monkeypatch.setattr(main.tts, "sintetizar", tts_nao_deveria_ser_chamado)

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        assert _conversar(websocket)["tipo"] == "resposta"
        websocket.send_json({"tipo": "ping"})
        assert websocket.receive_json() == {"tipo": "pong"}


def test_chat_sem_token_e_rejeitado_quando_token_esta_configurado(monkeypatch):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "segredo-teste")

    cliente = TestClient(main.app)
    resposta = cliente.post("/chat", json={"mensagem": "oi"})

    assert resposta.status_code == 401


def test_chat_com_token_errado_e_rejeitado(monkeypatch):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "segredo-teste")

    cliente = TestClient(main.app)
    resposta = cliente.post(
        "/chat", json={"mensagem": "oi"}, headers={"Authorization": "Bearer errado"}
    )

    assert resposta.status_code == 401


def test_chat_com_token_correto_funciona(monkeypatch):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "segredo-teste")
    monkeypatch.setattr(main.llm, "perguntar", lambda mensagem, tools=None, historico=None: FakeResponse("ok"))

    cliente = TestClient(main.app)
    resposta = cliente.post(
        "/chat", json={"mensagem": "oi"}, headers={"Authorization": "Bearer segredo-teste"}
    )

    assert resposta.status_code == 200
    assert resposta.json() == {"resposta": "ok", "opcoes": None}


def test_agente_briefing_sem_token_e_rejeitado_quando_token_esta_configurado(monkeypatch):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "segredo-teste")

    cliente = TestClient(main.app)
    resposta = cliente.post("/agente/briefing")

    assert resposta.status_code == 401


def test_agente_briefing_com_token_correto_gera_e_retorna_o_briefing(monkeypatch):
    chamadas = []
    monkeypatch.setattr(main.briefing, "gerar_briefing", lambda: chamadas.append(1) or "briefing de teste")

    cliente = TestClient(main.app)
    resposta = cliente.post("/agente/briefing")

    assert resposta.status_code == 200
    assert resposta.json() == {"briefing": "briefing de teste", "audio_base64": None}
    assert len(chamadas) == 1


def test_agente_briefing_com_voz_inclui_audio_em_base64(monkeypatch):
    import base64

    monkeypatch.setattr(main.briefing, "gerar_briefing", lambda: "briefing de teste")

    chamadas_tts = []

    async def fake_sintetizar(texto):
        chamadas_tts.append(texto)
        return b"audio-fake"

    monkeypatch.setattr(main.tts, "sintetizar", fake_sintetizar)

    cliente = TestClient(main.app)
    resposta = cliente.post("/agente/briefing?voz=true")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["briefing"] == "briefing de teste"
    assert base64.b64decode(corpo["audio_base64"]) == b"audio-fake"
    assert chamadas_tts == ["briefing de teste"]


def test_websocket_sem_token_e_recusado_quando_token_esta_configurado(monkeypatch):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "segredo-teste")

    cliente = TestClient(main.app)
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with cliente.websocket_connect("/ws") as websocket:
            websocket.receive_json()

    assert excinfo.value.code == status.WS_1008_POLICY_VIOLATION


def test_websocket_com_token_errado_e_recusado(monkeypatch):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "segredo-teste")

    cliente = TestClient(main.app)
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with cliente.websocket_connect("/ws?token=errado") as websocket:
            websocket.receive_json()

    assert excinfo.value.code == status.WS_1008_POLICY_VIOLATION


def test_websocket_com_token_correto_funciona(monkeypatch):
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "segredo-teste")

    _fake_perguntar(monkeypatch, "ok")

    cliente = TestClient(main.app)
    with cliente.websocket_connect("/ws?token=segredo-teste") as websocket:
        assert websocket.receive_json()["tipo"] == "ola"
        assert _conversar(websocket)["texto"] == "ok"
