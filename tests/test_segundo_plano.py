"""A KORA ligada com a janela fechada (pasta aplicativo/). Nenhum teste mostra aviso, icone ou janela na tela do dono."""

import ctypes
import json
import queue
import re
import sys
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

if sys.platform != "win32":
    pytest.skip("o aplicativo so existe no Windows", allow_module_level=True)

from aplicativo import avisos, bandeja, escolhas, iniciador, ouvido, segundo_plano, servidor, windows  # noqa: E402
from backend import config  # noqa: E402
from backend.brain import agentes, cerebro_claude, confirmacao, resumo_do_dia, silencio  # noqa: E402
from test_aplicativo import ambiente_falso, porta_qualquer  # noqa: E402, F401

SEGREDO = "x" * 32
DIA = "2030-03-05"


def as_(hora: str) -> datetime:
    return datetime.fromisoformat(f"{DIA}T{hora}:00-03:00")


def compromisso(titulo: str, inicio: str, fim: str = "23:00") -> dict:
    return {"titulo": titulo, "inicio": as_(inicio).isoformat(), "fim": as_(fim).isoformat(), "ocupa": True}


@pytest.fixture(autouse=True)
def nada_na_tela(monkeypatch):
    """O Windows de mentira: guarda o que iria para perto do relogio e os quadros que apareceriam."""
    feito = SimpleNamespace(icones=[], quadros=[], resposta=True)

    def icone(acao, ponteiro):
        dados = ctypes.cast(ponteiro, ctypes.POINTER(bandeja.Dados)).contents
        feito.icones.append((acao, dados.partes, dados.dica, dados.titulo, dados.texto, dados.tipo))
        return True

    def quadro(texto, pergunta=False):
        feito.quadros.append(texto)
        return feito.resposta

    monkeypatch.setattr(bandeja, "_s", SimpleNamespace(Shell_NotifyIconW=icone))
    monkeypatch.setattr(windows, "avisar", quadro)
    monkeypatch.setattr(windows, "trazer", lambda janela: None)
    monkeypatch.setattr(iniciador, "abrir_janela", lambda *_: pytest.fail("abriu uma janela de verdade"))
    feito.avisos = lambda: [(i[3], i[4]) for i in feito.icones if i[1] & bandeja.COM_AVISO]
    return feito


@pytest.fixture(autouse=True)
def do_zero(monkeypatch):
    monkeypatch.setattr(avisos, "_feitos", None)
    monkeypatch.setattr(avisos, "_ultima_agenda", (None, []))
    monkeypatch.setattr(avisos, "_sem_agenda_ate", 0.0)
    monkeypatch.setattr(avisos, "_resumo_depois_de", 0.0)
    monkeypatch.setattr(avisos, "_tentativas_do_resumo", 0)
    monkeypatch.setattr(silencio, "ativo_ate", lambda: None)


@pytest.fixture
def ligado():
    escolhas.guardar(escolhas.Escolhas(ligado=True))


@pytest.fixture
def agenda(monkeypatch):
    """A agenda do dia; None e "nao respondeu"."""
    guardada = SimpleNamespace(eventos=[], leituras=0)

    def ler(dia):
        guardada.leituras += 1
        return guardada.eventos

    monkeypatch.setattr(resumo_do_dia, "compromissos_de", ler)
    return guardada


@pytest.fixture
def resumo(monkeypatch):
    pronto = {"compromissos": [], "pendencias": {"itens": [], "total": 0}, "clima": None, "faltou": []}
    monkeypatch.setattr(resumo_do_dia, "montar", lambda agora: pronto)
    return pronto


def tarefa(monkeypatch, estado: str, id_: str = "abc") -> None:
    monkeypatch.setattr(agentes, "ligado", lambda: True)
    falsa = SimpleNamespace(id=id_, estado=estado, andando=estado in (agentes.PREPARANDO, agentes.RODANDO))
    monkeypatch.setattr(agentes, "_ultima", falsa)


# --- A escolha ---


def test_nasce_desligado_e_so_um_sim_exato_liga():
    assert escolhas.ler() == escolhas.Escolhas(ligado=False, ouvir=False)
    arquivo = escolhas.pasta() / escolhas.ARQUIVO
    arquivo.parent.mkdir(parents=True)
    for estranho in ("", "[]", "{", '{"ligado": "sim"}', '{"ligado": 1}', '{"outra": true}'):
        arquivo.write_text(estranho, encoding="utf-8")
        assert not escolhas.ler().ligado
    escolhas.guardar(escolhas.Escolhas(ligado=True))
    assert escolhas.ler().ligado
    assert [parte.name for parte in arquivo.parent.iterdir()] == [escolhas.ARQUIVO]


def test_ler_enquanto_o_outro_processo_grava_nunca_parece_desligado(ligado):
    parar = threading.Event()

    def gravar():
        while not parar.is_set():
            escolhas.guardar(escolhas.Escolhas(ligado=True))

    outra = threading.Thread(target=gravar)
    outra.start()
    try:
        assert all(escolhas.ler().ligado for _ in range(300))
    finally:
        parar.set()
        outra.join()


