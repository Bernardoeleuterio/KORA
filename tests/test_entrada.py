import hashlib
import json
import logging
import re
import threading
import time

import cbor2
import git
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from webauthn.helpers import bytes_to_base64url

from backend import aparelhos, config, entrada, main
from backend.brain import obsidian_tool, piloto

ORIGEM = "https://kora.exemplo.com"
SENHA = "senha-de-teste"
COM_SENHA = {"Authorization": f"Bearer {SENHA}"}


@pytest.fixture(autouse=True)
def cofre(monkeypatch, tmp_path):
    """Um cofre de teste, com o remoto em outra pasta."""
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
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", SENHA)
    monkeypatch.setattr(config, "KORA_ENTRADA_ORIGENS", [ORIGEM])
    monkeypatch.setattr(main.painel, "montar", lambda: {})
    yield repo
    _esperar_contadores()


@pytest.fixture
def cliente():
    return TestClient(main.app)


class Autenticador:
    """Um aparelho de mentira: guarda a chave e assina como um de verdade."""

    def __init__(self, contador=1):
        self.chave = ec.generate_private_key(ec.SECP256R1())
        self.id = hashlib.sha256(str(id(self)).encode() + str(time.time_ns()).encode()).digest()
        self.contador = contador

    def _dados(self, site, confirmou, extra=b""):
        marcas = 0x01 | (0x04 if confirmou else 0) | (0x40 if extra else 0)
        return hashlib.sha256(site.encode()).digest() + bytes([marcas]) + self.contador.to_bytes(4, "big") + extra

    def _credencial(self, tipo, desafio, origem, **resposta):
        cliente = json.dumps({"type": tipo, "challenge": desafio, "origin": origem}).encode()
        resposta = {nome: bytes_to_base64url(valor(cliente)) for nome, valor in resposta.items()}
        id_ = bytes_to_base64url(self.id)
        return {
            "id": id_,
            "rawId": id_,
            "type": "public-key",
            "response": {"clientDataJSON": bytes_to_base64url(cliente), **resposta},
        }

    def criar(self, opcoes, origem=ORIGEM, confirmou=True):
        ponto = self.chave.public_key().public_numbers()
        cose = {1: 2, 3: -7, -1: 1, -2: ponto.x.to_bytes(32, "big"), -3: ponto.y.to_bytes(32, "big")}
        extra = bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cbor2.dumps(cose)
        dados = self._dados(opcoes["rp"]["id"], confirmou, extra)
        objeto = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": dados})
        return self._credencial("webauthn.create", opcoes["challenge"], origem, attestationObject=lambda _: objeto)

    def assinar(self, opcoes, origem=ORIGEM, confirmou=True, site=None):
        self.contador += 1 if self.contador else 0
        dados = self._dados(site or opcoes["rpId"], confirmou)

        def assinatura(cliente):
            return self.chave.sign(dados + hashlib.sha256(cliente).digest(), ec.ECDSA(hashes.SHA256()))

        return self._credencial(
            "webauthn.get", opcoes["challenge"], origem, authenticatorData=lambda _: dados, signature=assinatura
        )


def _pedir(cliente, caminho, corpo=None, origem=ORIGEM, headers=None):
    return cliente.post(f"/entrada/{caminho}", json=corpo, headers={"Origin": origem, **(headers or {})})


def _cadastrar(cliente, aparelho, apelido="iPhone", headers=COM_SENHA, **como):
    opcoes = _pedir(cliente, "aparelhos/desafio", headers=headers).json()
    corpo = {"desafio": opcoes["challenge"], "credencial": aparelho.criar(opcoes, **como), "apelido": apelido}
    return _pedir(cliente, "aparelhos", corpo, headers=headers)


def _prova(cliente, aparelho, **como):
    opcoes = _pedir(cliente, "desafio").json()
    return {"desafio": opcoes["challenge"], "credencial": aparelho.assinar(opcoes, **como)}


