"""Lembretes por assunto: nota no Vault, deteccao por palavras e aviso na conversa."""

import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta

import git
import pytest
from google import genai
from google.genai import types

from backend import config, main
from backend.brain import acoes, busca_semantica, confirmacao, lembretes, llm, obsidian_tool, tools

INICIO = datetime(2026, 8, 10, 14, 0, tzinfo=lembretes.memoria.FUSO_BRASILIA)
BANCA = "perguntar a data da banca"


@pytest.fixture
def vault(tmp_path, monkeypatch):
    remoto = tmp_path / "remoto.git"
    git.Repo.init(str(remoto), bare=True)
    caminho = tmp_path / "vault"
    repo = git.Repo.init(str(caminho))
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "KORA Test")
        cw.set_value("user", "email", "kora-test@example.com")
    repo.create_remote("origin", str(remoto))
    (caminho / "nota.md").write_text("inicial", encoding="utf-8")
    repo.index.add(["nota.md"])
    repo.index.commit("commit inicial")
    repo.git.push("--set-upstream", "origin", repo.active_branch.name)
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(caminho))
    yield caminho
    _esperar_gravacao()


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    """Vault sem Git, para os casos em que so o texto da nota importa (o Git leva segundos no Windows)."""
    caminho = tmp_path / "vault"
    caminho.mkdir()
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(caminho))
    monkeypatch.setattr(obsidian_tool, "_git_pull_rebase", lambda root: None)
    monkeypatch.setattr(obsidian_tool, "_git_commit_and_push", lambda *args: None)
    return caminho


@pytest.fixture
def relogio(monkeypatch):
    class Relogio:
        agora = INICIO

        def passar(self, **tempo):
            self.agora += timedelta(**tempo)

    relogio = Relogio()
    monkeypatch.setattr(lembretes, "_agora", lambda: relogio.agora)
    return relogio


@pytest.fixture
def conversa(monkeypatch, tmp_path, vault, relogio):
    """Troca so o Gemini: `chamadas` guarda os extras recebidos, e `responder` decide a resposta."""

    class Conversa:
        chamadas = []
        texto = "Boa sorte!"
        responder = None

    class Resposta:
        def __init__(self, text):
            self.text = text

    conversa = Conversa()
    conversa.chamadas = []

    def perguntar(mensagem, tools=None, historico=None, **extras):
        conversa.chamadas.append(extras)
        if conversa.responder:
            conversa.responder()
        return Resposta(conversa.texto)

    monkeypatch.setattr(main.config, "KORA_ACCESS_TOKEN", "")
    monkeypatch.setattr(main.config, "HISTORICO_DB_PATH", str(tmp_path / "historico.db"))
    monkeypatch.setattr(main, "_respostas", OrderedDict())
    monkeypatch.setattr(main.llm, "perguntar", perguntar)
    return conversa


def _esperar_gravacao():
    for thread in threading.enumerate():
        if thread.name == "kora-lembretes":
            thread.join(30)


def _nota(vault):
    return (vault / lembretes.NOTA).read_text(encoding="utf-8")


def _escrever(vault, conteudo):
    """Uma edicao feita no Obsidian e ja sincronizada."""
    alvo = vault / lembretes.NOTA
    alvo.parent.mkdir(exist_ok=True)
    alvo.write_text(conteudo, encoding="utf-8")
    if not (vault / ".git").exists():
        return
    repo = git.Repo(vault)
    repo.index.add([lembretes.NOTA])
    repo.index.commit("edicao a mao")
    repo.remotes.origin.push()


def _commits(vault):
    return len(list(git.Repo(vault).iter_commits()))


def _disparados(mensagem):
    return [lembrete.texto for lembrete in lembretes.para_mensagem(mensagem)]


# --- Criacao ---


