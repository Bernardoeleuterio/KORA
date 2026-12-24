"""Fila de modelos, com os SDKs de verdade: so o transporte HTTP e falso."""

import json
import threading
import types as tipos
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from google.genai import errors

from backend import main
from backend.brain import confirmacao, imagem, llm, modelos, reserva, tools

PADRAO, SEGUNDO, TERCEIRO = "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash"
LIVRE = "openrouter/free"
FOTO = imagem.Foto(b"\xff\xd8\xff\xe0foto", "image/jpeg")
NOTA = {"caminho_relativo": "Ideia.md", "conteudo": "texto"}


def _gemini(*partes):
    return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": list(partes)}}]})


def _texto(texto):
    return _gemini({"text": texto})


def _chamada(nome, args):
    return _gemini({"functionCall": {"name": nome, "args": args}})


def _erro(codigo, mensagem="falhou", detalhes=(), **cabecalhos):
    corpo = {"error": {"code": codigo, "message": mensagem, "status": "ERRO", "details": list(detalhes)}}
    return httpx.Response(codigo, json=corpo, headers=cabecalhos)


def _openai(texto=None, *chamadas):
    pedidos = [
        {"id": f"c{i}", "type": "function", "function": {"name": nome, "arguments": json.dumps(args)}}
        for i, (nome, args) in enumerate(chamadas)
    ]
    mensagem = {"role": "assistant", "content": texto, **({"tool_calls": pedidos} if pedidos else {})}
    escolha = {"index": 0, "finish_reason": "stop", "message": mensagem}
    return httpx.Response(
        200, json={"id": "x", "object": "chat.completion", "created": 1, "model": "m", "choices": [escolha]}
    )


class Rede:
    """Cada modelo tem uma lista de respostas; a ultima se repete. Uma excecao na lista e levantada."""

    def __init__(self):
        self.respostas = {}
        self.pedidos = []
        self.relogio = 1000.0

    def __setitem__(self, modelo, respostas):
        self.respostas[modelo] = respostas if isinstance(respostas, list) else [respostas]

    @property
    def modelos(self):
        return [modelo for modelo, _, _ in self.pedidos]

    def corpos(self, modelo):
        return [corpo for nome, corpo, _ in self.pedidos if nome == modelo]

    def responder(self, requisicao):
        corpo = json.loads(requisicao.content)
        nome = corpo.get("model") or requisicao.url.path.rsplit("/", 1)[-1].split(":")[0]
        tempo = requisicao.extensions["timeout"]["read"]
        self.pedidos.append((nome, corpo, tempo))
        fila = self.respostas[nome]
        resposta = fila.pop(0) if len(fila) > 1 else fila[0]
        if isinstance(resposta, httpx.TimeoutException):
            self.relogio += tempo
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


@pytest.fixture
def rede(monkeypatch):
    rede = Rede()
    monkeypatch.setattr(httpx, "HTTPTransport", lambda: httpx.MockTransport(rede.responder))
    monkeypatch.setattr(modelos, "time", tipos.SimpleNamespace(monotonic=lambda: rede.relogio))
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _: None)
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm, "uso", llm.UsoGemini(1000))
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "chave-fake")
    monkeypatch.setattr(llm.config, "OPENROUTER_API_KEY", "chave-fake")
    monkeypatch.setattr(llm.config, "MODELOS_RESERVA", [SEGUNDO, TERCEIRO, LIVRE])
    return rede


@pytest.fixture
def cofre(monkeypatch, tmp_path):
    """As gravacoes so sao anotadas; as leituras usam uma pasta de teste."""
    pasta = tmp_path / "cofre"
    (pasta / "Pessoal").mkdir(parents=True)
    (pasta / "Pessoal" / "Segredo.md").write_text("nao pode sair", encoding="utf-8")
    (pasta / "Curso.md").write_text("A prova tem dez questoes.", encoding="utf-8")
    monkeypatch.setattr(main.config, "OBSIDIAN_VAULT_PATH", str(pasta))
    monkeypatch.setattr(main.config, "HISTORICO_DB_PATH", str(tmp_path / "historico.db"))
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "")
    monkeypatch.setattr(main, "_respostas", OrderedDict())
    monkeypatch.setattr(imagem, "_ultima", None)
    gravadas = []
    monkeypatch.setattr(tools.obsidian_tool, "write_note", lambda caminho, texto: gravadas.append(caminho))
    return gravadas