def _entrar(cliente, aparelho, **como):
    return _pedir(cliente, "entrar", _prova(cliente, aparelho, **como))


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def aparelho(cliente):
    novo = Autenticador()
    assert _cadastrar(cliente, novo).status_code == 200
    return novo


@pytest.fixture
def sessao(cliente, aparelho):
    return _entrar(cliente, aparelho).json()["sessao"]


def _esperar_contadores():
    """O contador vai em outra thread, que nao pode mexer na lista do teste seguinte."""
    for linha in threading.enumerate():
        if linha.name == aparelhos.THREAD_DO_CONTADOR:
            linha.join()


def _reiniciar(monkeypatch):
    _esperar_contadores()
    monkeypatch.setattr(aparelhos, "_lista", None)
    monkeypatch.setattr(aparelhos, "_tentar_depois", 0.0)
    monkeypatch.setattr(entrada, "_bloqueados", set())


def _git_fora(monkeypatch, cofre):
    cofre.git.remote("set-url", "origin", cofre.working_dir + "/nao-existe.git")


def _guardado(cofre):
    return git.Repo(next(cofre.remote("origin").urls)).git.show(f"{aparelhos.BRANCH}:{aparelhos.ARQUIVO}")


# --- O caminho certo ---


def test_opcoes_exigem_verificacao_e_nao_dizem_quais_aparelhos_existem(cliente):
    antes = _pedir(cliente, "desafio").json()
    assert _cadastrar(cliente, Autenticador()).status_code == 200
    depois = _pedir(cliente, "desafio").json()

    assert antes["userVerification"] == "required" and antes["rpId"] == "kora.exemplo.com"
    assert antes["allowCredentials"] == depois["allowCredentials"] == []
    assert antes.keys() == depois.keys() and antes["challenge"] != depois["challenge"]

    cadastro = _pedir(cliente, "aparelhos/desafio", headers=COM_SENHA).json()
    assert cadastro["authenticatorSelection"] == {
        "authenticatorAttachment": "platform",
        "residentKey": "required",
        "requireResidentKey": True,
        "userVerification": "required",
    }
    assert len(cadastro["excludeCredentials"]) == 1


def test_sessao_do_aparelho_vale_nas_rotas_e_no_ws(cliente, sessao):
    assert SENHA not in sessao
    assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 200
    with cliente.websocket_connect(f"/ws?token={sessao}") as ws:
        assert ws.receive_json()["tipo"] == "ola"
        ws.send_json({"tipo": "ping"})
        assert ws.receive_json() == {"tipo": "pong"}


def test_aparelho_sobrevive_ao_reinicio_do_servidor(cliente, aparelho, sessao, monkeypatch):
    _reiniciar(monkeypatch)
    assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 200
    assert _entrar(cliente, aparelho).status_code == 200


def test_quem_entrou_com_um_aparelho_pode_cadastrar_outro(cliente, sessao):
    assert _cadastrar(cliente, Autenticador(), headers=_bearer(sessao)).json()["apelido"] == "iPhone 2"
    lista = cliente.get("/entrada/aparelhos", headers=_bearer(sessao)).json()["aparelhos"]
    assert [(a["apelido"], a["este"]) for a in lista] == [("iPhone", True), ("iPhone 2", False)]


def test_guarda_so_o_publico_fora_das_notas(cliente, aparelho, cofre):
    corpo = json.loads(_guardado(cofre).split("\n", 1)[1])
    assert corpo["aparelhos"][0].keys() == {"credencial", "chave", "apelido", "contador"}
    assert SENHA not in _guardado(cofre)
    assert obsidian_tool.list_notes() == ["nota.md"]
    assert not cofre.git.status("--porcelain")
    remoto = git.Repo(next(cofre.remote("origin").urls))
    _cadastrar(cliente, Autenticador())
    assert len(list(remoto.iter_commits(aparelhos.BRANCH))) == 1


# --- O que tem de ser recusado ---