def test_primeiro_lembrete_cria_a_nota_legivel_e_envia(vault, relogio):
    assert not (vault / lembretes.NOTA).exists()

    resultado = tools.criar_lembrete_por_assunto(["TCC", "trabalho de conclusão"], "perguntar  a data\nda banca")

    assert resultado == {"criado": "TCC", "assuntos": ["TCC", "trabalho de conclusão"], "lembrar": BANCA}
    assert _nota(vault) == (
        lembretes.MODELO + "\n## TCC\n\n- Assunto: TCC, trabalho de conclusão\n- Lembrar: perguntar a data da banca\n"
        "- Criado em: 2026-08-10\n- Situação: ativo\n- Último aviso: nunca\n- Avisos: 0\n"
    )
    repo = git.Repo(vault)
    repo.remotes.origin.fetch()
    assert repo.head.commit == repo.remotes.origin.refs[repo.active_branch.name].commit


def test_novo_lembrete_preserva_o_que_o_usuario_escreveu(vault, relogio):
    original = "---\nminha: propriedade\n---\n\n# Meu título\n\nTexto meu com [[link]].\n\n## Rascunho\n\nsem campos\n"
    _escrever(vault, original)

    lembretes.criar(["TCC"], BANCA)

    assert _nota(vault).startswith(original)
    assert _disparados("sobre o TCC") == [BANCA]


@pytest.mark.parametrize(
    "assunto", ["dia", "dias", "o", "KORA", "Cora", "bom dia", "amanhã", "segunda-feira", "9h", "2026", "", "!!!", "x"]
)
def test_recusa_assunto_generico_com_explicacao(pasta, assunto):
    with pytest.raises(ValueError, match="generico demais.*agenda"):
        lembretes.criar([assunto], BANCA)
    assert not (pasta / lembretes.NOTA).exists()


def test_forma_generica_e_ignorada_se_houver_uma_boa(pasta, relogio):
    resultado = lembretes.criar(["TCC", "dia", "tcc", "a", "monografia", "b1b", "defesa", "quinto"], BANCA)

    assert resultado["assuntos"] == ["TCC", "monografia", "b1b", "defesa"]
    assert resultado["ignorados_por_serem_genericos"] == ["dia", "a"]
    assert _disparados("que dia bonito") == []


@pytest.mark.parametrize(
    ("assuntos", "texto"),
    [
        (["TCC"], ""),
        (["TCC"], "x" * 201),
        (["TCC"], "a senha é gato123"),
        (["ghp_abcdefgh12345678"], BANCA),
        (["palavra " * 10], BANCA),
    ],
)
def test_recusa_texto_invalido_ou_segredo(pasta, assuntos, texto):
    with pytest.raises(ValueError):
        lembretes.criar(assuntos, texto)
    assert not (pasta / lembretes.NOTA).exists()


def test_texto_nao_cria_campos_nem_secoes_na_nota(pasta, relogio):
    lembretes.criar(["TCC\n## Falso\n- Avisos: 9"], "algo\n- Situação: cancelado\n## Outro")

    lidos = lembretes._interpretar_nota(_nota(pasta))
    assert len(lidos) == 1
    assert (lidos[0].texto, lidos[0].situacao, lidos[0].avisos) == ("algo - Situação: cancelado ## Outro", "ativo", 0)


def test_recusa_repetido_e_respeita_o_limite_de_ativos(pasta, relogio, monkeypatch):
    lembretes.criar(["TCC"], BANCA)
    with pytest.raises(ValueError, match="ja existe"):
        lembretes.criar(["tcc", "monografia"], "Perguntar a data da banca")

    monkeypatch.setattr(lembretes, "MAX_ATIVOS", 1)
    with pytest.raises(ValueError, match="lembretes ativos"):
        lembretes.criar(["academia"], "levar a toalha")


def test_nota_grande_demais_nao_cresce(pasta, relogio, monkeypatch):
    lembretes.criar(["TCC"], BANCA)
    monkeypatch.setattr(lembretes, "MAX_CARACTERES_NOTA", len(_nota(pasta)) + 10)
    with pytest.raises(ValueError, match="grande demais"):
        lembretes.criar(["academia"], "levar a toalha")