@pytest.mark.parametrize(
    ("falha", "envios"),
    [
        (_erro(429), 1),
        # O SDK insiste uma vez em erro do servidor.
        (_erro(500), 2),
        (_erro(503), 2),
        (_erro(404), 1),
        (httpx.ReadTimeout("lento"), 1),
    ],
)
def test_falha_do_modelo_passa_para_o_proximo_gemini_com_todas_as_ferramentas(rede, falha, envios):
    rede[PADRAO] = falha
    rede[SEGUNDO] = _texto("resposta do segundo")

    resposta = llm.perguntar("oi", tools=tools.FERRAMENTAS)

    assert resposta.text == "resposta do segundo"
    assert not getattr(resposta, "sem_ferramentas", False)
    assert rede.modelos == [PADRAO] * envios + [SEGUNDO]
    declaradas = rede.corpos(SEGUNDO)[0]["tools"][0]["functionDeclarations"]
    assert len(declaradas) == len(tools.FERRAMENTAS)


@pytest.mark.parametrize("falha", [_erro(400, "API key not valid"), _erro(400, "bad"), _erro(401), _erro(403)])
def test_pedido_invalido_ou_chave_errada_aparece_e_nao_troca_de_modelo(rede, falha):
    rede[PADRAO] = falha

    with pytest.raises(errors.ClientError):
        llm.perguntar("oi")

    assert rede.modelos == [PADRAO]
    assert modelos._descansos == {}


def test_explicar_mostra_a_causa_do_erro_do_gemini():
    chave = errors.ClientError(400, {"error": {"message": "API key not valid. Please pass a valid API key."}})
    assert "confira a GEMINI_API_KEY" in modelos.explicar(chave)
    assert modelos.explicar(errors.ClientError(400, {"error": {"message": "campo X"}})).endswith("(erro 400): campo X")
    assert modelos.explicar(RuntimeError("ja pronto")) == "ja pronto"


def test_sem_conexao_nao_insiste_no_mesmo_provedor(rede):
    rede[PADRAO] = httpx.ConnectError("sem rota")
    rede[LIVRE] = _openai("resposta livre")

    assert llm.perguntar("oi").text == "resposta livre"
    assert rede.modelos == [PADRAO, LIVRE]


def test_modelo_com_problema_fica_de_lado_e_depois_volta(rede):
    rede[PADRAO] = [_erro(429), _texto("voltei")]
    rede[SEGUNDO] = _texto("segundo")

    assert [llm.perguntar("oi").text for _ in range(2)] == ["segundo", "segundo"]
    assert rede.modelos == [PADRAO, SEGUNDO, SEGUNDO]

    rede.relogio += modelos.DESCANSOS[modelos.COTA] + 1
    assert llm.perguntar("oi").text == "voltei"


INFO = "type.googleapis.com/google.rpc.RetryInfo"
COTA_DIARIA = {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}