def test_o_silencio_da_noite_e_o_mesmo_da_tela():
    roteiro = (servidor.main.DIRETORIO_FRONTEND / "js/avisos.js").read_text(encoding="utf-8")
    assert re.search(r"static COMECO = (\d+);", roteiro)[1] == str(escolhas.FIM_DO_SILENCIO)
    assert re.search(r"static FIM = (\d+);", roteiro)[1] == str(escolhas.COMECO_DO_SILENCIO)
    assert [escolhas.em_silencio(as_(hora)) for hora in ("06:59", "07:00", "21:59", "22:00")] == [True, False, False, True]


# --- O que avisar ---


def test_desligado_nao_avisa_nem_le_a_agenda(agenda):
    agenda.eventos = [compromisso("Aula", "14:05")]
    assert avisos.novos("fechada", as_("14:00")) == []
    assert agenda.leituras == 0


def test_compromisso_avisa_uma_vez_sem_dizer_o_assunto(ligado, agenda, monkeypatch):
    agenda.eventos = [compromisso("Consulta secreta", "14:00"), {"titulo": "Feriado", "inicio": DIA, "fim": "2030-03-06"}]
    assert avisos.novos("fechada", as_("13:49")) == []
    assert avisos.novos("fechada", as_("13:50")) == [
        {"titulo": "Compromisso às 14:00", "texto": "Abra a KORA para ver qual é."}
    ]
    assert avisos.novos("fechada", as_("13:51")) == []
    # A KORA reiniciou: o que ja foi dito esta no disco, sem o titulo.
    monkeypatch.setattr(avisos, "_feitos", None)
    assert avisos.novos("fechada", as_("13:52")) == []
    guardado = (escolhas.pasta() / avisos.ARQUIVO).read_text(encoding="utf-8")
    assert len(json.loads(guardado)) == 1
    assert "secreta" not in guardado
    # Mudou de hora: e outro aviso.
    agenda.eventos = [compromisso("Consulta secreta", "14:30")]
    assert avisos.novos("fechada", as_("14:21"))[0]["titulo"] == "Compromisso às 14:30"


def test_dois_compromissos_juntos_viram_um_aviso(ligado, agenda):
    agenda.eventos = [compromisso("Um", "14:00"), compromisso("Dois", "14:05")]
    assert avisos.novos("fechada", as_("13:56")) == [
        {"titulo": "2 compromissos chegando", "texto": "Às 14:00 e às 14:05. Abra a KORA para ver quais são."}
    ]


def test_agenda_fora_do_ar_usa_a_ultima_e_descansa(ligado, agenda):
    agenda.eventos = [compromisso("Aula", "14:00")]
    avisos.novos("fechada", as_("13:40"))
    agenda.eventos = None
    assert len(avisos.novos("fechada", as_("13:55"))) == 1
    avisos.novos("fechada", as_("13:56"))
    assert agenda.leituras == 2


def test_de_noite_nada_e_o_que_acabou_espera_ate_as_sete(ligado, agenda, resumo, monkeypatch):
    agenda.eventos = [compromisso("Noite", "22:05"), compromisso("Cedo", "07:05")]
    tarefa(monkeypatch, agentes.TERMINOU)
    assert avisos.novos("fechada", as_("22:01")) == []
    assert avisos.novos("fechada", as_("06:59")) == []
    assert agenda.leituras == 0
    titulos = [aviso["titulo"] for aviso in avisos.novos("fechada", as_("07:00"))]
    assert titulos == ["Compromisso às 07:05", "O agente terminou", "Bom dia"]
    assert avisos.novos("fechada", as_("07:01")) == []


def test_agente_avisa_uma_vez_e_so_quando_ele_nao_esta_vendo(ligado, agenda, monkeypatch):
    tarefa(monkeypatch, agentes.RODANDO)
    assert avisos.novos("aberta", as_("15:00")) == []
    tarefa(monkeypatch, agentes.TERMINOU)
    assert [aviso["titulo"] for aviso in avisos.novos("aberta", as_("15:01"))] == ["O agente terminou"]
    assert avisos.novos("fechada", as_("15:02")) == []
    tarefa(monkeypatch, agentes.FALHOU, "outra")
    assert "problema" in avisos.novos("fechada", as_("15:03"))[0]["titulo"]
    for vista in ("vista", "cancelada"):
        tarefa(monkeypatch, agentes.CANCELADA if vista == "cancelada" else agentes.TERMINOU, vista)
        assert avisos.novos("na-frente" if vista == "vista" else "fechada", as_("15:04")) == []
        assert avisos.novos("fechada", as_("15:05")) == []


def test_resumo_da_manha_uma_vez_e_so_com_a_janela_fechada(ligado, agenda, resumo, monkeypatch):
    assert [aviso["titulo"] for aviso in avisos.novos("fechada", as_("08:00"))] == ["Bom dia"]
    monkeypatch.setattr(avisos, "_feitos", None)
    assert avisos.novos("fechada", as_("09:00")) == []


def test_com_a_janela_aberta_de_manha_o_cartao_ja_basta(ligado, agenda, resumo):
    assert avisos.novos("aberta", as_("08:00")) == []
    assert avisos.novos("fechada", as_("08:10")) == []


def test_depois_da_manha_nao_ha_resumo(ligado, agenda, resumo):
    assert avisos.novos("fechada", as_("12:00")) == []


