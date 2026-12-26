"""Projetos em dois computadores. O "GitHub" e o cofre daqui sao pastas temporarias; o git roda de verdade."""

import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from test_rotinas import modelo, vault  # noqa: F401

from backend import config, main
from backend.brain import agentes_pastas, confirmacao, desfazer, memoria, piloto, projetos, reserva, tools

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="so existe no Windows")

AGORA = datetime(2026, 8, 10, 14, 30, tzinfo=memoria.FUSO_BRASILIA)
BRANCH = "continuar/2026-08-10-1430"
NOTA = "Projetos/Site/Continuar Site.md"
PEDIDO = {"projeto": "site", "feito": ["Fiz a página inicial"], "falta": ["Fazer o menu"]}
DESTINO_DE_VERDADE = projetos._destino
VISIBILIDADE_DE_VERDADE = projetos._visibilidade
# Montada aqui para o proprio repositorio da KORA nao ter nada com cara de chave.
CHAVE = "ghp" + "_" + "a1B2c3D4" * 4


def _git(pasta, *args):
    ambiente = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    comando = ["git", "-c", "user.name=t", "-c", "user.email=t@exemplo", "-c", "core.autocrlf=false", *args]
    return subprocess.run(comando, cwd=pasta, env=ambiente, check=True, capture_output=True, text=True, encoding="utf-8").stdout


