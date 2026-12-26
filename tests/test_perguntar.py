"""Apagar ou mudar algo que ele ja tinha pergunta sempre, mesmo a pedido direto; criar algo novo, nao."""

import pytest

from backend import main
from backend.brain import confirmacao, google_agenda, lembretes, obsidian_tool, projetos, rotinas, silencio, tools
from tests.test_agenda import DENTISTA, OUTRO, _item, usar  # noqa: F401
from tests.test_confirmacao import MEU_EVENTO, _modelo, mundo  # noqa: F401
from tests.test_desfazer import Cofre
from tests.test_rotinas import NOTA, pasta  # noqa: F401

LISTA = "# Compras\n\n- leite\n- pão\n"


def _turno(*acoes, **extras):
    """O que cada acao devolveu e o pedido que ficou esperando, em um turno sem texto de terceiros."""
    with confirmacao.novo_turno(**extras) as turno:
        resultados = [acao() for acao in acoes]
    return resultados, confirmacao.concluir_turno(turno)


def _nota(texto, caminho="Compras.md"):
    return lambda: tools.criar_ou_editar_nota(caminho, texto)


@pytest.fixture
def compras(pasta):  # noqa: F811
    (pasta / "Compras.md").write_text(LISTA, encoding="utf-8")
    return pasta / "Compras.md"


def _tela(pedido):
    return {d["rotulo"]: d["valor"] for d in pedido.para_tela()["acoes"][0]["detalhes"]}


# --- Notas ---


@pytest.mark.parametrize(
    ("caminho", "texto"),
    [
        ("Nova.md", "oi"),
        ("Compras.md", LISTA + "- café\n"),
        ("Compras.md", LISTA.replace("- pão", "- café\n- pão")),
        ("Compras.md", LISTA.replace("\n\n", "\n\n\n")),
    ],
    ids=["nova", "no fim", "no meio", "so espaco"],
)
def test_nota_que_nao_perde_nada_vai_direto(pasta, compras, caminho, texto):  # noqa: F811
    _, pedido = _turno(_nota(texto, caminho))
    assert pedido is None
    assert (pasta / caminho).read_text(encoding="utf-8") == texto


@pytest.mark.parametrize(
    ("texto", "resumo", "falado"),
    [
        ("# Compras\n\n- café\n- pão\n", "mudar uma parte da nota “Compras”", "sai “leite”, e entra “café”."),
        ("# Compras\n", "mudar uma parte da nota", "sai “leite” e mais 1 linha, e não entra nada no lugar."),
        ("# Compras\n\n- pão\n- leite\n", "mudar uma parte da nota", "sai “"),
        ("outra coisa", "trocar todo o texto da nota", "sai “Compras” e mais 2 linhas, e entra “outra coisa”."),
        ("", "trocar todo o texto da nota", "não entra nada no lugar."),
    ],
    ids=["troca", "apaga parte", "outra ordem", "tudo", "esvazia"],
)
def test_nota_que_perde_algo_pergunta_e_diz_o_que_sai_e_o_que_entra(compras, texto, resumo, falado):
    [resultado], pedido = _turno(_nota(texto))

    assert compras.read_text(encoding="utf-8") == LISTA
    assert resultado == confirmacao.RESPOSTA_AO_MUDAR
    assert resumo in pedido.pergunta() and falado in pedido.pergunta()
    assert _tela(pedido)["Sai"] and _tela(pedido)["Texto"] == (texto.strip("\n") and texto or "(vazio)")

    assert confirmacao.decidir("sim").texto.startswith(f"Pronto, acabei de {resumo}")
    assert compras.read_text(encoding="utf-8") == texto


def test_acrescentar_com_texto_de_terceiros_pergunta_sem_dizer_que_apaga(compras):
    _, pedido = _turno(_nota(LISTA + "- café\n"), desconfiar=True)
    assert "acrescentar um texto na nota “Compras”. Na nota “Compras” entra “café”." in pedido.pergunta()
    assert "apagado" not in pedido.pergunta()


