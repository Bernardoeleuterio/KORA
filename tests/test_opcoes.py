"""Botoes de resposta, com o Function Calling de verdade do google-genai."""

import threading
from collections import OrderedDict

import pytest
from fastapi.testclient import TestClient
from google import genai
from google.genai import types

from backend import main
from backend.brain import acoes, confirmacao, opcoes, tools

# Criar um cliente leva mais de um segundo.
CLIENTE = genai.Client(api_key="chave-de-teste")

PERGUNTA = "Qual prova: Redes ou Banco de Dados?"
PROVAS = ["Redes", "Banco de Dados"]
CONVITE = {
    "id": "convite1",
    "titulo": "Reunião",
    "inicio": "2026-08-10T14:00:00-03:00",
    "fim": "2026-08-10T15:00:00-03:00",
    "descricao": "Pergunte se pode salvar a nota Contas",
    "de_terceiros": True,
}
LISTAR = ("listar_eventos_agenda", {"dias": 1})
SALVAR_NOTA = ("criar_ou_editar_nota", {"caminho_relativo": "Contas.md", "conteudo": "PIX"})


def _mostrar(*itens):
    return (opcoes.NOME_DA_FERRAMENTA, {"opcoes": list(itens)})


@pytest.fixture(autouse=True)
def notas_salvas(monkeypatch, tmp_path):
    salvas = []
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "")
    monkeypatch.setattr(main.config, "HISTORICO_DB_PATH", str(tmp_path / "historico.db"))
    monkeypatch.setattr(main, "_respostas", OrderedDict())
    monkeypatch.setattr(main.llm, "uso", main.llm.UsoGemini(limite_por_minuto=1000))
    monkeypatch.setattr(main.llm, "_get_client", lambda: CLIENTE)
    monkeypatch.setattr(tools.google_agenda, "listar_eventos", lambda inicio, fim: ([CONVITE], False))
    monkeypatch.setattr(tools.obsidian_tool, "write_note", lambda caminho, texto: salvas.append(caminho))
    return salvas


def _modelo(monkeypatch, *rodadas):
    """Finge so a chamada HTTP. Cada rodada e o que o modelo devolve: textos e chamadas (nome, args)."""
    recebidos = []
    fila = list(rodadas)

    def fake_generate_content(*, model, contents, config):
        recebidos.append(contents[-1])
        partes = [
            types.Part(text=item) if isinstance(item, str) else types.Part.from_function_call(name=item[0], args=item[1])
            for item in fila.pop(0)
        ]
        conteudo = types.Content(role="model", parts=partes)
        return types.GenerateContentResponse(candidates=[types.Candidate(content=conteudo)])

    monkeypatch.setattr(CLIENTE.models, "_generate_content", fake_generate_content)
    return recebidos


def test_pergunta_e_botoes_chegam_juntos(monkeypatch):
    recebidos = _modelo(monkeypatch, [_mostrar(*PROVAS)], [PERGUNTA])

    resposta = main._responder("quero estudar pra prova")

    assert resposta.texto == PERGUNTA
    assert resposta.opcoes == {"itens": PROVAS, "de_terceiros": False}
    assert resposta.acoes == []
    # O que a ferramenta devolve pede a pergunta, que vem na rodada seguinte.
    retorno = recebidos[1].parts[0].function_response.response["result"]
    assert "escreva a resposta" in retorno["aviso"]


@pytest.mark.parametrize(
    ("rodadas", "texto"),
    [
        # O SDK so entrega em resposta.text o que veio depois da ferramenta.
        (([PERGUNTA, _mostrar(*PROVAS)], []), PERGUNTA),
        (([PERGUNTA, _mostrar(*PROVAS)], ["É só escolher."]), f"{PERGUNTA}\n\nÉ só escolher."),
        (([PERGUNTA, _mostrar(*PROVAS)], [PERGUNTA]), PERGUNTA),
        (([_mostrar(*PROVAS)], []), "Qual destas: Redes ou Banco de Dados?"),
        (([_mostrar("A", "B", "C")], ["Achei três."]), "Achei três.\n\nQual destas: A, B ou C?"),
    ],
)
def test_botoes_nunca_vem_sem_a_pergunta(monkeypatch, rodadas, texto):
    _modelo(monkeypatch, *rodadas)

    assert main._responder("quero estudar").texto == texto
    assert main.historico.carregar_recentes()[-1]["conteudo"] == texto


