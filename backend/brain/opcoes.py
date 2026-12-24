"""Botoes de resposta: opcoes curtas que a tela mostra embaixo de uma pergunta da KORA.

As opcoes sao lidas da propria resposta do Gemini, entao cada turno tem as suas.
"""

import re
import unicodedata

NOME_DA_FERRAMENTA = "mostrar_opcoes"
MIN_OPCOES = 2
MAX_OPCOES = 4
MAX_CARACTERES = 60


def mostrar_opcoes(opcoes: list[str]) -> dict:
    """Mostra botoes de resposta embaixo da pergunta que voce vai fazer ao usuario neste turno.

    Use so quando voce precisa da resposta para continuar e ela e uma escolha
    clara entre poucas opcoes (ex: qual de duas provas). Nao use em toda
    resposta, em perguntas abertas, para sugerir proximos passos, nem para pedir
    confirmacao antes de alterar algo: o sistema ja cuida disso.
    Depois de chamar, escreva a pergunta completa na resposta.

    Args:
        opcoes: de 2 a 4 respostas diferentes, com poucas palavras cada, como o usuario diria, sem Markdown.
    """
    limpas = _limpar(opcoes)
    if not MIN_OPCOES <= len(limpas) <= MAX_OPCOES or any(len(opcao) > MAX_CARACTERES for opcao in limpas):
        return {
            "aviso": f"Nenhum botao sera mostrado: precisam ser de {MIN_OPCOES} a {MAX_OPCOES} opcoes diferentes, "
            f"com ate {MAX_CARACTERES} letras cada. Faca a pergunta so em palavras, sem falar em botoes."
        }
    return {
        "opcoes": limpas,
        "aviso": "Os botoes vao aparecer embaixo da sua resposta. Agora escreva a resposta, terminando com a pergunta "
        "completa em uma frase que cite as opcoes: ela pode ser so ouvida. Nao fale dos botoes.",
    }


def _limpar(opcoes: list[str]) -> list[str]:
    """Deixa cada opcao em uma linha de texto puro e tira as vazias e as repetidas."""
    diferentes: dict[str, str] = {}
    for opcao in opcoes:
        # Cc e Cf: controles e caracteres invisiveis, que esconderiam texto ou fariam ler outra coisa.
        visivel = "".join(
            " " if letra.isspace() else letra
            for letra in opcao
            if letra.isspace() or unicodedata.category(letra) not in ("Cc", "Cf")
        )
        limpa = re.sub(r"^(\*\*|`)(.+)\1$", r"\2", " ".join(visivel.split())).strip()
        if limpa:
            diferentes.setdefault(limpa.casefold(), limpa)
    return list(diferentes.values())


def ler(resposta) -> tuple[str | None, list[str]]:
    """O texto e as opcoes de uma resposta do Gemini. Havendo opcoes, o texto sempre traz uma pergunta."""
    conteudos = getattr(resposta, "automatic_function_calling_history", None) or []
    opcoes: list[str] = []
    texto_da_chamada = ""
    for chamada, retorno in zip(conteudos, conteudos[1:]):
        for parte in retorno.parts or []:
            if not parte.function_response or parte.function_response.name != NOME_DA_FERRAMENTA:
                continue
            resultado = (parte.function_response.response or {}).get("result")
            if isinstance(resultado, dict) and "opcoes" in resultado:
                opcoes = resultado["opcoes"]
                texto_da_chamada = "".join(p.text for p in chamada.parts or [] if p.text and not p.thought).strip()

    texto = resposta.text
    if not opcoes or "?" in (texto or ""):
        return texto, opcoes
    # O modelo pode escrever a pergunta junto da chamada, e resposta.text so tem o que veio depois dela.
    texto = "\n\n".join(filter(None, [texto_da_chamada, texto]))
    if "?" not in texto:
        pergunta = f"Qual destas: {', '.join(opcoes[:-1])} ou {opcoes[-1]}?"
        texto = "\n\n".join(filter(None, [texto, pergunta]))
    return texto, opcoes
