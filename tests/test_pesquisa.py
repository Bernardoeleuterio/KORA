"""Pesquisa na web, com o SDK de verdade: so o transporte HTTP e falso, no formato que o Gemini devolve."""

import json
import threading
import types as tipos
from collections import OrderedDict

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.brain import confirmacao, imagem, llm, modelos, pesquisa, reserva, tools

PADRAO, BUSCADOR = "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"
GOOGLE = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"
QUATRO = ("ibge.gov.br", "g1.globo.com", "bbc.com", "uol.com.br")
SUGESTAO = '<div class="container">buscas do Google</div>'
PERGUNTA = "qual a melhor época para ver baleias"


def _corpo(partes, **extras):
    return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": partes}, **extras}]})


def _texto(texto):
    return _corpo([{"text": texto}])


def _chamada(nome, **args):
    return _corpo([{"functionCall": {"name": nome, "args": args}}])


def _achado(texto="De julho a novembro.", sites=QUATRO, lidas=(), citadas=(), **busca):
    paginas = [{"web": {"uri": f"{GOOGLE}{i}-{site}", "title": site}} for i, site in enumerate(sites)]
    dados = {
        "webSearchQueries": ["baleias epoca"],
        "searchEntryPoint": {"renderedContent": SUGESTAO},
        "groundingChunks": paginas,
        "groundingSupports": [{"segment": {"endIndex": 5}, "groundingChunkIndices": list(citadas)}],
        **busca,
    }
    leitura = [{"retrievedUrl": url, "urlRetrievalStatus": f"URL_RETRIEVAL_STATUS_{como}"} for url, como in lidas]
    return _corpo([{"text": texto}], groundingMetadata=dados, urlContextMetadata={"urlMetadata": leitura})


def _erro(codigo, mensagem="falhou"):
    return httpx.Response(codigo, json={"error": {"code": codigo, "message": mensagem, "status": "ERRO"}})


class Rede:
    """Cada modelo tem uma lista de respostas; a ultima se repete."""

    def __init__(self):
        self.respostas = {PADRAO: [_texto("busca um\nbusca dois")], BUSCADOR: [_achado()]}
        self.pedidos = []
        self.destinos = {}
        self.resolvidos = []
        self.relogio = 1000.0

    def __setitem__(self, modelo, respostas):
        self.respostas[modelo] = respostas if isinstance(respostas, list) else [respostas]

    def corpos(self, modelo):
        return [corpo for nome, corpo in self.pedidos if nome == modelo]

    def responder(self, requisicao):
        if requisicao.url.host == "vertexaisearch.cloud.google.com":
            assert "x-goog-api-key" not in requisicao.headers
            self.resolvidos.append(str(requisicao.url))
            site = requisicao.url.path.split("-", 3)[-1]
            destino = self.destinos.get(site, f"https://www.{site}/pagina")
            if isinstance(destino, Exception):
                raise destino
            return destino if isinstance(destino, httpx.Response) else httpx.Response(302, headers={"location": destino})
        assert requisicao.url.host == "generativelanguage.googleapis.com", "so o Gemini e o redirecionador"
        nome = requisicao.url.path.rsplit("/", 1)[-1].split(":")[0]
        self.pedidos.append((nome, json.loads(requisicao.content)))
        fila = self.respostas[nome]
        resposta = fila.pop(0) if len(fila) > 1 else fila[0]
        if isinstance(resposta, httpx.TimeoutException):
            self.relogio += requisicao.extensions["timeout"]["read"]
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


@pytest.fixture(autouse=True)
def rede(monkeypatch, tmp_path):
    rede = Rede()
    relogio = tipos.SimpleNamespace(monotonic=lambda: rede.relogio)
    monkeypatch.setattr(httpx, "HTTPTransport", lambda: httpx.MockTransport(rede.responder))
    monkeypatch.setattr(modelos, "time", relogio)
    monkeypatch.setattr(pesquisa, "time", relogio)
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _: None)
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm, "uso", llm.UsoGemini(1000))
    monkeypatch.setattr(main.config, "GEMINI_API_KEY", "chave-fake")
    monkeypatch.setattr(main.config, "MODELOS_RESERVA", [])
    monkeypatch.setattr(main.config, "MODELOS_PESQUISA", [BUSCADOR])
    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "")
    monkeypatch.setattr(main.config, "HISTORICO_DB_PATH", str(tmp_path / "historico.db"))
    monkeypatch.setattr(main, "_respostas", OrderedDict())
    monkeypatch.setattr(imagem, "_ultima", None)
    return rede