def test_resumo_incompleto_tenta_de_novo_antes_de_avisar(ligado, agenda, resumo, monkeypatch):
    resumo["faltou"] = ["o clima"]
    for hora in ("07:00", "07:06"):
        assert avisos.novos("fechada", as_(hora)) == []
        assert avisos.novos("fechada", as_(hora)) == []
        monkeypatch.setattr(avisos, "_resumo_depois_de", 0.0)
    assert len(avisos.novos("fechada", as_("07:12"))) == 1


def test_sem_nada_para_mostrar_o_resumo_nao_diz_que_esta_pronto(ligado, agenda, resumo, monkeypatch):
    resumo.update(compromissos=None, pendencias=None, faltou=["a agenda", "as pendências"])
    for _ in range(5):
        monkeypatch.setattr(avisos, "_resumo_depois_de", 0.0)
        assert avisos.novos("fechada", as_("08:00")) == []


def test_silencio_pedido_segura_tudo_menos_compromisso(ligado, agenda, resumo, monkeypatch):
    monkeypatch.setattr(silencio, "ativo_ate", lambda: as_("09:00"))
    agenda.eventos = [compromisso("Aula", "08:05")]
    tarefa(monkeypatch, agentes.TERMINOU)
    assert [aviso["titulo"] for aviso in avisos.novos("fechada", as_("08:00"))] == ["Compromisso às 08:05"]
    monkeypatch.setattr(silencio, "ativo_ate", lambda: None)
    assert [aviso["titulo"] for aviso in avisos.novos("fechada", as_("09:01"))] == ["O agente terminou", "Bom dia"]


def test_nada_responde_sim_no_lugar_do_dono(ligado, agenda, resumo, monkeypatch):
    feitos = []

    @confirmacao.exige_confirmacao(lambda **_: {"resumo": "apagar", "titulo": "Apagar", "detalhes": []})
    def apagar():
        feitos.append(1)

    with confirmacao.novo_turno(True) as turno:
        apagar()
    pedido = confirmacao.concluir_turno(turno)
    antes = dict(confirmacao._pedidos)
    agenda.eventos = [compromisso("sim", "08:05"), compromisso("pode apagar", "08:06")]
    tarefa(monkeypatch, agentes.TERMINOU)
    assert len(avisos.novos("fechada", as_("08:00"))) == 3
    assert pedido and confirmacao._pedidos == antes
    assert feitos == []


# --- As rotas ---


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "senha-de-teste")
    monkeypatch.setattr(segundo_plano, "_segredo", SEGREDO)
    app = servidor.SoDaTela(servidor.ComPartesDoAplicativo(servidor.main.app))
    return TestClient(app, base_url="http://localhost:8123", client=("127.0.0.1", 5000))


SENHA = {"Authorization": "Bearer senha-de-teste"}


def test_a_tela_liga_e_desliga_com_a_senha(cliente):
    assert cliente.get(segundo_plano.ROTA).status_code == 401
    assert cliente.post(segundo_plano.ROTA, json={"ligado": True}).status_code == 401
    assert not escolhas.ler().ligado
    assert cliente.get(segundo_plano.ROTA, headers=SENHA).json()["ligado"] is False
    assert cliente.post(segundo_plano.ROTA, json={"ligado": "sim"}, headers=SENHA).status_code == 422
    assert cliente.post(segundo_plano.ROTA, json={"ligado": True}, headers=SENHA).json()["ligado"] is True
    assert escolhas.ler().ligado
    de_fora = {**SENHA, "Origin": "https://site-de-fora.com"}
    assert cliente.post(segundo_plano.ROTA, json={"ligado": False}, headers=de_fora).status_code == 403
    cliente.post(segundo_plano.ROTA, json={"ligado": False}, headers=SENHA)
    assert not escolhas.ler().ligado


def test_so_o_iniciador_pega_os_avisos(cliente, ligado, agenda, monkeypatch):
    situacao = {"janela": "fechada"}
    for cabecalhos in ({}, SENHA, {"X-KORA-Segredo": "outro"}):
        assert cliente.post(segundo_plano.ROTA_DOS_AVISOS, json=situacao, headers=cabecalhos).status_code == 403
    certo = {"X-KORA-Segredo": SEGREDO}
    assert cliente.post(segundo_plano.ROTA_DOS_AVISOS, json={"janela": "outra"}, headers=certo).status_code == 422
    assert cliente.post(segundo_plano.ROTA_DOS_AVISOS, json=situacao, headers=certo).json() == {"avisos": []}
    monkeypatch.setattr(segundo_plano, "_segredo", "")
    assert cliente.post(segundo_plano.ROTA_DOS_AVISOS, json=situacao, headers={"X-KORA-Segredo": ""}).status_code == 403


def test_o_site_nao_tem_o_segundo_plano():
    site = TestClient(servidor.main.app)
    for rota in (segundo_plano.ROTA, segundo_plano.ROTA_DOS_AVISOS):
        assert site.get(rota).status_code == 404
        assert site.post(rota, json={}).status_code in (404, 405)


# --- O icone perto do relogio ---


def receber(icone: bandeja.Bandeja, mensagem: int, l: int = 0) -> None:
    """Como o Windows entrega: pela janela escondida."""
    bandeja._u.SendMessageW(ctypes.wintypes.HWND(icone.janela), mensagem, 0, l)