@pytest.mark.parametrize(
    ("falha", "segundos"),
    [
        (_erro(429), 60),
        (_erro(429, detalhes=[{"@type": INFO, "retryDelay": "34.5s"}]), 34.5),
        (_erro(429, **{"retry-after": "200"}), 200),
        (_erro(429, detalhes=[COTA_DIARIA, {"@type": INFO, "retryDelay": "20s"}]), 3600),
        (_erro(503, **{"retry-after": "5"}), 60),
        (_erro(429, **{"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}), 60),
        (_erro(404), 3600),
    ],
)
def test_tempo_de_descanso(rede, falha, segundos):
    rede[PADRAO] = falha
    rede[SEGUNDO] = _texto("ok")

    llm.perguntar("oi")

    assert modelos._descansos[modelos.Opcao(PADRAO)].fim == pytest.approx(rede.relogio + segundos)


def test_todos_de_lado_arrisca_so_o_que_volta_primeiro(rede, monkeypatch):
    monkeypatch.setattr(llm.config, "OPENROUTER_API_KEY", "")
    rede[PADRAO] = _erro(404)
    rede[SEGUNDO] = [_erro(429), _texto("voltei antes")]
    rede[TERCEIRO] = _erro(503)
    with pytest.raises(modelos.NenhumModeloRespondeu):
        llm.perguntar("oi")
    rede.pedidos.clear()

    assert llm.perguntar("oi").text == "voltei antes"
    assert rede.modelos == [SEGUNDO]


def test_teto_de_tempo_por_resposta(rede):
    for modelo in (PADRAO, SEGUNDO, TERCEIRO, LIVRE):
        rede[modelo] = httpx.ReadTimeout("lento")
    inicio = rede.relogio

    with pytest.raises(llm.GeminiDemorouDemais, match="demorou demais"):
        llm.perguntar("oi")

    assert rede.relogio - inicio <= modelos.TEMPO_TOTAL
    # O primeiro nao gasta o tempo dos outros.
    assert [tempo for _, _, tempo in rede.pedidos] == [25, 10, 10]

    # Na mensagem seguinte, os lentos ja estao de lado.
    rede[LIVRE] = _openai("eu respondo")
    inicio = rede.relogio
    assert llm.perguntar("oi").text == "eu respondo"
    assert rede.relogio == inicio


def test_falha_do_reserva_nao_esconde_o_motivo_original(rede):
    rede[PADRAO] = _erro(429)
    rede[SEGUNDO] = _erro(400, "pedido ruim")
    rede[TERCEIRO] = _erro(503)
    rede[LIVRE] = _erro(401, "No auth credentials found")

    with pytest.raises(modelos.NenhumModeloRespondeu) as falha:
        llm.perguntar("oi")
    texto = str(falha.value)
    assert texto.startswith("A cota gratuita do Gemini acabou")
    assert "OPENROUTER_API_KEY" in texto
    assert falha.value.__cause__.code == 429

    # Com o Gemini de lado, o motivo continua sendo o dele.
    with pytest.raises(modelos.NenhumModeloRespondeu, match="A cota gratuita do Gemini acabou"):
        llm.perguntar("oi")


@pytest.mark.parametrize("vazia", [httpx.Response(200, json={"error": {"message": "x"}}), _openai("")])
def test_reserva_sem_resposta_conta_como_falha(rede, vazia):
    for modelo in (PADRAO, SEGUNDO, TERCEIRO):
        rede[modelo] = _erro(429)
    rede[LIVRE] = vazia

    with pytest.raises(modelos.NenhumModeloRespondeu, match="cota"):
        llm.perguntar("oi")


# Nunca repetir uma acao.


def test_depois_de_gravar_nao_passa_para_outro_modelo(rede, cofre):
    rede[PADRAO] = [_chamada("criar_ou_editar_nota", NOTA), _erro(429)]

    resposta = main._responder("anota isso")

    assert cofre == ["Ideia.md"]
    assert rede.modelos == [PADRAO, PADRAO]
    assert resposta.texto.startswith("Isto já foi feito: salvou Ideia")


def test_gravacao_que_deu_erro_no_meio_tambem_nao_e_repetida(rede, cofre, monkeypatch):
    def falhar(caminho, texto):
        cofre.append(caminho)
        raise OSError("push recusado")

    monkeypatch.setattr(tools.obsidian_tool, "write_note", falhar)
    rede[PADRAO] = [_chamada("criar_ou_editar_nota", NOTA), _erro(503)]

    with pytest.raises(RuntimeError, match="Confira nas notas ou na agenda"):
        main._responder("anota isso")
    assert cofre == ["Ideia.md"]
    assert set(rede.modelos) == {PADRAO}


def test_pedido_de_confirmacao_nao_e_montado_por_dois_modelos(rede, cofre):
    rede[PADRAO] = [_chamada("criar_ou_editar_nota", NOTA), _erro(429)]
    imagem.lembrar(FOTO)

    resposta = main._responder("salva o que esta na foto")

    assert (cofre, set(rede.modelos)) == ([], {PADRAO})
    assert resposta.texto.startswith("Ainda não fiz nada")
    main._responder("sim", escolha={"id": resposta.confirmacao["id"], "aceita": True})
    assert cofre == ["Ideia.md"]


def test_depois_de_so_ler_o_proximo_modelo_comeca_do_zero(rede, cofre):
    rede[PADRAO] = [_chamada("ler_nota", {"caminho_relativo": "Curso.md"}), _erro(429)]
    rede[SEGUNDO] = [_chamada("criar_ou_editar_nota", NOTA), _texto("Pronto")]

    resposta = main._responder("resume e salva")

    assert (resposta.texto, resposta.aviso, cofre) == ("Pronto", None, ["Ideia.md"])
    assert len(rede.corpos(SEGUNDO)[0]["contents"]) == 1


def test_depois_de_gravar_ainda_ha_tempo_para_terminar(rede, cofre, monkeypatch):
    def demorar(caminho, texto):
        cofre.append(caminho)
        rede.relogio += 60

    monkeypatch.setattr(tools.obsidian_tool, "write_note", demorar)
    rede[PADRAO] = [_chamada("criar_ou_editar_nota", NOTA), _texto("Salvei")]

    assert main._responder("anota").texto == "Salvei"
    assert rede.pedidos[-1][2] == modelos.TEMPO_PARA_TERMINAR


# Ferramentas e avisos do modelo reserva.


@pytest.fixture
def sem_gemini(rede):
    for modelo in (PADRAO, SEGUNDO, TERCEIRO):
        rede[modelo] = _erro(429)
    return rede


@pytest.fixture
def openrouter_le(monkeypatch):
    monkeypatch.setattr(main.config, "RESERVA_LE_NOTAS", True)


def test_pedido_em_etapas_sem_gemini_nao_vai_para_o_reserva(sem_gemini, cofre):
    resposta = main._responder("organiza minha semana")

    assert (resposta.texto, resposta.aviso) == (main.rotinas.ETAPAS_SEM_FERRAMENTAS, None)
    assert sem_gemini.corpos(LIVRE) == []


def test_lista_de_leitura_so_tem_ferramentas_que_nao_alteram_nada():
    liberadas = reserva.so_leitura(tools.FERRAMENTAS)
    assert {f.__name__ for f in liberadas} == reserva.FERRAMENTAS_DE_LEITURA
    assert tools.desfazer_ultima_mudanca not in liberadas
    assert not any(hasattr(f, "__wrapped__") for f in liberadas)


def test_reserva_le_notas_mas_nao_grava_nem_abre_pasta_bloqueada(sem_gemini, openrouter_le, cofre):
    sem_gemini[LIVRE] = [
        _openai(
            None,
            ("ler_nota", {"caminho_relativo": "Curso.md"}),
            ("ler_nota", {"caminho_relativo": "Pessoal/Segredo.md"}),
            ("criar_ou_editar_nota", NOTA),
        ),
        _openai("São dez questões."),
    ]

    resposta = main._responder("quantas questoes?")

    assert (resposta.texto, resposta.aviso) == ("São dez questões.", main.AVISO_SO_LEITURA)
    assert [acao["texto"] for acao in resposta.acoes] == ["Leu Curso"]
    assert cofre == []
    primeiro, segundo = sem_gemini.corpos(LIVRE)
    assert {t["function"]["name"] for t in primeiro["tools"]} == reserva.FERRAMENTAS_DE_LEITURA
    lida, bloqueada, negada = [m["content"] for m in segundo["messages"] if m["role"] == "tool"]
    assert "dez questoes" in lida
    assert "error" in bloqueada and "nao pode sair" not in bloqueada
    assert "indisponivel" in negada


def test_reserva_que_nao_aceita_ferramentas_responde_sem_elas(sem_gemini, openrouter_le, cofre):
    sem_gemini[LIVRE] = [_erro(404, "No endpoints found that support tool use"), _openai("Oi!")]

    resposta = main._responder("oi")

    assert (resposta.texto, resposta.aviso) == ("Oi!", main.AVISO_SEM_FERRAMENTAS)
    com, sem = sem_gemini.corpos(LIVRE)
    assert "tools" in com and "tools" not in sem
    assert reserva.INSTRUCAO_SEM_LEITURA in sem["messages"][0]["content"]


def test_openrouter_nao_le_notas_sem_permissao(sem_gemini, cofre):
    sem_gemini[LIVRE] = _openai("Oi!")

    assert main._responder("oi").aviso == main.AVISO_SEM_FERRAMENTAS
    assert "tools" not in sem_gemini.corpos(LIVRE)[0]


def test_reserva_que_so_pede_ferramentas_e_obrigado_a_responder(sem_gemini, openrouter_le, cofre):
    insiste = _openai(None, ("listar_pasta", {}))
    sem_gemini[LIVRE] = [insiste] * reserva.MAX_CONSULTAS + [_openai("<think>hmm</think>Chega.")]

    assert main._responder("oi").texto == "Chega."
    assert "tools" not in sem_gemini.corpos(LIVRE)[-1]


# Foto.


def test_outro_gemini_ve_a_foto(rede):
    rede[PADRAO] = _erro(429)
    rede[SEGUNDO] = _texto("Um gato")

    assert llm.perguntar("o que e?", foto=FOTO).text == "Um gato"
    assert "inlineData" in rede.corpos(SEGUNDO)[0]["contents"][-1]["parts"][1]


@pytest.mark.parametrize("falha", [_erro(429), _erro(503), httpx.ReadTimeout("x"), httpx.ConnectError("x")])
def test_foto_nova_nunca_vai_para_quem_nao_ve(rede, cofre, falha):
    for modelo in (PADRAO, SEGUNDO, TERCEIRO):
        rede[modelo] = falha
    rede[LIVRE] = _openai("Vejo um gato!")

    resposta = main._responder("o que e?", foto=FOTO)

    assert (resposta.texto, resposta.aviso) == (imagem.RESPOSTA_SEM_VER_A_FOTO, main.AVISO_SEM_FOTO)
    assert LIVRE not in rede.modelos


# Ollama, contra um servidor HTTP de verdade.


@pytest.fixture
def ollama(monkeypatch):
    class Falso(BaseHTTPRequestHandler):
        recebidos = []

        def do_POST(self):
            corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.recebidos.append((self.path, corpo))
            leu = corpo["messages"][-1]["role"] == "tool"
            resposta = _openai("São dez.") if leu else _openai("", ("ler_nota", {"caminho_relativo": "Curso.md"}))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resposta.content)))
            self.end_headers()
            self.wfile.write(resposta.content)

        def log_message(self, *_):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Falso)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    monkeypatch.setattr(llm.config, "OLLAMA_URL", f"http://127.0.0.1:{servidor.server_port}/")
    monkeypatch.setattr(llm.config, "OLLAMA_MODELO", "modelo-local")
    yield Falso.recebidos
    servidor.shutdown()
    servidor.server_close()