@pytest.fixture
def cofre(monkeypatch, tmp_path):
    pasta = tmp_path / "cofre"
    pasta.mkdir()
    (pasta / "Saude.md").write_text("segredo-da-nota", encoding="utf-8")
    monkeypatch.setattr(main.config, "OBSIDIAN_VAULT_PATH", str(pasta))
    gravadas = []
    monkeypatch.setattr(tools.obsidian_tool, "write_note", lambda caminho, texto: gravadas.append(caminho))
    return gravadas


# A pesquisa


def test_divide_busca_e_devolve_as_fontes_da_busca(rede):
    andamento = []
    with pesquisa.avisando(andamento.append):
        achado = pesquisa.pesquisar(PERGUNTA)

    assert achado.texto == "De julho a novembro."
    assert [fonte["site"] for fonte in achado.fontes] == list(QUATRO)
    assert achado.fontes[0] == {
        "titulo": "ibge.gov.br", "endereco": "https://www.ibge.gov.br/pagina", "site": "ibge.gov.br",
    }  # fmt: skip
    assert (achado.sugestoes, achado.aviso) == ([SUGESTAO], None)
    # Com sites suficientes, um pedido so: a cota gratis e pequena.
    (busca,) = rede.corpos(BUSCADOR)
    assert busca["contents"][0]["parts"][0]["text"] == f"Pergunta: {PERGUNTA}\n\nBuscas:\n- busca um\n- busca dois"
    assert andamento == ["Dividindo a pergunta em buscas", "Fazendo 2 buscas na internet", "Conferindo 4 fontes"]


def test_as_chamadas_sao_isoladas_e_so_levam_a_pergunta(rede, monkeypatch):
    monkeypatch.setattr(llm.memoria, "instrucao_com_memoria", lambda *_: pytest.fail("a memoria nao pode ir"))
    main.historico.salvar_turno("usuario", "conversa-de-antes")

    pesquisa.pesquisar(PERGUNTA)

    assert "tools" not in rede.corpos(PADRAO)[0]
    assert [list(ferramenta) for ferramenta in rede.corpos(BUSCADOR)[0]["tools"]] == [["googleSearch"], ["urlContext"]]
    enviado = json.dumps(rede.pedidos, ensure_ascii=False)
    assert "conversa-de-antes" not in enviado and "Bernardo" not in enviado and "functionDeclarations" not in enviado


@pytest.mark.parametrize(
    ("linhas", "esperadas"),
    [
        ("1. baleias SC\n2) baleias BA\n- Baleias SC\n\n* julho", ["baleias SC", "baleias BA", "julho"]),
        ("a\nb\nc\nd\ne", ["a", "b", "c", "d"]),
        ("x" * 121, [PERGUNTA]),
        ("2026 eleições", ["2026 eleições"]),
    ],
)
def test_dividir_limpa_e_limita_as_buscas(rede, linhas, esperadas):
    rede[PADRAO] = _texto(linhas)
    assert pesquisa._dividir(PERGUNTA) == esperadas


def test_sem_dividir_busca_a_propria_pergunta_e_nao_poe_o_modelo_da_conversa_de_lado(rede):
    rede[PADRAO] = httpx.ReadTimeout("lento")
    assert len(pesquisa.pesquisar(PERGUNTA).fontes) == 4
    assert f"Buscas:\n- {PERGUNTA}" in rede.corpos(BUSCADOR)[0]["contents"][0]["parts"][0]["text"]
    assert modelos._descansos == {}


