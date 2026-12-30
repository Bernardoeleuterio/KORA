"""Configuracoes centrais do KORA, carregadas a partir de variaveis de ambiente."""

import os

from dotenv import load_dotenv

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")

# Quem responde quando o modelo principal falha, em ordem (ver brain/modelos.py).
# Nome com barra e do OpenRouter; sem barra, do Gemini, com todas as ferramentas.
MODELOS_RESERVA = [
    nome.strip()
    for nome in os.getenv("MODELOS_RESERVA", "gemini-3.5-flash-lite,gemini-3.8-flash,openrouter/free").split(",")
    if nome.strip()
]

# Chave do Tavily, que faz as buscas da pesquisa na web (ver brain/pesquisa.py). Vazia: a pesquisa nem aparece.
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()

# Modelo local, o ultimo da fila. So funciona com a KORA rodando no mesmo
# computador (ou rede) do Ollama. Vazio desliga.
OLLAMA_URL = os.getenv("OLLAMA_URL", "").strip()
OLLAMA_MODELO = os.getenv("OLLAMA_MODELO", "").strip() or "llama3.2"

# "sim" deixa o OpenRouter ler notas e agenda. Desligado por padrao: o modelo gratuito e
# escolhido la na hora, e nao da para saber o que ele guarda. O Ollama, local, sempre le.
RESERVA_LE_NOTAS = os.getenv("RESERVA_LE_NOTAS", "nao").strip().lower() in ("sim", "1", "true")

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO = os.getenv("GITHUB_REPO", "")
OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", "")
KORA_ACCESS_TOKEN = os.getenv("KORA_ACCESS_TOKEN", "")
PORT = int(os.getenv("PORT", "8000"))

# De quais enderecos da para entrar com Face ID ou digital (ver entrada.py), separados por virgula. No
# Render, o do proprio site, que ele informa sozinho; localhost so vale fora de la. Nunca o cabecalho Host.
KORA_ENTRADA_ORIGENS = [
    origem.strip().rstrip("/")
    for origem in (
        os.getenv("KORA_ENTRADA_ORIGENS", "")
        or (os.getenv("RENDER_EXTERNAL_URL", "") if os.getenv("RENDER") else f"http://localhost:{PORT}")
    ).split(",")
    if origem.strip()
]

# Nome do Vault no app do Obsidian, para a tela abrir as notas com um clique.
# Vazio: mostra o nome da nota sem link.
OBSIDIAN_VAULT_NOME = os.getenv("OBSIDIAN_VAULT_NOME", "Meu-Vault-Obsidian")

# Primeiro nome, para a saudacao da tela. Vazio: a tela so diz "Bom dia".
NOME_USUARIO = os.getenv("NOME_USUARIO", "Bernardo").strip()

# Pastas do Vault que o assistente nunca le, escreve, lista ou inclui em
# buscas (nem sequer aparecem como existentes). Lista separada por virgulas.
VAULT_PASTAS_BLOQUEADAS = [
    pasta.strip() for pasta in os.getenv("VAULT_PASTAS_BLOQUEADAS", "Pessoal").split(",") if pasta.strip()
]

# Arquivo SQLite com o historico de conversa entre sessoes. Em producao no
# Render (disco nao persistente), esse arquivo e perdido a cada cold start
# — assim como o Vault, so que sem um "GitHub" para recuperar depois. Migrar
# para armazenamento persistente e um passo futuro se isso for um problema.
HISTORICO_DB_PATH = os.getenv("HISTORICO_DB_PATH", "kora_historico.db")

# Arquivo SQLite com o indice da busca nas notas. Em producao o disco nao e
# persistente: os pedacos das notas sao refeitos na hora e os vetores voltam
# do INDICE_BRANCH.
INDICE_SEMANTICO_DB_PATH = os.getenv("INDICE_SEMANTICO_DB_PATH", "kora_indice_semantico.db")

# Branch do repositorio do Vault onde os vetores da busca ficam guardados. E
# sobrescrito a cada envio, entao nunca pode ser o das notas. Vazio desliga.
INDICE_BRANCH = os.getenv("INDICE_BRANCH", "kora-indice").strip()

