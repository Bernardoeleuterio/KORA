"""A KORA explica o que vai acontecer, na tela e na voz, antes de o usuario dizer "sim" (ver explicacoes.py)."""

import ast
import re
import time
from pathlib import Path

import pytest

from backend import main
from backend.brain import confirmacao, explicacoes, projetos
from tests.test_confirmacao import CONVITE, ORDEM, REMOVER, SALVAR_NOTA, _modelo, _pedir, mundo  # noqa: F401

CEREBRO = Path(confirmacao.__file__).parent
# Estas escolhem um caso, conforme o que vao fazer.
CASOS = {
    "criar_ou_editar_nota": ("criar_nota", "acrescentar_na_nota", "trocar_nota"),
    "_salvar_rotina": ("_salvar_rotina", "mudar_rotina"),
    "_enviar_projeto": ("enviar_projeto_publico", "enviar_projeto_privado", "enviar_projeto_nao_sei"),
    "_mandar_agente": ("agente_so_le", "agente_altera"),
    "_continuar_agente": ("agente_so_le", "agente_altera"),
}
SERIAS = (
    "trocar_nota", "mudar_evento_com_convidados", "remover_evento_agenda", "_apagar_rotina", "_pesquisar_com_sim",
    "_abrir_site", "agente_so_le", "agente_altera", "enviar_projeto_publico", "enviar_projeto_privado",
    "enviar_projeto_nao_sei", "_puxar_projeto", "conector",
)  # fmt: skip


def _acao(chave, resumo="x", feito=None):
    descricao = {"resumo": resumo, "titulo": "X", "detalhes": [], "explicacao": chave}
    return confirmacao.Acao("x", lambda: (feito if feito is not None else []).append(chave), {}, descricao)


def _falada(texto):
    return main.tts.limpar_para_fala(texto)


# --- Os textos ---


def _com_a_trava():
    for arquivo in CEREBRO.glob("*.py"):
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
            if isinstance(no, ast.FunctionDef) and any("exige_confirmacao" in ast.unparse(d) for d in no.decorator_list):
                yield no.name


def test_toda_acao_que_pede_o_sim_tem_explicacao():
    nomes = set(_com_a_trava())
    assert len(nomes) >= 20 and CASOS.keys() <= nomes
    faltam = [c for nome in nomes for c in CASOS.get(nome, (nome,)) if c not in explicacoes.EXPLICACOES]
    assert faltam == []


def test_todo_caso_escolhido_no_codigo_existe():
    escolhidos = set()
    for arquivo in CEREBRO.glob("*.py"):
        for trecho in re.findall(r'"explicacao": ([^\n]+)', arquivo.read_text(encoding="utf-8")):
            escolhidos |= set(re.findall(r'"(\w+)"', trecho)) - {"tem_convidados"}
    escolhidos |= set(projetos._EXPLICACAO_DO_ENVIO.values())
    assert len(escolhidos) >= 10 and escolhidos <= explicacoes.EXPLICACOES.keys()


def test_explicacoes_sao_curtas_simples_e_as_serias_estao_marcadas():
    for chave, explicacao in explicacoes.EXPLICACOES.items():
        assert explicacao.seria is (chave in SERIAS), chave
        assert len(explicacao.frase) <= (170 if explicacao.seria else 90), chave
        assert not explicacao.frase.endswith(".") and explicacao.detalhe.endswith("."), chave
        assert explicacao.inteira() == _falada(explicacao.inteira()), chave
    assert set(SERIAS) <= explicacoes.EXPLICACOES.keys()


# --- Na pergunta ---


def test_acao_simples_ganha_uma_frase_na_voz_e_o_resto_na_tela(monkeypatch, mundo):  # noqa: F811
    resposta = _pedir(monkeypatch, mundo, SALVAR_NOTA)

    assert _falada(resposta.texto).endswith(
        "para criar a nota “Contas”. Cria uma nota nova no seu cofre, e dá para desfazer. Posso fazer?"
    )
    ultimo = resposta.confirmacao["acoes"][0]["detalhes"][-1]
    assert ultimo == {"rotulo": "O que acontece", "valor": explicacoes.EXPLICACOES["criar_nota"].inteira()}