def test_poucos_sites_faz_um_segundo_pedido_e_junta_as_fontes(rede):
    rede[BUSCADOR] = [_achado("Primeira.", ["ibge.gov.br"]), _achado("Completa.", ["bbc.com", "uol.com.br"])]

    achado = pesquisa.pesquisar(PERGUNTA)

    assert achado.texto == "Completa."
    assert [fonte["site"] for fonte in achado.fontes] == ["bbc.com", "uol.com.br", "ibge.gov.br"]
    assert achado.sugestoes == [SUGESTAO] * 2
    segundo = rede.corpos(BUSCADOR)[1]["contents"][0]["parts"][0]["text"]
    assert "poucos sites (ibge.gov.br)" in segundo and "Primeira." in segundo
    assert len(rede.corpos(BUSCADOR)) == 2


def test_resposta_parcial_quando_o_segundo_pedido_falha(rede):
    rede[BUSCADOR] = [_achado("Primeira.", ["ibge.gov.br", "bbc.com"]), _erro(429)]
    achado = pesquisa.pesquisar(PERGUNTA)
    assert (achado.texto, len(achado.fontes), achado.aviso) == ("Primeira.", 2, pesquisa.AVISO_INCOMPLETA)


def test_primeiro_pedido_lento_tenta_de_novo_so_com_a_busca(rede):
    rede[BUSCADOR] = [httpx.ReadTimeout("lento"), _achado()]
    achado = pesquisa.pesquisar(PERGUNTA)
    assert achado.aviso == pesquisa.AVISO_INCOMPLETA
    assert [list(ferramenta) for ferramenta in rede.corpos(BUSCADOR)[1]["tools"]] == [["googleSearch"]]


def test_prazo_total(rede):
    rede[PADRAO] = rede[BUSCADOR] = httpx.ReadTimeout("lento")
    with pytest.raises(pesquisa.PesquisaFalhou, match="demorou demais"):
        pesquisa.pesquisar(PERGUNTA)
    assert rede.relogio - 1000 <= 60


def test_um_site_so_avisa_que_nao_comparou(rede):
    rede[BUSCADOR] = _achado(sites=["ibge.gov.br"])
    assert pesquisa.pesquisar(PERGUNTA).aviso == pesquisa.AVISO_UM_SITE


@pytest.mark.parametrize(
    "resposta",
    [_texto("Eu acho que é em julho: https://inventado.com"), httpx.Response(200, json={"candidates": []})],
)
def test_sem_fonte_nao_responde_de_memoria(rede, resposta):
    rede[BUSCADOR] = resposta
    assert pesquisa.pesquisar(PERGUNTA) == pesquisa.Resultado(pesquisa.SEM_FONTES)


@pytest.mark.parametrize(
    ("falha", "trecho", "pedidos"),
    [(_erro(429), "cota grátis de pesquisa", 1), (_erro(404), "não está disponível", 1), (_erro(503), "fora do ar", 4)],
)
def test_falha_tem_mensagem_clara_e_nao_mexe_na_fila_da_conversa(rede, falha, trecho, pedidos):
    rede[BUSCADOR] = falha
    with pytest.raises(pesquisa.PesquisaFalhou, match=trecho):
        pesquisa.pesquisar(PERGUNTA)
    assert len(rede.corpos(BUSCADOR)) == pedidos
    assert set(modelos._descansos) == {modelos.Opcao(BUSCADOR)}


# As fontes


def _ler(**extras):
    corpo = json.loads(_achado(**extras).content)
    return pesquisa._ler_fontes(llm.types.Candidate.model_validate(corpo["candidates"][0]))


def test_fontes_citadas_primeiro_e_paginas_lidas_de_verdade():
    fontes = _ler(
        sites=["a.com", "b.com"],
        citadas=[1, 9],
        lidas=[("https://www.c.com/x", "SUCCESS"), ("https://d.com", "ERROR"), ("https://e.com", "UNSAFE")],
    )
    assert [fonte["site"] for fonte in fontes] == ["b.com", "a.com", "c.com"]


@pytest.mark.parametrize(
    "endereco",
    [
        "javascript:alert(1)", "data:text/html,x", "ftp://a.com/x", "//a.com", "", None, "http://127.0.0.1/x",
        "http://localhost/x", "http://192.168.0.1", "http://[::1]/", "https://google.com@mal.com/", "https://a.com/ b",
        "http://nas.local/x", "http://metadata.google.internal/", "https://a.com/\u202egpj", "https://a.com/'onclick", "https://a.com/" + "x" * 2000, "http://[mal",
    ],
)  # fmt: skip
def test_endereco_estranho_nao_vira_fonte(endereco):
    assert pesquisa._fonte(endereco, "a.com") is None


