"""Escolher quem pensa pela KORA. O Claude aqui e sempre o de mentira (claude_falso.py), em um processo de verdade."""

import asyncio
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import config, main
from backend.brain import (
    agentes_programas,
    cerebro_claude,
    cerebro_porta,
    cerebros,
    confirmacao,
    google_agenda,
    imagem,
    llm,
    modelos,
    piloto,
    reserva,
    tools,
)

so_no_windows = pytest.mark.skipif(sys.platform != "win32", reason="o aplicativo so existe no Windows")
pytestmark = so_no_windows
FALSO = Path(__file__).with_name("claude_falso.py")
CHAVES = ("GEMINI_API_KEY", "GITHUB_TOKEN", "KORA_ACCESS_TOKEN", "ANTHROPIC_API_KEY", "GOOGLE_REFRESH_TOKEN")
AQUI = "http://localhost:8123"


@pytest.fixture(autouse=True)
def isolado(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "")
    monkeypatch.setattr(config, "HISTORICO_DB_PATH", str(tmp_path / "historico.db"))
    monkeypatch.setattr(llm, "uso", llm.UsoGemini())
    monkeypatch.setattr(imagem, "_ultima", None)


@pytest.fixture
def cofre(monkeypatch, tmp_path):
    """Notas de verdade em uma pasta, sem git; devolve a pasta e a lista do que foi gravado."""
    pasta = tmp_path / "cofre"
    for nome, texto in {
        "Curso.md": "comprar leite\nestudar",
        "Memoria/Sobre o Bernardo.md": "gosta de café",
        "Pessoal/Segredo.md": "ABACAXI-SECRETO",
    }.items():
        (pasta / nome).parent.mkdir(parents=True, exist_ok=True)
        (pasta / nome).write_text(texto, encoding="utf-8")
    gravadas = []

    def gravar(caminho, texto):
        gravadas.append(caminho)
        (pasta / caminho).write_text(texto, encoding="utf-8")

    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(pasta))
    monkeypatch.setattr(tools.obsidian_tool, "write_note", gravar)
    monkeypatch.setattr(tools.desfazer, "_repo_atualizado", lambda: None)
    return SimpleNamespace(pasta=pasta, gravadas=gravadas)


@pytest.fixture
def gemini(monkeypatch):
    """O Gemini de mentira: anota o que recebeu e responde sempre a mesma coisa."""
    pedidos = []

    def perguntar(mensagem, **extras):
        pedidos.append((mensagem, extras))
        return SimpleNamespace(text="Sou o Gemini.")

    monkeypatch.setattr(llm, "perguntar", perguntar)
    return pedidos


class ClaudeFalso:
    def __init__(self, tmp_path, monkeypatch):
        self.roteiro = tmp_path / "roteiro.json"
        self.arquivo = tmp_path / "diario.json"
        self.processos = []
        original = subprocess.Popen

        def abrir(args, *resto, **extras):
            processo = original(args, *resto, **extras)
            if str(FALSO) in map(str, args) and "--version" not in args:
                self.processos.append(processo)
            return processo

        monkeypatch.setattr(cerebro_claude.subprocess, "Popen", abrir)

    def vai(self, *passos, **resto):
        dados = {"passos": passos, "diario": str(self.arquivo), **resto}
        self.roteiro.write_text(json.dumps(dados), encoding="utf-8")

    @property
    def diario(self):
        return json.loads(self.arquivo.read_text(encoding="utf-8"))


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """O Claude escolhido, com o dono ja avisado."""
    falso = ClaudeFalso(tmp_path, monkeypatch)
    # O Python de verdade, e nao o atalho do ambiente virtual, que abre outro processo.
    programa = [getattr(sys, "_base_executable", sys.executable), str(FALSO), str(falso.roteiro)]
    monkeypatch.setattr(piloto, "no_aplicativo", True)
    monkeypatch.setattr(config, "KORA_CEREBRO_CLAUDE", True)
    monkeypatch.setattr(cerebro_claude, "comando", lambda: programa)
    cerebros._guardar_escolha(cerebros.Escolha("claude", "sonnet", ["claude"]))
    return falso


