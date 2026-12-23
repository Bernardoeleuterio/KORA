import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config  # noqa: E402


@pytest.fixture(autouse=True)
def vault_isolado(monkeypatch, tmp_path):
    """Impede que os testes leiam ou escrevam no Vault real configurado no .env."""
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(tmp_path / "vault-inexistente"))