def test_o_site_mostrado_e_o_do_endereco_e_o_titulo_e_limpo():
    fonte = pesquisa._fonte("https://mal.com/x", "google.com", "google.com")
    assert fonte["site"] == "mal.com"
    assert pesquisa._fonte(GOOGLE + "1", "Título longo", "bbc.com")["site"] == "bbc.com"
    titulo = pesquisa._fonte("https://a.com", "abc\u202edef\n" + "x" * 300)["titulo"]
    assert "\u202e" not in titulo and "\n" not in titulo and len(titulo) == pesquisa.MAX_TITULO


def test_sites_diferentes_antes_da_segunda_pagina_do_mesmo():
    sites = ["a.com", "a.com", "a.com", "b.com"]
    fontes = [pesquisa._fonte(f"{GOOGLE}{i}", site) for i, site in enumerate(sites)]
    escolhidas = pesquisa._escolher_fontes(fontes + fontes[:1])
    assert [fonte["endereco"][-1] for fonte in escolhidas] == ["0", "3", "1"]
    muitas = [pesquisa._fonte(f"https://s{i}.com") for i in range(20)]
    assert len(pesquisa._escolher_fontes(muitas)) == pesquisa.MAX_FONTES


@pytest.mark.parametrize(
    "destino",
    [
        httpx.ConnectTimeout("lento"), httpx.Response(200, text="<a href=x>"), httpx.Response(404), "javascript:alert(1)",
        "http://127.0.0.1/admin", "http://169.254.169.254/latest", "http://roteador.lan/", "/relativo", f"{GOOGLE}outro",
    ],
)  # fmt: skip
def test_sem_destino_publico_fica_o_endereco_do_google_com_o_site_no_titulo(rede, destino):
    rede.destinos["bbc.com"] = destino
    fonte = next(fonte for fonte in pesquisa.pesquisar(PERGUNTA).fontes if fonte["site"] == "bbc.com")
    assert fonte == {"titulo": "bbc.com", "endereco": f"{GOOGLE}2-bbc.com", "site": "bbc.com"}


def test_resolver_so_pergunta_ao_google_e_junta_a_mesma_pagina(rede):
    rede.destinos.update({"a.com": "https://real.com/x", "b.com": "https://real.com/x"})
    fontes = [
        pesquisa._fonte(f"{GOOGLE}0-a.com", "a.com"),
        pesquisa._fonte(f"{GOOGLE}1-b.com", "Notícia", "b.com"),
        pesquisa._fonte("https://c.com/lida"),
        pesquisa._fonte("https://vertexaisearch.cloud.google.com/outra", "d.com"),
    ]
    resolvidas = pesquisa._resolver_enderecos(fontes)
    # O site e o de verdade, mesmo que o titulo do Google diga outro.
    assert resolvidas[0] == {"titulo": "real.com", "endereco": "https://real.com/x", "site": "real.com"}
    assert [fonte["site"] for fonte in resolvidas] == ["real.com", "c.com", "d.com"]
    assert sorted(rede.resolvidos) == [f"{GOOGLE}0-a.com", f"{GOOGLE}1-b.com"]
    assert pesquisa._com_destino(fontes[1], None)["titulo"] == "Notícia (b.com)"


def test_texto_perde_links_imagens_e_inversao():
    sujo = "Veja [aqui](https://mal.com) ![x](https://mal.com/p.png) ou https://mal.com/y <img src=x> \u202e **ok**"
    limpo = pesquisa._limpar_texto(sujo)
    assert "mal.com" not in limpo and "<img" not in limpo and "\u202e" not in limpo
    assert limpo.startswith("Veja aqui") and limpo.endswith("**ok**")


def test_validar_a_pergunta():
    assert pesquisa.validar(" a\u200b\n b ") == "a b"
    for ruim in ("", " \u200b ", "x" * 501):
        with pytest.raises(pesquisa.PesquisaFalhou):
            pesquisa.validar(ruim)


# A ferramenta do modelo


