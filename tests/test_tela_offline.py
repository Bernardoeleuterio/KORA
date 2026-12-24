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
    assert {"/", *(f"/{arquivo}" for arquivo in usados)} <= set(arquivos)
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


def test_navegador_sempre_confere_se_o_arquivo_mudou():
    cliente = TestClient(main.app)
    for endereco in ("/", "/js/app.js", "/css/styles.css"):
        inteiro = cliente.get(endereco)
        assert inteiro.headers["cache-control"] == "no-cache"
        igual = cliente.get(endereco, headers={"If-None-Match": inteiro.headers["etag"]})
        assert (igual.status_code, igual.headers["cache-control"]) == (304, "no-cache")