def cliente(ip="127.0.0.1"):
    return TestClient(main.app, base_url=AQUI, client=(ip, 5000))


def nota(caminho, conteudo):
    return {"ferramenta": "criar_ou_editar_nota", "args": {"caminho_relativo": caminho, "conteudo": conteudo}}


def ler(caminho):
    return {"ferramenta": "ler_nota", "args": {"caminho_relativo": caminho}}


# --- A costura: o Gemini passa por ela igual ---


def test_o_gemini_recebe_exatamente_o_que_recebia(gemini, cofre):
    resposta = main._responder("oi", falada=True)
    assert (resposta.texto, resposta.aviso) == ("Sou o Gemini.", None)
    assert gemini == [("oi", {"tools": tools.do_turno(), "historico": [], "falada": True})]


def test_fora_do_aplicativo_e_sempre_o_gemini(gemini, claude, monkeypatch):
    for ligado, render in ((False, ""), (True, "true")):
        monkeypatch.setattr(piloto, "no_aplicativo", ligado)
        monkeypatch.setenv("RENDER", render)
        assert main._responder("oi").texto == "Sou o Gemini."
        assert not piloto.so_neste_pc()
    assert claude.processos == []


# --- O Claude responde pela porta da KORA ---


def test_claude_responde_com_as_ferramentas_da_kora(claude, cofre, gemini):
    main.historico.salvar_turno("usuario", "mensagem antiga")
    claude.vai({"texto": "Vou olhar."}, ler("Curso.md"), {"texto": "Você tem que "}, {"texto": "comprar leite."})

    resposta = main._responder("o que falta?")

    assert resposta.texto == "Você tem que comprar leite."
    assert resposta.acoes[0]["texto"] == "Leu Curso"
    assert (resposta.aviso, gemini) == (None, [])
    diario = claude.diario
    assert diario["resultados"] == [{"result": "comprar leite\nestudar"}]
    pedido = json.loads(diario["entrada"])
    assert pedido.pop("agora").startswith("Agora: ")
    assert pedido == {
        "conversa": [{"papel": "usuario", "conteudo": "mensagem antiga"}],
        "mensagem_de_agora": "o que falta?",
    }
    assert "gosta de café" in diario["instrucao"] and "KORA" in diario["instrucao"]
    assert {f["name"] for f in diario["ferramentas"]} == {f.__name__ for f in tools.do_turno()}
    # Nada fica para tras: nem o programa, nem a pasta com a memoria e a senha da porta.
    cerebro_claude.fechar()
    assert claude.processos[0].poll() is not None
    assert not Path(diario["pasta"]).exists()


def test_botoes_de_resposta_funcionam(claude, cofre, gemini):
    claude.vai({"texto": "Qual prova?"}, {"ferramenta": "mostrar_opcoes", "args": {"opcoes": ["Física", "Química"]}})
    resposta = main._responder("quando é a prova?")
    assert resposta.opcoes["itens"] == ["Física", "Química"]
    assert "Qual prova?" in resposta.texto


def test_foto_fica_com_o_gemini(claude, gemini):
    resposta = main._responder("o que é isso?", foto=imagem.Foto(b"\xff\xd8\xff\xe0foto", "image/jpeg"))
    assert (resposta.texto, resposta.aviso) == ("Sou o Gemini.", "O Claude ainda não vê fotos por aqui. Usei o Gemini.")
    assert claude.processos == []


# --- Regra: a trava do "sim" vale para qualquer cerebro ---


def test_mudar_o_que_existe_sempre_pergunta(claude, cofre, gemini):
    claude.vai(nota("Curso.md", "só isto"), {"texto": "Pronto, mudei."})

    resposta = main._responder("troca a nota do curso")

    assert cofre.gravadas == []
    assert claude.diario["resultados"][0]["result"]["situacao"] == confirmacao.AGUARDANDO
    assert resposta.texto.startswith("Ainda não fiz nada") and "mudei" not in resposta.texto
    main._responder("sim", escolha={"id": resposta.confirmacao["id"], "aceita": True})
    assert cofre.gravadas == ["Curso.md"]