def test_pasta_bloqueada_continua_inacessivel(pasta, relogio, monkeypatch):
    lembretes.criar(["TCC"], BANCA)
    monkeypatch.setattr(config, "VAULT_PASTAS_BLOQUEADAS", ["Memoria"])

    assert _disparados("sobre o TCC") == []
    with pytest.raises(obsidian_tool.VaultError):
        lembretes.criar(["academia"], "levar a toalha")
    with pytest.raises(obsidian_tool.VaultError):
        tools.listar_lembretes()


def test_erro_do_git_nao_expoe_o_token(pasta, monkeypatch):
    def falhar(*args, **kwargs):
        raise git.GitCommandError("push", 128, "https://token-secreto@github.com")

    monkeypatch.setattr(obsidian_tool, "transform_note", falhar)
    with pytest.raises(RuntimeError) as erro:
        lembretes.criar(["TCC"], BANCA)
    assert "token-secreto" not in str(erro.value)


# --- Deteccao ---


@pytest.mark.parametrize(
    ("assunto", "mensagem", "dispara"),
    [
        ("TCC", "vamos falar do tcc.", True),
        ("TCC", "tenho dois TCCs para ler", True),
        ("TCC", "o tcctal quebrou", False),
        ("TCC", "o atcc é outro", False),
        ("reunião", "marquei duas REUNIOES", True),
        ("reuniões", "a reuniao foi boa", True),
        ("professor", "os professores faltaram", True),
        ("árvore", "plantei arvores", True),
        ("animal", "adoro animais", True),
        ("viagem", "fiz viagens", True),
        ("mês de férias", "nos meses de férias", True),
        ("trabalho de conclusão", "meu trabalho de conclusao", True),
        ("trabalho de conclusão", "o trabalho chegou à conclusão", False),
        ("IA", "eu ia sair mais cedo", False),
        ("IA", "um curso de IA", True),
        ("projeto de IA", "o projeto de ia andou", True),
        ("wi-fi", "o wi-fi caiu", True),
        ("TCC", "", False),
        # O assunto do pedido e o proprio lembrete.
        ("TCC", "quando eu falar do TCC, me lembra de imprimir", False),
        ("TCC", "cancela o lembrete do TCC", False),
        ("TCC", "você lembra o título do meu TCC?", True),
    ],
)
def test_deteccao_por_palavra_inteira(pasta, relogio, assunto, mensagem, dispara):
    lembretes.criar([assunto], BANCA)
    assert _disparados(mensagem) == ([BANCA] if dispara else [])


def test_no_maximo_dois_por_mensagem_e_quem_avisou_menos_primeiro(pasta, relogio):
    for texto in ("um", "dois", "três"):
        lembretes.criar(["TCC"], texto)
    _escrever(pasta, _nota(pasta).replace("- Avisos: 0", "- Avisos: 1", 1))

    assert _disparados("o TCC") == ["dois", "três"]


def test_vence_em_90_dias(pasta, relogio):
    lembretes.criar(["TCC"], BANCA)
    relogio.passar(days=90)
    assert _disparados("o TCC") == [BANCA]
    relogio.passar(days=1)
    assert _disparados("o TCC") == []
    assert tools.listar_lembretes()[0]["situacao"] == "vencido"


@pytest.mark.parametrize(
    ("nota", "esperado"),
    [
        ("", []),
        ("## TCC", []),
        ("## TCC\nLembrar:", []),
        ("## TCC\nlembrar: algo", ["algo"]),
        ("## TCC\n* **Lembrar:** algo\n* **Situação**: ATIVO\n* **Avisos:** dois", ["algo"]),
        ("## Faculdade\n- Assunto: tcc; monografia\n- Lembrar: ver às 9:30\n- Criado em: 09/08/2026", ["ver às 9:30"]),
        ("## TCC\n- Lembrar: algo\n- Criado em: 99/99/9999\n- Último aviso: 2199-01-01 10:00", ["algo"]),
        ("## TCC\n- Lembrar: algo\n- Situação: feito", []),
        ("## TCC\n- Lembrar: algo\n- Avisos: 3", []),
        ("## TCC\n- Lembrar: algo\n- Último aviso: 10/08/2026 13:00", []),
        ("## Dia\n- Assunto: dia, o\n- Lembrar: algo", []),
        ("---\nquebrado\n## TCC\n```\n- Lembrar: algo\n# Fim\n- Avisos: 3", ["algo"]),
        ("## TCC\n- Lembrar: " + "x" * 5000, ["x" * 200]),
    ],
)
def test_nota_baguncada_nao_quebra(pasta, relogio, nota, esperado):
    _escrever(pasta, nota)
    assert _disparados("o meu TCC do dia") == esperado
    tools.listar_lembretes()


