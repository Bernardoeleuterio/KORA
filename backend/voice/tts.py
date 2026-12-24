"""Sintese de voz (Text-to-Speech) via edge-tts."""

import re

import edge_tts

VOZ_PADRAO = "pt-BR-FranciscaNeural"


def limpar_para_fala(texto: str) -> str:
    """Tira a marcacao do Markdown, que seria lida em voz alta como simbolos."""
    texto = re.sub(r"```.*?(```|\Z)", " (veja na tela) ", texto, flags=re.DOTALL)
    texto = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"https?://\S+", "link", texto)
    texto = re.sub(r"^[ \t:|-]*-{3,}[ \t:|-]*$", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"^[ \t]*(#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+)", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"\*\*|~~|`|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", texto)
    return texto.replace("|", ", ").strip()


async def sintetizar(texto: str, voz: str = VOZ_PADRAO) -> bytes:
    """Gera audio (mp3) a partir de um texto, usando a voz do edge-tts informada."""
    comunicador = edge_tts.Communicate(limpar_para_fala(texto) or "Veja a resposta na tela.", voz)
    pedacos = bytearray()
    async for chunk in comunicador.stream():
        if chunk["type"] == "audio":
            pedacos.extend(chunk["data"])
    return bytes(pedacos)