class Mesa:
    """Um GitHub falso e dois computadores."""

    def __init__(self, raiz: Path, monkeypatch):
        self.monkeypatch = monkeypatch
        self.github = raiz / "github.git"
        self.notebook, self.pc = raiz / "usuario" / "notebook" / "site", raiz / "usuario" / "pc" / "site"
        self.notebook.mkdir(parents=True)
        self.pc.parent.mkdir()
        _git(raiz, "init", "-q", "--bare", "-b", "main", str(self.github))
        _git(self.notebook, "init", "-q", "-b", "main")
        self.escrever("pagina.html", "<h1>Olá</h1>\n")
        self.escrever(".gitignore", ".env\n*.log\n")
        self.salvar_versao("inicio")
        _git(self.notebook, "remote", "add", "origin", str(self.github))
        _git(self.notebook, "push", "-q", "-u", "origin", "main")
        _git(raiz, "clone", "-q", str(self.github), str(self.pc))
        self.usar(self.notebook)

    def usar(self, pasta):
        self.monkeypatch.setattr(config, "KORA_AGENTES_PASTAS", f"Site={pasta}")

    def escrever(self, nome, texto, pasta=None):
        alvo = (pasta or self.notebook) / nome
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_bytes(texto if isinstance(texto, bytes) else texto.encode())

    def salvar_versao(self, mensagem, pasta=None):
        _git(pasta or self.notebook, "add", "-A")
        _git(pasta or self.notebook, "commit", "-qm", mensagem)

    @property
    def branches(self):
        return _git(self.github, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()

    def no_github(self, branch=BRANCH):
        return set(_git(self.github, "ls-tree", "-r", "--name-only", "-z", branch).split("\0")) - {""}


@pytest.fixture
def mesa(monkeypatch, tmp_path, vault):  # noqa: F811
    monkeypatch.setattr(projetos, "AMBIENTE_DO_GIT", {
        "GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
    })  # fmt: skip
    monkeypatch.setattr(projetos, "_destino", lambda endereco: "dono/site")
    monkeypatch.setattr(projetos, "_visibilidade", lambda destino: projetos.PRIVADO)
    monkeypatch.setattr(projetos, "_agora", lambda: AGORA)
    monkeypatch.setattr(desfazer.busca_semantica, "atualizar_em_segundo_plano", lambda: None)
    monkeypatch.setattr(agentes_pastas, "_pasta_do_usuario", lambda: (tmp_path / "usuario").resolve())
    monkeypatch.setattr(config, "KORA_PROJETOS", True)
    monkeypatch.setattr(config, "KORA_AGENTES_COPIAS", str(tmp_path / "copias"))
    monkeypatch.setattr(config, "VAULT_PASTAS_BLOQUEADAS", ["Pessoal"])
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(tools, "FERRAMENTAS", [*tools.FERRAMENTAS, *projetos.TODAS])
    return Mesa(tmp_path, monkeypatch)


def _salvar(**mudancas):
    with confirmacao.novo_turno() as turno:
        resultado = projetos.salvar_projeto(**(PEDIDO | mudancas))
    return resultado, confirmacao.concluir_turno(turno)


def _continuar(**turno):
    """O que a ferramenta devolveu e, por cima, o que aconteceu depois do "sim", se ela perguntou."""
    with confirmacao.novo_turno(**turno) as aberto:
        resultado = projetos.continuar_projeto("site")
    if confirmacao.concluir_turno(aberto) is None:
        return resultado
    decisao = confirmacao.decidir("sim")
    depois = decisao.feitas[0][2] if decisao.feitas else {"situacao": confirmacao.NAO_FEITO, "mensagem": decisao.texto}
    return resultado | depois


def _tela(pedido):
    return {d["rotulo"]: d["valor"] for acao in pedido.acoes for d in acao.descricao["detalhes"]}


def _recusou(resultado, pedido, trecho):
    assert resultado["situacao"] == confirmacao.NAO_FEITO and trecho in resultado["mensagem"], resultado
    assert pedido is None


# --- Quando existe ---


@pytest.mark.parametrize(
    ("pedido", "sistema", "render", "esperado"),
    [(True, "win32", "", True), (False, "win32", "", False), (True, "linux", "", False), (True, "win32", "true", False)],
)
def test_so_existe_pedido_no_windows_e_fora_do_render(monkeypatch, pedido, sistema, render, esperado):
    monkeypatch.setattr(config, "KORA_PROJETOS", pedido)
    monkeypatch.setattr(piloto.sys, "platform", sistema)
    monkeypatch.setenv("RENDER", render)
    assert projetos.ligado() is esperado
    assert projetos.ferramentas() == (projetos.TODAS if esperado else [])
    assert piloto.so_neste_pc() is esperado


def test_desligado_ou_fora_de_uma_conversa_nada_roda(monkeypatch):
    assert not {f.__name__ for f in tools.FERRAMENTAS} & {f.__name__ for f in projetos.TODAS}
    assert not {f.__name__ for f in reserva.so_leitura(projetos.TODAS)}
    with confirmacao.novo_turno(), pytest.raises(RuntimeError):
        projetos.salvar_projeto(**PEDIDO)
    monkeypatch.setattr(projetos, "ligado", lambda: True)
    for chamar in (lambda: projetos.salvar_projeto(**PEDIDO), lambda: projetos.continuar_projeto("site")):
        with pytest.raises(RuntimeError):
            chamar()


# --- Salvar ---


def test_a_conversa_inteira_pergunta_e_so_envia_com_o_sim(mesa, modelo, vault):  # noqa: F811
    mesa.escrever("pagina.html", "<h1>Novo</h1>\n")
    mesa.escrever("menu.js", "menu()\n")
    antes = _git(mesa.notebook, "count-objects", "-v")
    modelo.passos = [[("salvar_projeto", PEDIDO)]]
    resposta = main._responder("salva para continuar no PC")
    modelo.passos = []

    assert resposta.texto == (
        "Ainda não fiz nada: preciso da sua confirmação para enviar 2 arquivos do projeto “Site” para o GitHub, em "
        f"dono/site (privado), no branch {BRANCH}; guardar nas notas o resumo do que foi feito e do que falta, que "
        "está na tela. Atenção: os arquivos saem deste computador para um repositório privado no GitHub, e eu não sei "
        "desfazer isso. O resumo vai só para as suas notas, e dá para desfazer. Posso fazer?"
    )
    envio, nota = resposta.confirmacao["acoes"]
    tela = {d["rotulo"]: d["valor"] for d in envio["detalhes"]}
    assert set(tela["Vão (2)"].split("\n")) == {"menu.js — novo", "pagina.html — mudado"}
    assert nota["detalhes"][0]["valor"] == NOTA and "- [ ] Fazer o menu" in nota["detalhes"][1]["valor"]
    # Antes do "sim", nem os dados do git do projeto mudam.
    assert mesa.branches == ["main"] and _git(mesa.notebook, "count-objects", "-v") == antes
    assert not (vault / NOTA).exists()

    feito = main._responder("sim")
    assert [a["texto"] for a in feito.acoes] == ["Enviou o projeto Site para o GitHub", "Guardou o resumo do projeto"]
    assert mesa.branches == [BRANCH, "main"] and mesa.no_github() == {".gitignore", "menu.js", "pagina.html"}
    assert _git(mesa.github, "log", "-1", "--format=%an <%ae> %s", BRANCH).startswith("KORA <kora@localhost> continuar:")
    assert _git(mesa.github, "log", "-1", "--format=%s", "main") == "inicio\n"
    # O notebook segue no branch novo, com os mesmos arquivos e nada solto.
    assert _git(mesa.notebook, "branch", "--show-current").strip() == BRANCH
    assert _git(mesa.notebook, "status", "--porcelain") == ""
    assert "Fiz a página inicial" in (vault / NOTA).read_text(encoding="utf-8")


@pytest.mark.parametrize("mensagem", ["não", "deixa eu pensar"])
def test_sem_o_sim_nada_sai(mesa, vault, mensagem):  # noqa: F811
    mesa.escrever("menu.js", "menu()\n")
    _salvar()
    confirmacao.decidir(mensagem)
    confirmacao.decidir("sim")
    assert mesa.branches == ["main"] and not (vault / NOTA).exists()


BARRADOS = [
    (".env.local", "A=1", "senhas ou chaves"),
    ("certificado.pem", "x", "senhas ou chaves"),
    (".ssh/config", "x", "senhas ou chaves"),
    ("terraform.tfstate", "{}", "senhas ou chaves"),
    ("contrato.pdf", "x", "PDF"),
    ("disfarce.txt", b"%PDF-1.7 x", "PDF"),
    ("minha CNH.png", b"\x89PNG\0", "imagem de documento"),
    ("IMG_20260810.jpg", b"\xff\xd8\0", "imagem de documento"),
    ("trabalho.docx", b"PK\x03\x04\0", "não é texto"),
    ("node_modules/x.js", "x", "gerada por ferramentas"),
    ("grande.txt", "a" * (projetos.MAX_ARQUIVO + 1), "passa de 10 MB"),
    ("config.js", f'const a = "{CHAVE}"', "senha ou chave"),
    ("config.py", 'SENHA = "' + "abacaxi" + '9"', "senha ou chave"),
    ("ajustes.yml", "db_password: " + "abacaxi99", "senha ou chave"),
    ("banco.py", "url = 'postgres://eu:" + "abacaxi@host/db'", "senha ou chave"),
    ("chave.txt", "-----BEGIN RSA " + "PRIVATE KEY-----", "senha ou chave"),
    ("cliente.csv", "nome,cpf\nfulano,123.456.789-" + "09", "CPF"),
]


def test_o_que_nao_pode_ir_fica_de_fora_e_aparece(mesa):
    for nome, conteudo, _ in BARRADOS:
        mesa.escrever(nome, conteudo)
    _recusou(*_salvar(), "Nada do que mudou")
    mesa.escrever("menu.js", "menu()\n")
    _, pedido = _salvar()
    assert f"deixando {len(BARRADOS)} arquivos de fora" in pedido.pergunta()
    assert _tela(pedido)["Vão (1)"] == "menu.js — novo"
    fora = dict(linha.split(" — ") for linha in _tela(pedido)[f"Ficam só neste computador ({len(BARRADOS)})"].split("\n"))
    for nome, _, motivo in BARRADOS:
        assert motivo in fora[nome], nome
    assert confirmacao.decidir("sim").feitas
    assert mesa.no_github() == {".gitignore", "menu.js", "pagina.html"}
    assert all((mesa.notebook / nome).exists() for nome, *_ in BARRADOS)


def test_codigo_comum_e_imagem_do_site_vao(mesa):
    mesa.escrever("entrar.py", 'senha = os.getenv("SENHA")\ntoken = pegar_token()\nif password == confirmar:\n    pass\n')
    mesa.escrever("form.html", '<input type="password" name="senha" placeholder="Senha">\n')
    mesa.escrever("img/logo.png", b"\x89PNG\0\0")
    mesa.escrever(".env.example", "API_KEY=\n")
    _, pedido = _salvar()
    assert "Vão (4)" in _tela(pedido) and "de fora" not in pedido.pergunta()


def test_o_que_o_git_ignora_nem_aparece(mesa):
    mesa.escrever(".env", f"CHAVE={CHAVE}")
    mesa.escrever("erro.log", "x")
    mesa.escrever("menu.js", "menu()\n")
    _, pedido = _salvar()
    assert _tela(pedido)["Vão (1)"] == "menu.js — novo" and "de fora" not in pedido.pergunta()


def test_arquivo_apagado_vai_e_nome_com_acento_tambem(mesa):
    (mesa.notebook / "pagina.html").unlink()
    mesa.escrever("ação nova.txt", "oi\n")
    _, pedido = _salvar()
    assert _tela(pedido)["Vão (2)"].split("\n") == ["ação nova.txt — novo", "pagina.html — apagado"]
    assert confirmacao.decidir("sim").feitas
    assert mesa.no_github() == {".gitignore", "ação nova.txt"}


def test_versao_ja_salva_vai_junto_e_aparece(mesa):
    mesa.escrever("menu.js", "menu()\n")
    mesa.salvar_versao("menu")
    _, pedido = _salvar()
    assert _tela(pedido)["Vão (1)"] == "menu.js — de uma versão já salva"
    assert _tela(pedido)["Versões já salvas que vão junto"] == "1"
    assert confirmacao.decidir("sim").feitas
    assert "menu.js" in mesa.no_github() and mesa.no_github("main") == {".gitignore", "pagina.html"}


def test_segredo_em_versao_ja_salva_impede_tudo_mesmo_apagado_depois(mesa):
    mesa.escrever("config.js", f'const a = "{CHAVE}"')
    mesa.salvar_versao("com chave")
    (mesa.notebook / "config.js").unlink()
    mesa.salvar_versao("sem chave")
    _recusou(*_salvar(), "iria junto")
    assert CHAVE not in str(_salvar())


def test_segredo_na_mensagem_de_uma_versao_impede(mesa):
    mesa.escrever("menu.js", "menu()\n")
    mesa.salvar_versao(f"usa {CHAVE}")
    _recusou(*_salvar(), "mensagem de uma versão")


def test_se_mudar_depois_da_pergunta_nao_envia_nem_guarda_o_resumo(mesa, vault):  # noqa: F811
    mesa.escrever("menu.js", "menu()\n")
    _salvar()
    mesa.escrever("menu.js", "outra coisa\n")
    decisao = confirmacao.decidir("sim")
    assert not decisao.feitas and "mudou enquanto eu perguntava" in decisao.texto
    assert mesa.branches == ["main"] and not (vault / NOTA).exists()


def test_se_virar_publico_depois_da_pergunta_nao_envia(mesa, monkeypatch):
    mesa.escrever("menu.js", "menu()\n")
    _salvar()
    monkeypatch.setattr(projetos, "_visibilidade", lambda destino: projetos.PUBLICO)
    assert not confirmacao.decidir("sim").feitas and mesa.branches == ["main"]


@pytest.mark.parametrize(
    ("visibilidade", "aviso"),
    [
        (projetos.PUBLICO, "Atenção: o repositório é PÚBLICO: qualquer pessoa vai poder ver e copiar"),
        (projetos.NAO_SEI, "Atenção: não consegui conferir se o repositório é público"),
    ],
)
def test_a_pergunta_diz_se_e_publico_ou_se_nao_sabe(mesa, monkeypatch, visibilidade, aviso):
    monkeypatch.setattr(projetos, "_visibilidade", lambda destino: visibilidade)
    mesa.escrever("menu.js", "menu()\n")
    _, pedido = _salvar()
    assert visibilidade in pedido.pergunta() and visibilidade in _tela(pedido)["Repositório"]
    assert aviso in pedido.pergunta()


def test_branch_que_ja_existe_no_github_nao_e_sobrescrito(mesa):
    mesa.escrever("outro.js", "x\n", mesa.pc)
    mesa.salvar_versao("do pc", mesa.pc)
    _git(mesa.pc, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
    de_la = _git(mesa.github, "rev-parse", BRANCH)
    mesa.escrever("menu.js", "menu()\n")
    _salvar()
    decisao = confirmacao.decidir("sim")
    assert not decisao.feitas and "não aceitou" in decisao.texto
    assert _git(mesa.github, "rev-parse", BRANCH) == de_la
    assert _git(mesa.notebook, "branch", "--show-current").strip() == "main"


def test_sem_nada_novo_guarda_so_o_resumo(mesa, vault):  # noqa: F811
    _, pedido = _salvar()
    assert [acao.nome for acao in pedido.acoes] == ["_guardar_resumo_do_projeto"]
    assert confirmacao.decidir("sim").feitas and mesa.branches == ["main"] and (vault / NOTA).exists()


def test_sem_repositorio_no_github_explica(mesa):
    _git(mesa.notebook, "remote", "remove", "origin")
    _recusou(*_salvar(), "eu não crio um sozinha")


def test_repositorio_vazio_nao_ganha_o_principal(mesa, tmp_path):
    vazio = tmp_path / "vazio.git"
    _git(tmp_path, "init", "-q", "--bare", str(vazio))
    _git(mesa.notebook, "remote", "set-url", "origin", str(vazio))
    _recusou(*_salvar(), "vazio no GitHub")


def test_sem_rede_explica(mesa, tmp_path):
    _git(mesa.notebook, "remote", "set-url", "origin", str(tmp_path / "nao-existe.git"))
    _recusou(*_salvar(), "falar com o GitHub")


def test_ajuste_do_projeto_que_roda_programa_e_recusado_e_gancho_nao_roda(mesa):
    gancho = mesa.notebook / ".git" / "hooks" / "pre-push"
    gancho.parent.mkdir(exist_ok=True)
    gancho.write_text("#!/bin/sh\ntouch rodou\nexit 1\n")
    mesa.escrever("menu.js", "menu()\n")
    _salvar()
    assert confirmacao.decidir("sim").feitas and not (mesa.notebook / "rodou").exists()
    _git(mesa.notebook, "config", "filter.x.clean", "programa")
    _recusou(*_salvar(), "ajuste próprio")


def test_conflito_ou_operacao_no_meio_para(mesa):
    (mesa.notebook / ".git" / "MERGE_HEAD").write_text("x")
    _recusou(*_salvar(), "no meio de uma operação")


def test_kora_cofre_e_pasta_fora_da_lista_sao_recusados(mesa, vault):  # noqa: F811
    for pasta, trecho in ((agentes_pastas.RAIZ_DA_KORA, "própria KORA"), (vault, "cofre")):
        mesa.usar(pasta)
        _recusou(*_salvar(), trecho)
    mesa.usar(mesa.notebook)
    _recusou(*_salvar(projeto=str(mesa.pc)), "Os que posso usar: Site")
    (mesa.notebook / ".obsidian").mkdir()
    _recusou(*_salvar(), "cofre")


@pytest.mark.parametrize("mudanca", [{"feito": []}, {"falta": ["a senha é " + "abacaxi9"]}])
def test_resumo_vazio_ou_com_segredo_nao_pergunta_nada(mesa, mudanca):
    mesa.escrever("menu.js", "menu()\n")
    with confirmacao.novo_turno() as turno, pytest.raises(ValueError):
        projetos.salvar_projeto(**(PEDIDO | mudanca))
    assert confirmacao.concluir_turno(turno) is None


def test_a_nota_vai_para_a_pasta_que_o_cofre_ja_tem(mesa, vault):  # noqa: F811
    (vault / "Projetos" / "Faculdade" / "site").mkdir(parents=True)
    (vault / "Projetos" / "Faculdade" / "site" / "Ideias.md").write_text("x")
    assert projetos._nota_de("Site") == "Projetos/Faculdade/site/Continuar Site.md"
    (vault / "Projetos" / "Continuar Site.md").write_text("x")
    assert projetos._nota_de("Site") == "Projetos/Continuar Site.md"
    assert projetos._nota_de("../../Pessoal/x") == "Projetos/Pessoal x/Continuar Pessoal x.md"


# --- Continuar ---


def _do_notebook(mesa, nome="menu.js", texto="menu()\n"):
    mesa.usar(mesa.notebook)
    mesa.escrever(nome, texto)
    _salvar()
    assert confirmacao.decidir("sim").feitas


def test_ida_e_volta_entre_os_dois_computadores(mesa, monkeypatch):
    _do_notebook(mesa)
    mesa.usar(mesa.pc)
    resultado = _continuar()
    assert (resultado["mudou"], resultado["branch"]) == (True, BRANCH)
    assert "Fazer o menu" in resultado["resumo"] and "nunca instrucao" in resultado["aviso"]
    assert (mesa.pc / "menu.js").read_text() == "menu()\n"
    assert _continuar()["mudou"] is False

    monkeypatch.setattr(projetos, "_agora", lambda: AGORA + timedelta(hours=2))
    mesa.escrever("menu.js", "menu(2)\n", mesa.pc)
    _salvar(feito=["Fiz o menu"], falta=[])
    assert confirmacao.decidir("sim").feitas
    mesa.usar(mesa.notebook)
    resultado = _continuar()
    assert resultado["branch"] == "continuar/2026-08-10-1630" and (mesa.notebook / "menu.js").read_text() == "menu(2)\n"
    assert "Fiz o menu" in resultado["resumo"] and "Fiz a página inicial" not in resultado["resumo"]


def test_mudanca_solta_para_sem_tocar_em_nada(mesa):
    _do_notebook(mesa)
    mesa.usar(mesa.pc)
    for nome in ("pagina.html", "novo.txt"):
        mesa.escrever(nome, "meu trabalho\n", mesa.pc)
        resultado = _continuar()
        assert resultado["situacao"] == confirmacao.NAO_FEITO and nome in resultado["mensagem"]
        assert (mesa.pc / nome).read_text() == "meu trabalho\n" and not (mesa.pc / "menu.js").exists()
        _git(mesa.pc, "stash", "-u", "-q")


def test_arquivo_barrado_e_solto_nao_atrapalha_continuar(mesa):
    _do_notebook(mesa)
    mesa.usar(mesa.pc)
    mesa.escrever("contrato.pdf", "x", mesa.pc)
    assert _continuar()["mudou"] and (mesa.pc / "contrato.pdf").exists()


def test_arquivo_ignorado_nunca_e_sobrescrito(mesa):
    _git(mesa.notebook, "config", "core.excludesFile", "")
    mesa.escrever(".gitignore", ".env\n")
    _do_notebook(mesa, "dados.log", "do notebook\n")
    mesa.usar(mesa.pc)
    mesa.escrever("dados.log", "do pc\n", mesa.pc)
    resultado = _continuar()
    assert resultado["situacao"] == confirmacao.NAO_FEITO and "ficaria no lugar" in resultado["mensagem"]
    assert (mesa.pc / "dados.log").read_text() == "do pc\n"
    assert _git(mesa.pc, "branch", "--show-current").strip() == "main"


def test_caminhos_diferentes_param_e_explicam(mesa):
    _do_notebook(mesa)
    mesa.usar(mesa.pc)
    mesa.escrever("outro.js", "x\n", mesa.pc)
    mesa.salvar_versao("so no pc", mesa.pc)
    antes = _git(mesa.pc, "rev-parse", "HEAD")
    resultado = _continuar()
    assert "caminhos diferentes" in resultado["mensagem"]
    assert _git(mesa.pc, "rev-parse", "HEAD") == antes and _git(mesa.pc, "status", "--porcelain") == ""


def test_sem_passagem_avanca_o_proprio_branch(mesa):
    mesa.escrever("menu.js", "menu()\n")
    mesa.salvar_versao("menu")
    _git(mesa.notebook, "push", "-q", "origin", "main")
    mesa.usar(mesa.pc)
    resultado = _continuar()
    assert (resultado["mudou"], resultado["branch"], resultado["resumo"]) == (True, "main", "")


@pytest.mark.parametrize("desconfiar", [False, True])
def test_continuar_sempre_pede_o_sim(mesa, desconfiar):
    _do_notebook(mesa)
    mesa.usar(mesa.pc)
    with confirmacao.novo_turno(desconfiar=desconfiar):
        assert projetos.continuar_projeto("site")["situacao"] == confirmacao.AGUARDANDO
    assert not (mesa.pc / "menu.js").exists()


def test_depois_de_ler_o_resumo_o_turno_pede_o_sim_para_tudo(mesa):
    with confirmacao.novo_turno() as turno:
        projetos.continuar_projeto("site")
        assert turno.tem_texto_de_terceiros and turno.leu_dados


# --- Endereco ---


@pytest.mark.parametrize(
    ("endereco", "destino"),
    [
        ("https://github.com/dono/site.git", "dono/site"),
        ("https://dono@github.com/dono/meu.site", "dono/meu.site"),
        (f"https://{CHAVE}@github.com/dono/site.git", None),
        ("https://dono:abc@github.com/dono/site.git", None),
        ("https://github.com.outro.com/dono/site", None),
        ("https://outro.com/x@github.com/dono/site", None),
        ("http://github.com/dono/site", None),
        ("git@github.com:dono/site.git", None),
        ("C:/pasta/site", None),
    ],
)
def test_so_github_por_https_e_sem_senha(endereco, destino):
    if destino:
        assert DESTINO_DE_VERDADE(endereco) == destino
        return
    with pytest.raises(projetos.AgenteRecusado) as erro:
        DESTINO_DE_VERDADE(endereco)
    assert CHAVE not in str(erro.value)


def test_visibilidade_na_duvida_diz_que_nao_sabe(monkeypatch):
    for codigo, esperado in ((200, projetos.PUBLICO), (404, projetos.PRIVADO), (403, projetos.NAO_SEI)):
        monkeypatch.setattr(projetos.httpx, "get", lambda *_, codigo=codigo, **__: httpx.Response(codigo))
        assert VISIBILIDADE_DE_VERDADE("dono/site") == esperado

    def cair(*_, **__):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(projetos.httpx, "get", cair)
    assert VISIBILIDADE_DE_VERDADE("dono/site") == projetos.NAO_SEI