def test_cadastrar_ver_e_remover_exigem_ter_entrado(cliente):
    for headers in ({}, _bearer("errado"), _bearer(""), {"Authorization": SENHA}):
        assert _pedir(cliente, "aparelhos/desafio", headers=headers).status_code == 401
        assert _pedir(cliente, "aparelhos", {}, headers=headers).status_code == 401
        assert cliente.get("/entrada/aparelhos", headers=headers).status_code == 401
        assert cliente.delete("/entrada/aparelhos/x", headers=headers).status_code == 401


def test_desafio_so_serve_uma_vez(cliente, aparelho, monkeypatch):
    prova = _prova(cliente, aparelho)
    assert _pedir(cliente, "entrar", prova).status_code == 200
    # Contador 0, como no iCloud: so o desafio gasto segura a repeticao.
    lista = aparelhos._lista
    zerados = {c: aparelhos.replace(a, contador=0) for c, a in lista.itens.items()}
    monkeypatch.setattr(aparelhos, "_lista", aparelhos.replace(lista, itens=zerados))
    assert _pedir(cliente, "entrar", prova).status_code == 401


def test_desafio_do_cadastro_so_serve_uma_vez(cliente):
    opcoes = _pedir(cliente, "aparelhos/desafio", headers=COM_SENHA).json()
    corpo = {"desafio": opcoes["challenge"], "credencial": Autenticador().criar(opcoes)}
    assert _pedir(cliente, "aparelhos", corpo, headers=COM_SENHA).status_code == 200
    assert _pedir(cliente, "aparelhos", corpo, headers=COM_SENHA).status_code == 400


def test_desafio_vence(cliente, aparelho, monkeypatch):
    prova = _prova(cliente, aparelho)
    agora = time.time()
    monkeypatch.setattr(entrada.time, "time", lambda: agora + entrada.VALIDADE_DESAFIO_S + 1)
    assert _pedir(cliente, "entrar", prova).status_code == 401


def test_desafio_de_outra_operacao_inventado_ou_trocado(cliente, aparelho):
    do_cadastro = _pedir(cliente, "aparelhos/desafio", headers=COM_SENHA).json()["challenge"]
    inventado = bytes_to_base64url(bytes(64))
    for desafio in (do_cadastro, inventado, "", "@@@", None):
        opcoes = {"challenge": desafio or "", "rpId": "kora.exemplo.com"}
        corpo = {"desafio": desafio, "credencial": aparelho.assinar(opcoes)}
        assert _pedir(cliente, "entrar", corpo).status_code == 401
    # Um desafio bom ao lado de uma prova feita para outro.
    prova = _prova(cliente, aparelho)
    prova["desafio"] = _pedir(cliente, "desafio").json()["challenge"]
    assert _pedir(cliente, "entrar", prova).status_code == 401


def test_origem_de_fora_da_lista(cliente, aparelho):
    for origem in ("https://kora.exemplo.com.mal.com", "http://kora.exemplo.com", "http://localhost:8000", "null", ""):
        assert _pedir(cliente, "desafio", origem=origem).status_code == 404
        assert _pedir(cliente, "aparelhos/desafio", origem=origem, headers=COM_SENHA).status_code == 404
    # O Host nao decide nada.
    assert cliente.post("/entrada/desafio", headers={"Host": "kora.exemplo.com"}).status_code == 404
    # A pagina falsa consegue um desafio, mas o navegador assina o endereco dela.
    assert _entrar(cliente, aparelho, origem="https://mal.com").status_code == 401
    assert _entrar(cliente, aparelho, site="mal.com").status_code == 401
    assert _cadastrar(cliente, Autenticador(), origem="https://mal.com").status_code == 400


def test_desafio_de_uma_origem_nao_serve_em_outra(cliente, aparelho, monkeypatch):
    monkeypatch.setattr(config, "KORA_ENTRADA_ORIGENS", [ORIGEM, "http://localhost:8000"])
    prova = _prova(cliente, aparelho)
    assert _pedir(cliente, "entrar", prova, origem="http://localhost:8000").status_code == 401