def test_a_ferramenta_mostra_a_pesquisa_inteira_e_nao_o_que_o_modelo_reconta(rede):
    rede[PADRAO] = [_chamada("pesquisar_na_web", pergunta=PERGUNTA), _texto("busca um"), _texto("É no verão!")]

    resposta = main._responder("pesquisa a época das baleias")

    assert resposta.texto == "De julho a novembro."
    assert (len(resposta.fontes), resposta.sugestoes) == (4, [SUGESTAO])
    assert [acao["texto"] for acao in resposta.acoes] == ["Pesquisou na web"]
    assert main.historico.carregar_recentes()[-1]["conteudo"].startswith(pesquisa.MARCA_HISTORICO)


def test_depois_de_pesquisar_gravar_pede_o_sim_e_a_mensagem_seguinte_tambem(rede, cofre):
    gravar = _chamada("criar_ou_editar_nota", caminho_relativo="Baleias.md", conteudo="x")
    pesquisar = _chamada("pesquisar_na_web", pergunta=PERGUNTA)
    rede[PADRAO] = [pesquisar, _texto("b"), gravar, _texto("Pronto"), gravar, _texto("Salvei.")]

    primeira = main._responder("pesquisa baleias e salva numa nota")
    seguinte = main._responder("obrigado")

    assert primeira.texto.startswith("De julho a novembro.\n\nAinda não fiz nada") and len(primeira.fontes) == 4
    assert primeira.confirmacao and seguinte.confirmacao
    assert cofre == []


def test_uma_pesquisa_por_mensagem(rede):
    chamada = _chamada("pesquisar_na_web", pergunta=PERGUNTA)
    rede[PADRAO] = [chamada, _texto("b"), chamada, _texto("Pronto")]
    main._responder("pesquisa baleias")
    assert len(rede.corpos(BUSCADOR)) == 1


def test_o_modelo_da_conversa_cai_depois_da_pesquisa_e_ela_aparece_mesmo_assim(rede):
    rede[PADRAO] = [_chamada("pesquisar_na_web", pergunta=PERGUNTA), _texto("b"), _erro(429)]
    resposta = main._responder("pesquisa baleias")
    assert (resposta.texto, len(resposta.fontes)) == ("De julho a novembro.", 4)


def test_pesquisa_demorada_deixa_tempo_para_o_modelo_terminar(rede, monkeypatch):
    def lenta(*_):
        rede.relogio += 50
        return pesquisa.Resultado("Achei.", [{"titulo": "a", "endereco": "https://a.com", "site": "a.com"}])

    monkeypatch.setattr(pesquisa, "pesquisar", lenta)
    rede[PADRAO] = [_chamada("pesquisar_na_web", pergunta=PERGUNTA), _texto("Pronto")]
    assert main._responder("pesquisa baleias").texto == "Achei."
    assert len(rede.corpos(PADRAO)) == 2


def test_falha_da_pesquisa_volta_como_mensagem_para_o_modelo(rede):
    rede[BUSCADOR] = _erro(429)
    rede[PADRAO] = [_chamada("pesquisar_na_web", pergunta=PERGUNTA), _texto("b"), _texto("A cota acabou.")]
    resposta = main._responder("pesquisa baleias")
    assert (resposta.texto, resposta.fontes, resposta.acoes) == ("A cota acabou.", [], [])
    assert "cota grátis de pesquisa" in json.dumps(rede.corpos(PADRAO)[-1], ensure_ascii=False)


def test_depois_de_ler_uma_nota_a_pesquisa_mostra_o_texto_exato_e_espera_o_sim(rede, cofre):
    texto = "remedio *segredo-da-nota* " + "a" * 150
    rede[PADRAO] = [
        _chamada("ler_nota", caminho_relativo="Saude.md"),
        _chamada("pesquisar_na_web", pergunta=texto),
        _texto("Vou pesquisar."),
    ]
    resposta = main._responder("le a nota de saude e pesquisa")

    assert rede.corpos(BUSCADOR) == []
    assert resposta.confirmacao["acoes"][0]["detalhes"] == [{"rotulo": "Pesquisa", "valor": texto}]

    rede[PADRAO] = _texto("busca um")
    depois = main._responder("sim")
    assert texto in rede.corpos(BUSCADOR)[0]["contents"][0]["parts"][0]["text"]
    assert depois.texto.endswith("\n\nDe julho a novembro.") and len(depois.fontes) == 4
    assert [acao["texto"] for acao in depois.acoes] == ["Pesquisou na web"]


