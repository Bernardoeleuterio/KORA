"""O aplicativo do computador (pasta aplicativo/). Nada aqui abre janela nem usa a pasta real do dono."""

import asyncio
import http.client
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

if sys.platform != "win32":
    pytest.skip("o aplicativo so existe no Windows", allow_module_level=True)

from aplicativo import iniciador, servidor, windows  # noqa: E402

SEM_CREDENCIAIS = ("GEMINI_API_KEY", "GITHUB_TOKEN", "KORA_ACCESS_TOKEN", "OPENROUTER_API_KEY", "TAVILY_API_KEY")


@pytest.fixture
def ambiente_falso(monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    for nome in SEM_CREDENCIAIS:
        monkeypatch.setenv(nome, "")
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(tmp_path / "cofre"))
    for nome in ("HISTORICO_DB_PATH", "INDICE_SEMANTICO_DB_PATH"):
        monkeypatch.setenv(nome, str(tmp_path / f"{nome}.db"))
    # Ao ligar, o servidor apaga a pasta cerebro-aberto ao lado deste arquivo: nunca a de uma KORA em uso.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "dados"))
    monkeypatch.setenv("KORA_CEREBRO_ARQUIVO", str(tmp_path / "dados/KORA/cerebro.json"))


@pytest.fixture
def kora_em_uso(monkeypatch, tmp_path):
    """Faz o papel da KORA do dono: a memoria do cerebro aberto, que o servidor de teste nao pode apagar.

    Peça antes de `ambiente_falso`.
    """
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "do-dono"))
    monkeypatch.setenv("KORA_CEREBRO_ARQUIVO", str(tmp_path / "do-dono/KORA/cerebro.json"))
    memoria = tmp_path / "do-dono/KORA/cerebro-aberto/memoria.txt"
    memoria.parent.mkdir(parents=True)
    memoria.touch()
    return memoria


def porta_qualquer() -> int:
    with socket.create_server(("127.0.0.1", 0)) as tomada:
        return tomada.getsockname()[1]


def pedir(porta: int, **cabecalhos) -> int:
    conexao = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
    try:
        conexao.request("GET", "/", headers={nome.replace("_", "-"): valor for nome, valor in cabecalhos.items()})
        return conexao.getresponse().status
    finally:
        conexao.close()