def test_sem_verificacao_do_usuario(cliente, aparelho):
    assert _entrar(cliente, aparelho, confirmou=False).status_code == 401
    assert _cadastrar(cliente, Autenticador(), confirmou=False).status_code == 400
    assert _entrar(cliente, aparelho).status_code == 200


def test_chave_errada_e_contador_que_volta(cliente, aparelho):
    impostor = Autenticador(contador=50)
    impostor.id = aparelho.id
    assert _entrar(cliente, impostor).status_code == 401
    aparelho.contador = 10
    assert _entrar(cliente, aparelho).status_code == 200
    copia = Autenticador(contador=5)
    copia.id, copia.chave = aparelho.id, aparelho.chave
    assert _entrar(cliente, copia).status_code == 401


def test_recusa_e_igual_com_ou_sem_aparelho_cadastrado(cliente):
    sem_nenhum = _entrar(cliente, Autenticador())
    conhecido = Autenticador()
    _cadastrar(cliente, conhecido)
    outro = _entrar(cliente, Autenticador())
    sem_dedo = _entrar(cliente, conhecido, confirmou=False)
    assert sem_nenhum.status_code == outro.status_code == sem_dedo.status_code == 401
    assert sem_nenhum.json() == outro.json() == sem_dedo.json()


@pytest.mark.parametrize("corpo", ["", "[]", "nada", '{"credencial": 3}', '{"credencial": {"id": ["x"]}}', "[" * 9000])
def test_pedido_malformado_nao_derruba(cliente, corpo):
    resposta = cliente.post("/entrada/entrar", content=corpo, headers={"Origin": ORIGEM})
    assert resposta.status_code in (400, 401)


def test_pedido_enorme_e_cortado(cliente):
    corpo = "x" * (entrada.MAX_CORPO + 1)
    assert cliente.post("/entrada/entrar", content=corpo, headers={"Origin": ORIGEM}).status_code == 413


# --- Sessoes ---


def test_sessao_vencida(cliente, sessao, monkeypatch):
    agora = time.time()
    monkeypatch.setattr(entrada.time, "time", lambda: agora + entrada.VALIDADE_SESSAO_S + 5)
    assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 401
    monkeypatch.setattr(entrada.time, "time", lambda: agora + entrada.VALIDADE_SESSAO_S - 60)
    assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 200


def test_sessao_alterada(cliente, sessao):
    marca, id_aparelho, vence, assinatura = sessao.split(".")
    ruins = [
        f"{marca}.{id_aparelho}.{int(vence) + 1}.{assinatura}",
        f"{marca}.{'0' * 32}.{vence}.{assinatura}",
        f"{marca}.{id_aparelho}.{vence}.{'0' * 64}",
        f"{marca}.{id_aparelho}.{vence}.",
        f"{marca}.{id_aparelho}.{vence}",
        "kora1...",
        "kora1",
        "ç",
    ]
    for ruim in ruins:
        assert not entrada.liberado(ruim), ruim
        with pytest.raises(WebSocketDisconnect) as erro, cliente.websocket_connect(f"/ws?token={ruim}") as ws:
            ws.receive_json()
        assert erro.value.code == 1008


def _perguntar(cliente, token):
    """O que a tela faz antes de o /ws responder (perguntarAcesso, em entrada.js)."""
    return cliente.get("/entrada/aparelhos", headers=_bearer(token) if token else {})


def test_a_tela_sabe_por_http_que_foi_recusada(cliente, aparelho, sessao, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    vencida = f"kora1.{sessao.split('.')[1]}.{int(time.time()) - 1}"
    vencida += f".{entrada._assinar_sessao(vencida)}"
    recusas = [_perguntar(cliente, ruim) for ruim in (None, "senha-antiga", vencida, sessao[:-1] + "x")]
    assert [_perguntar(cliente, bom).status_code for bom in (SENHA, sessao)] == [200, 200]
    assert cliente.delete(f"/entrada/aparelhos/{sessao.split('.')[1]}", headers=COM_SENHA).status_code == 200
    recusas.append(_perguntar(cliente, sessao))
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "outra-senha")
    recusas.append(_perguntar(cliente, SENHA))
    # A mesma resposta para tudo: nao diz o que estava errado.
    assert {(r.status_code, r.text) for r in recusas} == {(401, recusas[0].text)}
    assert not any(segredo in caplog.text for segredo in (SENHA, "senha-antiga", sessao, vencida))


