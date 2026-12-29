"""Imita o Claude Code em -p com stream-json nas duas pontas: so a biblioteca padrao, sem internet e sem nada da KORA.

Como o de verdade: aberto, liga-se a porta e espera calado; a cada mensagem, mostra o init, trabalha e da o result.
Le o roteiro de novo a cada mensagem.

Uso: python claude_falso.py ROTEIRO.json [argumentos do Claude Code]. O roteiro diz o que ele faz, em ordem:
{"passos": [{"texto": "..."}, {"ferramenta": "ler_nota", "args": {}}, {"espera": 1}, {"evento": {}}, {"lixo": "..."},
{"cai": 1}, {"calado": "ler_nota", "args": {}} (chama sem anunciar; com "solto", sem esperar)], "inicio": {}, "fim": {},
"depois": [passos sem ninguem pedir], "diario": "arquivo", "teimoso": true (nao sai nem
quando a entrada fecha)}. No diario fica o que ele recebeu.
"""

import json
import os
import sys
import threading
import time
import urllib.request


def ler_roteiro():
    with open(sys.argv[1], encoding="utf-8") as arquivo:
        return json.load(arquivo)


ROTEIRO = ler_roteiro()
ARGS = sys.argv[2:]
DIARIO = {"args": ARGS, "ambiente": dict(os.environ), "pasta": os.getcwd(), "pid": os.getpid()}
DIARIO |= {"resultados": [], "crus": [], "mensagens": []}


def valor(opcao):
    return ARGS[ARGS.index(opcao) + 1]


def mostrar(**evento):
    sys.stdout.write(json.dumps({**evento, "session_id": "s", "uuid": "u"}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def anotar():
    if ROTEIRO.get("diario"):
        with open(ROTEIRO["diario"], "w", encoding="utf-8") as arquivo:
            json.dump(DIARIO, arquivo)


if "--version" in ARGS:
    print("2.1.358 (Claude Code)")
    sys.exit()

sys.stdout.reconfigure(encoding="utf-8")
DIARIO["instrucao"] = open(valor("--system-prompt-file"), encoding="utf-8").read()
SERVIDOR = json.load(open(valor("--mcp-config"), encoding="utf-8"))["mcpServers"]["kora"]
numero = 0


def pedir(metodo, parametros=None, repetir=False, aviso=False):
    global numero
    numero += 0 if repetir else 1
    corpo = {"jsonrpc": "2.0", "method": metodo, "params": parametros or {}, **({} if aviso else {"id": numero})}
    cabecalhos = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **SERVIDOR["headers"]}
    pedido = urllib.request.Request(SERVIDOR["url"], json.dumps(corpo).encode(), cabecalhos)
    # Sem proxy: o endereco e deste computador.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(pedido, timeout=60) as resposta:
        return json.loads(resposta.read() or b"null")


pedir("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "falso", "version": "1"}})
pedir("notifications/initialized", aviso=True)
DIARIO["ferramentas"] = pedir("tools/list")["result"]["tools"]
anotar()
nomes = [f"mcp__kora__{ferramenta['name']}" for ferramenta in DIARIO["ferramentas"]]


def chamar(passo, nome, repetir=False):
    volta = pedir("tools/call", {"name": nome, "arguments": passo["args"]}, repetir=repetir)["result"]
    DIARIO["crus"].append(volta["content"][0]["text"])
    DIARIO["resultados"].append(json.loads(volta["content"][0]["text"]))
    anotar()


def fazer(passos):
    texto = ""
    for passo in passos:
        if "texto" in passo:
            texto += passo["texto"]
            for palavra in passo["texto"].split(" "):
                delta = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": palavra}}
                mostrar(type="stream_event", event=delta, parent_tool_use_id=None)
            mostrar(type="assistant", message={"content": [{"type": "text", "text": passo["texto"]}]}, parent_tool_use_id=None)
        elif "ferramenta" in passo:
            uso = {"type": "tool_use", "id": f"t{numero}", "name": f"mcp__kora__{passo['ferramenta']}", "input": passo["args"]}
            mostrar(type="assistant", message={"content": [uso]}, parent_tool_use_id=None)
            for vez in range(passo.get("vezes", 1)):
                chamar(passo, passo["ferramenta"], repetir=vez > 0)
            texto = ""
        elif "calado" in passo:
            tarefa = threading.Thread(target=chamar, args=(passo, passo["calado"], passo.get("repetir", False)))
            tarefa.start()
            if not passo.get("solto"):
                tarefa.join()
        elif "espera" in passo:
            time.sleep(passo["espera"])
        elif "evento" in passo:
            mostrar(**passo["evento"])
        elif "lixo" in passo:
            print(passo["lixo"], flush=True)
        elif "cai" in passo:
            os._exit(passo["cai"])
    return texto


for linha in sys.stdin.buffer:
    ROTEIRO = ler_roteiro()
    mensagem = json.loads(linha)
    DIARIO["mensagens"].append(mensagem)
    DIARIO["entrada"] = mensagem["message"]["content"]
    anotar()
    inicio = {"tools": nomes, "mcp_servers": [{"name": "kora", "status": "connected"}], "apiKeySource": "none", "model": "falso"}
    mostrar(type="system", subtype="init", **{**inicio, **ROTEIRO.get("inicio", {})})
    mostrar(type="rate_limit_event", rate_limit_info={"status": "allowed", "resetsAt": time.time() + 3600})
    texto = fazer(ROTEIRO["passos"])
    fim = {"subtype": "success", "is_error": False, "result": texto, "num_turns": 1, "permission_denials": [], "ttft_ms": 10}
    fim["usage"] = {"input_tokens": 5, "output_tokens": 7}
    mostrar(type="result", **{**fim, **ROTEIRO.get("fim", {})})
    if ROTEIRO.get("depois"):
        threading.Thread(target=fazer, args=(ROTEIRO["depois"],), daemon=True).start()

if ROTEIRO.get("teimoso"):
    time.sleep(120)