def test_icone_aparece_avisa_abre_e_some(nada_na_tela, monkeypatch):
    feito = []
    itens = [("Abrir", lambda: feito.append("abrir")), None, ("Fechar", lambda: feito.append("fechar"))]
    icone = bandeja.Bandeja(iniciador.ICONE, "KORA ligada", lambda: feito.append("clique"), itens)
    try:
        assert icone.icone
        assert not windows._u.IsWindowVisible(icone.janela)
        assert nada_na_tela.icones[0][0] == bandeja.POR
        assert nada_na_tela.icones[0][2] == "KORA ligada"
        icone.avisar("T" * 100, "x" * 400)
        acao, partes, _, titulo, texto, tipo = nada_na_tela.icones[-1]
        assert (acao, partes, len(titulo), len(texto)) == (bandeja.MUDAR, bandeja.COM_AVISO, 63, 255)
        assert tipo & bandeja.RESPEITAR_SILENCIO
        receber(icone, bandeja.DO_ICONE, bandeja.CLIQUE)
        receber(icone, bandeja.DO_ICONE, bandeja.CLIQUE_NO_AVISO)
        assert feito == ["clique", "clique"]

        textos = []
        falso = SimpleNamespace(
            **{nome: getattr(bandeja._u, nome) for nome in ("CreatePopupMenu", "GetCursorPos", "DestroyMenu", "DefWindowProcW")},
            AppendMenuW=lambda menu, tipo, numero, texto: textos.append(texto),
            SetForegroundWindow=lambda janela: None,
            TrackPopupMenu=lambda *_: 3,
        )
        with monkeypatch.context() as troca:
            troca.setattr(bandeja, "_u", falso)
            icone._menu()
        assert textos == ["Abrir", None, "Fechar"]
        assert feito[-1] == "fechar"

        # O Explorer reiniciou: o icone volta sozinho.
        receber(icone, icone.barra_voltou)
        assert nada_na_tela.icones[-1][0] == bandeja.POR
    finally:
        icone.fechar()
    assert nada_na_tela.icones[-1][0] == bandeja.TIRAR
    # Da para por de novo depois de tirar.
    bandeja.Bandeja(iniciador.ICONE, "de novo", lambda: None, []).fechar()


def test_icone_recusado_pelo_windows_e_posto_de_novo_e_nenhum_aviso_se_perde(kora, ligado, nada_na_tela, monkeypatch):
    """Acontece ao ligar com o Windows: a barra ainda nao responde, e a KORA ficaria ligada sem sinal nenhum."""
    responde = []
    original = bandeja._s.Shell_NotifyIconW
    monkeypatch.setattr(bandeja, "_s", SimpleNamespace(Shell_NotifyIconW=lambda *a: bool(responde) and original(*a)))
    kora.avisos.put({"titulo": "Um", "texto": "t"})
    assert kora.a_cada_segundo()
    assert nada_na_tela.icones == []
    responde.append(1)
    assert kora.a_cada_segundo()
    assert nada_na_tela.icones[0][:3] == (bandeja.POR, bandeja.COM_MENSAGEM | bandeja.COM_ICONE | bandeja.COM_DICA, iniciador.LIGADA)
    assert nada_na_tela.avisos() == [("Um", "t")]
    # Posto uma vez so.
    kora.a_cada_segundo()
    assert [i[0] for i in nada_na_tela.icones].count(bandeja.POR) == 1


# --- O iniciador, com janela e servidor de mentira ---


class ServidorFalso:
    porta = 1

    def __init__(self, porta=1):
        self.ligado = True
        self.novos = []

    def vivo(self):
        return self.ligado

    def esperar(self): ...

    def desligar(self):
        self.ligado = False

    def avisos(self, janela):
        novos, self.novos = self.novos, []
        return novos


@pytest.fixture
def kora(monkeypatch, tmp_path):
    abertas = set()
    monkeypatch.setattr(windows, "aberta", lambda janela: janela in abertas)
    monkeypatch.setattr(windows, "na_frente", lambda janela: False)
    monkeypatch.setattr(windows, "fechar", abertas.discard)
    monkeypatch.setattr(escolhas, "em_silencio", lambda: False)
    monkeypatch.setattr(iniciador, "Servidor", ServidorFalso)

    def abrir(porta, perfil, chamada=False):
        assert not app.ouvido.ligado, "a janela abriu com o microfone da escuta ainda ligado"
        app.chamadas.append(chamada)
        abertas.add(len(abertas) + 100)
        return max(abertas)

    monkeypatch.setattr(iniciador, "abrir_janela", abrir)
    app = iniciador.Aplicativo(f"KORA-teste-{tmp_path.name}", tmp_path)
    app.servidor = ServidorFalso()
    app.abertas = abertas
    app.chamadas = []
    app._mostrar_janela()
    yield app
    app.ouvido.desligar()
    if app.bandeja:
        app.bandeja.fechar()
    windows.soltar(app.chamado)


def test_desligado_fechar_a_janela_encerra_como_sempre(kora, nada_na_tela):
    assert kora.a_cada_segundo()
    kora.abertas.clear()
    assert not kora.a_cada_segundo()
    assert nada_na_tela.icones == []