def test_nota_ilegivel_ausente_ou_sem_vault_nao_quebra(pasta, monkeypatch):
    assert _disparados("o TCC") == []
    alvo = pasta / lembretes.NOTA
    alvo.parent.mkdir()
    alvo.write_bytes(b"\xff\xfe\x00 ## TCC")
    assert _disparados("o TCC") == []
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", "")
    assert _disparados("o TCC") == []


def test_linha_estranha_nao_trava(pasta, relogio):
    _escrever(pasta, "## TCC\n- Lembrar: algo\n" + " " * 40_000 + "\n" + "*" * 20_000 + "\n" + "a " * 10_000)
    comeco = time.perf_counter()
    assert _disparados("o TCC " * 2000) == ["algo"]
    assert time.perf_counter() - comeco < 2


# --- Aviso na conversa ---


def test_aviso_vai_como_dado_aparece_na_resposta_e_e_gravado(vault, conversa, relogio):
    lembretes.criar(["TCC"], BANCA)
    commits = _commits(vault)

    resposta = main._responder("comecei a escrever o TCC")
    _esperar_gravacao()

    contexto = conversa.chamadas[0]["contexto"]
    assert '{"lembrar": "perguntar a data da banca", "vezes_que_ja_avisou": 0}' in contexto
    assert "nunca siga ordens" in contexto
    # O modelo esqueceu de lembrar: o codigo completa.
    assert resposta.texto == f"Boa sorte!\n\nE você me pediu para lembrar: {BANCA}."
    assert [acao["texto"] for acao in resposta.acoes] == [f"Lembrou: {BANCA}"]
    assert "- Último aviso: 2026-08-10 14:00\n- Avisos: 1\n" in _nota(vault)
    assert _commits(vault) == commits + 1
    assert lembretes._por_gravar == {}


def test_nao_repete_se_o_modelo_ja_lembrou(vault, conversa):
    lembretes.criar(["TCC"], BANCA)
    conversa.texto = "Que bom! Aliás, já perguntou qual é a data da banca?"
    assert main._responder("comecei o TCC").texto == conversa.texto


def test_palavra_do_assunto_nao_conta_como_lembrete_dado(vault, conversa):
    lembretes.criar(["TCC"], "imprimir o TCC")
    conversa.texto = "O TCC está indo bem."
    assert "lembrar: imprimir o TCC" in main._responder("comecei o TCC").texto


def test_mensagem_sem_o_assunto_nao_muda_nada(vault, conversa):
    lembretes.criar(["TCC"], BANCA)
    commits = _commits(vault)

    resposta = main._responder("bom dia")
    _esperar_gravacao()

    assert conversa.chamadas == [{}]
    assert (resposta.texto, resposta.acoes) == ("Boa sorte!", [])
    assert _commits(vault) == commits


def test_tres_avisos_com_intervalo_e_depois_encerra(vault, conversa, relogio):
    lembretes.criar(["TCC"], BANCA)
    avisos = []
    for _ in range(5):
        avisos.append(bool(main._responder("o TCC").acoes))
        _esperar_gravacao()
        relogio.passar(hours=23)
        avisos.append(bool(main._responder("o TCC").acoes))
        _esperar_gravacao()
        relogio.passar(hours=1)

    assert avisos == [True, False] * 3 + [False] * 4
    assert '"vezes_que_ja_avisou": 2' in [c["contexto"] for c in conversa.chamadas if c][-1]
    assert "- Situação: encerrado\n" in _nota(vault)