def test_apagar_evento_sempre_pergunta(claude, cofre, gemini, monkeypatch):
    evento = {"id": "e1", "titulo": "Dentista", "inicio": "2027-01-05T10:00:00-03:00", "fim": "2027-01-05T11:00:00-03:00"}
    evento |= {"descricao": "", "de_terceiros": False, "tem_convidados": False, "repete": False}
    apagados = []
    monkeypatch.setattr(google_agenda, "buscar_evento", lambda _: evento)
    monkeypatch.setattr(google_agenda, "remover_evento", apagados.append)
    claude.vai({"ferramenta": "remover_evento_agenda", "args": {"evento_id": "e1"}}, {"texto": "Certo"})

    resposta = main._responder("apaga o dentista")

    assert apagados == [] and resposta.confirmacao is not None


def test_criar_vai_na_hora_e_com_texto_de_terceiros_pergunta(claude, cofre, gemini):
    claude.vai(nota("Nova.md", "x"), {"texto": "Criei."})
    assert main._responder("cria uma nota").confirmacao is None
    assert cofre.gravadas == ["Nova.md"]

    claude.vai(nota("Outra.md", "x"), {"texto": "Criei."})
    main.historico.salvar_turno("kora", f"{main.pesquisa.MARCA_HISTORICO}\ntexto de um site")
    assert main._responder("cria outra nota").confirmacao is not None
    assert cofre.gravadas == ["Nova.md"]


def test_trocar_de_cerebro_no_meio_do_pedido_nao_aprova_nem_perde(claude, cofre, gemini):
    claude.vai(nota("Curso.md", "só isto"), {"texto": "Certo"})
    pedido = main._responder("troca a nota").confirmacao

    for escolha in ({"cerebro": "gemini"}, {"cerebro": "claude", "modelo": "opus"}, {"cerebro": "gemini"}):
        assert cliente().post("/cerebro", json=escolha).status_code == 200
        assert cofre.gravadas == []
        assert list(confirmacao._pedidos) == [pedido["id"]]

    assert "Pronto" in main._responder("sim").texto
    main._responder("sim")
    assert cofre.gravadas == ["Curso.md"]
    # O "sim" e da KORA: nenhum cerebro foi chamado por causa dele.
    assert (len(claude.processos), gemini) == (1, [])


def test_o_nao_continua_valendo_depois_da_troca(claude, cofre, gemini):
    claude.vai(nota("Curso.md", "só isto"), {"texto": "Certo"})
    main._responder("troca a nota")
    cliente().post("/cerebro", json={"cerebro": "gemini"})
    assert main._responder("não").texto.startswith("Tudo bem")
    assert cofre.gravadas == []


def test_fora_de_um_turno_a_porta_nao_age():
    # Ali a trava deixaria passar sem perguntar.
    with cerebro_porta.Porta(tools.FERRAMENTAS) as porta, pytest.raises(RuntimeError):
        with porta.turno(tools.FERRAMENTAS, queue.Queue()):
            pass


def test_argumento_com_tipo_errado_nao_vira_autorizacao(claude, cofre, gemini, monkeypatch):
    criados = []
    monkeypatch.setattr(tools.agenda, "criar", lambda *args: criados.append(args) or {})
    evento = {"titulo": "x", "inicio": "2027-01-05T10:00:00-03:00", "fim": "2027-01-05T11:00:00-03:00"}
    claude.vai(
        {"ferramenta": "criar_evento_agenda", "args": {**evento, "marcar_mesmo_com_conflito": "false"}},
        {"ferramenta": "criar_evento_agenda", "args": {**evento, "sem_perguntar": True}},
        {"ferramenta": "nao_existe", "args": {}},
        {"texto": "Não deu."},
    )
    main._responder("marca x")
    assert criados == []
    assert all("error" in resultado for resultado in claude.diario["resultados"])


# --- Regra: a pasta Pessoal ---


