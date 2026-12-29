"""Imita o Claude Code em -p com stream-json: so a biblioteca padrao, sem internet e sem nada da KORA.

Uso: python claude_falso.py ROTEIRO.json [argumentos do Claude Code]. O roteiro diz o que ele faz, em ordem:
{"passos": [{"texto": "..."}, {"ferramenta": "ler_nota", "args": {}}, {"espera": 1}, {"evento": {}}, {"lixo": "..."},
{"cai": 1}], "inicio": {}, "fim": {}, "diario": "arquivo"}. No diario fica o que ele recebeu.
"""

import json
import os
import sys
import time
import urllib.request

ROTEIRO = json.load(open(sys.argv[1], encoding="utf-8"))
ARGS = sys.argv[2:]
DIARIO = {"args": ARGS, "ambiente": dict(os.environ), "pasta": os.getcwd(), "resultados": []}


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
DIARIO["entrada"] = sys.stdin.buffer.read().decode("utf-8")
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
inicio = {"tools": nomes, "mcp_servers": [{"name": "kora", "status": "connected"}], "apiKeySource": "none", "model": "falso"}
mostrar(type="system", subtype="init", **{**inicio, **ROTEIRO.get("inicio", {})})
mostrar(type="rate_limit_event", rate_limit_info={"status": "allowed", "resetsAt": time.time() + 3600})

texto = ""
for passo in ROTEIRO["passos"]:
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
            chamada = {"name": passo["ferramenta"], "arguments": passo["args"]}
            volta = pedir("tools/call", chamada, repetir=vez > 0)["result"]
            DIARIO["resultados"].append(json.loads(volta["content"][0]["text"]))
        anotar()
        texto = ""
    elif "espera" in passo:
        time.sleep(passo["espera"])
    elif "evento" in passo:
        mostrar(**passo["evento"])
    elif "lixo" in passo:
        print(passo["lixo"], flush=True)
    elif "cai" in passo:
        os._exit(passo["cai"])

fim = {"subtype": "success", "is_error": False, "result": texto, "num_turns": 1, "permission_denials": [], "ttft_ms": 10}
fim["usage"] = {"input_tokens": 5, "output_tokens": 7}
mostrar(type="result", **{**fim, **ROTEIRO.get("fim", {})})