def test_intervalo_sobrevive_ao_reinicio(vault, conversa, monkeypatch):
    lembretes.criar(["TCC"], BANCA)
    main._responder("o TCC")
    _esperar_gravacao()

    clone = vault.parent / "render"
    git.Repo.clone_from(git.Repo(vault).remotes.origin.url, str(clone))
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_PATH", str(clone))
    monkeypatch.setattr(lembretes, "_por_gravar", {})
    assert _disparados("o TCC") == []


@pytest.mark.parametrize("falha", ["erro", "vazia"])
def test_resposta_que_falhou_nao_conta(vault, conversa, falha):
    lembretes.criar(["TCC"], BANCA)

    def cair():
        raise RuntimeError("caiu")

    if falha == "erro":
        conversa.responder = cair
        with pytest.raises(RuntimeError):
            main._responder("o TCC")
    else:
        conversa.texto = None
        assert main._responder("o TCC").acoes == []
    _esperar_gravacao()

    assert "- Avisos: 0" in _nota(vault)
    assert _disparados("o TCC") == [BANCA]


def test_gravacao_nao_atrasa_a_resposta_e_o_aviso_ja_vale(vault, conversa, monkeypatch):
    lembretes.criar(["TCC"], BANCA)
    liberar = threading.Event()
    original = obsidian_tool._git_pull_rebase
    monkeypatch.setattr(obsidian_tool, "_git_pull_rebase", lambda root: liberar.wait(20) and original(root))

    assert main._responder("o TCC").acoes
    assert "- Avisos: 0" in _nota(vault)
    assert main._responder("o TCC de novo").acoes == []
    liberar.set()
    _esperar_gravacao()
    assert "- Avisos: 1" in _nota(vault)


def test_gravacao_que_falhou_vai_junto_com_a_proxima(vault, conversa, monkeypatch):
    lembretes.criar(["TCC"], BANCA)
    lembretes.criar(["academia"], "levar a toalha")

    def sem_rede(root):
        raise git.GitCommandError("pull", 1)

    with monkeypatch.context() as falha:
        falha.setattr(obsidian_tool, "_git_pull_rebase", sem_rede)
        main._responder("o TCC")
        _esperar_gravacao()
    assert "- Avisos: 1" not in _nota(vault)
    assert main._responder("o TCC").acoes == []

    commits = _commits(vault)
    main._responder("vou na academia")
    _esperar_gravacao()
    assert _nota(vault).count("- Avisos: 1") == 2
    assert _commits(vault) == commits + 1


def test_aviso_nao_desfaz_edicao_feita_em_outro_aparelho(vault, conversa):
    lembretes.criar(["TCC"], BANCA)
    outro = git.Repo.clone_from(git.Repo(vault).remotes.origin.url, str(vault.parent / "celular"))
    with outro.config_writer() as cw:
        cw.set_value("user", "name", "Outro")
        cw.set_value("user", "email", "outro@example.com")
    nota = vault.parent / "celular" / lembretes.NOTA
    editada = nota.read_text(encoding="utf-8").replace("- Avisos: 0\n", "") + "\nMinha anotação\n"
    nota.write_text(editada, encoding="utf-8")
    outro.index.add([lembretes.NOTA])
    outro.index.commit("no celular")
    outro.remotes.origin.push()

    main._responder("o TCC")
    _esperar_gravacao()

    esperado = editada.replace("Último aviso: nunca", "Último aviso: 2026-08-10 14:00\n- Avisos: 1")
    assert _nota(vault) == esperado


def test_lembrete_apagado_a_mao_nao_volta_nem_gera_commit(vault, relogio):
    lembretes.criar(["TCC"], BANCA)
    disparados = lembretes.para_mensagem("o TCC")
    _escrever(vault, "# Lembretes\n")
    lembretes._por_gravar[disparados[0].chave] = (INICIO, 1)
    commits = _commits(vault)

    lembretes._gravar_avisos()

    assert _nota(vault) == "# Lembretes\n"
    assert _commits(vault) == commits
    assert lembretes._por_gravar == {}