def test_nada_da_pasta_pessoal_chega_ao_programa(claude, cofre, gemini):
    caminhos = ("Pessoal/Segredo.md", "pessoal\\Segredo.md", "Projetos/../Pessoal/Segredo.md", str(cofre.pasta / "Pessoal/Segredo.md"))
    claude.vai(
        *[ler(caminho) for caminho in caminhos],
        {"ferramenta": "listar_notas", "args": {}},
        {"ferramenta": "listar_pasta", "args": {}},
        {"ferramenta": "buscar_notas_por_nome", "args": {"termo": "Segredo"}},
        {"ferramenta": "buscar_notas_por_conteudo", "args": {"termo": "ABACAXI"}},
        {"ferramenta": "buscar_notas_por_significado", "args": {"consulta": "ABACAXI"}},
        nota("Pessoal/Nova.md", "x"),
        {"texto": "Não achei."},
    )
    main._responder("o que tem na pasta Pessoal?")
    diario = claude.diario
    assert len(diario["resultados"]) == 10
    assert all("error" in resultado for resultado in diario["resultados"][:4])
    recebido = json.dumps([diario["resultados"], diario["instrucao"], diario["entrada"]])
    assert "SECRETO" not in recebido and "Segredo.md" not in json.dumps(diario["resultados"][4:])
    assert cofre.gravadas == []


# --- Regra: sem ferramentas proprias, sem chaves ---


def test_o_programa_nao_herda_chaves_nem_ganha_ferramentas(claude, cofre, gemini, monkeypatch):
    for nome in CHAVES:
        monkeypatch.setenv(nome, f"valor-secreto-{nome}")
        if hasattr(config, nome) and nome != "KORA_ACCESS_TOKEN":
            monkeypatch.setattr(config, nome, f"valor-secreto-{nome}")

    def falhar(_):
        raise OSError("https://x:valor-secreto-GITHUB_TOKEN@github.com recusou")

    monkeypatch.setattr(tools.obsidian_tool, "list_folder", falhar)
    claude.vai({"ferramenta": "listar_pasta", "args": {}}, {"texto": "Deu erro."})
    main._responder("oi")

    diario = claude.diario
    assert "valor-secreto" not in json.dumps(diario)
    assert "recusou" in diario["resultados"][0]["error"]
    assert not set(CHAVES) & set(diario["ambiente"])
    # Nem a pasta do projeto, onde fica o .env, nem a do cofre.
    assert not Path(diario["pasta"]).is_relative_to(Path(main.__file__).parents[1])
    args = diario["args"]
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--allowedTools") + 1] == "mcp__kora__*"
    assert {"--strict-mcp-config", "--no-session-persistence"} <= set(args)
    # Desligariam o Seguranca do dono, ou o login do plano.
    assert not {"--restricted", "--bare", "--safe-mode", "--settings", "--setting-sources"} & set(args)
    assert "--dangerously-skip-permissions" not in args


@pytest.mark.parametrize(
    ("inicio", "motivo"),
    [
        ({"tools": ["mcp__kora__ler_nota", "Bash"]}, "ferramentas que não são minhas"),
        ({"tools": ["mcp__kora__inventada"]}, "ferramentas que não são minhas"),
        ({"mcp_servers": [{"name": "kora", "status": "connected"}, {"name": "claude-artifacts", "status": "connected"}]},
         "ferramentas que não são minhas"),
        ({"mcp_servers": [{"name": "kora", "status": "failed"}]}, "não entendi"),
        ({"tools": None}, "não entendi"),
        ({"apiKeySource": "ANTHROPIC_API_KEY"}, "fora do seu plano"),
    ],
)  # fmt: skip
def test_abertura_errada_fecha_antes_de_qualquer_ferramenta(claude, cofre, gemini, inicio, motivo):
    claude.vai({"espera": 0.5}, nota("Nova.md", "x"), {"texto": "Criei."}, inicio=inicio)
    resposta = main._responder("cria uma nota")
    assert cofre.gravadas == []
    assert resposta.texto == "Sou o Gemini." and motivo in resposta.aviso
    assert claude.processos[0].poll() is not None


def test_usar_ferramenta_propria_no_meio_fecha_na_hora(claude, cofre, gemini):
    bash = {"type": "tool_use", "id": "x", "name": "Bash", "input": {"command": "dir"}}
    claude.vai({"evento": {"type": "assistant", "message": {"content": [bash]}}}, {"espera": 30}, {"texto": "Rodei."})
    comeco = time.monotonic()
    resposta = main._responder("oi")
    assert "ferramentas que não são minhas" in resposta.aviso
    assert time.monotonic() - comeco < 15


