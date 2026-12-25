import pytest

from backend.brain import tools


def test_ler_nota_chama_obsidian_tool(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.obsidian_tool, "read_note", lambda caminho: chamadas.append(caminho) or "conteudo da nota"
    )

    resultado = tools.ler_nota("Projetos/IA/IA.md")

    assert resultado == "conteudo da nota"
    assert chamadas == ["Projetos/IA/IA.md"]


def test_listar_notas_chama_obsidian_tool(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.obsidian_tool, "list_notes", lambda subpasta: chamadas.append(subpasta) or ["a.md", "b.md"]
    )

    resultado = tools.listar_notas("Projetos")

    assert resultado == ["a.md", "b.md"]
    assert chamadas == ["Projetos"]


def test_listar_pasta_chama_obsidian_tool(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.obsidian_tool,
        "list_folder",
        lambda subpasta: chamadas.append(subpasta) or {"pastas": [], "arquivos": ["a.md"]},
    )

    resultado = tools.listar_pasta()

    assert resultado == {"pastas": [], "arquivos": ["a.md"]}
    assert chamadas == [""]


def test_criar_ou_editar_nota_chama_obsidian_tool(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.obsidian_tool,
        "write_note",
        lambda caminho, conteudo: chamadas.append((caminho, conteudo)),
    )

    resultado = tools.criar_ou_editar_nota("Diario/2026-07-30.md", "conteudo novo")

    assert resultado == "Nota salva em Diario/2026-07-30.md"
    assert chamadas == [("Diario/2026-07-30.md", "conteudo novo")]


def test_buscar_notas_por_nome_chama_obsidian_tool(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.obsidian_tool, "buscar_por_nome", lambda termo: chamadas.append(termo) or ["a.md"]
    )

    resultado = tools.buscar_notas_por_nome("IA")

    assert resultado == ["a.md"]
    assert chamadas == ["IA"]


def test_buscar_notas_por_conteudo_chama_obsidian_tool(monkeypatch):
    chamadas = []
    resultado_esperado = [{"caminho": "a.md", "linha": 1, "trecho": "algo sobre IA"}]
    monkeypatch.setattr(
        tools.obsidian_tool,
        "buscar_por_conteudo",
        lambda termo: chamadas.append(termo) or resultado_esperado,
    )

    resultado = tools.buscar_notas_por_conteudo("IA")

    assert resultado == resultado_esperado
    assert chamadas == ["IA"]


def test_buscar_notas_por_significado_chama_busca_semantica(monkeypatch):
    chamadas = []
    resultado_esperado = [{"caminho": "a.md", "pontuacao": 0.9}]
    monkeypatch.setattr(
        tools.busca_semantica,
        "buscar_por_significado",
        lambda consulta: chamadas.append(consulta) or resultado_esperado,
    )

    resultado = tools.buscar_notas_por_significado("assunto sobre IA")

    assert resultado == resultado_esperado
    assert chamadas == ["assunto sobre IA"]


@pytest.mark.parametrize("ha_mais", [False, True])
def test_listar_eventos_agenda_marca_terceiros_e_avisa_se_faltou_evento(monkeypatch, ha_mais):
    chamadas = []
    meu = {"id": "a", "titulo": "Reuniao", "de_terceiros": False}
    convite = {"id": "b", "titulo": "Convite", "de_terceiros": True}
    monkeypatch.setattr(
        tools.google_agenda,
        "listar_eventos",
        lambda inicio, fim: chamadas.append((inicio, fim)) or ([meu, convite], ha_mais),
    )

    resultado = tools.listar_eventos_agenda(dias=3)

    assert resultado[-2:] == [meu, convite]
    avisos = [item["aviso"] for item in resultado[:-2]]
    assert any("de_terceiros=true" in aviso for aviso in avisos)
    assert any("Lista incompleta" in aviso for aviso in avisos) == ha_mais
    assert len(chamadas) == 1
    inicio, fim = chamadas[0]
    assert (fim - inicio).days == 3