def test_nao_ou_falha_depois_do_sim(rede):
    rede[BUSCADOR] = _erro(429)
    for resposta, esperado in (("não", "Tudo bem"), ("sim", "A cota grátis de pesquisa")):
        with confirmacao.novo_turno() as turno:
            confirmacao.registrar_leitura()
            assert tools.pesquisar_na_web(PERGUNTA)["situacao"] == confirmacao.AGUARDANDO
        confirmacao.concluir_turno(turno)
        assert main._responder(resposta).texto.startswith(esperado)


def test_foto_convite_ou_alteracao_no_turno_tambem_pedem_o_sim(rede):
    for campo in ("tem_texto_de_terceiros", "leu_dados", "alterou"):
        with confirmacao.novo_turno() as turno:
            setattr(turno, campo, True)
            assert tools.pesquisar_na_web(PERGUNTA)["situacao"] == confirmacao.AGUARDANDO
    assert rede.pedidos == []


def test_pergunta_grande_demais_ou_fora_de_um_turno_nao_sai(rede):
    with confirmacao.novo_turno():
        assert tools.pesquisar_na_web("x" * 201)["situacao"] == confirmacao.NAO_FEITO
    with pytest.raises(RuntimeError):
        tools.pesquisar_na_web(PERGUNTA)
    assert rede.pedidos == []


# Quem le dados do usuario precisa chamar confirmacao.registrar_leitura; as que alteram marcam `alterou`.
LEITURAS = {
    "ler_nota": ["a.md"], "ler_secao_da_nota": ["a.md", "b"], "listar_notas": [], "listar_pasta": [],
    "buscar_notas_por_nome": ["a"], "buscar_notas_por_conteudo": ["a"], "buscar_notas_por_significado": ["a"],
    "listar_eventos_agenda": [], "buscar_horarios_livres": ["2026-08-13"], "ver_ultimas_mudancas": [],
    "desfazer_ultima_mudanca": [], "listar_lembretes": [], "listar_rotinas": [], "ver_resumo_do_dia": [],
    "retomar_conversa": [], "ver_conversa_de_hoje": [],
}  # fmt: skip
SEM_LEITURA = {"mostrar_opcoes", "pesquisar_na_web", "salvar_rotina", "apagar_rotina", "guardar_conversa"}


def test_toda_ferramenta_que_le_dados_marca_o_turno(monkeypatch):
    def quebrado(*_, **__):
        raise RuntimeError("sem rede no teste")

    for modulo, nome in [
        (tools.google_agenda, "listar_eventos"), (tools.agenda, "procurar_livres"), (tools.desfazer, "listar"),
        (tools.desfazer, "escolher"), (tools.lembretes, "listar"), (tools.rotinas, "listar"),
        (tools.resumo_do_dia, "montar"), (tools.busca_semantica, "buscar_por_significado"),
        (tools.conversas, "_dias"), (tools.conversas.historico, "carregar_desde"),
    ]:  # fmt: skip
        monkeypatch.setattr(modulo, nome, quebrado)
    for ferramenta in tools.FERRAMENTAS:
        nome = ferramenta.__name__
        if nome not in LEITURAS:
            assert hasattr(ferramenta, "__wrapped__") or nome in SEM_LEITURA, f"{nome}: le dados do usuario?"
            continue
        with confirmacao.novo_turno() as turno:
            try:
                ferramenta(*LEITURAS[nome])
            except Exception:
                pass
            assert turno.leu_dados, nome


def test_o_modelo_reserva_nao_recebe_a_pesquisa():
    assert tools.pesquisar_na_web in tools.FERRAMENTAS
    assert tools.pesquisar_na_web not in reserva.so_leitura(tools.FERRAMENTAS)


# O campo "pesquisar" do WebSocket


def _enviar(websocket, **dados):
    websocket.send_json({"id": "m1", **dados})
    recebidas = []
    while not recebidas or recebidas[-1]["tipo"] not in ("resposta", "erro"):
        recebidas.append(websocket.receive_json())
    return recebidas