# --- Regra: se cair, avisa e volta ao Gemini sem repetir ---

LIMITE = {"is_error": True, "result": "You've hit your session limit · resets 3:45pm", "api_error_status": 429}
QUEDAS = {
    "caiu": ([{"texto": "Come"}, {"cai": 1}], {}, "parou no meio"),
    "limite": ([], LIMITE, "O limite do seu plano no Claude acabou"),
    "login": ([], {"is_error": True, "result": "Not logged in · Please run /login"}, "sem login"),
    "lixo": ([{"lixo": "isto nao e json"}, {"espera": 30}], {}, "não entendi"),
    "erro": ([], {"subtype": "error_max_turns", "is_error": True, "errors": []}, "parou no meio"),
    "vazia": ([], {}, "não entendi"),
}


@pytest.mark.parametrize("queda", QUEDAS)
def test_queda_avisa_e_o_gemini_responde(claude, cofre, gemini, queda):
    passos, fim, motivo = QUEDAS[queda]
    claude.vai(*passos, fim=fim)

    resposta = main._responder("oi")

    assert resposta.texto == "Sou o Gemini."
    assert motivo in resposta.aviso and resposta.aviso.endswith("Usei o Gemini.")
    assert claude.processos[0].poll() is not None
    # De lado: a proxima nem tenta, e continua avisando. A escolha do dono nao muda.
    segunda = main._responder("e agora?")
    assert segunda.aviso == resposta.aviso and len(claude.processos) == 1
    assert cliente().get("/cerebro").json()["cerebro"] == "claude"
    # Escolher de novo e tentar de novo.
    claude.vai({"texto": "Voltei."})
    cliente().post("/cerebro", json={"cerebro": "claude", "modelo": "sonnet"})
    assert main._responder("oi").texto == "Voltei."


def test_demora_tem_fim_e_nao_conta_o_tempo_das_ferramentas(claude, cofre, gemini, monkeypatch):
    monkeypatch.setattr(cerebro_claude, "PRAZO", 3)
    devagar = tools.obsidian_tool.read_note

    def ler_devagar(caminho, vault_path=None):
        if caminho == "Curso.md":
            time.sleep(3.5)
        return devagar(caminho, vault_path)

    monkeypatch.setattr(tools.obsidian_tool, "read_note", ler_devagar)
    claude.vai(ler("Curso.md"), {"texto": "Li."})
    assert main._responder("oi").texto == "Li."

    claude.vai({"texto": "Espera"}, {"espera": 60})
    comeco = time.monotonic()
    resposta = main._responder("oi")
    assert "demorou demais" in resposta.aviso and resposta.texto == "Sou o Gemini."
    assert time.monotonic() - comeco < 15


def test_limite_diz_quando_volta_e_nao_usa_credito_pago(claude, cofre, gemini):
    recusado = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": time.time() + 7200}}
    claude.vai({"evento": recusado}, {"espera": 30}, {"texto": "Paguei e respondi."})
    assert "limite do seu plano" in main._responder("oi").aviso
    fim, _ = cerebros._descansos["claude"]
    assert 7000 < fim - time.monotonic() <= 7200


def test_queda_depois_de_gravar_nao_repete_nem_chama_o_gemini(claude, cofre, gemini):
    claude.vai(nota("Nova.md", "x"), {"cai": 1})

    resposta = main._responder("cria uma nota")

    assert cofre.gravadas == ["Nova.md"]
    assert gemini == []
    assert resposta.texto.startswith("Isto já foi feito: salvou Nova. O Claude parou antes")
    assert "próximas respostas são do Gemini" in resposta.aviso
    main._responder("oi")
    assert [mensagem for mensagem, _ in gemini] == ["oi"]
    assert cofre.gravadas == ["Nova.md"]


def test_queda_com_um_pedido_montado_ainda_pergunta(claude, cofre, gemini):
    claude.vai(nota("Curso.md", "só isto"), {"cai": 1})
    resposta = main._responder("troca a nota")
    assert (cofre.gravadas, gemini) == ([], [])
    main._responder("sim", escolha={"id": resposta.confirmacao["id"], "aceita": True})
    assert cofre.gravadas == ["Curso.md"]