def test_a_pergunta_da_tela_sem_senha_configurada_e_com_o_git_fora(cliente, sessao, cofre, monkeypatch):
    _reiniciar(monkeypatch)
    _git_fora(monkeypatch, cofre)
    resposta = _perguntar(cliente, sessao)
    # O JSON diferencia este 503 do que o Render manda enquanto acorda.
    assert resposta.status_code == 503 and "json" in resposta.headers["content-type"]
    assert _perguntar(cliente, None).status_code == 401
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "")
    assert [_perguntar(cliente, token).status_code for token in (None, sessao)] == [404, 404]


def test_trocar_a_senha_derruba_sessoes_e_aparelhos(cliente, aparelho, sessao, monkeypatch):
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "outra-senha")
    _reiniciar(monkeypatch)
    assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 401
    assert cliente.get("/painel", headers=COM_SENHA).status_code == 401
    assert _entrar(cliente, aparelho).status_code == 401
    # Com a senha nova, da para cadastrar de novo.
    assert _cadastrar(cliente, aparelho, headers=_bearer("outra-senha")).status_code == 200
    assert _entrar(cliente, aparelho).status_code == 200


def test_remover_derruba_as_sessoes_do_aparelho_e_a_conexao_aberta(cliente, aparelho, sessao, monkeypatch):
    outro = Autenticador()
    id_outro = _cadastrar(cliente, outro).json()["id"]
    sessao_do_outro = _entrar(cliente, outro).json()["sessao"]
    with cliente.websocket_connect(f"/ws?token={sessao_do_outro}") as ws:
        ws.receive_json()
        assert cliente.delete(f"/entrada/aparelhos/{id_outro}", headers=_bearer(sessao)).status_code == 200
        ws.send_json({"tipo": "ping"})
        with pytest.raises(WebSocketDisconnect) as erro:
            ws.receive_json()
        assert erro.value.code == 1008
    for _ in range(2):
        assert cliente.get("/painel", headers=_bearer(sessao_do_outro)).status_code == 401
        assert _entrar(cliente, outro).status_code == 401
        assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 200
        _reiniciar(monkeypatch)
    assert cliente.delete(f"/entrada/aparelhos/{id_outro}", headers=_bearer(sessao)).status_code == 404


# --- Git fora do ar e branch mexido ---


def test_git_fora_a_senha_entra_e_a_sessao_espera(cliente, sessao, cofre, monkeypatch):
    _reiniciar(monkeypatch)
    _git_fora(monkeypatch, cofre)
    assert cliente.get("/painel", headers=COM_SENHA).status_code == 200
    with cliente.websocket_connect(f"/ws?token={SENHA}") as ws:
        assert ws.receive_json()["tipo"] == "ola"
    # Nem "sim" nem "nao": a tela nao pode apagar a sessao guardada.
    assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 503
    with pytest.raises(WebSocketDisconnect) as erro, cliente.websocket_connect(f"/ws?token={sessao}") as ws:
        ws.receive_json()
    assert erro.value.code == 1013
    assert _entrar(cliente, Autenticador()).status_code == 503
    # Uma sessao inventada nem chega ao git.
    assert cliente.get("/painel", headers=_bearer(sessao[:-1] + "x")).status_code == 401