def test_ligado_continua_sem_janela_e_mostra_que_esta_ligado(kora, ligado, nada_na_tela):
    assert kora.a_cada_segundo()
    assert nada_na_tela.icones[0][2] == iniciador.LIGADA
    kora.abertas.clear()
    assert kora.a_cada_segundo()
    assert kora.a_cada_segundo()
    assert nada_na_tela.avisos() == [
        ("Continuo ligada", "Estou no ícone perto do relógio. Por ele você me abre ou desliga.")
    ]
    assert kora.situacao == "fechada"
    # Abrir de novo pelo atalho chega por aqui, e abre uma janela nova.
    windows.chamar(f"KORA-teste-{kora.perfil.name}")
    assert kora.a_cada_segundo()
    assert len(kora.abertas) == 1


def test_desligar_pelo_icone(kora, ligado, nada_na_tela):
    kora.a_cada_segundo()
    kora.desligar_segundo_plano()
    assert not escolhas.ler().ligado
    # Com a janela aberta, so o icone some.
    assert kora.a_cada_segundo()
    assert nada_na_tela.icones[-1][0] == bandeja.TIRAR
    kora.abertas.clear()
    assert not kora.a_cada_segundo()


def test_fechar_pelo_icone_encerra_e_guarda_a_escolha(kora, ligado):
    kora.a_cada_segundo()
    kora.fechar()
    assert not kora.abertas
    assert not kora.a_cada_segundo()
    assert escolhas.ler().ligado


def test_os_avisos_saem_um_de_cada_vez(kora, ligado, nada_na_tela):
    for numero in "12":
        kora.avisos.put({"titulo": numero, "texto": "t"})
    kora.a_cada_segundo()
    kora.a_cada_segundo()
    assert nada_na_tela.avisos() == [("1", "t")]
    kora.proximo_aviso = 0
    kora.a_cada_segundo()
    assert nada_na_tela.avisos() == [("1", "t"), ("2", "t")]


def test_sem_janela_religa_sozinha_uma_vez_e_depois_pergunta(kora, ligado, nada_na_tela):
    kora.abertas.clear()
    kora.servidor.ligado = False
    assert kora.a_cada_segundo()
    assert kora.servidor.ligado
    assert nada_na_tela.quadros == []
    kora.servidor.ligado = False
    nada_na_tela.resposta = False
    assert not kora.a_cada_segundo()
    assert len(nada_na_tela.quadros) == 1


def test_janela_que_nao_abre_nao_derruba_a_kora(kora, ligado, nada_na_tela, monkeypatch):
    kora.abertas.clear()

    def falhar(*_):
        raise iniciador.NaoAbriu("não abriu")

    monkeypatch.setattr(iniciador, "abrir_janela", falhar)
    kora.abrir()
    assert nada_na_tela.quadros == ["não abriu"]
    assert kora.a_cada_segundo()


def test_ligar_com_o_windows_sem_a_escolha_nao_faz_nada(monkeypatch, tmp_path):
    ligadas = []
    monkeypatch.setattr(iniciador, "Aplicativo", lambda nome, perfil: SimpleNamespace(rodar=lambda **k: ligadas.append(k)))
    pasta = tmp_path / "dados"
    iniciador.rodar(pasta, sem_janela=True)
    assert ligadas == []
    assert not pasta.exists()
    monkeypatch.setenv("KORA_APLICATIVO_PASTA", str(pasta))
    escolhas.guardar(escolhas.Escolhas(ligado=True))
    iniciador.rodar(pasta, sem_janela=True)
    assert ligadas == [{"com_janela": False}]


def test_a_kora_de_verdade_fica_ligada_sem_janela_e_entrega_avisos(ambiente_falso, ligado, nada_na_tela, monkeypatch, tmp_path):  # noqa: F811
    """O servidor real, em outro processo e sem credenciais, com o laco de mensagens real; so a tela e de mentira."""
    monkeypatch.setattr(iniciador, "escolher_porta", porta_qualquer)
    monkeypatch.setattr(iniciador, "SEGUNDOS_ENTRE_AVISOS", 0.2)
    monkeypatch.setattr(windows, "janela_da_kora", lambda perfil: None)
    app = iniciador.Aplicativo(f"KORA-teste-{tmp_path.name}", tmp_path)
    respostas, segundos = [], []
    original_avisos, original_segundo = iniciador.Servidor.avisos, app.a_cada_segundo

    def anotar(kora, janela):
        respostas.append((janela, original_avisos(kora, janela)))
        return [{"titulo": "Teste", "texto": "t"}] if len(respostas) == 1 else []

    def segundo():
        segundos.append(1)
        if len(segundos) == 4:
            app.desligar_segundo_plano()
        return original_segundo()

    monkeypatch.setattr(iniciador.Servidor, "avisos", anotar)
    app.a_cada_segundo = segundo
    app.rodar(com_janela=False)
    assert app.servidor.processo.returncode == 0
    assert len(segundos) == 4
    assert respostas and all(janela == "fechada" for janela, _ in respostas)
    assert ("Teste", "t") in nada_na_tela.avisos()
    assert nada_na_tela.icones[-1][0] == bandeja.TIRAR