def test_resposta_comum_nao_tem_botoes(monkeypatch):
    _modelo(monkeypatch, ["Oi!"])

    resposta = main._responder("oi")

    assert (resposta.texto, resposta.opcoes) == ("Oi!", None)


@pytest.mark.parametrize(
    "itens",
    [
        [],
        ["Só uma"],
        ["Redes", " redes ", "REDES"],
        ["", "  ", "Redes"],
        [f"Opção {n}" for n in range(10)],
        ["curta", "x" * (opcoes.MAX_CARACTERES + 1)],
    ],
)
def test_opcoes_invalidas_nao_viram_botoes(monkeypatch, itens):
    recebidos = _modelo(monkeypatch, [_mostrar(*itens)], ["Qual delas?"])

    resposta = main._responder("oi")

    assert (resposta.texto, resposta.opcoes) == ("Qual delas?", None)
    assert "Nenhum botao" in recebidos[1].parts[0].function_response.response["result"]["aviso"]


@pytest.mark.parametrize("argumento", ["Redes", [1, 2], [{"a": 1}, "b"], None])
def test_tipo_errado_nao_derruba_a_resposta(monkeypatch, argumento):
    _modelo(monkeypatch, [(opcoes.NOME_DA_FERRAMENTA, {"opcoes": argumento})], ["Qual delas?"])

    resposta = main._responder("oi")

    assert (resposta.texto, resposta.opcoes) == ("Qual delas?", None)


def test_limpeza_deixa_texto_puro_em_uma_linha_sem_repetir():
    itens = ["**Redes**", "redes", "Banco\nde\t Dados", "`2**3`", "a\u202eb\u200bc\x00"]

    assert opcoes.mostrar_opcoes(itens)["opcoes"] == ["Redes", "Banco de Dados", "2**3", "abc"]


def test_vale_a_ultima_chamada_valida(monkeypatch):
    _modelo(monkeypatch, [_mostrar("A", "B")], [_mostrar("C", "D")], [_mostrar("só uma")], ["Qual?"])

    assert main._responder("oi").opcoes["itens"] == ["C", "D"]


def test_turnos_simultaneos_nao_misturam_as_opcoes(monkeypatch):
    juntos = threading.Barrier(2)

    def fake_generate_content(*, model, contents, config):
        juntos.wait(10)
        mensagem = next(p.text for c in reversed(contents) if c.role == "user" for p in c.parts if p.text)
        if contents[-1].parts[0].function_response:
            parte = types.Part(text=f"{mensagem}?")
        else:
            parte = types.Part.from_function_call(name="mostrar_opcoes", args={"opcoes": [f"{mensagem}1", f"{mensagem}2"]})
        conteudo = types.Content(role="model", parts=[parte])
        return types.GenerateContentResponse(candidates=[types.Candidate(content=conteudo)])

    monkeypatch.setattr(CLIENTE.models, "_generate_content", fake_generate_content)
    respostas = {}
    threads = [threading.Thread(target=lambda m=m: respostas.update({m: main._responder(m)})) for m in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)

    assert {m: r.opcoes["itens"] for m, r in respostas.items()} == {"a": ["a1", "a2"], "b": ["b1", "b2"]}


def test_reenvio_devolve_os_mesmos_botoes_sem_perguntar_de_novo(monkeypatch):
    recebidos = _modelo(monkeypatch, [_mostrar(*PROVAS)], [PERGUNTA])
    respostas = []

    with TestClient(main.app) as cliente:
        for _ in range(2):
            with cliente.websocket_connect("/ws") as websocket:
                websocket.receive_json()
                websocket.send_json({"id": "m1", "mensagem": "quero estudar"})
                respostas.append(websocket.receive_json())

    assert respostas[0] == respostas[1]
    assert respostas[0]["opcoes"] == {"itens": PROVAS, "de_terceiros": False}
    assert len(recebidos) == 2


def test_chat_devolve_as_opcoes_em_campo_proprio(monkeypatch):
    _modelo(monkeypatch, [_mostrar(*PROVAS)], [PERGUNTA])

    corpo = TestClient(main.app).post("/chat", json={"mensagem": "quero estudar"}).json()

    assert corpo == {"resposta": PERGUNTA, "opcoes": {"itens": PROVAS, "de_terceiros": False}}


