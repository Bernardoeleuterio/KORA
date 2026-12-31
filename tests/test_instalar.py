"""O instalador (aplicativo/instalar.py), sempre em pastas temporarias: nada e criado no computador do dono."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("o aplicativo so existe no Windows", allow_module_level=True)

from aplicativo import escolhas, instalar, iniciador, windows  # noqa: E402


@pytest.fixture
def lugar(tmp_path, monkeypatch):
    """Uma KORA de mentira em pastas com acento, espaco e aspas, com um .env que ninguem pode tocar."""
    raiz = tmp_path / "Programas d'aqui" / "kora"
    (raiz / "aplicativo").mkdir(parents=True)
    for nome in ("atalhos.ps1", "iniciador.py", "kora.ico"):
        shutil.copy(instalar.RAIZ / "aplicativo" / nome, raiz / "aplicativo")
    (raiz / "requirements.txt").write_text("# nenhuma, para nao baixar nada\n", encoding="utf-8")
    (raiz / ".env").write_text("SEGREDO=1", encoding="utf-8")
    pastas = {"Área de Trabalho": tmp_path / "Área de Trabalho", "Menu Iniciar": tmp_path / "Menu Iniciar"}
    for pasta in (*pastas.values(), tmp_path / "Inicializar"):
        pasta.mkdir()
    monkeypatch.setattr(instalar, "_pasta_do_windows", lambda numero: pytest.fail("usou uma pasta real do Windows"))
    return instalar.Instalador(raiz, pastas, tmp_path / "Inicializar")


@pytest.fixture
def ambiente_de_mentira(monkeypatch):
    """Cria um .venv vazio em vez do verdadeiro, que demora; os atalhos sao de verdade."""
    original, comandos = instalar._rodar, []

    def rodar(comando, o_que):
        comandos.append([str(parte) for parte in comando])
        if "venv" in comando:
            pasta = Path(comando[-1])
            (pasta / "Scripts").mkdir(parents=True)
            (pasta / "Scripts/pythonw.exe").touch()
            (pasta / "pyvenv.cfg").touch()
        elif "pip" not in comando:
            original(comando, o_que)

    monkeypatch.setattr(instalar, "_rodar", rodar)
    return comandos


def tudo(pasta: Path) -> dict:
    return {str(p.relative_to(pasta)): p.read_bytes() if p.is_file() else None for p in pasta.rglob("*")}


def atalho(caminho: Path) -> str:
    comando = f"$a = (New-Object -ComObject WScript.Shell).CreateShortcut('{str(caminho).replace(chr(39), chr(39) * 2)}'); $a.Arguments"
    return subprocess.run(["powershell", "-NoProfile", "-Command", comando], capture_output=True, text=True, timeout=60).stdout.strip()


def nunca(_):
    raise AssertionError("nao era para perguntar")


def test_simular_conta_tudo_e_nao_muda_nada(lugar, tmp_path, ambiente_de_mentira, capsys):
    antes = tudo(tmp_path)
    assert instalar.executar(lugar, "instalar", True, False, nunca) == 0
    dito = capsys.readouterr().out
    assert str(lugar.ambiente) in dito
    assert "pypi.org" in dito
    assert dito.count("KORA.lnk") == 2
    assert "Ligar com o Windows: continua como está" in dito
    assert tudo(tmp_path) == antes
    assert ambiente_de_mentira == []


@pytest.mark.parametrize("resposta", ["", "não", "s", "talvez"])
def test_sem_um_sim_inteiro_nada_acontece(lugar, tmp_path, ambiente_de_mentira, resposta):
    antes = tudo(tmp_path)
    assert instalar.executar(lugar, "instalar", False, False, lambda _: resposta) == 0
    assert tudo(tmp_path) == antes


def test_instala_e_desinstala_sem_deixar_nem_levar_nada(lugar, tmp_path, ambiente_de_mentira, capsys):
    antes = tudo(tmp_path)
    assert instalar.executar(lugar, "instalar", False, False, lambda _: "Sim") == 0
    assert all((pasta / "KORA.lnk").is_file() for pasta in lugar.pastas.values())
    assert not (lugar.inicializar / "KORA.lnk").exists()
    # De novo: nao repete nem anota em dobro.
    assert instalar.executar(lugar, "instalar", False, True, nunca) == 0
    assert len(lugar.criado["atalhos"]) == 2

    assert instalar.executar(lugar, "desinstalar", False, True, nunca) == 0
    depois = tudo(tmp_path)
    # Sobra so o arquivo de anotacoes, vazio.
    assert {nome: v for nome, v in depois.items() if not nome.startswith("aplicativo")} == antes
    assert escolhas.ler_json(instalar.ANOTACOES) == {}
    capsys.readouterr()
    instalar.executar(lugar, "desinstalar", True, False, nunca)
    assert "Nada a fazer" in capsys.readouterr().out


def test_desinstalar_deixa_o_que_ja_existia(lugar, ambiente_de_mentira):
    (lugar.ambiente / "Scripts").mkdir(parents=True)
    (lugar.ambiente / "Scripts/pythonw.exe").touch()
    dele = lugar.pastas["Área de Trabalho"] / "KORA.lnk"
    dele.write_bytes(b"atalho dele")
    instalar.executar(lugar, "instalar", False, True, nunca)
    assert not any("pip" in comando or "venv" in comando for comando in ambiente_de_mentira)
    assert (lugar.pastas["Menu Iniciar"] / "KORA.lnk").is_file()
    instalar.executar(lugar, "desinstalar", False, True, nunca)
    assert not (lugar.pastas["Menu Iniciar"] / "KORA.lnk").exists()
    assert dele.read_bytes() == b"atalho dele"
    assert (lugar.ambiente / "Scripts/pythonw.exe").is_file()


def test_ligar_com_o_windows_e_uma_escolha_separada(lugar, ambiente_de_mentira, capsys):
    assert instalar.executar(lugar, "ligar-com-windows", False, True, nunca) == 1
    instalar.executar(lugar, "instalar", False, True, nunca)
    assert instalar.executar(lugar, "ligar-com-windows", False, True, nunca) == 0
    novo = lugar.inicializar / "KORA.lnk"
    assert atalho(novo).endswith(f'iniciador.py" {iniciador.SEM_JANELA}')
    assert not atalho(lugar.pastas["Menu Iniciar"] / "KORA.lnk").endswith(iniciador.SEM_JANELA)
    assert instalar.executar(lugar, "nao-ligar-com-windows", False, True, nunca) == 0
    assert not novo.exists()
    assert (lugar.pastas["Menu Iniciar"] / "KORA.lnk").is_file()
    # Desinstalar tambem leva este atalho, se ele existir.
    instalar.executar(lugar, "ligar-com-windows", False, True, nunca)
    instalar.executar(lugar, "desinstalar", False, True, nunca)
    assert not novo.exists()


def test_aspas_curvas_no_caminho_nao_quebram_o_atalho(lugar, tmp_path):
    """O PowerShell trata as aspas curvas como a reta: sem cuidado, o resto do caminho viraria comando."""
    pasta = tmp_path / "Joana D’Arc; ni invadiu ‘a‚b"
    pasta.mkdir()
    raiz = tmp_path / "KORA d’água"
    shutil.copytree(lugar.raiz, raiz)
    (raiz / ".venv/Scripts").mkdir(parents=True)
    (raiz / ".venv/Scripts/pythonw.exe").touch()
    outro = instalar.Instalador(raiz, {"Área de Trabalho": pasta}, tmp_path / "Inicializar")
    assert instalar.executar(outro, "instalar", False, True, nunca) == 0
    assert (pasta / "KORA.lnk").is_file()
    assert instalar.executar(outro, "desinstalar", False, True, nunca) == 0
    assert list(pasta.iterdir()) == []


def test_falha_no_meio_fica_anotada_e_da_para_desfazer(lugar, ambiente_de_mentira, monkeypatch, capsys):
    de_mentira = instalar._rodar

    def falhar(comando, o_que):
        if "pip" in comando:
            raise instalar.NaoDeu("sem internet")
        de_mentira(comando, o_que)

    monkeypatch.setattr(instalar, "_rodar", falhar)
    assert instalar.executar(lugar, "instalar", False, True, nunca) == 1
    assert "sem internet" in capsys.readouterr().out
    assert lugar.criado["ambiente"]
    assert instalar.executar(lugar, "desinstalar", False, True, nunca) == 0
    assert not lugar.ambiente.exists()


def test_nao_apaga_uma_pasta_que_nao_e_mais_o_ambiente(lugar, tmp_path, ambiente_de_mentira, capsys):
    instalar.executar(lugar, "instalar", False, True, nunca)
    shutil.rmtree(lugar.ambiente)
    documentos = tmp_path / "Documentos"
    documentos.mkdir()
    (documentos / "pyvenv.cfg").touch()
    (documentos / "Scripts").mkdir()
    (documentos / "Scripts/pythonw.exe").touch()
    # Uma juncao no lugar do ambiente levaria a apagar outra pasta.
    subprocess.run(["cmd", "/c", "mklink", "/J", str(lugar.ambiente), str(documentos)], check=True, capture_output=True)
    assert instalar.executar(lugar, "ligar-com-windows", False, True, nunca) == 0
    capsys.readouterr()
    # So o ambiente fica: os atalhos saem, inclusive o de ligar com o Windows.
    assert instalar.executar(lugar, "desinstalar", False, True, nunca) == 0
    assert "virou um desvio" in capsys.readouterr().out
    assert not any((pasta / "KORA.lnk").exists() for pasta in (*lugar.pastas.values(), lugar.inicializar))
    assert lugar.ambiente.is_junction()
    assert (documentos / "pyvenv.cfg").is_file()
    assert (documentos / "Scripts/pythonw.exe").is_file()
    ambiente_de_mentira.clear()
    assert instalar.executar(lugar, "instalar", False, True, nunca) == 0
    assert not any("venv" in comando or "pip" in comando for comando in ambiente_de_mentira)
    lugar.ambiente.rmdir()


def test_nao_apaga_nem_muda_o_ambiente_que_o_dono_refez(lugar, ambiente_de_mentira, capsys):
    instalar.executar(lugar, "instalar", False, True, nunca)
    # Ele apagou o do instalador e fez outro, a mao, no mesmo lugar.
    shutil.rmtree(lugar.ambiente)
    (lugar.ambiente / "Scripts").mkdir(parents=True)
    for nome in ("pyvenv.cfg", "Scripts/pythonw.exe", "Scripts/ferramenta_dele.exe"):
        (lugar.ambiente / nome).touch()
    ambiente_de_mentira.clear()
    assert instalar.executar(lugar, "instalar", False, True, nunca) == 0
    assert ambiente_de_mentira == []
    capsys.readouterr()
    assert instalar.executar(lugar, "desinstalar", False, True, nunca) == 0
    assert "não é mais o que eu criei" in capsys.readouterr().out
    assert (lugar.ambiente / "Scripts/ferramenta_dele.exe").is_file()
    assert not any((pasta / "KORA.lnk").exists() for pasta in lugar.pastas.values())


def test_apagar_o_ambiente_nao_entra_nas_juncoes_de_dentro(lugar, tmp_path, ambiente_de_mentira):
    instalar.executar(lugar, "instalar", False, True, nunca)
    documentos = tmp_path / "Documentos"
    documentos.mkdir()
    (documentos / "nota.txt").write_text("dele", encoding="utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(lugar.ambiente / "desvio"), str(documentos)], check=True, capture_output=True)
    assert instalar.executar(lugar, "desinstalar", False, True, nunca) == 0
    assert not lugar.ambiente.exists()
    assert (documentos / "nota.txt").read_text(encoding="utf-8") == "dele"


def test_com_a_kora_aberta_nao_desinstala(lugar, ambiente_de_mentira, capsys):
    instalar.executar(lugar, "instalar", False, True, nunca)
    trava = windows.reservar(iniciador.nome_da_trava(escolhas.pasta() / "janela"))
    try:
        assert instalar.executar(lugar, "desinstalar", False, True, nunca) == 1
        assert "está aberta" in capsys.readouterr().out
        assert lugar.ambiente.exists()
    finally:
        windows.soltar(trava)
    assert not instalar.kora_aberta()


def test_cria_um_ambiente_python_de_verdade(lugar):
    """Sem bibliotecas na lista, o pip nao baixa nada."""
    lugar._criar_ambiente()
    lugar._instalar_bibliotecas()
    feito = subprocess.run([lugar.ambiente / "Scripts/python.exe", "-c", "import sys; print(sys.prefix)"], capture_output=True, text=True)
    assert Path(feito.stdout.strip()) == lugar.ambiente
    lugar._apagar_ambiente()
    assert not lugar.ambiente.exists()
    assert (lugar.raiz / ".env").read_text(encoding="utf-8") == "SEGREDO=1"


@pytest.mark.parametrize("acao", ["instalar", "ligar-com-windows"])
def test_porcentagem_no_caminho_e_recusada_antes_de_criar_qualquer_coisa(lugar, tmp_path, ambiente_de_mentira, capsys, acao):
    raiz = tmp_path / "100%TEMP% kora"
    shutil.copytree(lugar.raiz, raiz)
    (raiz / ".venv/Scripts").mkdir(parents=True)
    (raiz / ".venv/Scripts/pythonw.exe").touch()
    outro = instalar.Instalador(raiz, lugar.pastas, lugar.inicializar)
    antes = tudo(tmp_path)
    assert instalar.executar(outro, acao, False, True, nunca) == 1
    assert "sinal %" in capsys.readouterr().out
    assert tudo(tmp_path) == antes
    assert ambiente_de_mentira == []
    # O roteiro dos atalhos, chamado a mao, tambem recusa.
    with pytest.raises(instalar.NaoDeu):
        outro._atalhos(lugar.inicializar)
    assert tudo(tmp_path) == antes


def test_o_powershell_e_chamado_pelo_caminho_completo(lugar, ambiente_de_mentira):
    instalar.executar(lugar, "instalar", False, True, nunca)
    chamados = [Path(comando[0]) for comando in ambiente_de_mentira if "-Command" in comando]
    assert chamados
    for programa in chamados:
        assert programa.is_absolute() and programa.is_file()
        assert str(programa).lower().endswith(r"\system32\windowspowershell\v1.0\powershell.exe")


def test_menu(capsys):
    assert instalar._escolher(lambda _: "") is None
    assert instalar._escolher(lambda _: "9") is None
    assert instalar._escolher(lambda _: "2") == ("desinstalar", False)
    assert instalar._escolher(lambda _: "5") == ("instalar", True)
