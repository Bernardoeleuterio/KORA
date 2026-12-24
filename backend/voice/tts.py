"""Sintese de voz (Text-to-Speech) via edge-tts."""

import re

import edge_tts

VOZ_PADRAO = "pt-BR-FranciscaNeural"
FALA_SEM_TEXTO = "Veja a resposta na tela."

# Frase curta demais acaba antes de a seguinte ficar pronta; longa demais
# atrasa o comeco da fala. O tempo de sintese quase nao muda ate ~200 caracteres.
MINIMO_POR_FRASE = 40
MAXIMO_POR_FRASE = 180

# O edge-tts devolve mp3 de taxa fixa (24 kHz, 48 kbps): quadros de 24 ms com 144 bytes.
BYTES_POR_QUADRO = 144

_ABREVIACOES = frozenset(
    "dr dra drs sr sra srs sras srta prof profa profª av eng enga engª exmo exma núm num pág pag págs tel ex obs "
    "art cap vol fig séc aprox gov dep gen cel cia vs".split()
)
_FIM_DE_FRASE = re.compile(r"""[.!?…]+["'”’»)\]]*\s+""")


def limpar_para_fala(texto: str) -> str:
    """Tira a marcacao do Markdown, que seria lida em voz alta como simbolos."""
    texto = re.sub(r"```.*?(```|\Z)", " (veja na tela) ", texto, flags=re.DOTALL)
    texto = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"https?://\S+", "link", texto)
    texto = re.sub(r"^[ \t:|-]*-{3,}[ \t:|-]*$", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"^[ \t]*(#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+)", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"\*\*|~~|`|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", texto)
    return texto.replace("|", ", ").strip()


def _termina_frase(linha: str, corte: re.Match) -> bool:
    if linha[corte.end() : corte.end() + 1].islower():
        return False  # "etc. e", "p. ex. isto", "Bem... vamos"
    if not re.match(r"\.(?!\.)", corte.group()):
        return True
    palavra = re.search(r"\S*$", linha[: corte.start()]).group().lstrip("(\"'“‘[").lower()
    # Letra sozinha e inicial ("J. Silva"); numero curto pode ser item de lista ("1. Comprar").
    return palavra not in _ABREVIACOES and not re.fullmatch(r"(.*\W)?[^\W\d]|\d{1,2}", palavra)


def _cortar_frase_longa(frase: str) -> list[str]:
    pedacos = []
    while len(frase) > MAXIMO_POR_FRASE:
        # Deixa sempre um resto que nao seja curto demais.
        inicio = frase[: min(MAXIMO_POR_FRASE, len(frase) - MINIMO_POR_FRASE)]
        corte = max(inicio.rfind(sinal) + 1 for sinal in (", ", "; ", ": "))
        if corte < MINIMO_POR_FRASE:
            corte = inicio.rfind(" ")
        if corte < MINIMO_POR_FRASE:
            corte = len(inicio)
        pedacos.append(frase[:corte].strip())
        frase = frase[corte:].strip()
    return [*pedacos, frase]


def dividir_em_frases(texto: str) -> list[str]:
    """Limpa o texto e o divide em frases para sintetizar uma a uma. Sempre devolve ao menos uma."""
    pedacos = []
    for linha in limpar_para_fala(texto).splitlines():
        linha = re.sub(r"\s+", " ", linha).strip(" ,")
        inicio = 0
        partes = []
        for corte in _FIM_DE_FRASE.finditer(linha):
            if _termina_frase(linha, corte):
                partes.append(linha[inicio : corte.end()].strip())
                inicio = corte.end()
        partes.append(linha[inicio:])
        for parte in partes:
            # So emoji ou pontuacao: o servico nao devolve audio e daria erro.
            if any(caractere.isalnum() for caractere in parte):
                # Titulos e itens de lista costumam vir sem ponto e soariam emendados.
                pontuada = re.search(r"""[.!?…:;,]["'”’»)\]]*$""", parte)
                pedacos.extend(_cortar_frase_longa(parte if pontuada else f"{parte}."))

    frases = []
    for pedaco in pedacos:
        if frases and len(frases[-1]) < MINIMO_POR_FRASE:
            frases[-1] += f" {pedaco}"
        else:
            frases.append(pedaco)
    return frases or [FALA_SEM_TEXTO]


def _tirar_silencio_final(audio: bytes) -> bytes:
    """Corta os ~0,7 s de silencio que o servico poe no fim, que somariam 1 s de pausa entre as frases.

    Silencio digital vira uma sequencia de quadros iguais (o ultimo de todos sai
    diferente); fala nunca se repete assim, entao nada e cortado se o servico mudar.
    """
    quadros = [audio[i : i + BYTES_POR_QUADRO] for i in range(0, len(audio), BYTES_POR_QUADRO)]
    if len(quadros) < 3 or quadros[-2] != quadros[-3]:
        return audio
    fim = len(quadros) - 1
    while fim and quadros[fim - 1] == quadros[-2]:
        fim -= 1
    return b"".join(quadros[:fim])


async def sintetizar(texto: str, voz: str = VOZ_PADRAO) -> bytes:
    """Gera audio (mp3) a partir de um texto, usando a voz do edge-tts informada."""
    return await sintetizar_frase(limpar_para_fala(texto) or FALA_SEM_TEXTO, voz)


async def sintetizar_frase(frase: str, voz: str = VOZ_PADRAO) -> bytes:
    """Gera audio (mp3) de um texto ja limpo (ver dividir_em_frases), sem o silencio do fim."""
    comunicador = edge_tts.Communicate(frase, voz)
    pedacos = bytearray()
    async for chunk in comunicador.stream():
        if chunk["type"] == "audio":
            pedacos.extend(chunk["data"])
    return _tirar_silencio_final(bytes(pedacos))
