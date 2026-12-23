import logging

import git
import pytest

from backend.brain import llm, memoria


@pytest.fixture
def vault(tmp_path):
    """Vault com remote proprio, ja configurado como o Vault da KORA."""
    remote = tmp_path / "remote.git"
    git.Repo.init(str(remote), bare=True)
    caminho = tmp_path / "vault"
    repo = git.Repo.init(str(caminho))
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "KORA Test")
        cw.set_value("user", "email", "kora-test@example.com")
    repo.create_remote("origin", str(remote))
    (caminho / "nota.md").write_text("inicial", encoding="utf-8")
    repo.index.add(["nota.md"])
    repo.index.commit("commit inicial")
    repo.git.push("--set-upstream", "origin", repo.active_branch.name)
    return caminho


@pytest.fixture
def escritas(monkeypatch):
    """Substitui a escrita no Vault por um dicionario em memoria."""
    notas = {}

    def fake_transform(caminho, transformar, commit_message=None, vault_path=None):
        notas[caminho] = transformar(notas.get(caminho, ""))

    monkeypatch.setattr(memoria.obsidian_tool, "transform_note", fake_transform)
    return notas


def _escrever(vault, caminho, conteudo):
    alvo = vault / caminho
    alvo.parent.mkdir(exist_ok=True)
    alvo.write_text(conteudo, encoding="utf-8")


def test_carregar_memoria_sem_notas_ou_sem_vault_retorna_vazio(tmp_path):
    assert memoria.carregar_memoria(str(tmp_path)) == ""
    assert memoria.carregar_memoria() == ""


def test_carregar_memoria_junta_as_notas_sem_frontmatter(tmp_path):
    _escrever(tmp_path, memoria.NOTA_SOBRE, "---\ntipo: memoria\n---\n\n# Sobre\n- gosta de café")
    _escrever(tmp_path, memoria.NOTA_DECISOES, "# Decisões\n- usar git")

    assert memoria.carregar_memoria(str(tmp_path)) == "# Sobre\n- gosta de café\n\n# Decisões\n- usar git"


def test_carregar_memoria_limita_o_tamanho_e_avisa(tmp_path, caplog):
    linhas = "\n".join(f"- item {i:04d}" for i in range(1000))
    _escrever(tmp_path, memoria.NOTA_SOBRE, linhas)
    with caplog.at_level(logging.WARNING, logger="kora.memoria"):
        sobre = memoria.carregar_memoria(str(tmp_path))
    assert len(sobre) <= memoria.LIMITE_CARACTERES_POR_NOTA
    assert "item 0000" in sobre and "item 0999" not in sobre
    assert "limite" in caplog.text

    (tmp_path / memoria.NOTA_SOBRE).unlink()
    _escrever(tmp_path, memoria.NOTA_DECISOES, linhas)
    decisoes = memoria.carregar_memoria(str(tmp_path))
    assert "item 0999" in decisoes and "item 0000" not in decisoes


def test_registrar_cria_a_nota_e_depois_so_acrescenta(escritas):
    memoria.registrar("preferencia", "respostas  curtas\n# e diretas")
    memoria.registrar("correcao", "não inventar datas")
    antes = escritas[memoria.NOTA_SOBRE]
    memoria.registrar("preferencia", "português")
    depois = escritas[memoria.NOTA_SOBRE]

    assert [linha for linha in depois.splitlines() if "português" not in linha] == antes.splitlines()
    secao = depois.split("## Preferências")[1].split("## Jeito de trabalhar")[0]
    assert secao.index("respostas curtas # e diretas") < secao.index("português")
    assert "não inventar datas" in depois.split("## Correções")[1]


def test_registrar_preserva_texto_editado_a_mao_e_recria_secao_ausente(escritas):
    original = "---\ntipo: memoria\n---\n\n# Minhas decisões\n\nTexto meu com [[link]].\n"
    escritas[memoria.NOTA_DECISOES] = original

    memoria.registrar("decisao", "usar git")

    novo = escritas[memoria.NOTA_DECISOES]
    assert novo.startswith(original)
    assert "## Decisões gerais\n\n- " in novo


@pytest.mark.parametrize(
    "texto",
    [
        "a senha do wifi é gato123",
        "token: abc",
        "usar ghp_abcdefgh12345678",
        "minha chave AIzaSyA1234567890",
        "guardar 9f8e7d6c5b4a39281706f5e4d3c2",
        "",
        "x" * 301,
    ],
)
def test_registrar_recusa_segredos_e_textos_invalidos(escritas, texto):
    with pytest.raises(ValueError):
        memoria.registrar("preferencia", texto)
    assert escritas == {}


@pytest.mark.parametrize(
    "texto",
    [
        "nunca colocar senhas, tokens ou chaves no cofre",
        "decisões de projeto ficam em Projetos/IA/Etapas-do-Desenvolvimento-2026.md",
        "prefere commits em português, sem linha de atribuição",
    ],
)
def test_registrar_aceita_textos_comuns(escritas, texto):
    memoria.registrar("jeito_de_trabalhar", texto)
    assert texto in escritas[memoria.NOTA_SOBRE]


def test_registrar_recusa_tipo_desconhecido(escritas):
    with pytest.raises(ValueError):
        memoria.registrar("fofoca", "algo")


def test_registrar_commita_envia_e_mantem_edicao_feita_em_outro_aparelho(vault):
    memoria.registrar("decisao", "usar git", vault_path=str(vault))

    repo = git.Repo(vault)
    outro = git.Repo.clone_from(repo.remotes.origin.url, str(vault.parent / "outro"))
    with outro.config_writer() as cw:
        cw.set_value("user", "name", "Outro")
        cw.set_value("user", "email", "outro@example.com")
    nota = vault.parent / "outro" / memoria.NOTA_DECISOES
    nota.write_text(nota.read_text(encoding="utf-8") + "- feita no celular\n", encoding="utf-8")
    outro.index.add([memoria.NOTA_DECISOES])
    outro.index.commit("edicao concorrente")
    outro.remotes.origin.push()

    memoria.registrar("decisao", "usar embeddings", vault_path=str(vault))

    texto = (vault / memoria.NOTA_DECISOES).read_text(encoding="utf-8")
    assert all(trecho in texto for trecho in ("usar git", "feita no celular", "usar embeddings"))
    assert repo.head.commit.message == "docs: kora registra decisao em Memoria/Decisoes"
    repo.remotes.origin.fetch()
    assert repo.head.commit == repo.remotes.origin.refs[repo.active_branch.name].commit


def test_llm_inclui_memoria_so_na_instrucao_padrao(tmp_path, monkeypatch):
    _escrever(tmp_path, memoria.NOTA_SOBRE, "- gosta de café")
    monkeypatch.setattr(llm.config, "OBSIDIAN_VAULT_PATH", str(tmp_path))

    com_ferramentas = llm._resolver_instrucao(llm.INSTRUCAO_SISTEMA_PADRAO, pode_registrar=True)
    assert "gosta de café" in com_ferramentas
    assert memoria.INSTRUCAO_REGISTRO in com_ferramentas

    sem_ferramentas = llm._resolver_instrucao(llm.INSTRUCAO_SISTEMA_PADRAO, pode_registrar=False)
    assert "gosta de café" in sem_ferramentas
    assert memoria.INSTRUCAO_SEM_REGISTRO in sem_ferramentas
    assert memoria.INSTRUCAO_REGISTRO not in sem_ferramentas

    assert llm._resolver_instrucao("instrucao do briefing", pode_registrar=False) == "instrucao do briefing"
    assert llm._resolver_instrucao(None, pode_registrar=True) is None