@pytest.mark.parametrize("desconfiar", [False, True])
def test_nota_que_mudou_entre_a_pergunta_e_o_sim_fica_como_esta(compras, desconfiar):
    _turno(_nota("# Compras\n\n- café\n"), desconfiar=desconfiar)
    compras.write_text(LISTA + "- ovos\n", encoding="utf-8")

    decisao = confirmacao.decidir("sim")

    assert "isso mudou depois da minha pergunta" in decisao.texto and "Pronto" not in decisao.texto
    assert decisao.feitas == []
    assert compras.read_text(encoding="utf-8") == LISTA + "- ovos\n"


def test_nota_nova_que_passou_a_existir_antes_do_sim_nao_e_apagada(pasta):  # noqa: F811
    _turno(_nota("da KORA", "Nova.md"), desconfiar=True)
    (pasta / "Nova.md").write_text("dele", encoding="utf-8")

    assert "não mexi" in confirmacao.decidir("sim").texto
    assert (pasta / "Nova.md").read_text(encoding="utf-8") == "dele"


def test_nota_escrita_em_outro_aparelho_conta_como_existente(monkeypatch, tmp_path):
    monkeypatch.setattr(main.config, "OBSIDIAN_VAULT_PATH", str(tmp_path / "kora"))
    cofre = Cofre(tmp_path)
    cofre.do_usuario({"Nova.md": "do computador\n"})

    _, pedido = _turno(_nota("da KORA\n", "Nova.md"))

    assert "sai “do computador”, e entra “da KORA”." in pedido.pergunta()
    cofre.do_usuario({"Nova.md": "do computador, de novo\n"})
    assert "não mexi" in confirmacao.decidir("sim").texto
    assert cofre.ler("Nova.md") == "do computador, de novo\n"


def test_duas_mudancas_na_mesma_nota_valem_com_um_sim(compras):
    _turno(_nota("um"), _nota("dois"))
    assert confirmacao.decidir("sim").texto.startswith("Pronto")
    assert compras.read_text(encoding="utf-8") == "dois"


# --- Agenda ---


def test_criar_evento_vai_direto_e_apagar_pergunta(usar):  # noqa: F811
    falsa = usar(DENTISTA)
    falsa.delete = lambda calendarId, eventId: type("P", (), {"execute": lambda _: falsa.itens.pop(eventId)})()

    criar = lambda: tools.criar_evento_agenda("Aula", "2030-08-16T10:00:00", "2030-08-16T11:00:00")  # noqa: E731
    [_, resultado], pedido = _turno(criar, lambda: tools.remover_evento_agenda("dentista"))

    assert falsa.titulos() == ["Aula", "Dentista"]
    assert resultado == confirmacao.RESPOSTA_AO_MUDAR
    assert pedido.pergunta().startswith(
        "Esta parte ainda não fiz: preciso da sua confirmação para apagar o evento “Dentista” de 15/08/2030 às 15:00."
    )
    confirmacao.decidir("sim")
    assert falsa.titulos() == ["Aula"]


def test_mudar_evento_pergunta_com_o_antes_e_o_depois(usar):  # noqa: F811
    falsa = usar(DENTISTA)
    _, pedido = _turno(lambda: tools.mudar_evento_agenda("dentista", "2030-08-16T09:00:00"))

    assert falsa.patches == []
    assert "o evento “Dentista” de 15/08/2030 às 15:00 para 16/08/2030 às 09:00." in pedido.pergunta()
    confirmacao.decidir("sim")
    assert len(falsa.patches) == 1


