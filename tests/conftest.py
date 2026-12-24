import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config  # noqa: E402
from backend.brain import confirmacao, lembretes  # noqa: E402


@pytest.fixture(autouse=True)
def vault_isolado(monkeypatch, tmp_path):
    """Impede que os testes leiam ou escrevam no Vault real configurado no .env."""
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(tmp_path / "vault-inexistente"))
    monkeypatch.setattr(config, "INDICE_SEMANTICO_DB_PATH", str(tmp_path / "indice.db"))


@pytest.fixture(autouse=True)
def sem_pedido_pendente(monkeypatch):
    monkeypatch.setattr(confirmacao, "_pedidos", {})
    monkeypatch.setattr(confirmacao, "_ultimo_pedido", None)


@pytest.fixture(autouse=True)
def sem_avisos_por_gravar(monkeypatch):
    monkeypatch.setattr(lembretes, "_por_gravar", {})