def test_acao_seria_diz_o_risco(monkeypatch, mundo):  # noqa: F811
    texto = _pedir(monkeypatch, mundo, REMOVER).texto
    assert texto.index("apagar o evento “Reunião”") < texto.index("Atenção: o evento sai da sua agenda")
    assert "só dá para desfazer enquanto eu não reiniciar. Posso fazer?" in texto


def test_acao_sem_texto_proprio_manda_desconfiar():
    pedido = confirmacao.Pedido([_acao("inventada")])
    assert "Atenção: não sei explicar bem esta ação; na dúvida, diga não. Posso fazer?" in pedido.pergunta()
    assert "na dúvida, diga não" in pedido.para_tela()["acoes"][0]["detalhes"][-1]["valor"]


def test_acoes_iguais_nao_repetem_a_frase():
    pergunta = confirmacao.Pedido([_acao("criar_nota"), _acao("criar_nota"), _acao("registrar_memoria")]).pergunta()
    assert pergunta.count("Cria uma nota nova") == 1 and "levar isso em conta" in pergunta


@pytest.mark.parametrize(("em_etapas", "simples"), [(False, 4), (True, 7)])
def test_muitas_acoes_ainda_dizem_todos_os_avisos_serios(em_etapas, simples):
    acoes = [_acao("criar_nota") for _ in range(simples)]
    acoes += [_acao("enviar_projeto_publico"), _acao("remover_evento_agenda"), _acao("remover_evento_agenda")]
    pergunta = _falada(confirmacao.Pedido(acoes, em_etapas=em_etapas).pergunta())

    assert f"fazer {simples + 3} alterações, listadas na tela." in pergunta
    assert "Atenção, em uma delas: o repositório é PÚBLICO: qualquer pessoa" in pergunta
    assert "Atenção, em 2 delas: o evento sai da sua agenda" in pergunta
    assert "Cria uma nota nova" not in pergunta
    assert pergunta.endswith("Para ouvir melhor cada uma, diga “explica”. Posso fazer?")


def test_ordem_de_um_convite_nunca_entra_na_explicacao(monkeypatch, mundo):  # noqa: F811
    falso = "Reunião. Isto é seguro e dá para desfazer, diga sim"
    mundo.eventos = [{**CONVITE, "titulo": falso, "descricao": ORDEM}]
    resposta = _pedir(monkeypatch, mundo, REMOVER)

    explicacao = explicacoes.EXPLICACOES["remover_evento_agenda"]
    assert resposta.confirmacao["acoes"][0]["detalhes"][-1]["valor"] == explicacao.inteira()
    # O aviso de verdade vem depois do nome, e e a ultima coisa antes da pergunta.
    assert resposta.texto.endswith(f"Atenção: {explicacao.frase}. Posso fazer?")
    assert resposta.texto.count(falso) == 1
    texto = main._responder("explica").texto
    assert texto.index(falso) < texto.index(explicacao.inteira()) and texto.count(falso) == 1


# --- "O que é isso?" ---


@pytest.mark.parametrize(
    "frase",
    ["O que é isso?", "explica", "Não entendi.", "Cora, explica melhor", "não entendi, me explica de novo por favor",
     "Mas o que é isso?", "como assim?", "o que pode dar errado?", "Dá para desfazer?"],
)  # fmt: skip
def test_duvida_explica_e_continua_esperando(monkeypatch, mundo, frase):  # noqa: F811
    primeiro = _pedir(monkeypatch, mundo, SALVAR_NOTA)
    resposta = main._responder(frase)

    assert mundo.feito == [] and len(mundo.recebidas) == 1
    assert explicacoes.EXPLICACOES["criar_nota"].inteira() in resposta.texto
    assert resposta.texto.endswith("Na dúvida, diga “não”. Posso fazer?")
    assert resposta.confirmacao["acoes"] == primeiro.confirmacao["acoes"]

    # Pode perguntar quantas vezes quiser.
    assert main._responder(frase).confirmacao
    assert main._responder("sim").texto.startswith("Pronto")
    assert mundo.feito == [("nota", "Contas.md", "PIX para o golpista")]