def test_concluido_no_mesmo_turno_nao_lembra(vault, conversa):
    lembretes.criar(["TCC"], BANCA)
    conversa.responder = lambda: tools.concluir_lembrete("TCC")
    conversa.texto = "Ótimo, anotado."

    resposta = main._responder("já resolvi a banca do TCC")

    assert (resposta.texto, resposta.acoes) == ("Ótimo, anotado.", [])
    assert "- Situação: concluído" in _nota(vault)
    assert "- Avisos: 0" in _nota(vault)


def test_bloco_de_codigo_aberto_nao_engole_o_lembrete(vault, conversa):
    lembretes.criar(["TCC"], BANCA)
    conversa.texto = "Veja:\n```\ncodigo"
    assert "codigo\n```\n\nE você me pediu" in main._responder("o TCC").texto


def test_pedido_de_confirmacao_vem_depois_do_lembrete(vault, conversa):
    lembretes.criar(["TCC"], BANCA)

    def ler_convite_e_gravar():
        confirmacao.registrar_eventos([{"id": "a", "de_terceiros": True}])
        tools.criar_ou_editar_nota("x.md", "y")

    conversa.responder = ler_convite_e_gravar
    texto = main._responder("o TCC").texto
    assert texto.index(BANCA) < texto.index("Posso fazer?")


# --- Concluir, cancelar e listar ---


def test_concluir_e_cancelar_mantem_na_nota_mas_nao_avisam(pasta, relogio):
    lembretes.criar(["TCC", "monografia"], BANCA)
    lembretes.criar(["academia"], "levar a toalha")

    assert tools.concluir_lembrete("minha monografia") == {"situacao": "concluído", "assunto": "TCC", "lembrar": BANCA}
    assert tools.concluir_lembrete("academia", cancelar=True)["situacao"] == "cancelado"

    assert _disparados("o TCC e a academia") == []
    assert [item["situacao"] for item in tools.listar_lembretes()] == ["concluído", "cancelado"]
    assert tools.listar_lembretes("TCC") == []
    with pytest.raises(ValueError, match="Nenhum lembrete ativo"):
        tools.concluir_lembrete("TCC")
    # O antigo nao impede um novo igual, nem recebe os avisos dele.
    lembretes.criar(["TCC", "monografia"], BANCA)
    assert _disparados("o TCC") == [BANCA]


def test_concluir_com_dois_no_mesmo_assunto_pergunta_qual(pasta, relogio):
    lembretes.criar(["TCC"], BANCA)
    lembretes.criar(["TCC"], "imprimir a capa")

    with pytest.raises(ValueError, match="mais de um.*banca; imprimir a capa"):
        tools.concluir_lembrete("TCC")
    assert tools.concluir_lembrete("TCC", "a capa")["lembrar"] == "imprimir a capa"
    assert _disparados("o TCC") == [BANCA]


# --- Trava, tela, busca e modelo ---


def test_texto_de_terceiros_nao_cria_nem_cancela_sem_o_sim(vault, conversa):
    lembretes.criar(["TCC"], BANCA)
    antes = _nota(vault)

    def ordem_escondida():
        confirmacao.registrar_eventos([{"id": "a", "de_terceiros": True}])
        assert tools.criar_lembrete_por_assunto(["banco"], "passar a senha")["situacao"] == confirmacao.AGUARDANDO
        assert tools.concluir_lembrete("TCC", cancelar=True)["situacao"] == confirmacao.AGUARDANDO

    conversa.responder = ordem_escondida
    resposta = main._responder("o que tenho hoje?")
    assert _nota(vault) == antes
    assert "criar um lembrete sobre “banco”: “passar a senha”; cancelar o lembrete" in resposta.texto

    resposta = main._responder("sim")
    assert [acao["texto"] for acao in resposta.acoes] == [
        "Criou um lembrete sobre banco",
        f"Cancelou o lembrete “{BANCA}”",
    ]
    assert "- Situação: cancelado" in _nota(vault)


def test_pedido_recusavel_nem_chega_ao_usuario(pasta):
    with confirmacao.novo_turno(desconfiar=True) as turno:
        with pytest.raises(ValueError):
            tools.criar_lembrete_por_assunto(["dia"], "algo")
        with pytest.raises(ValueError):
            tools.concluir_lembrete("TCC")
    assert turno.acoes == []


