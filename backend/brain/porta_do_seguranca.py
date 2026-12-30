"""Gancho PreToolUse do Claude que a KORA chama: passa cada ferramenta pelo Seguranca do dono.

Roda em um Python separado, com a pasta do Seguranca e a pasta das marcas como argumentos (ver
agentes_programas.ajustes_do_claude). As regras sao as de la, sem mudar nada. So muda o que acontece quando ele falha ou
demora: na conversa do dono ele se cala, porque ha as permissoes normais e o dono na frente; aqui ninguem esta olhando,
entao a acao e barrada (codigo 2). Quando ele pede o "sim", tambem nada e feito: nestas tarefas ninguem responde
(--permission-prompts none).

O Claude trata como "sem objecao" toda resposta que ele nao entende. Por isso a resposta do Seguranca nao vai direto: ela
e guardada, conferida e escrita de novo; o que nao for silencio nem um pedido de "sim" bem formado barra a acao.
"""

import json
import os
import sys
import time

BARRADO = "O Seguranca nao conseguiu conferir esta acao, entao ela foi barrada e nao foi feita."
CONFERIDA, BARRADA = "conferida", "barrada"
_sair = os._exit


def marcar(como):
    """Um arquivo vazio por acao: e assim que a KORA sabe, no fim, que o gancho rodou mesmo."""
    nome = f"{como}-{os.getpid()}-{time.time_ns()}"
    os.close(os.open(os.path.join(sys.argv[2], nome), os.O_CREAT | os.O_EXCL | os.O_WRONLY))


def barrar(*_):
    try:
        marcar(BARRADA)
    except BaseException:
        pass  # Sem a marca, a KORA conta a tarefa como nao vigiada: continua sendo o lado seguro.
    try:
        os.write(2, BARRADO.encode("ascii"))
    finally:
        _sair(2)


def perguntar(pasta):
    """O que o Seguranca escreveu, por qualquer caminho: nada chega ao Claude sem passar por `conferir`."""
    guardado = os.path.join(sys.argv[2], f"resposta-{os.getpid()}-{time.time_ns()}")
    # O_TEMPORARY: o Windows apaga o arquivo quando este processo acaba.
    arquivo = os.open(guardado, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_BINARY | os.O_TEMPORARY)
    os.dup2(arquivo, 1)
    sys.path.append(pasta)
    import seguranca

    anotar = seguranca._falhou

    def falhou(*args, **quem):
        try:
            anotar(*args, **quem)
        finally:
            barrar()

    seguranca._falhou = falhou
    # Sair no meio, sem responder, seria lido como "sem objecao".
    os._exit = barrar
    seguranca.porta()
    sys.stdout.flush()
    os.lseek(arquivo, 0, os.SEEK_SET)
    partes = []
    while parte := os.read(arquivo, 65536):
        partes.append(parte)
    return b"".join(partes).decode("utf-8")


def conferir(texto):
    """"" ou o pedido de "sim", escrito de novo so com o que o Claude precisa. Qualquer outra coisa vira erro."""
    if not texto.strip():
        return ""
    decisao = json.loads(texto)["hookSpecificOutput"]
    motivo = decisao.get("permissionDecisionReason", "")
    if (
        decisao["hookEventName"] != "PreToolUse"
        or decisao["permissionDecision"] not in ("ask", "deny")
        or not isinstance(motivo, str)
    ):
        raise ValueError("resposta desconhecida")
    limpa = {
        "hookEventName": "PreToolUse",
        "permissionDecision": decisao["permissionDecision"],
        "permissionDecisionReason": motivo,
    }
    return json.dumps({"hookSpecificOutput": limpa})


def vigiar(pasta):
    verdadeira = os.dup(1)
    resposta = conferir(perguntar(pasta)).encode("ascii")
    marcar(CONFERIDA)
    while resposta:
        resposta = resposta[os.write(verdadeira, resposta) :]
    _sair(0)


if __name__ == "__main__":
    try:
        vigiar(sys.argv[1])
    except BaseException:
        barrar()
