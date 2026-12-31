import json
import re

from fastapi.testclient import TestClient

from backend import main, tela_offline


def _arquivos(texto):
    return json.loads(re.search(r"const ARQUIVOS = (\[.*?\]);", texto).group(1))


def test_service_worker_guarda_todos_os_arquivos_da_tela_e_nada_mais():
    cliente = TestClient(main.app)
    resposta = cliente.get("/sw.js")

    assert resposta.headers["content-type"].startswith("text/javascript")
    assert resposta.headers["cache-control"] == "no-cache"
    assert "__" not in resposta.text
    arquivos = _arquivos(resposta.text)
    pagina = cliente.get("/").text
    usados = re.findall(r'(?:src|href)="((?:js|css|icons)/[^"]+|manifest\.json)"', pagina)
    usados += [icone["src"] for icone in cliente.get("/manifest.json").json()["icons"]]
    # O service worker compara sem o ?v= (ver tests/js/tela-offline.test.js).
    assert {"/", *(f"/{arquivo.split('?')[0]}" for arquivo in usados)} <= set(arquivos)
    # Um arquivo que faltasse impediria a instalacao inteira.
    assert all(cliente.get(arquivo).status_code == 200 for arquivo in arquivos)
    assert not {"/sw.js", "/index.html", "/ws", "/painel", "/chat", "/health"} & set(arquivos)


def test_versao_muda_quando_qualquer_arquivo_da_tela_muda(tmp_path):
    (tmp_path / "js").mkdir()
    (tmp_path / "sw.js").write_text('"__VERSAO__"; const ARQUIVOS = ["__ARQUIVOS__"];', encoding="utf-8")
    (tmp_path / "index.html").write_text("a", encoding="utf-8")
    (tmp_path / "js" / "app.js").write_text("1", encoding="utf-8")
    montar = tela_offline.montar.__wrapped__

    antes = montar(tmp_path)
    assert montar(tmp_path) == antes
    assert _arquivos(antes) == ["/", "/js/app.js"]
    (tmp_path / "js" / "app.js").write_text("2", encoding="utf-8")
    assert montar(tmp_path) != antes


def test_todo_endereco_de_icone_leva_a_mesma_versao_e_o_servidor_entrega_com_e_sem_ela():
    cliente = TestClient(main.app)
    icones = re.findall(r'href="(icons/[^"]+)"', cliente.get("/").text)
    icones += [icone["src"] for icone in cliente.get("/manifest.json").json()["icons"]]
    assert len(icones) == 7
    assert len({icone.partition("?")[2] for icone in icones}) == 1
    for icone in icones:
        com, sem = cliente.get(f"/{icone}"), cliente.get(f"/{icone.split('?')[0]}")
        assert (com.status_code, com.headers["content-type"]) == (200, "image/png")
        assert com.content == sem.content


def test_o_globo_funciona_sem_internet_e_sem_placa_de_video():
    # Sem WebGL, o globo vira uma foto por estado: elas precisam estar na copia guardada no aparelho.
    arquivos = _arquivos(TestClient(main.app).get("/sw.js").text)
    roteiro = (main.DIRETORIO_FRONTEND / "js" / "globo.js").read_text(encoding="utf-8")
    estados = re.findall(r'"(\w+)"', re.search(r"static ESTADOS = \[(.*?)\]", roteiro).group(1))
    assert estados == ["ocioso", "ouvindo", "pensando", "falando"]
    assert {f"/globo/{estado}.webp" for estado in estados} <= set(arquivos)
    # Tudo o que ele usa sai da propria KORA.
    assert "http" not in roteiro


def test_a_tela_do_globo_nao_alarga_a_pagina_no_celular():
    # A tela do globo e maior que o palco: sem o corte, no celular a pagina fica mais larga que a tela.
    estilo = (main.DIRETORIO_FRONTEND / "css" / "globo.css").read_text(encoding="utf-8")
    assert ".hud { overflow-x: clip; }" in estilo


def test_navegador_sempre_confere_se_o_arquivo_mudou():
    cliente = TestClient(main.app)
    for endereco in ("/", "/js/app.js", "/css/styles.css"):
        inteiro = cliente.get(endereco)
        assert inteiro.headers["cache-control"] == "no-cache"
        igual = cliente.get(endereco, headers={"If-None-Match": inteiro.headers["etag"]})
        assert (igual.status_code, igual.headers["cache-control"]) == (304, "no-cache")


def test_o_site_nao_sabe_do_escritorio_3d():
    # O botao e a permissao da moldura so existem no aplicativo do computador (ver aplicativo/servidor.py).
    cliente = TestClient(main.app)
    for endereco in ("/", "/index.html"):
        pagina = cliente.get(endereco)
        assert pagina.content == (main.DIRETORIO_FRONTEND / "index.html").read_bytes()
        assert "content-security-policy" not in pagina.headers
    for nome in ("escritorio.js", "escritorio.css"):
        assert cliente.get(f"/aplicativo/{nome}").status_code == 404
    textos = [a.read_text(encoding="utf-8").lower() for a in main.DIRETORIO_FRONTEND.rglob("*") if a.suffix in (".js", ".css", ".html")]
    assert not any("escritorio" in texto or ":8050" in texto for texto in [*textos, cliente.get("/sw.js").text])