def test_do_iniciador_ao_servidor_real_o_segredo_vale(ambiente_falso, ligado):  # noqa: F811
    kora = iniciador.Servidor(porta_qualquer())
    try:
        kora.esperar()
        # Sem agenda, notas nem agente, nao ha o que avisar; a resposta tem de ser um 200, e nao uma recusa.
        monitor = []
        original = json.loads
        iniciador.json = SimpleNamespace(dumps=json.dumps, loads=lambda texto: monitor.append(texto) or original(texto))
        try:
            assert kora.avisos("na-frente") == []
        finally:
            iniciador.json = json
        assert original(monitor[0]) == {"avisos": []}
        kora.segredo = "outro"
        monitor.clear()
        assert kora.avisos("na-frente") == []
        assert monitor == []
    finally:
        kora.desligar()



def relogio_de_mentira(monkeypatch) -> list:
    agora = [1000.0]
    monkeypatch.setattr(iniciador, "time", SimpleNamespace(monotonic=lambda: agora[0], sleep=time.sleep))
    return agora


@pytest.mark.parametrize("janela_abre", [True, False])
def test_sem_icone_e_sem_janela_por_um_minuto_ela_se_mostra_ou_encerra(kora, ligado, nada_na_tela, monkeypatch, janela_abre):
    agora = relogio_de_mentira(monkeypatch)
    monkeypatch.setattr(bandeja, "_s", SimpleNamespace(Shell_NotifyIconW=lambda *_: False))
    if not janela_abre:

        def falhar(*_):
            raise iniciador.NaoAbriu("não abriu")

        monkeypatch.setattr(iniciador, "abrir_janela", falhar)
    kora.abertas.clear()
    assert kora.a_cada_segundo()
    agora[0] += 59
    assert kora.a_cada_segundo()
    assert not kora.abertas
    agora[0] += 2
    assert kora.a_cada_segundo() is janela_abre
    assert len(kora.abertas) == int(janela_abre)
    assert len(nada_na_tela.quadros) == int(not janela_abre)


def test_sem_icone_a_janela_so_se_abre_sozinha_uma_vez(kora, ligado, nada_na_tela, monkeypatch):
    agora = relogio_de_mentira(monkeypatch)
    recusa, original = [True], bandeja._s.Shell_NotifyIconW
    monkeypatch.setattr(bandeja, "_s", SimpleNamespace(Shell_NotifyIconW=lambda *a: not recusa and original(*a)))

    def esperar_um_minuto():
        assert kora.a_cada_segundo()
        agora[0] += 61
        assert kora.a_cada_segundo()

    def fechar_a_janela() -> bool:
        kora.abertas.clear()
        return kora.a_cada_segundo()

    # Aberta por ele (aqui, a da partida e a do atalho) nao conta como abertura sozinha.
    assert fechar_a_janela()
    kora.abrir()
    assert fechar_a_janela()
    esperar_um_minuto()
    assert len(kora.abertas) == 1

    # O icone voltou: a regra recomeca.
    recusa.clear()
    assert kora.a_cada_segundo()
    recusa.append(True)
    kora.bandeja.posto = False
    assert fechar_a_janela()
    esperar_um_minuto()
    assert len(kora.abertas) == 1

    # Ele desligou e religou a escolha, com a janela aberta: tambem recomeca.
    escolhas.guardar(escolhas.Escolhas())
    assert kora.a_cada_segundo()
    escolhas.guardar(escolhas.Escolhas(ligado=True))
    assert kora.a_cada_segundo()
    assert fechar_a_janela()
    esperar_um_minuto()
    assert len(kora.abertas) == 1

    # Fechou a que se abriu sozinha, e o icone continua recusado: ela encerra, sem quadro nenhum.
    assert not fechar_a_janela()
    assert not kora.abertas
    assert nada_na_tela.quadros == []


def test_desligar_o_segundo_plano_joga_fora_os_avisos_na_fila(kora, ligado, nada_na_tela):
    kora.a_cada_segundo()
    kora.proximo_aviso = float("inf")
    kora.avisos.put({"titulo": "velho", "texto": "t"})
    kora.desligar_segundo_plano()
    kora.a_cada_segundo()
    escolhas.guardar(escolhas.Escolhas(ligado=True))
    kora.proximo_aviso = 0
    kora.a_cada_segundo()
    assert nada_na_tela.avisos() == []


@pytest.mark.parametrize("janela, fecha", [("fechada", True), ("aberta", False), ("na-frente", False)])
def test_sem_janela_o_claude_aberto_e_fechado(cliente, ligado, monkeypatch, janela, fecha):
    fechou = threading.Event()
    monkeypatch.setattr(cerebro_claude, "fechar", fechou.set)
    monkeypatch.setattr(segundo_plano, "_segredo", SEGREDO)
    monkeypatch.setattr(avisos, "novos", lambda janela: [])
    resposta = cliente.post(segundo_plano.ROTA_DOS_AVISOS, json={"janela": janela}, headers={"X-KORA-Segredo": SEGREDO})
    assert resposta.status_code == 200
    assert fechou.wait(2 if fecha else 0.2) is fecha


def test_resumo_que_falha_nao_leva_junto_o_aviso_do_compromisso(ligado, agenda, resumo, monkeypatch):
    def quebrar(agora):
        raise RuntimeError("sem resumo")

    agenda.eventos = [compromisso("Dentista", "08:05")]
    monkeypatch.setattr(resumo_do_dia, "montar", quebrar)
    assert [a["titulo"] for a in avisos.novos("fechada", as_("08:00"))] == ["Compromisso às 08:05"]
    assert avisos.novos("fechada", as_("08:01")) == []
    # O resumo nao foi dado como avisado: sai quando der.
    monkeypatch.setattr(resumo_do_dia, "montar", lambda agora: resumo | {"clima": "sol"})
    monkeypatch.setattr(avisos, "_resumo_depois_de", 0.0)
    assert [a["titulo"] for a in avisos.novos("fechada", as_("08:10"))] == ["Bom dia"]


