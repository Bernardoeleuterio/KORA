from array import array

import git
import httpx
import pytest

from backend.brain import busca_semantica as bs
from backend.brain import indice_remoto


@pytest.fixture
def vault(tmp_path):
    raiz = tmp_path / "vault"
    for caminho, texto in {
        "Projetos/gatos.md": "# Gatos\n\n## Comida\n\nO felino domestico prefere racao umida.\n\n"
        "## Sono\n\nO felino domestico dorme dezesseis horas por dia.",
        "Projetos/caes.md": "# Caes\n\n## Passeio\n\nO cachorro precisa passear duas vezes por dia.",
        "Pessoal/segredo.md": "O felino secreto dorme escondido na gaveta.",
        "Diario/Briefing-2026-12-01.md": "O felino do briefing dorme no relatorio diario.",
    }.items():
        (raiz / caminho).parent.mkdir(parents=True, exist_ok=True)
        (raiz / caminho).write_text(texto, encoding="utf-8")
    return raiz


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    monkeypatch.setattr(bs.config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(bs.config, "INDICE_BRANCH", "kora-indice")
    monkeypatch.setattr(bs.time, "sleep", lambda _: None)


@pytest.fixture
def gemini(monkeypatch):
    """Embeddings falsos: um eixo para "dormir" e outro para "passear". Guarda os textos pedidos."""
    pedidos = []

    def fake(textos, task_type):
        pedidos.append((task_type, list(textos)))
        return [
            array(
                "f",
                [
                    float(any(p in t for p in ("dorme", "descanso"))),
                    float(any(p in t for p in ("passear", "caminhada"))),
                    0.1,
                ],
            ).tobytes()
            for t in textos
        ]

    monkeypatch.setattr(bs, "_embeddings", fake)
    monkeypatch.setattr(bs, "DIMENSOES_EMBEDDING", 3)
    return pedidos


def _buscar(vault, consulta, **kwargs):
    return bs.buscar_por_significado(consulta, vault_path=str(vault), **kwargs)


def test_busca_sem_vetores_responde_por_palavra_com_secao_e_trecho(vault):
    resultado = _buscar(vault, "quantas horas o felino dorme?")

    assert resultado[0]["caminho"] == "Projetos/gatos.md"
    assert resultado[0]["secao"] == "Gatos > Sono"
    assert "dezesseis horas" in resultado[0]["trecho"]


def test_busca_ignora_acento_plural_e_pasta_bloqueada_ou_excluida(vault):
    assert _buscar(vault, "domésticos")[0]["caminho"] == "Projetos/gatos.md"
    assert {r["caminho"] for r in _buscar(vault, "felino dorme", top_k=10)} == {"Projetos/gatos.md"}


@pytest.mark.parametrize("consulta", ["", "???", "o que é", 'aspas " AND (', "NEAR* -x:y"])
def test_busca_aceita_qualquer_texto(vault, consulta):
    _buscar(vault, consulta)


def test_busca_acha_por_significado_o_que_a_palavra_nao_acha(vault, gemini):
    bs.completar_vetores(str(vault))

    assert _buscar(vault, "caminhada")[0]["caminho"] == "Projetos/caes.md"
    assert _buscar(vault, "descanso", top_k=1)[0]["secao"] == "Gatos > Sono"


def test_busca_continua_por_palavra_quando_o_gemini_falha(vault, gemini, monkeypatch):
    bs.completar_vetores(str(vault))

    def falhar(*_):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(bs, "_embeddings", falhar)
    assert _buscar(vault, "cachorro")[0]["caminho"] == "Projetos/caes.md"


def test_nota_alterada_e_removida_so_reprocessa_o_que_mudou(vault, gemini):
    assert bs.completar_vetores(str(vault)) == 3
    assert bs.completar_vetores(str(vault)) == 0

    nota = vault / "Projetos" / "gatos.md"
    nota.write_text(nota.read_text(encoding="utf-8").replace("dezesseis", "catorze"), encoding="utf-8")
    (vault / "Projetos" / "caes.md").unlink()

    assert bs.completar_vetores(str(vault)) == 1
    assert "catorze" in gemini[-1][1][0]
    assert _buscar(vault, "cachorro passear") == [] or all(
        r["caminho"] != "Projetos/caes.md" for r in _buscar(vault, "cachorro passear")
    )


def test_erro_no_meio_nao_perde_os_lotes_ja_salvos(vault, gemini, monkeypatch):
    monkeypatch.setattr(bs, "CARACTERES_POR_LOTE", 1)
    original = bs._embeddings
    chamadas = []

    def falha_depois_da_primeira(textos, task_type):
        chamadas.append(textos)
        if len(chamadas) > 1:
            raise bs.errors.ClientError(429, {"error": {"message": "cota"}})
        return original(textos, task_type)

    monkeypatch.setattr(bs, "_embeddings", falha_depois_da_primeira)
    assert bs.completar_vetores(str(vault)) == 1
    assert len(chamadas) == 1 + bs.MAX_ERROS_SEGUIDOS

    monkeypatch.setattr(bs, "_embeddings", original)
    assert bs.completar_vetores(str(vault)) == 2


@pytest.fixture
def vault_git(vault):
    remoto = vault.parent / "remote.git"
    git.Repo.init(str(remoto), bare=True)
    repo = git.Repo.init(str(vault), initial_branch="main")
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "KORA Test")
        cw.set_value("user", "email", "kora-test@example.com")
    repo.create_remote("origin", str(remoto))
    repo.git.add(".")
    repo.index.commit("notas")
    repo.git.push("--set-upstream", "origin", "main")
    return repo


def test_indice_volta_do_github_sem_gastar_cota_nem_tocar_nas_notas(vault, vault_git, gemini, monkeypatch):
    monkeypatch.setattr(bs, "MIN_VETORES_NOVOS_PARA_GUARDAR", 1)
    commit_das_notas = vault_git.head.commit.hexsha
    bs.completar_vetores(str(vault))
    pedidos = len(gemini)

    assert bs.completar_vetores(str(vault), str(vault.parent / "servidor_novo.db")) == 0
    assert len(gemini) == pedidos

    assert vault_git.head.commit.hexsha == commit_das_notas
    assert not vault_git.is_dirty(untracked_files=True)
    assert vault_git.git.ls_remote("origin", "refs/heads/main").split()[0] == commit_das_notas
    assert vault_git.git.rev_list("--count", indice_remoto.REF_LOCAL) == "1"


def test_indice_de_outro_modelo_e_ignorado(vault, vault_git):
    vetores = {"ab" * 32: b"123456789012"}
    assert indice_remoto.guardar("modelo-a", vetores, str(vault))

    assert indice_remoto.carregar("modelo-a", 12, str(vault)) == vetores
    assert indice_remoto.carregar("modelo-b", 12, str(vault)) == {}


@pytest.mark.parametrize("branch", ["main", "master", ""])
def test_indice_nunca_sobrescreve_o_branch_das_notas(vault, vault_git, monkeypatch, branch):
    monkeypatch.setattr(bs.config, "INDICE_BRANCH", branch)

    assert indice_remoto.guardar("x", {"ab" * 32: b"1234"}, str(vault)) is False
    assert vault_git.git.ls_remote("origin").count("refs/heads/") == 1
