"""Modo piloto. Nada aqui abre programa ou site, nem mexe no som: o que toca no Windows e sempre um duble."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_confirmacao import CLIENTE, CONVITE, LISTAR, _modelo, mundo  # noqa: F401

from backend import main
from backend.brain import acoes, confirmacao, piloto, reserva, tools

ABRIR_APP = ("abrir_aplicativo", {"nome": "editor"})
ABRIR_SITE = ("abrir_site", {"endereco": "https://www.exemplo.com/pagina?q=1"})
TOCAR = ("controlar_midia", {"comando": "tocar_pausar"})


@pytest.fixture(autouse=True)
def windows_de_mentira(monkeypatch):
    """Troca as chamadas mais baixas: mesmo um teste errado nao chega ao computador."""
    feito = []
    monkeypatch.setattr(piloto.subprocess, "Popen", lambda args, **extras: feito.append(("programa", args, extras)))
    monkeypatch.setattr(piloto.os, "startfile", lambda alvo: feito.append(("startfile", alvo)), raising=False)
    monkeypatch.setattr(piloto, "_apertar", lambda tecla, vezes: feito.append(("tecla", tecla, vezes)))
    return feito


@pytest.fixture
def ligado(monkeypatch, tmp_path):
    editor = tmp_path / "Editor.exe"
    editor.write_bytes(b"MZ")
    monkeypatch.setattr(piloto, "ligado", lambda: True)
    monkeypatch.setattr(piloto.config, "KORA_PILOTO_APPS", f"Éditor={editor}")
    # tmp_path nao tem letra de unidade fora do Windows.
    if not editor.drive:
        monkeypatch.setattr(piloto, "_conferir_programa", lambda nome, caminho: Path(caminho))
    monkeypatch.setattr(tools, "FERRAMENTAS", [*tools.FERRAMENTAS, *piloto.ferramentas()])
    return editor


# --- Quando existe ---


@pytest.mark.parametrize(
    ("pedido", "sistema", "render", "esperado"),
    [(True, "win32", "", True), (False, "win32", "", False), (True, "linux", "", False), (True, "win32", "true", False)],
)
def test_so_existe_pedido_no_windows_e_fora_do_render(monkeypatch, pedido, sistema, render, esperado):
    monkeypatch.setattr(piloto.config, "KORA_PILOTO", pedido)
    monkeypatch.setattr(piloto.sys, "platform", sistema)
    monkeypatch.setenv("RENDER", render)

    assert piloto.ligado() is esperado
    assert bool(piloto.ferramentas()) is esperado


def test_desligado_as_ferramentas_nao_aparecem_nem_funcionam(monkeypatch, windows_de_mentira):
    monkeypatch.setattr(piloto, "ligado", lambda: False)
    nomes = {ferramenta.__name__ for ferramenta in tools.FERRAMENTAS}
    assert not nomes & {"abrir_aplicativo", "abrir_site", "controlar_midia"}

    with confirmacao.novo_turno():
        for ferramenta, argumento in (
            (piloto.abrir_aplicativo, "calculadora"),
            (piloto.abrir_site, "https://exemplo.com"),
            (piloto.controlar_midia, "mudo"),
        ):
            with pytest.raises(RuntimeError, match="desligado"):
                ferramenta(argumento)
    assert windows_de_mentira == []


def test_modelo_reserva_nao_recebe_o_piloto(ligado):
    assert len(tools.FERRAMENTAS) > 3 and tools.FERRAMENTAS[-1] is piloto.controlar_midia
    assert {f.__name__ for f in reserva.so_leitura(tools.FERRAMENTAS)} == reserva.FERRAMENTAS_DE_LEITURA


# --- O "sim" ---


@pytest.mark.parametrize(
    ("chamada", "pergunta", "acao"),
    [
        (
            ABRIR_APP,
            "abrir o aplicativo “Éditor” neste computador. Só abre o programa neste computador; para voltar atrás, é só "
            "fechar",
            "Abriu Éditor",
        ),
        (ABRIR_SITE, "abrir o site “www.exemplo.com” no navegador. Atenção: esse site recebe o endereço inteiro que "
         "está na tela, e isso não dá para desfazer; se não conhece o site, diga não", "Abriu o site www.exemplo.com"),
    ],
)
def test_abrir_sempre_espera_o_sim(monkeypatch, mundo, ligado, windows_de_mentira, chamada, pergunta, acao):  # noqa: F811
    _modelo(monkeypatch, mundo, [chamada], texto="")

    resposta = main._responder("abre pra mim")

    assert windows_de_mentira == []
    assert resposta.acoes == []
    assert resposta.texto == f"Ainda não fiz nada: preciso da sua confirmação para {pergunta}. Posso fazer?"
    assert "Nada foi aberto" in mundo.resultados[0]["result"]["aviso"]

    resposta = main._responder("sim")

    assert len(windows_de_mentira) == 1
    assert [a["texto"] for a in resposta.acoes] == [acao]
    assert main._responder("sim").texto == confirmacao.PEDIDO_SEM_EFEITO
    assert len(windows_de_mentira) == 1


def test_recusar_nao_abre(monkeypatch, mundo, ligado, windows_de_mentira):  # noqa: F811
    _modelo(monkeypatch, mundo, [ABRIR_APP, ABRIR_SITE])
    main._responder("abre pra mim")
    main._responder("não")

    assert windows_de_mentira == []


@pytest.mark.parametrize("abrir", [piloto.abrir_aplicativo, piloto.abrir_site])
def test_sem_um_turno_nao_ha_quem_confirme_e_nada_abre(ligado, windows_de_mentira, abrir):
    with pytest.raises(RuntimeError, match="confirmacao"):
        abrir("editor")
    assert windows_de_mentira == []


def test_midia_roda_direto_em_um_turno_comum(monkeypatch, mundo, ligado, windows_de_mentira):  # noqa: F811
    _modelo(monkeypatch, mundo, [TOCAR], texto="Mandei tocar.")

    resposta = main._responder("toca a música")

    assert windows_de_mentira == [("tecla", 0xB3, 1)]
    assert (resposta.texto, resposta.confirmacao) == ("Mandei tocar.", None)
    assert [a["texto"] for a in resposta.acoes] == ["Apertou tocar/pausar"]


def test_midia_pede_o_sim_depois_de_ler_texto_de_terceiros(monkeypatch, mundo, ligado, windows_de_mentira):  # noqa: F811
    _modelo(monkeypatch, mundo, [LISTAR], [TOCAR])

    resposta = main._responder("o que tenho amanhã?")

    assert windows_de_mentira == []
    assert "tocar ou pausar a mídia" in resposta.texto


# --- Aplicativos ---


def test_aplicativo_abre_sem_argumentos_sem_shell_e_sem_as_chaves(monkeypatch, ligado, windows_de_mentira):
    monkeypatch.setenv("GEMINI_API_KEY", "segredo")
    monkeypatch.setenv("GITHUB_TOKEN", "segredo")

    assert piloto._abrir_aplicativo.__wrapped__("EDITOR") == {"feito": "Abriu Éditor"}

    [(_, args, extras)] = windows_de_mentira
    assert args == [str(ligado)]
    assert not extras.get("shell")
    assert "segredo" not in extras["env"].values() and "PATH" in {nome.upper() for nome in extras["env"]}


@pytest.mark.parametrize("nome", ["powershell", "", r"C:\Windows\System32\cmd.exe", "editor /c dir", "editor.exe"])
def test_fora_da_lista_nao_abre_e_o_erro_diz_o_que_ha(ligado, nome):
    with confirmacao.novo_turno() as turno, pytest.raises(ValueError, match="Bloco de Notas, Calculadora, Éditor"):
        piloto.abrir_aplicativo(nome)
    assert turno.acoes == []


def test_lista_vazia_ou_torta_fica_so_com_o_padrao(monkeypatch):
    monkeypatch.setattr(piloto.config, "KORA_PILOTO_APPS", " ; sem caminho ; =C:\\x.exe; Nada= ;")
    assert list(piloto.aplicativos()) == ["bloco de notas", "calculadora"]


com_unidade = pytest.mark.skipif(not Path.cwd().drive, reason="caminhos do Windows")


@com_unidade
@pytest.mark.parametrize("caminho", ["editor.exe", r"\\servidor\pasta\editor.exe", r"C:\x\editor.bat", "https://x.com/a.exe"])
def test_caminho_precisa_ser_local_completo_e_de_programa(caminho):
    with pytest.raises(ValueError, match="completo"):
        piloto._conferir_programa("Editor", caminho)


@com_unidade
@pytest.mark.parametrize("arquivo", ["cmd.exe", "PowerShell.exe", "regedit.exe", "wt.exe", "python.exe"])
def test_terminais_nao_abrem_nem_se_estiverem_na_lista(tmp_path, arquivo):
    (tmp_path / arquivo).write_bytes(b"MZ")
    with pytest.raises(ValueError, match="terminais"):
        piloto._conferir_programa("Editor", str(tmp_path / arquivo))


@com_unidade
@pytest.mark.parametrize(
    ("dentro", "pode"),
    [
        (r"C:\Windows\System32\cmd.exe".encode("utf-16-le"), False),
        (rb"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", False),
        ("Microsoft.WindowsTerminal_8wekyb3d8bbwe!App".encode("utf-16-le"), False),
        (rb"C:\Scripts\rotina.bat", False),
        (r"C:\Apps\Word\winword.exe".encode("utf-16-le"), True),
    ],
)
def test_atalho_para_terminal_ou_script_nao_abre(tmp_path, dentro, pode):
    atalho = tmp_path / "Atalho.lnk"
    atalho.write_bytes(b"L\0\0\0" + dentro)
    if pode:
        assert piloto._conferir_programa("Editor", str(atalho)) == atalho
    else:
        with pytest.raises(ValueError, match="terminais"):
            piloto._conferir_programa("Editor", str(atalho))


@com_unidade
def test_os_dois_do_padrao_existem_neste_windows():
    for nome, caminho in piloto.APLICATIVOS_PADRAO:
        assert piloto._conferir_programa(nome, caminho).is_file()


# --- Sites ---


@pytest.mark.parametrize(
    ("endereco", "aberto", "dominio"),
    [
        ("https://www.YouTube.com", "https://www.youtube.com", "www.youtube.com"),
        ("http://exemplo.com:8080/a?b=c#d", "http://exemplo.com:8080/a?b=c#d", "exemplo.com:8080"),
        ("https://google.com.golpe.net/x", "https://google.com.golpe.net/x", "google.com.golpe.net"),
        # A letra cirilica que imita o "a" aparece como e de verdade.
        ("https://b\u0430nco.com", "https://xn--bnco-53d.com", "xn--bnco-53d.com"),
        ('https://exemplo.com/a" --opcao b', "https://exemplo.com/a%22%20--opcao%20b", "exemplo.com"),
        ("https://exemplo.com/%USERNAME%", "https://exemplo.com/%25USERNAME%25", "exemplo.com"),
    ],
)
def test_pergunta_mostra_o_dominio_que_vai_abrir(endereco, aberto, dominio):
    assert piloto._conferir_endereco(endereco) == (aberto, dominio)
    descricao = piloto._descrever_site(endereco)
    assert f"“{dominio}”" in descricao["resumo"]
    assert descricao["detalhes"][1]["valor"] == aberto


@pytest.mark.parametrize(
    "endereco",
    [
        "", "exemplo.com", "file:///C:/Windows/System32/cmd.exe", "javascript:alert(1)", "ms-settings:", "ftp://exemplo.com",
        "C:\\Windows\\System32\\cmd.exe", "https://banco.com@golpe.com", "https://eu:senha@exemplo.com",
        "https://golpe.com\\@banco.com", "https://banco.com\\.golpe.com", "https://exemplo%2ecom", "https://a b.com",
        "https://exemplo.com/\u202egpj", "https://exemplo.com/a\nb", "http://localhost:8000", "http://127.0.0.1",
        "http://2130706433", "http://0x7f.0x1", "http://[::1]/", "https://exemplo.com:porta", "https://",
        f"https://{'a.' * 60}com", f"https://exemplo.com/{'a' * 2000}",
    ],
)  # fmt: skip
def test_endereco_perigoso_e_recusado(ligado, windows_de_mentira, endereco):
    with confirmacao.novo_turno() as turno, pytest.raises(ValueError):
        piloto.abrir_site(endereco)
    assert turno.acoes == [] and windows_de_mentira == []


# --- Midia ---


def test_volume_tem_limite_e_o_resto_aperta_uma_vez(ligado, windows_de_mentira):
    for comando, passos in (("aumentar_volume", 500), ("diminuir_volume", -3), ("proxima", 9)):
        piloto.controlar_midia(comando, passos)
    assert windows_de_mentira == [("tecla", 0xAF, 10), ("tecla", 0xAE, 1), ("tecla", 0xB0, 1)]


def test_so_ha_teclas_de_midia(ligado, windows_de_mentira):
    assert {tecla for tecla, _, _ in piloto.COMANDOS.values()} == set(range(0xAD, 0xB4)) - {0xB2}
    with pytest.raises(ValueError, match="Comando desconhecido"):
        piloto.controlar_midia("enter")
    assert windows_de_mentira == []


def test_toda_ferramenta_tem_texto_na_tela():
    for nome in piloto.ICONES:
        assert acoes.descrever(nome, {}, {"feito": "Feito"})[0]["texto"] == "Feito"


# --- Quem pode falar com o servidor ---

AQUI = "http://localhost:8000"


def _cliente(ip="127.0.0.1", base=AQUI):
    return TestClient(main.app, base_url=base, client=(ip, 50000))


@pytest.mark.parametrize("base", [AQUI, "http://127.0.0.1:8000"])
def test_o_proprio_computador_entra(ligado, base):
    assert _cliente(base=base).get("/health", headers={"Origin": base}).status_code == 200
    assert _cliente("::1", base).get("/health").status_code == 200


def test_ipv6_do_proprio_computador_entra():
    # O TestClient nao aceita um endereco IPv6.
    cabecalhos = [(b"host", b"[::1]:8000"), (b"origin", b"http://[::1]:8000")]
    assert piloto.pedido_local({"type": "websocket", "client": ("::1", 5), "headers": cabecalhos})


@pytest.mark.parametrize("ip", ["192.168.0.20", "10.0.0.2", "8.8.8.8", "testclient", "::ffff:192.168.0.20"])
def test_outro_aparelho_nao_entra(ligado, ip):
    cliente = _cliente(ip)
    assert cliente.get("/health").status_code == 403
    assert cliente.post("/chat", json={"mensagem": "sim"}).status_code == 403


@pytest.mark.parametrize(
    "cabecalho",
    [
        {"X-Forwarded-For": "127.0.0.1"}, {"X-Forwarded-Host": "localhost"}, {"Forwarded": "for=127.0.0.1"},
        {"Via": "1.1 proxy"}, {"X-Real-IP": "127.0.0.1"}, {"CF-Connecting-IP": "8.8.8.8"},
        {"Tailscale-User-Login": "x"}, {"Host": "kora.tunel.com"}, {"Host": "localhost.golpe.com:8000"},
        {"Origin": "https://golpe.com"}, {"Origin": "null"}, {"Origin": "http://localhost:3000"},
        {"Sec-Fetch-Dest": "iframe"},
    ],
)  # fmt: skip
def test_proxy_outro_site_e_moldura_nao_entram(ligado, cabecalho):
    assert _cliente().get("/health", headers=cabecalho).status_code == 403


def test_websocket_so_da_propria_tela(ligado):
    with _cliente().websocket_connect("ws://localhost:8000/ws", headers={"Origin": AQUI}) as websocket:
        assert websocket.receive_json()["tipo"] == "ola"

    recusados = [{}, {"Origin": "https://golpe.com"}, {"Origin": "http://localhost:3000"}, {"Origin": "null"}]
    for cabecalhos in recusados:
        with pytest.raises(WebSocketDisconnect):
            with _cliente().websocket_connect("ws://localhost:8000/ws", headers=cabecalhos):
                pass
    with pytest.raises(WebSocketDisconnect):
        with _cliente("192.168.0.20").websocket_connect("ws://localhost:8000/ws", headers={"Origin": AQUI}):
            pass


def test_desligado_o_site_continua_aberto_a_todos():
    cliente = _cliente("8.8.8.8", "https://kora.exemplo.com")
    assert cliente.get("/health", headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 200
    with cliente.websocket_connect("wss://kora.exemplo.com/ws", headers={"Origin": "https://outro.com"}) as websocket:
        assert websocket.receive_json()["tipo"] == "ola"