# --- "Ei, Cora" com a janela fechada: microfone e detector de mentira ---


@pytest.fixture
def som(monkeypatch):
    """O microfone falso guarda o que aconteceu; o detector falso reconhece um pedaco combinado."""
    feito = SimpleNamespace(fila=queue.SimpleQueue(), abertos=0, historia=[], falhar=False, sinal=lambda: True)

    class MicrofoneFalso:
        def __init__(self):
            if feito.falhar:
                raise OSError("sem microfone")
            assert feito.sinal(), "o microfone abriu antes do sinal"
            feito.abertos += 1
            feito.historia.append("abriu")
            self.aberto = True

        def pedaco(self):
            try:
                return feito.fila.get(timeout=0.02)
            except queue.Empty:
                return b"silencio"

        def fechar(self):
            if self.aberto:
                self.aberto = False
                feito.abertos -= 1
                feito.historia.append("fechou")

    detector = SimpleNamespace(ouviu=lambda pedaco: pedaco == b"ei cora")
    monkeypatch.setattr(ouvido, "PREPARAR", lambda: (MicrofoneFalso(), detector))
    return feito


def esperar(condicao) -> None:
    limite = time.monotonic() + 5
    while not condicao():
        assert time.monotonic() < limite, "demorou demais"
        time.sleep(0.01)


def dica(nada_na_tela) -> str:
    return next(i[2] for i in reversed(nada_na_tela.icones) if i[1] & bandeja.COM_DICA)


def test_sem_detector_escolhido_nada_liga_nem_guardado_no_arquivo(cliente, kora, nada_na_tela):
    assert ouvido.PREPARAR is None
    resposta = cliente.post(segundo_plano.ROTA, json={"ligado": True, "ouvir": True}, headers=SENHA)
    assert resposta.status_code == 409
    assert resposta.json()["detail"] == cliente.get(segundo_plano.ROTA, headers=SENHA).json()["sem_ouvir"] != ""
    escolhas.guardar(escolhas.Escolhas(ligado=True, ouvir=True))
    kora.abertas.clear()
    assert kora.a_cada_segundo()
    assert not kora.ouvido.ligado
    assert dica(nada_na_tela) == iniciador.LIGADA


def test_ouvir_so_vale_com_o_segundo_plano(cliente, som):
    ligar = {"ligado": True, "ouvir": True}
    assert cliente.post(segundo_plano.ROTA, json=ligar, headers=SENHA).json() == {**ligar, "sem_ouvir": ""}
    cliente.post(segundo_plano.ROTA, json={"ligado": False, "ouvir": True}, headers=SENHA)
    assert escolhas.ler() == escolhas.Escolhas(False, False)


def test_o_nome_abre_a_janela_com_o_microfone_ja_solto(kora, som, nada_na_tela):
    escolhas.guardar(escolhas.Escolhas(ligado=True, ouvir=True))
    som.sinal = lambda: dica(nada_na_tela) == iniciador.OUVINDO
    # Com a janela aberta, quem ouve e ela.
    assert kora.a_cada_segundo()
    assert som.historia == []
    kora.abertas.clear()
    assert kora.a_cada_segundo()
    esperar(lambda: som.abertos == 1)
    som.fila.put(b"outra conversa")
    kora.a_cada_segundo()
    assert kora.chamadas == [False]
    som.fila.put(b"ei cora")
    esperar(lambda: som.abertos == 0)
    kora.a_cada_segundo()
    assert kora.chamadas == [False, True]
    assert dica(nada_na_tela) == iniciador.LIGADA
    kora.a_cada_segundo()
    assert som.historia == ["abriu", "fechou"]
    # Fechou de novo: volta a esperar o nome.
    kora.abertas.clear()
    kora.a_cada_segundo()
    esperar(lambda: som.abertos == 1)


def test_parar_de_ouvir_pelo_icone_solta_o_microfone_antes_do_sinal(kora, som, nada_na_tela):
    escolhas.guardar(escolhas.Escolhas(ligado=True, ouvir=True))
    kora.abertas.clear()
    kora.a_cada_segundo()
    esperar(lambda: som.abertos == 1)
    parar = next(item for item in kora.bandeja.itens if item and "Parar de ouvir" in item[0])
    original = kora.bandeja.mudar
    kora.bandeja.mudar = lambda *a: som.historia.append("sinal apagado") or original(*a)
    parar[1]()
    assert som.historia == ["abriu", "fechou", "sinal apagado"]
    assert escolhas.ler() == escolhas.Escolhas(ligado=True, ouvir=False)
    assert kora.a_cada_segundo()
    assert som.abertos == 0
    assert not any(item and "Parar de ouvir" in item[0] for item in kora.bandeja.itens)


def test_parar_de_ouvir_nao_religa_o_que_ele_acabou_de_desligar_na_tela(kora, ligado):
    kora.a_cada_segundo()
    escolhas.guardar(escolhas.Escolhas())
    kora.desligar_escuta()
    assert escolhas.ler() == escolhas.Escolhas(ligado=False, ouvir=False)


