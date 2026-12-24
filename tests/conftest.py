import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config  # noqa: E402
from backend.brain import agenda, confirmacao, google_agenda, lembretes, silencio  # noqa: E402


@pytest.fixture(autouse=True)
def vault_isolado(monkeypatch, tmp_path):
    """Impede que os testes leiam ou escrevam no Vault real configurado no .env."""
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(tmp_path / "vault-inexistente"))
    monkeypatch.setattr(config, "INDICE_SEMANTICO_DB_PATH", str(tmp_path / "indice.db"))


@pytest.fixture(autouse=True)
def agenda_livre(monkeypatch):
    """Criar evento consulta a agenda antes; sem isto, cada teste que cria um precisaria fingir a consulta."""
    monkeypatch.setattr(google_agenda, "listar_compromissos", lambda inicio, fim: [])
    monkeypatch.setattr(agenda, "_ja_avisados", set())


@pytest.fixture(autouse=True)
def sem_pedido_pendente(monkeypatch):
    monkeypatch.setattr(confirmacao, "_pedidos", {})
    monkeypatch.setattr(confirmacao, "_ultimo_pedido", None)


@pytest.fixture(autouse=True)
def sem_avisos_por_gravar(monkeypatch):
    monkeypatch.setattr(lembretes, "_por_gravar", {})


@pytest.fixture(autouse=True)
def sem_silencio(monkeypatch):
    monkeypatch.setattr(silencio, "_lido", False)
    monkeypatch.setattr(silencio, "_ate", None)
