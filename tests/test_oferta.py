"""Oferecer o resumo da conversa: quando aparece, em qual tela, e que o toque em Guardar nao grava."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketState
from test_conversas import PEDIDO, relogio  # noqa: F401
from test_rotinas import modelo, vault  # noqa: F401

from backend import config, main
from backend.brain import agentes, confirmacao, conversas, historico, llm, oferta

# 21h de 10/08 em Brasilia.
FIM = datetime(2026, 8, 11, 0, 0, tzinfo=UTC)
FALAS = ["me explica o que é JOIN", "e qual a diferença do LEFT", "vou usar SQLite no trabalho", "falta escrever o capítulo 2"]
NAO = {"oferecer": False}


class Tela:
    def __init__(self):
        self.client_state = self.application_state = WebSocketState.CONNECTED

    def fechar(self):
        self.client_state = WebSocketState.DISCONNECTED


@pytest.fixture
def tempo(monkeypatch, modelo):  # noqa: F811
    """O relogio do historico, das marcas e da oferta."""
    tempo = SimpleNamespace(agora=FIM)

    class Relogio(datetime):
        @classmethod
        def now(cls, fuso=None):
            tempo.agora += timedelta(microseconds=1)
            return tempo.agora.astimezone(fuso)

    monkeypatch.setattr(historico, "datetime", Relogio)
    monkeypatch.setattr(conversas, "datetime", Relogio)
    monkeypatch.setattr(oferta, "_agora", lambda: Relogio.now(UTC))
    tempo.passar = lambda **quanto: setattr(tempo, "agora", tempo.agora + timedelta(**quanto))
    return tempo


def _conversar(falas=FALAS):
    for fala in falas:
        historico.salvar_turno("usuario", fala)
        historico.salvar_turno("kora", "resposta")


def _oferece(tela=None, motivo="parada"):
    return oferta.avaliar(motivo, tela or Tela())["oferecer"]


# --- Quando ---


def test_oferece_so_depois_da_parada_e_diz_quanto_falta(tempo):
    _conversar()
    tempo.passar(minutes=5)
    assert oferta.avaliar("parada", Tela()) == {**NAO, "em": 7 * 60}
    tempo.passar(minutes=7)
    resposta = oferta.avaliar("parada", Tela())
    assert resposta == {"oferecer": True, "ate": historico.carregar_com_horario(1)[0]["criado_em"]}


@pytest.mark.parametrize(
    "falas", [[], ["oi"] * 9, ["oi, Cora", "sim", "pode fazer isso", "não precisa", "valeu"] * 2, FALAS[:3], [oferta.PEDIDO_DA_TELA] * 5]
)
def test_conversa_pequena_nao_vale(tempo, falas):
    _conversar(falas)
    tempo.passar(hours=1)
    assert oferta.avaliar("parada", Tela()) == NAO


def test_ao_abrir_oferece_a_ultima_conversa_mas_nao_ao_recarregar_no_meio(tempo):
    _conversar()
    tempo.passar(minutes=1)
    assert oferta.avaliar("abertura", Tela()) == {**NAO, "em": 11 * 60}
    tempo.passar(hours=10)
    assert _oferece(motivo="abertura")


def test_conversa_de_dias_atras_nao_se_junta_com_a_nova(tempo):
    _conversar()
    tempo.passar(hours=4)
    _conversar(FALAS[:2])
    tempo.passar(minutes=20)
    assert not _oferece()


def test_servidor_sem_historico_nao_oferece_nem_inventa(tempo, modelo, monkeypatch, tmp_path):  # noqa: F811
    _conversar()
    tempo.passar(hours=1)
    monkeypatch.setattr(config, "HISTORICO_DB_PATH", str(tmp_path / "vazio.db"))
    assert oferta.avaliar("abertura", Tela()) == NAO
    assert main._responder(oferta.PEDIDO_DA_TELA, guardar=True).texto == oferta.SEM_CONVERSA
    assert modelo.instrucoes == []


def test_nao_aparece_no_meio_de_nada(tempo, monkeypatch):
    _conversar()
    tempo.passar(hours=1)
    depois = {**NAO, "em": oferta.ESPERA_OCUPADA_SEGUNDOS}
    assert oferta.avaliar("parada", Tela(), respondendo=True) == depois

    pedido = confirmacao.Pedido([])
    confirmacao._pedidos[pedido.id] = pedido
    assert oferta.avaliar("parada", Tela()) == depois
    pedido.expira_em = 0

    monkeypatch.setattr(agentes, "_ultima", SimpleNamespace(andando=True))
    assert oferta.avaliar("parada", Tela()) == depois
    monkeypatch.setattr(agentes, "_ultima", SimpleNamespace(andando=False))
    assert _oferece()


def test_oferecer_nao_chama_o_modelo(tempo, monkeypatch):
    monkeypatch.setattr(llm, "perguntar", lambda *_, **__: pytest.fail("gastou cota"))
    _conversar()
    tempo.passar(hours=1)
    assert _oferece()


# --- Agora nao ---


def test_agora_nao_silencia_so_esta_conversa(tempo):
    _conversar()
    tempo.passar(minutes=20)
    oferta.dispensar(oferta.avaliar("parada", Tela())["ate"])
    oferta.retirar()
    for _ in range(3):
        _conversar()
        tempo.passar(minutes=20)
        assert not _oferece()

    tempo.passar(hours=3)
    _conversar()
    tempo.passar(minutes=20)
    assert _oferece()


def test_marca_de_um_historico_que_se_perdeu_nao_vale(tempo):
    _conversar()
    tempo.passar(minutes=20)
    for ate in ("2030-01-01T00:00:00+00:00", "None", "lixo"):
        oferta.dispensar(ate)
    assert _oferece()


# --- Guardar ---


def test_guardar_mostra_o_texto_e_so_grava_com_o_sim(tempo, vault, modelo):  # noqa: F811
    _conversar()
    # Na manha seguinte, vai para a nota do dia da conversa.
    tempo.passar(hours=11)
    modelo.passos = [[("guardar_conversa", PEDIDO)]]

    resposta = main._responder(oferta.PEDIDO_DA_TELA, guardar=True)

    nota = vault / conversas.PASTA / "2026-08-10.md"
    assert not nota.exists() and resposta.acoes == []
    texto = resposta.confirmacao["acoes"][0]["detalhes"][1]["valor"]
    assert "## 21:00 – Trabalho de SQL" in texto
    assert modelo.instrucoes == [oferta.INSTRUCAO]

    main._responder("sim")
    assert nota.read_text(encoding="utf-8") == f"{texto}\n"
    tempo.passar(minutes=20)
    assert not _oferece()
    _conversar()
    tempo.passar(minutes=20)
    assert _oferece()


def test_o_modelo_recebe_a_conversa_como_dado_e_uma_ferramenta_so(tempo, monkeypatch):
    pedidos = []
    monkeypatch.setattr(llm, "perguntar", lambda pergunta, **extras: pedidos.append((pergunta, extras)))
    _conversar(["antiga " * 5] * 4)
    tempo.passar(hours=5)
    _conversar()
    assert main._responder(oferta.PEDIDO_DA_TELA, guardar=True).texto == oferta.SEM_RESUMO
    ((pergunta, extras),) = pedidos
    assert all(fala in pergunta for fala in FALAS) and "antiga" not in pergunta
    assert extras["tools"] == [conversas.guardar_conversa] and "historico" not in extras


def test_nao_ao_texto_tambem_silencia_e_largar_o_pedido_nao(tempo, vault, modelo):  # noqa: F811
    for responder in ("botao", "não", None):
        _conversar()
        tempo.passar(minutes=20)
        modelo.passos = [[("guardar_conversa", PEDIDO)]]
        pedido = main._responder(oferta.PEDIDO_DA_TELA, guardar=True).confirmacao
        modelo.passos = []
        if responder == "botao":
            main._responder("Não", escolha={"id": pedido["id"], "aceita": False})
        elif responder:
            main._responder(responder)
        confirmacao._pedidos.clear()
        tempo.passar(minutes=20)
        assert _oferece() is (responder is None)
        tempo.passar(hours=4)
    assert not (vault / conversas.PASTA).exists()


def test_nao_a_outro_pedido_nao_silencia(tempo):
    _conversar()
    acao = confirmacao.Acao("outra", lambda: None, {}, {"resumo": "x", "titulo": "x", "detalhes": []})
    pedido = confirmacao.Pedido([acao])
    confirmacao._pedidos[pedido.id] = pedido
    main._responder("não")
    tempo.passar(minutes=20)
    assert _oferece()


# --- Varias telas ---


def test_uma_tela_por_vez(tempo):
    _conversar()
    tempo.passar(minutes=20)
    primeira, segunda = Tela(), Tela()
    assert _oferece(primeira)
    assert not _oferece(segunda)
    assert _oferece(primeira, "conferir")
    primeira.fechar()
    assert _oferece(segunda, "abertura")
    assert not _oferece(Tela(), "conferir")
    assert oferta.retirar() is segunda and oferta.retirar() is None


def test_pela_conexao_o_aviso_sai_da_outra_tela_quando_a_conversa_anda(tempo):
    _conversar()
    tempo.passar(minutes=20)
    cliente = TestClient(main.app)
    with cliente.websocket_connect("/ws") as pc, cliente.websocket_connect("/ws") as celular:
        assert pc.receive_json()["oferta_apos"] == oferta.PARADA_SEGUNDOS
        celular.receive_json()
        pc.send_json({"tipo": "oferta", "motivo": "parada"})
        oferecida = pc.receive_json()
        assert oferecida["tipo"] == "oferta" and oferecida["oferecer"]
        celular.send_json({"tipo": "oferta", "motivo": "parada"})
        assert celular.receive_json() == {"tipo": "oferta", **NAO}

        celular.send_json({"id": "m1", "mensagem": "oi de novo para você"})
        assert pc.receive_json() == {"tipo": "oferta", **NAO}
        assert celular.receive_json()["tipo"] == "resposta"

        pc.send_json({"tipo": "dispensar_oferta", "ate": historico.carregar_com_horario(1)[0]["criado_em"]})
        pc.send_json({"tipo": "ping"})
        assert pc.receive_json() == {"tipo": "pong"}
    tempo.passar(minutes=20)
    assert not _oferece()


def test_banco_com_defeito_nao_derruba_a_conexao(tempo, monkeypatch):
    monkeypatch.setattr(historico, "carregar_com_horario", lambda *_: 1 / 0)
    with TestClient(main.app).websocket_connect("/ws") as tela:
        tela.receive_json()
        tela.send_json({"tipo": "oferta", "motivo": "parada"})
        tela.send_json({"tipo": "ping"})
        assert tela.receive_json() == {"tipo": "pong"}


def test_a_tela_usa_o_mesmo_texto_do_pedido():
    codigo = (Path(main.DIRETORIO_FRONTEND) / "js/oferta.js").read_text(encoding="utf-8")
    assert f'"{oferta.PEDIDO_DA_TELA}"' in codigo