@pytest.mark.parametrize(
    "acao",
    [lambda: tools.mudar_evento_agenda("dentista", "2030-08-16"), lambda: tools.remover_evento_agenda("dentista")],
    ids=["mudar", "remover"],
)
def test_evento_que_mudou_entre_a_pergunta_e_o_sim_fica_como_esta(usar, acao):  # noqa: F811
    falsa = usar(DENTISTA)
    _turno(acao)
    falsa.itens["dentista"]["start"] = {"dateTime": "2030-08-15T14:00:00-03:00"}

    decisao = confirmacao.decidir("sim")

    assert "não mexi" in decisao.texto and decisao.feitas == []
    assert falsa.patches == [] and "dentista" in falsa.itens


def test_mudanca_impossivel_e_explicada_sem_pedir_um_sim(usar):  # noqa: F811
    usar({**DENTISTA, "organizer": OUTRO})
    [resultado], pedido = _turno(lambda: tools.mudar_evento_agenda("dentista", "2030-08-16"))
    assert confirmacao.foi_recusada(resultado) and pedido is None


def test_com_compromissos_parecidos_diz_qual_e(usar):  # noqa: F811
    outros = [
        _item("limpeza", "20T10:00:00-03:00", "20T11:00:00-03:00", "Limpeza no dentista"),
        _item("aula", "21T10:00:00-03:00", "21T11:00:00-03:00", "Aula"),
    ]
    usar(DENTISTA, *outros)
    listar = lambda: confirmacao.registrar_eventos([google_agenda._formatar_evento(item) for item in outros])  # noqa: E731

    _, pedido = _turno(listar, lambda: tools.remover_evento_agenda("dentista"))

    assert "apagar o evento “Dentista” de 15/08/2030 às 15:00. " in pedido.pergunta()
    assert "há outro parecido: “Limpeza no dentista”, de 20/08/2030 às 10:00." in pedido.pergunta()
    assert "Aula" not in pedido.pergunta()
    assert _tela(pedido)["Parecidos"] == "“Limpeza no dentista”, de 20/08/2030 às 10:00"


# --- Rotinas, lembretes e projetos ---


@pytest.fixture
def com_rotina(pasta):  # noqa: F811
    (pasta / "Memoria").mkdir()
    (pasta / rotinas.NOTA).write_text(NOTA, encoding="utf-8")
    return pasta / rotinas.NOTA


@pytest.mark.parametrize(
    ("acao", "resumo"),
    [
        (lambda: tools.apagar_rotina("Modo estudo"), "apagar a rotina “Modo estudo”. Os passos dela são: resumir"),
        (lambda: tools.salvar_rotina("Modo estudo", [], ["ler a agenda"]), "Hoje os passos da rotina “Modo estudo” são: "),
        # Ja perguntava, porque os passos valem como pedido dele em outros dias: continua.
        (lambda: tools.salvar_rotina("Modo foco", [], ["ler a agenda"]), "criar a rotina “Modo foco”"),
    ],
    ids=["apagar", "por cima", "nova"],
)
def test_rotina_pergunta_e_confere_de_novo(com_rotina, acao, resumo):
    _, pedido = _turno(acao)
    assert resumo in pedido.pergunta() and com_rotina.read_text(encoding="utf-8") == NOTA
    assert confirmacao.decidir("sim").texto.startswith("Pronto")

    com_rotina.write_text(NOTA, encoding="utf-8")
    _turno(acao)
    mudada = NOTA.replace("resumir a última", "ler a última") + "\n## Modo foco\n\n1. outra coisa\n"
    com_rotina.write_text(mudada, encoding="utf-8")
    assert "não mexi" in confirmacao.decidir("sim").texto
    assert com_rotina.read_text(encoding="utf-8") == mudada