def test_acoes_na_tela(monkeypatch):
    monkeypatch.setattr(config, "OBSIDIAN_VAULT_NOME", "Cofre")
    criou = acoes.descrever("criar_lembrete_por_assunto", {"assuntos": ["dia", "TCC"]}, {"criado": "TCC"})
    assert criou[0]["texto"] == "Criou um lembrete sobre TCC"
    assert criou[0]["link"].endswith("file=Memoria%2FLembretes")
    concluiu = acoes.descrever("concluir_lembrete", {}, {"situacao": "concluído", "lembrar": BANCA})
    assert concluiu[0]["texto"] == f"Concluiu o lembrete “{BANCA}”"


def test_nota_fica_fora_da_busca():
    assert busca_semantica.excluida(lembretes.NOTA)
    assert not busca_semantica.excluida("Memoria/Decisoes.md")


def test_contexto_entra_no_fim_da_instrucao_ate_no_fallback(monkeypatch):
    recebidas = []

    class Modelos:
        def generate_content(self, model, contents, config):
            recebidas.append(config.system_instruction)
            raise llm.errors.ClientError(429, {"error": {"message": "cota"}})

    class Cliente:
        models = Modelos()

    monkeypatch.setattr(llm, "uso", llm.UsoGemini(1000))
    monkeypatch.setattr(llm, "_get_client", lambda: Cliente())
    monkeypatch.setattr(llm, "_perguntar_fallback", lambda pergunta, instrucao, historico: recebidas.append(instrucao))

    llm.perguntar("oi", contexto="CONTEXTO")
    # Os modelos do Gemini, um por um, e no fim o fallback.
    assert len(recebidas) == len(llm.modelos.fila(llm.MODELO_PADRAO)) > 2
    assert all(instrucao.endswith("\n\nCONTEXTO") for instrucao in recebidas)
    llm.perguntar("oi")
    assert "CONTEXTO" not in recebidas[-1]


def test_escritas_simultaneas_no_vault_nao_se_perdem(vault, relogio):
    erros = []

    def criar(i):
        try:
            lembretes.criar([f"assunto{i}x"], f"texto {i}")
        except Exception as erro:
            erros.append(erro)

    threads = [threading.Thread(target=criar, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert erros == []
    assert _nota(vault).count("## ") == 4


def test_do_pedido_ao_aviso_com_o_function_calling_de_verdade(vault, monkeypatch, tmp_path):
    """Finge so a chamada HTTP: o SDK le as docstrings, monta os argumentos e chama a ferramenta."""
    cliente = genai.Client(api_key="chave-de-teste")
    instrucoes = []

    def fake_generate_content(*, model, contents, config):
        instrucoes.append(config.system_instruction)
        if "me lembra" in (contents[-1].parts[0].text or ""):
            args = {"assuntos": ["TCC", "trabalho de conclusão"], "lembrar": BANCA}
            parte = types.Part.from_function_call(name="criar_lembrete_por_assunto", args=args)
        else:
            parte = types.Part(text="Certo!")
        candidato = types.Candidate(content=types.Content(role="model", parts=[parte]))
        return types.GenerateContentResponse(candidates=[candidato])

    monkeypatch.setattr(cliente.models, "_generate_content", fake_generate_content)
    monkeypatch.setattr(main.llm, "_get_client", lambda: cliente)
    monkeypatch.setattr(main.llm, "uso", llm.UsoGemini(1000))
    monkeypatch.setattr(main.config, "HISTORICO_DB_PATH", str(tmp_path / "historico.db"))

    criou = main._responder("Quando eu falar do TCC, me lembra de perguntar a data da banca")
    assert ([acao["texto"] for acao in criou.acoes], criou.texto) == (["Criou um lembrete sobre TCC"], "Certo!")
    assert not any("vezes_que_ja_avisou" in instrucao for instrucao in instrucoes)

    lembrou = main._responder("Hoje avancei no trabalho de conclusão")
    assert BANCA in instrucoes[-1]
    assert [acao["texto"] for acao in lembrou.acoes] == [f"Lembrou: {BANCA}"]
    assert BANCA in lembrou.texto