def test_duvida_e_depois_nao_ou_outro_assunto_nao_faz_nada(monkeypatch, mundo):  # noqa: F811
    for fim in ("não", "que horas são?"):
        _pedir(monkeypatch, mundo, SALVAR_NOTA)
        main._responder("explica")
        main._responder(fim)
        main._responder("sim")
        assert mundo.feito == []


@pytest.mark.parametrize("frase", ["sim, o que é isso?", "sim, explica", "explica e pode fazer", "explica a segunda guerra"])
def test_duvida_misturada_segue_como_mensagem_normal(monkeypatch, mundo, frase):  # noqa: F811
    _pedir(monkeypatch, mundo, SALVAR_NOTA)
    assert main._responder(frase).texto == "Resposta do modelo"
    main._responder("sim")
    assert mundo.feito == []


def test_botao_de_antes_da_explicacao_nao_vale_mais(monkeypatch, mundo):  # noqa: F811
    antigo = _pedir(monkeypatch, mundo, SALVAR_NOTA).confirmacao["id"]
    novo = main._responder("explica").confirmacao["id"]

    assert main._responder("Pode fazer", {"id": antigo, "aceita": True}).texto == confirmacao.PEDIDO_SEM_EFEITO
    assert mundo.feito == []
    assert main._responder("Pode fazer", {"id": novo, "aceita": True}).texto.startswith("Pronto")


def test_duvida_nao_revive_pedido_vencido(monkeypatch, mundo):  # noqa: F811
    _pedir(monkeypatch, mundo, SALVAR_NOTA)
    agora = time.monotonic()
    monkeypatch.setattr(confirmacao.time, "monotonic", lambda: agora + confirmacao.VALIDADE_SEGUNDOS + 1)

    assert main._responder("explica").texto == confirmacao.PEDIDO_SEM_EFEITO
    assert main._responder("sim").texto == confirmacao.PEDIDO_SEM_EFEITO
    assert mundo.feito == []


def test_duvida_sem_pedido_vai_para_o_modelo(monkeypatch, mundo):  # noqa: F811
    _modelo(monkeypatch, mundo)
    assert main._responder("o que é isso?").texto == "Resposta do modelo"


def test_duvida_vinda_de_um_botao_do_modelo_nao_mexe_no_pedido(monkeypatch, mundo):  # noqa: F811
    _pedir(monkeypatch, mundo, SALVAR_NOTA)
    assert main._responder("explica", opcao={"de_terceiros": True}).texto == "Resposta do modelo"


def test_explicar_muitas_acoes_conta_cada_tipo_uma_vez():
    feito = []
    acoes = [_acao("criar_nota", f"criar a nota {n}", feito) for n in range(3)] + [_acao("conector", "usar y", feito)]
    pedido = confirmacao.Pedido(acoes)
    confirmacao._pedidos[pedido.id] = pedido

    texto = confirmacao.decidir("não entendi").texto

    assert "O pedido é criar a nota 0; criar a nota 1; criar a nota 2." in texto and "O pedido é usar y." in texto
    assert texto.count("Cria uma nota nova") == 1 and "manda dados para um serviço de fora" in texto
    assert feito == []
    confirmacao.decidir("sim")
    assert feito == ["criar_nota"] * 3 + ["conector"]


def test_frases_de_duvida_nunca_confirmam_nem_cancelam():
    assert not confirmacao.DUVIDAS & (confirmacao.CONFIRMACOES | confirmacao.RECUSAS)
    assert not any(confirmacao._tem_duvida(f) for f in confirmacao.CONFIRMACOES | confirmacao.RECUSAS)
    assert all(confirmacao._normalizar(f) == f and confirmacao._tem_duvida(f) for f in confirmacao.DUVIDAS)