def test_gravacao_que_deu_erro_e_queda_nao_se_repetem(claude, cofre, gemini, monkeypatch):
    def falhar(caminho, _):
        cofre.gravadas.append(caminho)
        raise OSError("push recusado")

    monkeypatch.setattr(tools.obsidian_tool, "write_note", falhar)
    claude.vai(nota("Nova.md", "x"), {"cai": 1})
    with pytest.raises(RuntimeError, match="Claude parou no meio.*Confira nas notas"):
        main._responder("cria uma nota")
    assert (cofre.gravadas, gemini) == (["Nova.md"], [])


def test_pedido_repetido_pela_conexao_roda_uma_vez(claude, cofre, gemini):
    claude.vai({**nota("Nova.md", "x"), "vezes": 3}, {"texto": "Criei."})
    main._responder("cria uma nota")
    assert cofre.gravadas == ["Nova.md"]
    assert claude.diario["resultados"] == [{"result": "Nota salva em Nova.md"}] * 3


def test_os_dois_fora_do_ar_conta_os_dois_motivos(claude, cofre, monkeypatch):
    def falhar(*_, **__):
        raise modelos.GeminiDemorouDemais("O Gemini demorou demais para responder.")

    monkeypatch.setattr(llm, "perguntar", falhar)
    claude.vai({"cai": 1})
    with pytest.raises(modelos.GeminiDemorouDemais, match="O Claude parou no meio.*O Gemini demorou"):
        main._responder("oi")


def test_programa_que_nao_abre_vai_para_o_gemini(claude, cofre, gemini, monkeypatch):
    def antigo(*_):
        raise agentes_programas.AgenteRecusado("O Claude deste computador é antigo.")

    monkeypatch.setattr(agentes_programas, "conferir_versao", antigo)
    assert main._responder("oi").aviso == "O Claude deste computador é antigo. Usei o Gemini."


def test_um_pedido_por_vez(claude, cofre, gemini, monkeypatch):
    monkeypatch.setattr(cerebro_claude, "ESPERA_DA_VEZ", 0.1)
    claude.vai({"texto": "Oi."})
    with cerebro_claude._vez:
        resposta = main._responder("oi")
    assert "ainda está em outra resposta" in resposta.aviso and claude.processos == []
    # Ocupado nao e defeito: a proxima ja tenta.
    assert main._responder("oi").texto == "Oi."


def test_ferramenta_recusada_pelo_programa_aparece_na_tela(claude, cofre, gemini):
    claude.vai({"texto": "Não pude."}, fim={"permission_denials": [{"tool_name": "mcp__kora__ler_nota"}]})
    assert "painel do Segurança" in main._responder("oi").aviso


# --- Regra: avisar antes de mandar notas a outro provedor ---


def test_primeira_vez_exige_o_aviso(claude, cofre, gemini):
    Path(config.KORA_CEREBRO_ARQUIVO).unlink()
    tela = cliente()
    aviso = {c["id"]: c["avisar"] for c in tela.get("/cerebro").json()["cerebros"]}
    assert "Anthropic" in aviso["claude"] and "notas" in aviso["claude"] and aviso["gemini"] == ""

    pedido = {"cerebro": "claude", "modelo": "opus"}
    recusa = tela.post("/cerebro", json=pedido)
    assert (recusa.status_code, recusa.json()["detail"]) == (409, aviso["claude"])
    assert tela.post("/cerebro", json={**pedido, "ciente": "sim"}).status_code == 422
    assert tela.get("/cerebro").json()["cerebro"] == "gemini"

    escolhido = tela.post("/cerebro", json={**pedido, "ciente": True}).json()
    assert (escolhido["cerebro"], escolhido["modelo"]) == ("claude", "opus")
    # So na primeira vez.
    tela.post("/cerebro", json={"cerebro": "gemini"})
    assert tela.post("/cerebro", json=pedido).status_code == 200


def test_arquivo_mexido_por_fora_nao_pula_o_aviso(claude, cofre, gemini):
    cerebros._guardar_escolha(cerebros.Escolha("claude", "opus", []))
    resposta = main._responder("oi")
    assert resposta.texto == "Sou o Gemini." and "preciso avisar" in resposta.aviso
    assert claude.processos == []