def test_ollama_responde_quando_nao_ha_internet(monkeypatch, cofre, ollama):
    sem_rota = "http://127.0.0.1:9"
    monkeypatch.setattr(llm, "OPCOES_HTTP", llm.OPCOES_HTTP.model_copy(update={"base_url": sem_rota}))
    monkeypatch.setattr(llm, "URL_BASE_OPENROUTER", sem_rota)
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm, "uso", llm.UsoGemini(1000))
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "chave-fake")
    monkeypatch.setattr(llm.config, "OPENROUTER_API_KEY", "chave-fake")

    resposta = main._responder("quantas questoes?")

    assert (resposta.texto, resposta.aviso) == ("São dez.", main.AVISO_SO_LEITURA)
    assert [caminho for caminho, _ in ollama] == ["/v1/chat/completions"] * 2
    assert ollama[0][1]["model"] == "modelo-local"


def test_ollama_so_entra_na_fila_com_endereco(monkeypatch):
    assert modelos.OLLAMA not in [opcao.provedor for opcao in modelos.fila(PADRAO)]
    monkeypatch.setattr(llm.config, "OLLAMA_URL", "http://localhost:11434")
    assert modelos.fila(PADRAO)[-1] == modelos.Opcao(llm.config.OLLAMA_MODELO, modelos.OLLAMA)


def test_transporte_fora_de_uma_resposta_nao_mexe_no_tempo():
    vistos = []

    def responder(requisicao):
        vistos.append(requisicao.extensions["timeout"]["read"])
        return httpx.Response(200)

    with httpx.Client(transport=modelos.Transporte(httpx.MockTransport(responder)), timeout=77) as cliente:
        cliente.get("http://teste")
        with modelos.prazo(modelos.time.monotonic() + 45, 20), modelos.no_maximo(4):
            cliente.get("http://teste")
    assert vistos == [77, 4]


def test_recusa_da_ferramenta_nao_conta_como_alteracao():
    @confirmacao.exige_confirmacao(lambda: {})
    def ferramenta():
        return {"situacao": confirmacao.NAO_FEITO, "mensagem": "ocupado"}

    with confirmacao.novo_turno():
        ferramenta()
        assert not modelos.algo_ja_foi_feito()
