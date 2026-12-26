"""Descreve, para mostrar na tela, o que a KORA fez com as ferramentas em uma resposta."""

from urllib.parse import quote

from backend import config
from backend.brain import agentes, conectores, confirmacao, conversas, lembretes, opcoes, piloto, projetos, rotinas

MAX_NOTAS_POR_BUSCA = 5


def _acao(icone: str, texto: str, nota: str | None = None) -> dict:
    acao = {"icone": icone, "texto": texto}
    if nota and config.OBSIDIAN_VAULT_NOME:
        cofre = quote(config.OBSIDIAN_VAULT_NOME, safe="")
        acao["link"] = f"obsidian://open?vault={cofre}&file={quote(nota.removesuffix('.md'), safe='')}"
    return acao


def descrever(nome: str, args: dict, resultado: object) -> list[dict]:
    if isinstance(resultado, dict) and resultado.get("situacao") == confirmacao.AGUARDANDO:
        # Nada foi feito: o pedido aparece a parte, com os botoes.
        return []
    if confirmacao.foi_recusada(resultado):
        return []
    caminho = str(args.get("caminho_relativo", ""))
    nome_da_nota = caminho.removesuffix(".md")
    if nome == "ler_nota":
        return [_acao("📖", f"Leu {nome_da_nota}", caminho)]
    if nome == "ler_secao_da_nota":
        return [_acao("📖", f"Leu {nome_da_nota} › {args.get('secao', '')}", caminho)]
    if nome == "criar_ou_editar_nota":
        return [_acao("✏️", f"Salvou {nome_da_nota}", caminho)]
    if nome == "buscar_notas_por_significado" and isinstance(resultado, list):
        # Os trechos dessas notas vao para o modelo: sao a fonte da resposta.
        notas = list(dict.fromkeys(r["caminho"] for r in resultado if isinstance(r, dict) and "caminho" in r))
        if notas:
            return [_acao("🔎", f"Consultou {n.removesuffix('.md')}", n) for n in notas[:MAX_NOTAS_POR_BUSCA]]
    if nome.startswith("buscar_notas_"):
        return [_acao("🔎", f"Buscou “{args.get('termo') or args.get('consulta') or ''}” nas notas")]
    if nome in ("listar_notas", "listar_pasta"):
        return [_acao("🗂️", f"Listou {args.get('subpasta') or 'as notas'}")]
    if nome == "listar_eventos_agenda":
        return [_acao("📅", "Consultou a agenda")]
    if nome == "ver_resumo_do_dia":
        return [_acao("☀️", "Montou o resumo do dia")]
    if nome == "_guardar_conversa" and isinstance(resultado, dict):
        return [_acao("📝", "Guardou o resumo da conversa", resultado["guardado_em"])]
    if nome == "retomar_conversa":
        if isinstance(resultado, dict) and (dia := resultado.get("dia")):
            return [_acao("🕘", f"Releu o resumo da conversa de {dia[8:]}/{dia[5:7]}", f"{conversas.PASTA}/{dia}.md")]
        return []
    if nome == "ver_conversa_de_hoje":
        return [_acao("🕘", "Releu a conversa de hoje")]
    if nome == "criar_evento_agenda":
        junto = isinstance(resultado, dict) and resultado.get("conflitos")
        return [_acao("📅", f"Criou o evento {args.get('titulo', '')}{', junto com outro compromisso' if junto else ''}")]
    if nome == "mudar_evento_agenda" and isinstance(resultado, dict):
        return [_acao("📅", f"Mudou o evento {resultado['antes']['titulo']} {resultado['mudanca']}")]
    if nome == "buscar_horarios_livres":
        return [_acao("📅", "Procurou horários livres na agenda")]
    if nome == "remover_evento_agenda":
        return [_acao("🗑️", "Removeu um evento da agenda")]
    if nome == "ver_ultimas_mudancas":
        return [_acao("🕘", "Consultou as últimas mudanças")]
    if nome in ("desfazer_ultima_mudanca", "desfazer_mudanca") and isinstance(resultado, dict):
        return [_acao("↩️", resultado["feito"], resultado["nota"])]
    if nome == "registrar_memoria":
        # A ferramenta devolve a recusa como texto, sem erro.
        if str(resultado).startswith("Registrado em "):
            return [_acao("🧠", "Anotou na memória", str(resultado).removeprefix("Registrado em "))]
        return []
    if nome == opcoes.NOME_DA_FERRAMENTA:
        # Os proprios botoes ja aparecem na tela.
        return []
    if nome == "criar_lembrete_por_assunto" and isinstance(resultado, dict):
        return [_acao("🔔", f"Criou um lembrete sobre {resultado.get('criado', '')}", lembretes.NOTA)]
    if nome == "listar_lembretes":
        return [_acao("🔔", "Consultou os lembretes", lembretes.NOTA)]
    if nome == "concluir_lembrete" and isinstance(resultado, dict):
        verbo = "Cancelou" if resultado.get("situacao") == lembretes.CANCELADO else "Concluiu"
        return [_acao("🔔", f"{verbo} o lembrete “{resultado.get('lembrar', '')}”", lembretes.NOTA)]
    if nome in ("salvar_rotina", "_salvar_rotina") and isinstance(resultado, dict):
        verbo = "Mudou" if resultado.get("mudou") else "Criou"
        return [_acao("⚡", f"{verbo} a rotina {resultado.get('rotina', '')}", rotinas.NOTA)]
    if nome == "listar_rotinas":
        return [_acao("⚡", "Consultou as rotinas", rotinas.NOTA)]
    if nome in ("apagar_rotina", "_apagar_rotina") and isinstance(resultado, dict):
        return [_acao("🗑️", f"Apagou a rotina {resultado.get('apagada', '')}", rotinas.NOTA)]
    if nome == "silenciar_lembretes" and isinstance(resultado, dict):
        ate = resultado.get("silenciados_ate")
        return [_acao("🔕", f"Silenciou os lembretes até {ate}") if ate else _acao("🔔", "Voltou os lembretes")]
    if nome in ("pesquisar_na_web", "_pesquisar_com_sim"):
        return [_acao("🌐", "Pesquisou na web")]
    if nome in piloto.ICONES and isinstance(resultado, dict):
        return [_acao(piloto.ICONES[nome], resultado["feito"])]
    if uso := agentes.descrever_uso(nome, resultado):
        return [_acao(*uso)]
    if uso := projetos.descrever_uso(nome, resultado):
        return [_acao(*uso)]
    if uso := conectores.descrever_uso(nome):
        return [_acao("🔌", uso)]
    return [_acao("⚙️", nome)]


def lembrou(texto: str) -> dict:
    return _acao("🔔", f"Lembrou: {texto}", lembretes.NOTA)


def chamou_rotina(nome: str) -> dict:
    return _acao("⚡", f"Rotina {nome}", rotinas.NOTA)


def listar(resposta) -> list[dict]:
    """Acoes concluidas em uma resposta do Gemini, na ordem e sem repetir; as que deram erro ficam de fora."""
    acoes: list[dict] = []
    pendentes: list = []
    for conteudo in getattr(resposta, "automatic_function_calling_history", None) or []:
        for parte in conteudo.parts or []:
            if parte.function_call:
                pendentes.append(parte.function_call)
            elif parte.function_response:
                nome = parte.function_response.name
                chamada = next((c for c in pendentes if c.name == nome), None)
                if chamada is None:
                    continue
                pendentes.remove(chamada)
                retorno = parte.function_response.response or {}
                if "error" in retorno:
                    continue
                for acao in descrever(nome, chamada.args or {}, retorno.get("result")):
                    if acao not in acoes:
                        acoes.append(acao)
    return acoes