def test_criar_evento_agenda_chama_google_agenda(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.google_agenda,
        "criar_evento",
        lambda titulo, inicio, fim, descricao="": chamadas.append((titulo, inicio, fim, descricao))
        or {"id": "evt1", "titulo": titulo},
    )

    resultado = tools.criar_evento_agenda(
        "Dentista", "2026-08-10T14:00:00-03:00", "2026-08-10T15:00:00-03:00", "Consulta"
    )

    assert resultado == {"id": "evt1", "titulo": "Dentista"}
    assert chamadas == [
        (
            "Dentista",
            tools.datetime.fromisoformat("2026-08-10T14:00:00-03:00"),
            tools.datetime.fromisoformat("2026-08-10T15:00:00-03:00"),
            "Consulta",
        )
    ]


def test_criar_evento_agenda_sem_fuso_usa_horario_de_brasilia(monkeypatch):
    chamadas = []
    monkeypatch.setattr(tools.google_agenda, "criar_evento", lambda *args: chamadas.append(args))

    tools.criar_evento_agenda("Dentista", "2026-12-24T14:00:00", "2026-12-24T15:00:00")

    assert chamadas[0][1].isoformat() == "2026-12-24T14:00:00-03:00"


def test_ler_secao_da_nota_devolve_so_a_secao_ou_os_titulos(monkeypatch):
    monkeypatch.setattr(tools.obsidian_tool, "read_note", lambda caminho: "# Nota\n\n## Um\nalfa\n\n## Dois\nbeta")

    assert tools.ler_secao_da_nota("a.md", "Nota > Dois") == "## Dois\nbeta"
    assert "Nota > Um" in tools.ler_secao_da_nota("a.md", "Tres")


def test_remover_evento_agenda_chama_google_agenda(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.google_agenda, "remover_evento", lambda evento_id: chamadas.append(evento_id)
    )

    resultado = tools.remover_evento_agenda("evt123")

    assert resultado == "Evento evt123 removido"
    assert chamadas == ["evt123"]


def test_registrar_memoria_chama_memoria(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        tools.memoria, "registrar", lambda tipo, texto: chamadas.append((tipo, texto)) or "Memoria/Decisoes.md"
    )

    assert tools.registrar_memoria("decisao", "usar X") == "Registrado em Memoria/Decisoes.md"
    assert chamadas == [("decisao", "usar X")]


def test_registrar_memoria_devolve_a_recusa_para_o_modelo():
    assert tools.registrar_memoria("decisao", "a senha é 1234").startswith("Nao registrado:")


def test_ferramentas_registra_todas_as_funcoes():
    assert tools.FERRAMENTAS == [
        tools.ler_nota,
        tools.ler_secao_da_nota,
        tools.listar_notas,
        tools.listar_pasta,
        tools.criar_ou_editar_nota,
        tools.buscar_notas_por_nome,
        tools.buscar_notas_por_conteudo,
        tools.buscar_notas_por_significado,
        tools.listar_eventos_agenda,
        tools.criar_evento_agenda,
        tools.mudar_evento_agenda,
        tools.buscar_horarios_livres,
        tools.remover_evento_agenda,
        tools.registrar_memoria,
        tools.opcoes.mostrar_opcoes,
        tools.ver_ultimas_mudancas,
        tools.desfazer_ultima_mudanca,
        tools.criar_lembrete_por_assunto,
        tools.listar_lembretes,
        tools.concluir_lembrete,
        tools.silenciar_lembretes,
        tools.salvar_rotina,
        tools.listar_rotinas,
        tools.apagar_rotina,
        tools.ver_resumo_do_dia,
        tools.conversas.guardar_conversa,
        tools.conversas.retomar_conversa,
        tools.conversas.ver_conversa_de_hoje,
        tools.pesquisar_na_web,
    ]