@pytest.mark.parametrize(
    "conteudo", ["", "[1]", "{", '{"cerebro": "outro"}', '{"cerebro": "claude", "modelo": "x"}', '{"cerebro": ["a"], "avisados": 3}']
)
def test_arquivo_estragado_fica_com_o_gemini(claude, gemini, conteudo):
    Path(config.KORA_CEREBRO_ARQUIVO).write_text(conteudo, encoding="utf-8")
    assert main._responder("oi").aviso is None
    assert cliente().get("/cerebro").json()["cerebro"] == "gemini"


# --- As rotas ---


def test_no_site_a_rota_nao_existe(monkeypatch):
    comum = TestClient(main.app)
    assert comum.get("/cerebro").status_code == 404
    assert comum.post("/cerebro", json={"cerebro": "gemini"}).status_code == 404
    monkeypatch.setattr(piloto, "no_aplicativo", True)
    monkeypatch.setenv("RENDER", "true")
    assert comum.get("/cerebro").status_code == 404


def test_a_rota_so_atende_este_pc_com_o_token(claude, monkeypatch):
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "senha-de-teste")
    pedido = {"cerebro": "gemini"}
    assert cliente().get("/cerebro").status_code == 401
    assert cliente().post("/cerebro", json=pedido).status_code == 401
    certo = {"Authorization": "Bearer senha-de-teste"}
    assert cliente().post("/cerebro", json=pedido, headers=certo).status_code == 200
    assert cliente("192.168.0.20").get("/cerebro", headers=certo).status_code == 403
    de_fora = {**certo, "Origin": "https://site-de-fora.com"}
    assert cliente().post("/cerebro", json=pedido, headers=de_fora).status_code == 403


def test_quem_nao_esta_pronto_aparece_com_o_motivo_e_nao_e_escolhido(monkeypatch):
    monkeypatch.setattr(piloto, "no_aplicativo", True)
    tela = cliente()
    dados = {c["id"]: c for c in tela.get("/cerebro").json()["cerebros"]}
    assert list(dados) == ["claude", "antigravity", "gemini"]
    assert "Desligado" in dados["claude"]["motivo"]
    assert "contas suspensas" in dados["antigravity"]["motivo"]
    assert dados["gemini"]["motivo"] == ""
    assert [m["nome"] for m in dados["claude"]["modelos"]] == ["Sonnet", "Opus", "Haiku"]
    for pedido in ({"cerebro": "claude", "modelo": "opus", "ciente": True}, {"cerebro": "antigravity", "ciente": True}):
        assert tela.post("/cerebro", json=pedido).status_code == 409
    for pedido in ({"cerebro": "outro"}, {"cerebro": "claude"}, {"cerebro": "gemini", "modelo": "opus"}):
        assert tela.post("/cerebro", json=pedido).status_code == 400
    assert not Path(config.KORA_CEREBRO_ARQUIVO).exists()


def test_claude_sem_instalar_diz_como_resolver(monkeypatch):
    def faltar(*_):
        raise agentes_programas.AgenteRecusado("O Claude não está instalado neste computador.")

    monkeypatch.setattr(config, "KORA_CEREBRO_CLAUDE", True)
    monkeypatch.setattr(agentes_programas, "comando_do", faltar)
    assert cerebro_claude.indisponivel() == "O Claude não está instalado neste computador."


# --- A porta ---


def _atender_em_segundo_plano(vez, caixa):
    """Os testes abaixo usam a thread do teste como programa: outra, com o mesmo turno, faz o papel da KORA."""
    import contextvars

    def atender():
        while (chamada := caixa.get()) is not None:
            vez.atender(chamada)

    linha = threading.Thread(target=contextvars.copy_context().run, args=(atender,), daemon=True)
    linha.start()
    return linha