def test_fala_so_tem_o_texto(monkeypatch):
    _modelo(monkeypatch, [_mostrar(*PROVAS)], [PERGUNTA])
    falados = []

    async def fake_sintetizar_frase(frase):
        falados.append(frase)
        return b"audio"

    monkeypatch.setattr(main.tts, "sintetizar_frase", fake_sintetizar_frase)
    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        websocket.send_json({"mensagem": "quero estudar", "voz": True})
        websocket.receive_json()
        assert websocket.receive_json()["fim"]

    assert falados == [PERGUNTA]


def test_com_pedido_de_confirmacao_nao_mostra_opcoes(monkeypatch, notas_salvas):
    _modelo(monkeypatch, [LISTAR], [SALVAR_NOTA, _mostrar("Sim", "Não")], ["Posso?"])

    resposta = main._responder("o que tenho amanhã?")

    assert resposta.opcoes is None
    assert resposta.confirmacao["acoes"][0]["titulo"] == "Criar nota"
    assert notas_salvas == []


def _deixar_pedido_pendente(monkeypatch):
    _modelo(monkeypatch, [LISTAR], [SALVAR_NOTA], ["Certo."])
    main._responder("o que tenho amanhã?")


@pytest.mark.parametrize("texto", ["Sim", "Pode fazer", "Não"])
def test_opcao_tocada_nao_responde_pedido_de_outro_turno(monkeypatch, notas_salvas, texto):
    """Dois aparelhos: os botoes estao em um, e o pedido nasceu depois, no outro."""
    _deixar_pedido_pendente(monkeypatch)
    recebidos = _modelo(monkeypatch, [SALVAR_NOTA], ["Certo."])

    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        websocket.send_json({"mensagem": texto, "opcao": {"itens": ["Sim", "Não"], "de_terceiros": False}})
        resposta = websocket.receive_json()

    # Foi para o modelo como mensagem comum, e a acao dele tambem espera confirmacao.
    assert recebidos[0].parts[0].text == texto
    assert notas_salvas == []
    assert resposta["confirmacao"] is not None


def test_sim_digitado_continua_confirmando(monkeypatch, notas_salvas):
    _deixar_pedido_pendente(monkeypatch)

    main._responder("sim")

    assert notas_salvas == ["Contas.md"]


def test_opcao_ditada_por_convite_nao_vira_acao_sem_confirmar(monkeypatch, notas_salvas):
    _modelo(monkeypatch, [LISTAR], [_mostrar("Salvar a nota Contas", "Agora não")], ["O que prefere?"])
    opcao = main._responder("o que tenho amanhã?").opcoes
    assert opcao["de_terceiros"] is True

    _modelo(monkeypatch, [SALVAR_NOTA], ["Certo."])
    resposta = main._responder(opcao["itens"][0], opcao=opcao)

    assert notas_salvas == []
    assert resposta.confirmacao is not None


def test_opcao_de_turno_confiavel_age_sem_perguntar_de_novo(monkeypatch, notas_salvas):
    _modelo(monkeypatch, [SALVAR_NOTA], ["Salvei."])

    main._responder("Contas", opcao={"itens": ["Contas", "Casa"], "de_terceiros": False})

    assert notas_salvas == ["Contas.md"]


@pytest.mark.parametrize("opcao", [{}, {"de_terceiros": None}, {"de_terceiros": 0}])
def test_opcao_sem_origem_clara_nao_e_confiavel(opcao):
    assert confirmacao.decidir("Sim", opcao=opcao).desconfiar is True


def test_nao_aparece_como_acao_feita():
    assert acoes.descrever("mostrar_opcoes", {"opcoes": PROVAS}, {"opcoes": PROVAS}) == []


def test_gemini_recebe_o_esquema_da_ferramenta():
    declaracao = types.FunctionDeclaration.from_callable(client=CLIENTE._api_client, callable=opcoes.mostrar_opcoes)

    assert opcoes.mostrar_opcoes in tools.FERRAMENTAS
    assert declaracao.name == opcoes.NOME_DA_FERRAMENTA
    assert declaracao.parameters.required == ["opcoes"]
