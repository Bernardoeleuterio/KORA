from datetime import datetime, timedelta

import git
import pytest
from fastapi.testclient import TestClient

from backend import config, main
from backend.brain import google_agenda, memoria, painel


@pytest.fixture
def cofre(monkeypatch, tmp_path):
    raiz = tmp_path / "cofre"
    raiz.mkdir()
    repo = git.Repo.init(raiz)
    repo.config_writer().set_value("user", "name", "teste").set_value("user", "email", "t@exemplo").release()
    notas = ["Pessoal/Segredo.md", "Projetos/Redes.md", "Projetos/IA/Memória.md", "Diario/Briefing-1.md", "Inicio.md"]
    for i, nota in enumerate(notas):
        caminho = raiz / nota
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text("texto", encoding="utf-8")
        repo.index.add([nota])
        repo.index.commit(nota, commit_date=f"{1700000000 + i} +0000")
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(raiz))
    return raiz


@pytest.fixture
def agenda(monkeypatch):
    pedidos = []

    def listar(inicio, fim):
        pedidos.append((inicio, fim))
        evento = {"id": "x", "titulo": "Aula", "inicio": "a", "fim": "b", "descricao": "senha", "de_terceiros": True}
        return [evento], False

    monkeypatch.setattr(google_agenda, "listar_eventos", listar)
    return pedidos


def test_painel_nao_mostra_pasta_bloqueada_nem_excluida(cofre, agenda):
    dados = painel.montar()

    assert dados["pastas"] == [{"nome": "Projetos", "total": 2}]
    assert dados["notas"] == [
        {"caminho": "Inicio.md", "alterada_em": 1700000004},
        {"caminho": "Projetos/IA/Memória.md", "alterada_em": 1700000002},
        {"caminho": "Projetos/Redes.md", "alterada_em": 1700000001},
    ]


def test_nota_apagada_nao_aparece_nas_recentes(cofre, agenda):
    (cofre / "Projetos/Redes.md").unlink()

    assert "Projetos/Redes.md" not in [nota["caminho"] for nota in painel.montar()["notas"]]


def test_painel_mostra_so_titulo_e_horario_do_dia_de_brasilia(cofre, agenda):
    assert painel.montar()["agenda"] == [{"titulo": "Aula", "inicio": "a", "fim": "b"}]

    [(inicio, fim)] = agenda
    assert inicio.date() == datetime.now(memoria.FUSO_BRASILIA).date()
    assert (inicio.hour, inicio.minute, fim - inicio) == (0, 0, timedelta(days=1))


def test_painel_distingue_agenda_fora_do_ar_de_dia_livre(cofre, monkeypatch):
    def falhar(inicio, fim):
        raise google_agenda.GoogleAgendaError("sem credencial")

    monkeypatch.setattr(google_agenda, "listar_eventos", falhar)
    assert painel.montar()["agenda"] is None

    monkeypatch.setattr(google_agenda, "listar_eventos", lambda inicio, fim: ([], False))
    assert painel.montar()["agenda"] == []


def test_painel_abre_mesmo_sem_o_vault(agenda):
    dados = painel.montar()

    assert (dados["pastas"], dados["notas"], len(dados["agenda"])) == ([], [], 1)


def test_painel_exige_o_token(monkeypatch, cofre, agenda):
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "certo")
    cliente = TestClient(main.app)

    assert cliente.get("/painel").status_code == 401
    assert cliente.get("/painel", headers={"Authorization": "Bearer errado"}).status_code == 401
    assert cliente.get("/painel", headers={"Authorization": "Bearer certo"}).status_code == 200
