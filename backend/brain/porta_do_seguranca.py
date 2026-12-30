"""Gancho PreToolUse do Claude que a KORA chama: passa cada ferramenta pelo Seguranca do dono.

Roda em um Python separado, com a pasta do Seguranca como argumento (ver agentes_programas.ajustes_do_claude). As regras
sao as de la, sem mudar nada. So muda o que acontece quando ele falha ou demora: na conversa do dono ele se cala, porque
ha as permissoes normais e o dono na frente; aqui ninguem esta olhando, entao a acao e barrada (codigo 2).
Quando ele pede o "sim", tambem nada e feito: nestas tarefas ninguem responde (--permission-prompts none).
"""

import os
import sys

BARRADO = "O Seguranca nao conseguiu conferir esta acao, entao ela foi barrada e nao foi feita."


def barrar():
    os.write(2, BARRADO.encode("ascii"))
    os._exit(2)


def vigiar(pasta):
    sys.path.append(pasta)
    import seguranca

    anotar = seguranca._falhou

    def falhou(*args, **quem):
        try:
            anotar(*args, **quem)
        finally:
            barrar()

    seguranca._falhou = falhou
    seguranca.porta()


if __name__ == "__main__":
    try:
        vigiar(sys.argv[1])
    except BaseException:
        barrar()