def test_git_fora_o_cadastro_avisa_que_nao_salvou(cliente, cofre, monkeypatch):
    novo = Autenticador()
    opcoes = _pedir(cliente, "aparelhos/desafio", headers=COM_SENHA).json()
    _git_fora(monkeypatch, cofre)
    corpo = {"desafio": opcoes["challenge"], "credencial": novo.criar(opcoes)}
    resposta = _pedir(cliente, "aparelhos", corpo, headers=COM_SENHA)
    assert (resposta.status_code, resposta.json()["detail"]) == (503, entrada.NAO_SALVOU)
    assert _entrar(cliente, novo).status_code == 401


def test_git_fora_remover_bloqueia_na_hora_e_avisa(cliente, aparelho, sessao, cofre, monkeypatch):
    endereco = next(cofre.remote("origin").urls)
    _git_fora(monkeypatch, cofre)
    id_aparelho = cliente.get("/entrada/aparelhos", headers=COM_SENHA).json()["aparelhos"][0]["id"]
    assert cliente.delete(f"/entrada/aparelhos/{id_aparelho}", headers=COM_SENHA).status_code == 503
    assert cliente.get("/painel", headers=_bearer(sessao)).status_code == 401
    assert _entrar(cliente, aparelho).status_code == 401
    cofre.git.remote("set-url", "origin", endereco)
    assert cliente.delete(f"/entrada/aparelhos/{id_aparelho}", headers=COM_SENHA).status_code == 200
    assert cliente.get("/entrada/aparelhos", headers=COM_SENHA).json()["aparelhos"] == []


def _gravar_no_branch(cofre, texto):
    blob = cofre.git.hash_object("-w", "--stdin", istream=aparelhos.indice_remoto._entrada(texto))
    arvore = cofre.git.mktree(istream=aparelhos.indice_remoto._entrada(f"100644 blob {blob}\t{aparelhos.ARQUIVO}\n"))
    commit = cofre.git.commit_tree(arvore, "-m", "x")
    cofre.git.push("origin", f"+{commit}:refs/heads/{aparelhos.BRANCH}")


def test_quem_so_escreve_no_branch_nao_cadastra_aparelho(cliente, aparelho, cofre, monkeypatch):
    invasor = Autenticador()
    ponto = invasor.chave.public_key().public_numbers()
    cose = {1: 2, 3: -7, -1: 1, -2: ponto.x.to_bytes(32, "big"), -3: ponto.y.to_bytes(32, "big")}
    assinatura, corpo = _guardado(cofre).split("\n", 1)
    lista = json.loads(corpo)
    lista["aparelhos"].append(
        {
            "credencial": bytes_to_base64url(invasor.id),
            "chave": bytes_to_base64url(cbor2.dumps(cose)),
            "apelido": "x",
            "contador": 0,
        }
    )
    for texto in (f"{assinatura}\n{json.dumps(lista)}", "lixo", ""):
        _gravar_no_branch(cofre, texto)
        _reiniciar(monkeypatch)
        assert _entrar(cliente, invasor).status_code == 401
        assert cliente.get("/painel", headers=COM_SENHA).status_code == 200
    assert _cadastrar(cliente, Autenticador()).status_code == 200


def test_lista_antiga_de_volta_no_branch_nao_vale_no_servidor_ligado(cliente, aparelho, cofre):
    antiga = _guardado(cofre)
    removido = cliente.get("/entrada/aparelhos", headers=COM_SENHA).json()["aparelhos"][0]["id"]
    cliente.delete(f"/entrada/aparelhos/{removido}", headers=COM_SENHA)
    _gravar_no_branch(cofre, antiga)
    assert _cadastrar(cliente, Autenticador(), apelido="Mac").status_code == 200
    assert [a["apelido"] for a in json.loads(_guardado(cofre).split("\n", 1)[1])["aparelhos"]] == ["Mac"]


def test_contador_novo_vai_para_o_repositorio(cliente, aparelho, sessao, cofre):
    _esperar_contadores()
    assert json.loads(_guardado(cofre).split("\n", 1)[1])["aparelhos"][0]["contador"] == aparelho.contador


def test_nunca_usa_o_branch_das_notas(cliente, cofre):
    cofre.git.checkout("-b", aparelhos.BRANCH)
    assert _pedir(cliente, "aparelhos/desafio", headers=COM_SENHA).status_code == 503