def test_websocket_forca_a_pesquisa_e_conta_o_andamento(rede):
    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        *andamento, resposta = _enviar(websocket, mensagem=PERGUNTA, pesquisar=True)

    assert andamento[0] == {"tipo": "andamento", "id": "m1", "texto": "Dividindo a pergunta em buscas"}
    assert {aviso["tipo"] for aviso in andamento} == {"andamento"}
    assert resposta["texto"] == "De julho a novembro." and len(resposta["fontes"]) == 4
    # So as chamadas isoladas: o modelo da conversa nem foi chamado.
    assert [nome for nome, _ in rede.pedidos] == [PADRAO, BUSCADOR]
    assert main._telas == {}


def test_reconectar_no_meio_leva_o_andamento_para_a_conexao_nova_sem_repetir(monkeypatch):
    soltar, chamadas = threading.Event(), []

    def lenta(pergunta, falada):
        chamadas.append(pergunta)
        pesquisa._andamento("primeiro")
        assert soltar.wait(20)
        pesquisa._andamento("segundo")
        return pesquisa.Resultado("Achei.")

    monkeypatch.setattr(pesquisa, "pesquisar", lenta)
    pedido = {"id": "m1", "mensagem": PERGUNTA, "pesquisar": True}
    # Um cliente so: as duas conexoes no mesmo servidor.
    with TestClient(main.app) as cliente:
        with cliente.websocket_connect("/ws") as antiga:
            antiga.receive_json()
            antiga.send_json(pedido)
            assert antiga.receive_json()["texto"] == "primeiro"
        with cliente.websocket_connect("/ws") as nova:
            nova.receive_json()
            nova.send_json(pedido)
            recebidas = [nova.receive_json()]
            soltar.set()
            recebidas += [nova.receive_json(), nova.receive_json()]

    assert [recebida["texto"] for recebida in recebidas] == ["primeiro", "segundo", "Achei."]
    assert chamadas == [PERGUNTA]
    assert main._telas == {} and main._andamentos == {}


def test_websocket_sem_o_campo_conversa_normal(rede):
    rede[PADRAO] = _texto("Oi!")
    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        for dados in ({}, {"pesquisar": False}, {"pesquisar": "true"}):
            (resposta,) = _enviar(websocket, mensagem="oi", **dados)
            assert (resposta["texto"], resposta["fontes"]) == ("Oi!", [])
            main._respostas.clear()
    assert rede.corpos(BUSCADOR) == []


def test_websocket_mostra_o_erro_da_cota(rede):
    rede[BUSCADOR] = _erro(429)
    with TestClient(main.app).websocket_connect("/ws") as websocket:
        websocket.receive_json()
        assert _enviar(websocket, mensagem=PERGUNTA, pesquisar=True)[-1] == {
            "tipo": "erro", "id": "m1", "mensagem": pesquisa.FALHAS[modelos.COTA],
        }  # fmt: skip


def test_pesquisar_sim_nao_confirma_o_pedido_pendente(rede, cofre):
    with confirmacao.novo_turno(desconfiar=True) as turno:
        tools.criar_ou_editar_nota("X.md", "x")
    confirmacao.concluir_turno(turno)
    main._responder("sim", pesquisar=True)
    assert cofre == [] and len(rede.corpos(BUSCADOR)) == 1


def test_pesquisar_com_foto_ou_vazio_so_explica(rede):
    foto = imagem.Foto(b"\xff\xd8\xff\xe0foto", "image/jpeg")
    assert main._responder("o que é isso?", foto=foto, pesquisar=True).texto == pesquisa.SEM_FOTO
    assert main._responder(" ", pesquisar=True).texto == pesquisa.SEM_PERGUNTA
    assert rede.pedidos == []


def test_chat_por_http_lista_as_fontes_no_texto(rede):
    rede[PADRAO] = [_chamada("pesquisar_na_web", pergunta=PERGUNTA), _texto("b"), _texto("Pronto")]
    resposta = TestClient(main.app).post("/chat", json={"mensagem": "pesquisa baleias"}).json()["resposta"]
    assert "Fontes:\n- ibge.gov.br: https://www.ibge.gov.br/pagina" in resposta
