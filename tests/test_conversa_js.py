"""Roda os testes da conversa por voz (tests/js), que e so do navegador. Sem Node instalado, sao pulados."""

import shutil
import subprocess
from pathlib import Path

import pytest

PASTA = Path(__file__).parent / "js"


@pytest.mark.skipif(shutil.which("node") is None, reason="precisa do Node")
@pytest.mark.parametrize("arquivo", sorted(PASTA.glob("*.test.js")), ids=lambda arquivo: arquivo.name)
def test_conversa_no_node(arquivo):
    resultado = subprocess.run(
        ["node", "--test", str(arquivo)], capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
