from datetime import date

import git
import pytest

from backend import config
from backend.brain import pendencias

HOJE = date(2026, 8, 10)


@pytest.fixture
def cofre(monkeypatch, tmp_path):
    """Recebe {nota: texto}; cada nota vira um commit, na ordem dada."""

    def criar(notas):
        raiz = tmp_path / "cofre"
        repo = git.Repo.init(raiz, mkdir=True)
        repo.config_writer().set_value("user", "name", "teste").set_value("user", "email", "t@exemplo").release()
        for i, (nota, texto) in enumerate(notas.items()):
            caminho = raiz / nota
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_text(texto, encoding="utf-8")
            repo.index.add([nota])
            repo.index.commit(nota, commit_date=f"{1700000000 + i} +0000")
        repo.close()
        monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(raiz))
        return raiz

    return criar


def _textos(hoje=HOJE):
    return [item["texto"] for item in pendencias.listar(hoje)["itens"]]


def test_hoje_e_atrasadas_primeiro_depois_notas_mais_novas_e_futuras_no_fim(cofre):
    cofre(
        {
            "Antiga.md": "- [ ] velha atrasada 📅 2024-01-05\n- [ ] sem data antiga\n- [ ] futura 📅 2026-09-01",
            "Meio.md": "- [ ] atrasada 📅 2026-08-09\n- [x] feita 📅 2026-08-10",
            "Nova.md": "- [ ] sem data nova\n- [ ] de hoje até 10/08",
        }
    )

    resultado = pendencias.listar(HOJE)

    assert [(item["texto"], item["prazo"]) for item in resultado["itens"]] == [
        ("de hoje até 10/08", "hoje"),
        ("atrasada", "atrasada"),
        ("velha atrasada", "atrasada"),
        ("sem data nova", ""),
        ("sem data antiga", ""),
    ]
    assert resultado["total"] == 6
    assert resultado["itens"][1]["nota"] == "Meio"


def test_ignora_bloqueada_modelos_briefings_lixeira_e_blocos_de_codigo(cofre, monkeypatch):
    monkeypatch.setattr(config, "VAULT_PASTAS_BLOQUEADAS", ["Pessoal"])
    # Mesmo que o INDICE_EXCLUIR seja trocado no ambiente.
    monkeypatch.setattr(config, "INDICE_EXCLUIR", [])
    cofre(
        {
            "Pessoal/Segredo.md": "- [ ] segredo",
            "Templates/Dia.md": "- [ ] modelo",
            "Diario/Briefing-2026-08-09.md": "- [ ] briefing",
            ".trash/Fora.md": "- [ ] lixo",
            "Memoria/Lembretes.md": "- [ ] lembrete",
            "Boa.md": "```\n- [ ] exemplo\n~~~\n```\n  * [ ] vale\n1. [ ] numerada\n- [ ]   \n- [ ] vale",
        }
    )

    assert _textos() == ["vale", "numerada"]


@pytest.mark.parametrize(
    ("tarefa", "prazo"),
    [
        ("pagar 📅 2026-08-10", date(2026, 8, 10)),
        ("pagar 📅\ufe0f 2026-08-10", date(2026, 8, 10)),
        ("pagar [due:: 2026-08-10]", date(2026, 8, 10)),
        ("pagar ➕ 2026-08-01 📅 2026-08-20", date(2026, 8, 20)),
        ("pagar ➕ 2026-08-01", None),
        ("pagar [[2026-08-10]]", date(2026, 8, 10)),
        ("pagar 10/08/2026", date(2026, 8, 10)),
        ("pagar até 05/01", date(2027, 1, 5)),
        ("revisar a ata de 2026-08-01", None),
        ("comprar 1/2 kg", None),
        ("pagar dia 31/02", None),
        ("pagar 📅 2026-13-40", None),
    ],
)
def test_prazo_so_quando_da_para_ter_certeza(tarefa, prazo):
    hoje = date(2026, 12, 20) if "05/01" in tarefa else HOJE
    assert pendencias._prazo(tarefa, hoje) == prazo


def test_texto_da_tarefa_sai_limpo_e_curto(cofre):
    cofre({"A.md": f"- [ ] **Ler** [[Notas/X|o livro]] em [site](http://a.b) \u202e📅 2026-08-10 ^abc\n- [ ] {'a' * 500}"})

    primeira, segunda = _textos()
    assert primeira == "Ler o livro em site \ufffd"
    assert len(segunda) == pendencias.MAX_CARACTERES + 1


def test_nota_ilegivel_nao_derruba_as_outras(cofre):
    raiz = cofre({"Boa.md": "- [ ] vale"})
    (raiz / "Ruim.md").write_bytes(b"- [ ] \xff\xfe")

    assert _textos() == ["vale"]


def test_sem_git_so_perde_a_ordem(monkeypatch, tmp_path):
    (tmp_path / "A.md").write_text("- [ ] vale", encoding="utf-8")
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(tmp_path))

    assert _textos() == ["vale"]