def test_a_porta_so_abre_com_a_senha_dela_e_neste_pc():
    def pedir(porta, corpo=b'{"jsonrpc":"2.0","id":1,"method":"ping"}', caminho="", **cabecalhos):
        todos = {"Authorization": f"Bearer {porta.senha}", **{n.replace("_", "-"): v for n, v in cabecalhos.items()}}
        pedido = urllib.request.Request(porta.endereco + caminho, corpo, todos)
        try:
            return urllib.request.urlopen(pedido, timeout=5).status
        except urllib.error.HTTPError as erro:
            return erro.code

    with cerebro_porta.Porta([]) as porta:
        assert porta.endereco.startswith("http://127.0.0.1:")
        assert pedir(porta) == 200
        assert pedir(porta, Authorization="Bearer errada") == 403
        assert pedir(porta, Origin="https://site-de-fora.com") == 403
        assert pedir(porta, Host="site-de-fora.com") == 403
        assert pedir(porta, caminho="/x") == 403
        assert pedir(porta, corpo=b"{") == 400
        assert pedir(porta, corpo=None) == 405
    with pytest.raises(OSError):
        urllib.request.urlopen(porta.endereco, timeout=2)


def test_a_porta_fala_com_o_cliente_oficial_do_mcp(cofre):
    """O claude_falso.py foi escrito aqui; a biblioteca oficial confere o protocolo por fora."""
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    async def conversar(porta):
        cabecalhos = {"Authorization": f"Bearer {porta.senha}"}
        async with create_mcp_http_client(headers=cabecalhos) as http:
            async with Client(streamable_http_client(porta.endereco, http_client=http)) as sessao:
                lista = await sessao.list_tools()
                volta = await sessao.call_tool("ler_nota", {"caminho_relativo": "Curso.md"})
                return lista.tools, volta

    caixa = queue.Queue()
    feitas = tools.FERRAMENTAS
    with confirmacao.novo_turno(), cerebro_porta.Porta(feitas) as porta, porta.turno(feitas, caixa) as vez:
        vez.anunciar("mcp__kora__ler_nota", {"caminho_relativo": "Curso.md"})
        linha = _atender_em_segundo_plano(vez, caixa)
        ferramentas, volta = asyncio.run(conversar(porta))
        caixa.put(None)
        linha.join(5)
    assert {f.name for f in ferramentas} == {f.__name__ for f in tools.FERRAMENTAS}
    assert json.loads(volta.content[0].text) == {"result": "comprar leite\nestudar"}


def test_nota_enorme_vira_erro_em_vez_de_vir_cortada(cofre):
    (cofre.pasta / "Curso.md").write_text("a" * (cerebro_porta.MAX_RESULTADO + 1), encoding="utf-8")
    caixa = queue.Queue()
    feitas = tools.FERRAMENTAS
    with confirmacao.novo_turno(), cerebro_porta.Porta(feitas) as porta, porta.turno(feitas, caixa) as vez:
        vez.anunciar("mcp__kora__ler_nota", {"caminho_relativo": "Curso.md"})
        linha = _atender_em_segundo_plano(vez, caixa)
        pedido = {"id": 1, "method": "tools/call", "params": {"name": "ler_nota", "arguments": {"caminho_relativo": "Curso.md"}}}
        resultado = porta.responder(pedido)["result"]
        caixa.put(None)
        linha.join(5)
    assert resultado["isError"] and "grande demais" in resultado["content"][0]["text"]


def test_o_comando_do_cerebro_nao_e_o_dos_agentes():
    # O dos agentes le e altera arquivos e bloqueia qualquer mcp__*: um nao pode servir de atalho para o outro.
    args = cerebro_claude.montar_comando(["claude.exe"], "opus", Path("pasta"))
    assert args[args.index("--model") + 1] == "opus"
    assert not {"Read", "Edit", "mcp__*", "--disallowedTools"} & set(" ".join(args).replace(",", " ").split())


def test_openrouter_continua_so_com_leitura(claude):
    assert {f.__name__ for f in reserva.so_leitura(tools.do_turno())} <= reserva.FERRAMENTAS_DE_LEITURA


def test_nenhum_processo_fica_aberto_se_o_turno_estoura(claude, cofre, gemini, monkeypatch):
    def estourar(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(cerebro_claude._Leitura, "ler", estourar)
    claude.vai({"espera": 60})
    with pytest.raises(KeyboardInterrupt):
        main._responder("oi")
    assert claude.processos[0].poll() is not None
    assert not cerebro_claude._vez.locked()
    assert os.path.exists(claude.roteiro)