def test_sem_sinal_visivel_o_microfone_nao_liga(kora, som, monkeypatch):
    escolhas.guardar(escolhas.Escolhas(ligado=True, ouvir=True))
    kora.abertas.clear()
    monkeypatch.setattr(bandeja, "_s", SimpleNamespace(Shell_NotifyIconW=lambda *_: False))
    assert kora.a_cada_segundo()
    assert som.historia == []


def test_microfone_ocupado_nao_derruba_e_tenta_depois(kora, som, nada_na_tela):
    escolhas.guardar(escolhas.Escolhas(ligado=True, ouvir=True))
    som.falhar = True
    kora.abertas.clear()
    assert kora.a_cada_segundo()
    esperar(lambda: not kora.ouvido.ligado)
    assert kora.a_cada_segundo()
    assert dica(nada_na_tela) == iniciador.LIGADA
    som.falhar = False
    assert kora.a_cada_segundo()
    assert som.historia == []
    kora.ouvido._tentar_depois_de = 0
    kora.a_cada_segundo()
    esperar(lambda: som.abertos == 1)


def test_a_escuta_nao_grava_o_som_nem_o_poe_no_registro(som, monkeypatch, caplog, tmp_path):
    antes = set(tmp_path.rglob("*"))
    monkeypatch.setattr("builtins.open", lambda *a, **k: pytest.fail("a escuta abriu um arquivo"))

    def quebrar(pedaco):
        raise ValueError(f"{pedaco!r}")

    microfone = ouvido.PREPARAR()[0]
    monkeypatch.setattr(ouvido, "PREPARAR", lambda: (microfone, SimpleNamespace(ouviu=quebrar)))
    som.fila.put(b"segredo falado")
    escuta = ouvido.Ouvido()
    escuta.ligar()
    esperar(lambda: not escuta.ligado)
    monkeypatch.undo()
    assert "ValueError" in caplog.text
    assert "segredo" not in caplog.text
    assert som.abertos == 0
    assert set(tmp_path.rglob("*")) == antes


def ouvindo_sem_janela(kora, som) -> None:
    escolhas.guardar(escolhas.Escolhas(ligado=True, ouvir=True))
    kora.abertas.clear()
    kora.a_cada_segundo()
    esperar(lambda: som.abertos == 1)


def test_icone_que_some_fecha_o_microfone(kora, som, monkeypatch):
    ouvindo_sem_janela(kora, som)
    monkeypatch.setattr(bandeja, "_s", SimpleNamespace(Shell_NotifyIconW=lambda *_: False))
    kora.bandeja.posto = False
    assert kora.a_cada_segundo()
    assert som.abertos == 0


def test_com_o_microfone_preso_o_icone_fica_e_a_janela_nao_abre(kora, som, nada_na_tela, monkeypatch):
    ouvindo_sem_janela(kora, som)
    solta = kora.ouvido.desligar
    monkeypatch.setattr(kora.ouvido, "desligar", lambda: False)
    kora.abrir()
    assert not kora.abertas
    assert len(nada_na_tela.quadros) == 1
    # Com uma janela na tela, a KORA segue viva depois de desligar, e e o icone que tem de esperar.
    kora.abertas.add(1)
    kora.janela = 1
    kora.desligar_segundo_plano()
    assert kora.a_cada_segundo()
    assert kora.bandeja and dica(nada_na_tela) == iniciador.OUVINDO
    assert not any(i[0] == bandeja.TIRAR for i in nada_na_tela.icones)
    # Soltou: no segundo seguinte o icone sai.
    monkeypatch.setattr(kora.ouvido, "desligar", solta)
    kora.a_cada_segundo()
    assert nada_na_tela.icones[-1][0] == bandeja.TIRAR
    assert som.abertos == 0


@pytest.mark.parametrize("solto", [True, False])
def test_ao_encerrar_o_icone_so_sai_com_o_microfone_solto(kora, ligado, nada_na_tela, monkeypatch, solto):
    monkeypatch.setattr(windows, "janela_da_kora", lambda perfil: None)
    monkeypatch.setattr(iniciador, "escolher_porta", lambda: 1)
    monkeypatch.setattr(windows, "acompanhar", lambda letra, abrir, segundo: segundo())
    monkeypatch.setattr(kora.ouvido, "desligar", lambda: solto)
    kora.rodar(com_janela=False)
    assert any(i[0] == bandeja.TIRAR for i in nada_na_tela.icones) is solto
    if not solto:
        kora.bandeja.fechar()
    kora.bandeja = None


def test_a_janela_chamada_pela_voz_sabe_disso(tmp_path):
    comum = iniciador.comando_da_janela(tmp_path, 8123, tmp_path)
    pela_voz = iniciador.comando_da_janela(tmp_path, 8123, tmp_path, chamada=True)
    assert set(pela_voz) - set(comum) == {
        "--app=http://localhost:8123/#ei-cora", "--autoplay-policy=no-user-gesture-required",
    }  # fmt: skip
    roteiro = (servidor.TELA / "segundo-plano.js").read_text(encoding="utf-8")
    assert f'CHAMADA = "{iniciador.CHAMADA}"' in roteiro