def test_porta_ocupada_passa_para_a_seguinte(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as tomada:
        ocupada = tomada.getsockname()[1]
        livre = porta_qualquer()
        monkeypatch.setattr(iniciador, "PORTAS", (ocupada, livre))
        assert iniciador.escolher_porta() == livre
        monkeypatch.setattr(iniciador, "PORTAS", (ocupada,))
        with pytest.raises(iniciador.NaoAbriu, match="ocupadas"):
            iniciador.escolher_porta()


def test_liga_a_kora_so_neste_pc_e_desliga(kora_em_uso, ambiente_falso):
    porta = porta_qualquer()
    kora = iniciador.Servidor(porta)
    try:
        kora.esperar()
        assert pedir(porta) == 200
        assert pedir(porta, Host="site-de-fora.com") == 403
        assert pedir(porta, Origin="https://site-de-fora.com") == 403
        with pytest.raises(OSError):
            socket.create_connection((socket.gethostbyname(socket.gethostname()), porta), timeout=2)
        kora.marca = "outra"
        assert not kora._respondeu()
    finally:
        kora.desligar()
    # Encerrou sozinho, a pedido: nao precisou ser derrubado.
    assert kora.processo.returncode == 0
    assert kora_em_uso.exists()


def test_servidor_para_se_o_iniciador_cair(ambiente_falso):
    porta = porta_qualquer()
    codigo = (
        "from aplicativo import iniciador; import os;"
        f"kora = iniciador.Servidor({porta}); kora.esperar(); print(kora.processo.pid, flush=True); os._exit(1)"
    )
    saida = subprocess.run([sys.executable, "-B", "-c", codigo], cwd=iniciador.RAIZ, stdout=subprocess.PIPE, timeout=120)
    assert saida.stdout.strip().isdigit()
    for _ in range(100):
        if iniciador._livre(porta):
            return
        windows._k.Sleep(100)
    pytest.fail("o servidor continuou ligado")


def test_falha_ao_ligar_nao_mostra_o_erro_bruto(monkeypatch):
    def falhar(codigo: str) -> str:
        monkeypatch.setattr(
            iniciador.subprocess, "Popen", lambda _, _original=subprocess.Popen, **k: _original([sys.executable, "-c", codigo], **k)
        )
        kora = iniciador.Servidor(porta_qualquer())
        monkeypatch.undo()
        with pytest.raises(iniciador.NaoAbriu) as erro:
            kora.esperar()
        return str(erro.value)

    assert "segredo" not in falhar("raise SystemExit('segredo-123')")
    assert "biblioteca nao_existe_1" in falhar("import nao_existe_1")


def test_websocket_de_outro_site_e_recusado():
    enviados = []

    async def app(*_):
        raise AssertionError("nao podia chegar na KORA")

    async def receber():
        return {"type": "websocket.connect"}

    async def enviar(mensagem):
        enviados.append(mensagem)

    cabecalhos = [(b"host", b"localhost:8123"), (b"origin", b"https://site-de-fora.com")]
    pedido = {"type": "websocket", "path": "/ws", "client": ("127.0.0.1", 5000), "headers": cabecalhos}
    asyncio.run(servidor.SoDaTela(app)(pedido, receber, enviar))
    assert enviados == [{"type": "websocket.close", "code": 1008}]


def test_so_o_aplicativo_poe_as_partes_dele_na_tela():
    original = (servidor.main.DIRETORIO_FRONTEND / "index.html").read_text(encoding="utf-8")
    cliente = TestClient(servidor.ComPartesDoAplicativo(servidor.main.app))
    for endereco in ("/", "/index.html"):
        pagina = cliente.get(endereco)
        # Uma pagina so pode aparecer dentro da KORA, e nenhuma outra regra muda.
        assert pagina.headers["content-security-policy"] == "frame-src http://127.0.0.1:8050"
        assert pagina.headers["cache-control"] == "no-cache"
        linhas = pagina.text.splitlines()
        a_mais = [linha for linha in linhas if "/aplicativo/" in linha]
        assert len(a_mais) == 6
        assert [linha for linha in linhas if linha not in a_mais] == original.splitlines()
    for parte in ("escritorio", "cerebro", "segundo-plano"):
        for nome, tipo in (("js", "text/javascript"), ("css", "text/css")):
            arquivo = cliente.get(f"/aplicativo/{parte}.{nome}")
            assert arquivo.status_code == 200
            assert arquivo.headers["content-type"].startswith(tipo)
    assert f'ENDERECO = "{servidor.ESCRITORIO}"' in cliente.get("/aplicativo/escritorio.js").text
    assert "content-security-policy" not in cliente.get("/js/app.js").headers
    assert cliente.get("/aplicativo/servidor.py").status_code == 404


def test_a_conversa_ao_lado_usa_as_pecas_da_tela():
    # E a mesma conversa, movida por CSS: se uma peca mudar de nome em frontend/, a coluna quebra calada.
    pagina = (servidor.main.DIRETORIO_FRONTEND / "index.html").read_text(encoding="utf-8")
    roteiro = (servidor.TELA / "escritorio.js").read_text(encoding="utf-8")
    ids = set(re.findall(r'getElementById\("([^"]+)"\)', roteiro))
    assert {"chat", "campo-mensagem", "ligacao-chamado", "orbe"} <= ids
    assert [nome for nome in ids if f'id="{nome}"' not in pagina] == []
    for classe in ("lateral", "centro", "relogio", "palco", "estado", "legenda", "painel painel-conversa", "pe", "sugestoes"):
        assert f'class="{classe}"' in pagina
    # Nenhuma mensagem do escritorio e ouvida, e nada da conversa vai para ele.
    assert "postMessage" not in roteiro
    assert '"message"' not in roteiro


def test_uma_copia_por_vez():
    nome = f"KORA-teste-{os.getpid()}"
    trava = windows.reservar(nome)
    assert trava
    assert windows.reservar(nome) is None
    windows._k.CloseHandle(trava)
    assert windows.reservar(nome)


def test_janela_com_perfil_proprio_e_sem_conta_microsoft():
    comando = iniciador.comando_da_janela(Path("msedge.exe"), 8123, Path("C:/perfil"))
    assert "--app=http://localhost:8123/" in comando
    assert f"--user-data-dir={Path('C:/perfil')}" in comando
    assert "--disable-features=msImplicitSignin,msEdgeImplicitSignin" in comando
    assert "--disable-sync" in comando


def test_atalhos_criam_e_desfazem_sem_tocar_nos_de_outros(tmp_path):
    raiz = tmp_path / "kora"
    (raiz / ".venv/Scripts").mkdir(parents=True)
    (raiz / ".venv/Scripts/pythonw.exe").touch()
    (raiz / "aplicativo").mkdir()
    roteiro = raiz / "aplicativo/atalhos.ps1"
    roteiro.write_bytes((iniciador.RAIZ / "aplicativo/atalhos.ps1").read_bytes())
    pastas = [tmp_path / "Area de Trabalho", tmp_path / "Menu Iniciar"]
    for pasta in pastas:
        pasta.mkdir()

    def rodar(extra: str = "") -> str:
        lista = ",".join(f"'{pasta}'" for pasta in pastas)
        comando = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", f"& '{roteiro}' -Pastas {lista} {extra}"]
        return subprocess.run(comando, capture_output=True, text=True, timeout=60, check=True).stdout

    rodar()
    assert all((pasta / "KORA.lnk").is_file() for pasta in pastas)
    rodar("-Desfazer")
    assert not any((pasta / "KORA.lnk").exists() for pasta in pastas)

    alheio = pastas[0] / "KORA.lnk"
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"$a = (New-Object -ComObject WScript.Shell).CreateShortcut('{alheio}'); $a.TargetPath = 'notepad.exe'; $a.Save()"],
        check=True, timeout=60,
    )  # fmt: skip
    antes = alheio.read_bytes()
    assert "Ja existe outro" in rodar()
    rodar("-Desfazer")
    assert alheio.read_bytes() == antes


def test_identidade_da_janela_na_barra_de_tarefas():
    criar = windows._u.CreateWindowExW
    criar.restype = windows.wintypes.HWND
    janela = criar(0, "STATIC", "teste", 0, 0, 0, 10, 10, None, None, None, None)
    assert janela
    try:
        assert windows.identificar(janela, '"pythonw.exe" "iniciador.py"', f"{iniciador.ICONE},0")
    finally:
        windows._u.DestroyWindow(windows.wintypes.HWND(janela))