# --- Limite, log e modos ---


def test_estranho_insistindo_nao_tranca_o_dono(cliente, aparelho):
    codigos = [_entrar(cliente, Autenticador()).status_code for _ in range(25)]
    assert codigos == [401] * 20 + [429] * 5
    assert _entrar(cliente, aparelho).status_code == 200
    assert cliente.get("/painel", headers=COM_SENHA).status_code == 200


def test_limite_volta_depois_da_janela(monkeypatch):
    limite = entrada.Limite(total=1, janela=60)
    assert limite.permite() and not limite.permite()
    agora = time.monotonic()
    monkeypatch.setattr(entrada.time, "monotonic", lambda: agora + 61)
    assert limite.permite()


def test_token_nao_vai_para_o_log(cliente, aparelho, caplog):
    registro = logging.LogRecord("uvicorn.error", 20, "", 0, '%s - "WebSocket %s" [accepted]', ("ip", "/ws?token=abc"), None)
    assert all(filtro.filter(registro) for filtro in logging.getLogger("uvicorn.error").filters)
    assert "abc" not in registro.getMessage() and "/ws?..." in registro.getMessage()

    caplog.set_level(logging.DEBUG)
    prova = _prova(cliente, aparelho, confirmou=False)
    _pedir(cliente, "entrar", prova)
    sessao = _entrar(cliente, aparelho).json()["sessao"]
    for segredo in (prova["desafio"], prova["credencial"]["id"], sessao, SENHA):
        assert segredo not in caplog.text


def test_respostas_nao_ficam_em_cache_nem_no_service_worker(cliente, sessao):
    assert cliente.get("/entrada/aparelhos", headers=_bearer(sessao)).headers["cache-control"] == "no-store"
    assert _pedir(cliente, "desafio").headers["cache-control"] == "no-store"
    guardados = json.loads(re.search(r"const ARQUIVOS = (\[.*?\]);", cliente.get("/sw.js").text).group(1))
    assert "/js/entrada.js" in guardados
    assert not [caminho for caminho in guardados if caminho.startswith("/entrada")]


def test_sem_senha_configurada_nada_disto_existe(cliente, monkeypatch):
    monkeypatch.setattr(config, "KORA_ACCESS_TOKEN", "")
    assert cliente.get("/painel").status_code == 200
    assert cliente.get("/entrada/aparelhos", headers=_bearer("")).status_code == 404
    for caminho in ("desafio", "entrar", "aparelhos/desafio", "aparelhos"):
        assert _pedir(cliente, caminho, {}).status_code == 404


def test_com_o_piloto_ligado(monkeypatch):
    monkeypatch.setattr(piloto, "ligado", lambda: True)
    monkeypatch.setattr(config, "KORA_ENTRADA_ORIGENS", ["http://localhost:8000"])
    local = TestClient(main.app, base_url="http://localhost:8000", client=("127.0.0.1", 5000))
    assert _pedir(local, "desafio", origem="http://localhost:8000").json()["rpId"] == "localhost"
    de_fora = TestClient(main.app, base_url="http://localhost:8000", client=("10.0.0.2", 5000))
    assert _pedir(de_fora, "desafio", origem="http://localhost:8000").status_code == 403


def test_ligado_ao_mesmo_tempo_so_uma_repeticao_passa(cliente, aparelho):
    aparelho.contador = 0
    aparelhos._lista = aparelhos.replace(
        aparelhos._lista, itens={c: aparelhos.replace(a, contador=0) for c, a in aparelhos._lista.itens.items()}
    )
    prova = _prova(cliente, aparelho)
    codigos = []
    linhas = [threading.Thread(target=lambda: codigos.append(_pedir(cliente, "entrar", prova).status_code)) for _ in range(6)]
    [linha.start() for linha in linhas]
    [linha.join() for linha in linhas]
    assert sorted(codigos) == [200] + [401] * 5