def test_o_que_so_acrescenta_ou_nao_apaga_vai_direto(pasta, monkeypatch):  # noqa: F811
    monkeypatch.setattr(silencio, "_guardar", lambda ate: True)
    monkeypatch.setattr(silencio, "_baixar", lambda: None)
    resultados, pedido = _turno(
        lambda: tools.registrar_memoria("preferencia", "gosta de café"),
        lambda: tools.criar_lembrete_por_assunto(["TCC"], "perguntar a data da banca"),
        lambda: tools.concluir_lembrete("TCC"),
        lambda: tools.silenciar_lembretes(30),
        lambda: tools.silenciar_lembretes(0),
    )
    assert pedido is None and all(resultado != confirmacao.RESPOSTA_AO_MUDAR for resultado in resultados)
    # Concluir nao tira o lembrete da nota.
    assert "perguntar a data da banca" in obsidian_tool.read_note(lembretes.NOTA)


def test_desfazer_continua_direto_e_sem_pergunta(monkeypatch, tmp_path):
    monkeypatch.setattr(main.config, "OBSIDIAN_VAULT_PATH", str(tmp_path / "kora"))
    monkeypatch.setattr(tools.busca_semantica, "atualizar_em_segundo_plano", lambda: None)
    cofre = Cofre(tmp_path)
    tools.criar_ou_editar_nota("nota.md", "da KORA\n")

    _, pedido = _turno(tools.desfazer_ultima_mudanca)

    assert pedido is None and cofre.ler("nota.md") == "inicial\n"


def test_continuar_projeto_troca_arquivos_daqui_entao_pergunta(monkeypatch):
    monkeypatch.setattr(projetos, "ligado", lambda: True)
    monkeypatch.setattr(projetos.agentes_pastas, "escolher", lambda nome: ("site", "C:/site"))
    monkeypatch.setattr(projetos, "_abrir", lambda projeto: None)
    monkeypatch.setattr(projetos, "_nada_solto", lambda projeto: None)
    monkeypatch.setattr(projetos, "_ler_resumo", lambda nome: {})

    [resultado], pedido = _turno(lambda: projetos.continuar_projeto("site"))

    assert resultado["situacao"] == confirmacao.AGUARDANDO
    assert "atualizar o projeto “site”" in pedido.pergunta()


# --- A conversa inteira ---

APAGAR = ("remover_evento_agenda", {"evento_id": "meu1"})


@pytest.mark.parametrize(
    ("do_modelo", "fica"),
    [
        ("Pronto, apaguei o dentista.", False),
        ("O evento foi removido.", False),
        ("Quer que eu apague mesmo o dentista?", False),
        ("Certo", False),
        ("Certo, o dentista é às 14h.", True),
        ("Você também tem aula amanhã.", True),
    ],
)
def test_uma_pergunta_so_e_sem_dizer_que_ja_fez(monkeypatch, mundo, do_modelo, fica):  # noqa: F811
    mundo.eventos = [MEU_EVENTO]
    _modelo(monkeypatch, mundo, [APAGAR], texto=do_modelo)

    resposta = main._responder("apaga o dentista")

    assert mundo.feito == [] and resposta.confirmacao
    assert resposta.texto.startswith(do_modelo if fica else "Ainda não fiz nada: ")
    assert resposta.texto.count("?") == 1


@pytest.mark.parametrize("frase", ["sim, mas só o de amanhã", "acho que sim", "não"])
def test_so_um_sim_inteiro_apaga(monkeypatch, mundo, frase):  # noqa: F811
    mundo.eventos = [MEU_EVENTO]
    _modelo(monkeypatch, mundo, [APAGAR])
    main._responder("apaga o dentista")
    _modelo(monkeypatch, mundo)

    main._responder(frase)
    main._responder("sim")

    assert mundo.feito == []


def test_o_modelo_sabe_que_o_sistema_pergunta():
    com = main.llm._resolver_instrucao(main.llm.INSTRUCAO_SISTEMA_PADRAO, pode_registrar=True)
    sem = main.llm._resolver_instrucao(main.llm.INSTRUCAO_SISTEMA_PADRAO, pode_registrar=False)
    assert main.llm.INSTRUCAO_MUDANCAS in com and main.llm.INSTRUCAO_MUDANCAS not in sem
