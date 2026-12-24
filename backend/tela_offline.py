"""Monta o service worker com a lista de arquivos da tela e uma versao que muda junto com eles.

A versao sai do conteudo dos arquivos: cada publicacao que muda a tela gera um
cache novo, e o antigo e apagado. A lista sai da pasta, entao um arquivo novo
da tela entra sozinho.
"""

import functools
import hashlib
import json
from pathlib import Path

from fastapi.staticfiles import StaticFiles

# O navegador guarda, mas confere com o servidor antes de usar. Sem isso, ele supoe que um
# arquivo antigo continua valendo e mostra a tela velha depois de uma publicacao.
CABECALHOS = {"Cache-Control": "no-cache"}


class ArquivosDaTela(StaticFiles):
    def file_response(self, *args, **kwargs):
        resposta = super().file_response(*args, **kwargs)
        resposta.headers.update(CABECALHOS)
        return resposta


def _arquivos(pasta: Path) -> list[Path]:
    return sorted(
        arquivo
        for arquivo in pasta.rglob("*")
        if arquivo.is_file() and arquivo.name != "sw.js" and not arquivo.name.startswith(".")
    )


@functools.lru_cache
def montar(pasta: Path) -> str:
    modelo = (pasta / "sw.js").read_text(encoding="utf-8")
    resumo = hashlib.sha256(modelo.encode("utf-8"))
    enderecos = []
    for arquivo in _arquivos(pasta):
        endereco = f"/{arquivo.relative_to(pasta).as_posix()}"
        # A pagina e guardada so como "/", que e o endereco que o app abre.
        enderecos.append("/" if endereco == "/index.html" else endereco)
        resumo.update(endereco.encode("utf-8") + b"\0" + arquivo.read_bytes() + b"\0")
    return modelo.replace("__VERSAO__", resumo.hexdigest()[:16]).replace('["__ARQUIVOS__"]', json.dumps(enderecos))