# Notas fora da busca por conteudo/significado, por padrao de caminho (ex:
# "Vagas/*"), separados por virgula. Diferente das pastas bloqueadas, a KORA
# ainda pode ler e escrever nelas.
INDICE_EXCLUIR = [
    padrao.strip()
    for padrao in os.getenv("INDICE_EXCLUIR", "Diario/Briefing-*,Templates/*,Memoria/Lembretes.md,Memoria/Rotinas.md").split(",")
    if padrao.strip()
]

# Credenciais OAuth do Google Agenda (Etapa 19). GOOGLE_CLIENT_ID/SECRET vem
# da credencial "Desktop app" criada no Google Cloud Console; GOOGLE_REFRESH_TOKEN
# e gerado uma unica vez pelo scripts/autorizar_google_agenda.py (autorizacao
# manual pelo navegador) e depois reutilizado pelo backend sem interacao, do
# mesmo jeito que o GITHUB_TOKEN (Etapa 14).
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REFRESH_TOKEN = os.getenv("GOOGLE_REFRESH_TOKEN", "")

# Onde ver o clima do resumo do dia, em graus decimais. So no ambiente: o repositorio e publico.
# Sem as duas, o resumo simplesmente nao mostra clima.
KORA_CLIMA_LATITUDE = os.getenv("KORA_CLIMA_LATITUDE", "").strip()
KORA_CLIMA_LONGITUDE = os.getenv("KORA_CLIMA_LONGITUDE", "").strip()

# Modo piloto: abrir aplicativos e sites e controlar a midia do PC onde a KORA roda (ver brain/piloto.py).
KORA_PILOTO = os.getenv("KORA_PILOTO", "nao").strip().lower() == "sim"
# Aplicativos que ela pode abrir, no formato "nome=caminho;nome=caminho". So no ambiente: o repositorio e publico.
KORA_PILOTO_APPS = os.getenv("KORA_PILOTO_APPS", "")

# Agentes locais: mandar tarefas ao Claude Code e ao Antigravity deste PC (ver brain/agentes.py).
KORA_AGENTES = os.getenv("KORA_AGENTES", "nao").strip().lower() == "sim"
# Projetos em que eles podem trabalhar, "nome=caminho;nome=caminho". So no ambiente: o repositorio e publico.
KORA_AGENTES_PASTAS = os.getenv("KORA_AGENTES_PASTAS", "")
# Onde ficam as copias de cada tarefa. Vazio: a pasta KORA\agentes dos dados de programas do usuario.
KORA_AGENTES_COPIAS = os.getenv("KORA_AGENTES_COPIAS", "").strip()
# A pasta do Seguranca, que vigia os agentes (ver brain/agentes_programas.py). Vazio: a pasta escritorio3d deste projeto.
# Sem ele nesta pasta, nenhum agente trabalha.
KORA_SEGURANCA = os.getenv("KORA_SEGURANCA", "").strip()

# Levar um projeto de um computador para o outro pelo GitHub, nas pastas de KORA_AGENTES_PASTAS (ver brain/projetos.py).
KORA_PROJETOS = os.getenv("KORA_PROJETOS", "nao").strip().lower() == "sim"

# O cerebro escolhido no aplicativo do computador (ver brain/cerebros.py): fica so neste PC, fora do projeto.
KORA_CEREBRO_ARQUIVO = os.getenv("KORA_CEREBRO_ARQUIVO", "").strip() or os.path.join(
    os.getenv("LOCALAPPDATA") or os.path.expanduser("~"), "KORA", "cerebro.json"
)
# Libera o Claude no seletor do aplicativo. Cada mensagem gasta o limite do plano do dono.
KORA_CEREBRO_CLAUDE = os.getenv("KORA_CEREBRO_CLAUDE", "nao").strip().lower() == "sim"

# Conectores MCP (ver brain/conectores.py), em JSON: na variavel (site) ou no arquivo, que o git
# ignora (PC). Sem nenhum dos dois, desligado.
KORA_CONECTORES = os.getenv("KORA_CONECTORES", "").strip()
KORA_CONECTORES_ARQUIVO = os.getenv("KORA_CONECTORES_ARQUIVO", "").strip() or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "conectores.json"
)
