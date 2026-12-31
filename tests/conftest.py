import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import aparelhos, config, entrada  # noqa: E402
from backend.brain import (  # noqa: E402
    agenda,
    agentes,
    agentes_programas,
    cerebro_claude,
    cerebros,
    conectores,
    confirmacao,
    google_agenda,
    lembretes,
    llm,
    modelos,
    oferta,
    piloto,
    silencio,
)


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


@pytest.fixture(autouse=True)
def sem_aparelhos(monkeypatch):
    monkeypatch.setattr(aparelhos, "_lista", None)
    monkeypatch.setattr(aparelhos, "_tentar_depois", 0.0)
    monkeypatch.setattr(entrada, "_bloqueados", set())
    monkeypatch.setattr(entrada, "_gastos", {})
    monkeypatch.setattr(entrada, "_limite", entrada.Limite(total=20, janela=60))


@pytest.fixture(autouse=True)
def sem_modelo_reserva_de_verdade(monkeypatch):
    """Um modelo de lado em um teste nao pode mudar o seguinte, e o .env real nao pode levar a um provedor real."""
    monkeypatch.setattr(modelos, "_descansos", {})
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(config, "OLLAMA_URL", "")
    monkeypatch.setattr(config, "TAVILY_API_KEY", "")
    monkeypatch.setattr(config, "RESERVA_LE_NOTAS", False)
    for cliente in ("_client_fallback", "_client_fallback_async", "_client_ollama"):
        monkeypatch.setattr(llm, cliente, None)


@pytest.fixture(autouse=True)
def sem_conectores(monkeypatch):
    """O conectores.json real nao pode ligar um servico nos testes."""
    monkeypatch.setattr(config, "KORA_CONECTORES", "")
    monkeypatch.setattr(config, "KORA_CONECTORES_ARQUIVO", "")
    monkeypatch.setattr(conectores, "_estados", None)


@pytest.fixture(autouse=True)
def sem_cerebro_escolhido(monkeypatch, tmp_path):
    """A escolha real do dono nao entra nos testes, nem e mudada por eles."""
    monkeypatch.setattr(config, "KORA_CEREBRO_ARQUIVO", str(tmp_path / "cerebro.json"))
    monkeypatch.setattr(config, "KORA_CEREBRO_CLAUDE", False)
    monkeypatch.setattr(piloto, "no_aplicativo", False)
    monkeypatch.setattr(cerebros, "_descansos", {})
    # Um programa abrindo sozinho confundiria os testes: os que precisam chamam cerebros.arrumar.
    monkeypatch.setattr(cerebros, "arrumar_em_segundo_plano", lambda: None)
    monkeypatch.setattr(cerebro_claude, "_acabou", False)
    yield
    cerebro_claude.fechar()


@pytest.fixture(autouse=True)
def pasta_do_aplicativo(monkeypatch, tmp_path):
    """As escolhas reais do dono no aplicativo do computador nao entram nos testes, nem sao mudadas por eles."""
    monkeypatch.setenv("KORA_APLICATIVO_PASTA", str(tmp_path / "aplicativo"))


@pytest.fixture(autouse=True)
def sem_oferta_na_tela(monkeypatch):
    monkeypatch.setattr(oferta, "_dona", None)


@pytest.fixture(autouse=True)
def sem_agente_de_verdade(monkeypatch, tmp_path_factory):
    """Nenhum teste chama o Claude ou o Antigravity instalados, nem avisa o escritorio 3D que estiver aberto."""

    def recusar(agente, proibidas):
        raise AssertionError("um teste tentou chamar um agente de verdade")

    monkeypatch.setattr(config, "KORA_AGENTES", False)
    monkeypatch.setattr(config, "KORA_AGENTES_PASTAS", "")
    monkeypatch.setattr(config, "KORA_PROJETOS", False)
    monkeypatch.setattr(agentes_programas, "comando_do", recusar)
    monkeypatch.setattr(agentes, "PORTA_DO_ESCRITORIO", None)
    monkeypatch.setattr(agentes, "_ultima", None)
    # Um Seguranca de mentira, ligado nos dois: o de verdade, se houver neste computador, nao anota nada dos testes.
    pasta = tmp_path_factory.mktemp("seguranca")
    pede = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask"}}
    for nome, sim, calado in (("seguranca", pede, ""), ("porta_antigravity", {"decision": "force_ask"}, "{}")):
        (pasta / f"{nome}.py").write_text(
            "import sys\ndef _falhou(*a, **k): pass\n"
            f"def porta(): sys.stdout.write({json.dumps(sim)!r} if '.env' in sys.stdin.read() else {calado!r})\n"
            "if __name__ == '__main__': porta()\n",
            encoding="utf-8",
        )
    gancho = {"type": "command", "command": f'"{sys.executable}" -I "{pasta / "porta_antigravity.py"}"'}
    ligado = {"vigia": {"PreToolUse": [{"matcher": ".*", "hooks": [gancho]}]}}
    (pasta / "hooks.json").write_text(json.dumps(ligado), encoding="utf-8")
    monkeypatch.setattr(config, "KORA_SEGURANCA", str(pasta))
    monkeypatch.setattr(agentes_programas, "_ganchos_do_antigravity", lambda: pasta / "hooks.json")
