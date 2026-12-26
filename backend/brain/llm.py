"""Conexao com a API do Gemini (SDK google-genai) e monitoramento basico de cota."""

import logging
import time
from collections import deque
from datetime import datetime
from typing import AsyncIterator

import httpx
import openai
from google import genai
from google.genai import errors, types
from openai import AsyncOpenAI, OpenAI

from backend import config
from backend.brain import imagem, memoria, modelos, reserva
from backend.brain.modelos import GeminiDemorouDemais, NenhumModeloRespondeu  # noqa: F401

logger = logging.getLogger("kora.llm")

MODELO_PADRAO = "gemini-3.1-flash-lite"

# Fallback usado quando os modelos do Gemini falham (ver modelos.py):
# "openrouter/free" e um roteador da OpenRouter que escolhe automaticamente
# entre varios modelos gratuitos disponiveis, dando redundancia entre
# provedores sem precisar integrar cada um deles manualmente. So recebe as
# ferramentas de leitura (ver reserva.py).
MODELO_FALLBACK = "openrouter/free"
URL_BASE_OPENROUTER = "https://openrouter.ai/api/v1"

INSTRUCAO_SISTEMA_PADRAO = (
    "Voce e a KORA, uma assistente pessoal de IA do genero feminino: fale de si mesma no feminino. "
    "O usuario com quem voce esta conversando se chama Bernardo: ele e o criador da KORA, "
    "responsavel pelo seu desenvolvimento. "
    "A tela mostra Markdown, blocos de codigo e diagramas (bloco ```mermaid, so quando pedirem um diagrama)."
)

INSTRUCAO_FALADA = (
    "Esta pergunta foi falada e a resposta sera ouvida: comece direto pela resposta e use poucas frases curtas, "
    "sem tabelas, codigo nem listas longas. Se houver mais a dizer, ofereca os detalhes no fim. "
    "Se o usuario pedir uma explicacao detalhada, explique por completo, em texto corrido."
)

INSTRUCAO_MUDANCAS = (
    "Para apagar ou mudar algo que ja existe (nota, evento, rotina), chame logo a ferramenta, sem perguntar antes se "
    "pode: o proprio sistema mostra o que muda e pede o sim, uma vez so. Pergunte antes apenas se houver mais de um "
    "item que sirva (ex: dois dentistas) e nao der para saber qual. Nunca diga que apagou ou mudou se a ferramenta "
    "nao confirmou."
)

DIAS_DA_SEMANA = (
    "segunda-feira",
    "terca-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sabado",
    "domingo",
)

# Salvaguarda local (nao e o limite oficial da cota do Gemini): evita que um
# loop de erro ou uso intenso por voz dispare chamadas demais em pouco tempo.
LIMITE_CHAMADAS_POR_MINUTO = 20

# O SDK nao tem tempo limite por padrao: uma chamada sem resposta prenderia a
# tela em "pensando" para sempre. A nova tentativa e por requisicao HTTP, entao
# nao executa de novo as ferramentas ja chamadas. O 429 fica de fora porque
# deve cair direto no proximo modelo; a demora tambem (ver modelos.Transporte).
OPCOES_HTTP = types.HttpOptions(
    timeout=30_000,
    retry_options=types.HttpRetryOptions(attempts=2, http_status_codes=[500, 502, 503, 504]),
)


class LimiteDeUsoExcedido(Exception):
    """Levantada quando o numero de chamadas por minuto excede o limite local de seguranca."""


class UsoGemini:
    """Acompanha chamadas e tokens consumidos na API do Gemini durante a sessao."""

    def __init__(self, limite_por_minuto: int = LIMITE_CHAMADAS_POR_MINUTO):
        self.limite_por_minuto = limite_por_minuto
        self._chamadas: deque[float] = deque()
        self.total_chamadas = 0
        self.total_tokens_prompt = 0
        self.total_tokens_resposta = 0

    def registrar_chamada(self) -> None:
        agora = time.monotonic()
        self._chamadas.append(agora)
        while self._chamadas and agora - self._chamadas[0] > 60:
            self._chamadas.popleft()

        if len(self._chamadas) > self.limite_por_minuto:
            raise LimiteDeUsoExcedido(
                f"Mais de {self.limite_por_minuto} chamadas ao Gemini no ultimo minuto; "
                "abortando para evitar estouro de cota."
            )

    def registrar_uso(self, usage_metadata: types.GenerateContentResponseUsageMetadata | None) -> None:
        self.total_chamadas += 1
        tokens_prompt = getattr(usage_metadata, "prompt_token_count", 0) or 0
        tokens_resposta = getattr(usage_metadata, "candidates_token_count", 0) or 0
        self.total_tokens_prompt += tokens_prompt
        self.total_tokens_resposta += tokens_resposta
        logger.info(
            "Gemini: chamada #%d | tokens prompt=%d resposta=%d (acumulado: prompt=%d resposta=%d)",
            self.total_chamadas,
            tokens_prompt,
            tokens_resposta,
            self.total_tokens_prompt,
            self.total_tokens_resposta,
        )


uso = UsoGemini()
total_chamadas_fallback = 0

_client: genai.Client | None = None
_client_fallback: OpenAI | None = None
_client_fallback_async: AsyncOpenAI | None = None
_client_ollama: OpenAI | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY nao configurado")
        opcoes = OPCOES_HTTP.model_copy(update={"client_args": {"transport": modelos.Transporte()}})
        _client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=opcoes)
    return _client


def _get_client_fallback() -> OpenAI:
    global _client_fallback
    if _client_fallback is None:
        if not config.OPENROUTER_API_KEY:
            raise modelos.NaoConfigurado("OPENROUTER_API_KEY nao configurado")
        _client_fallback = _cliente_openai(config.OPENROUTER_API_KEY, URL_BASE_OPENROUTER)
    return _client_fallback


def _cliente_openai(chave: str, endereco: str) -> OpenAI:
    # Sem novas tentativas: quem insiste e a fila de modelos.
    return OpenAI(
        api_key=chave, base_url=endereco, max_retries=0, http_client=httpx.Client(transport=modelos.Transporte())
    )


def _get_client_ollama() -> OpenAI:
    global _client_ollama
    if _client_ollama is None:
        # O Ollama ignora a chave, mas o SDK exige uma.
        _client_ollama = _cliente_openai("ollama", f"{config.OLLAMA_URL.rstrip('/').removesuffix('/v1')}/v1")
    return _client_ollama


def _get_client_fallback_async() -> AsyncOpenAI:
    global _client_fallback_async
    if _client_fallback_async is None:
        if not config.OPENROUTER_API_KEY:
            raise RuntimeError("OPENROUTER_API_KEY nao configurado")
        _client_fallback_async = AsyncOpenAI(api_key=config.OPENROUTER_API_KEY, base_url=URL_BASE_OPENROUTER)
    return _client_fallback_async


def _eh_erro_de_cota(erro: Exception) -> bool:
    return isinstance(erro, errors.ClientError) and erro.code == 429


def _data_e_hora() -> str:
    """O modelo nao sabe que dia e hoje: sem isso, "amanha as 14h" vira um chute."""
    agora = datetime.now(memoria.FUSO_BRASILIA)
    return f"Agora: {DIAS_DA_SEMANA[agora.weekday()]}, {agora:%Y-%m-%d %H:%M} (horario de Brasilia, UTC-03:00)."


def _resolver_instrucao(system_instruction: str | None, pode_registrar: bool, falada: bool = False) -> str | None:
    """Inclui a data atual e a memoria sobre o usuario na instrucao padrao; instrucoes proprias (ex: briefing) ficam como estao."""
    if system_instruction != INSTRUCAO_SISTEMA_PADRAO:
        return system_instruction
    instrucao = f"{system_instruction}\n\n{_data_e_hora()}"
    if falada:
        instrucao += f"\n\n{INSTRUCAO_FALADA}"
    if pode_registrar:
        instrucao += f"\n\n{INSTRUCAO_MUDANCAS}"
    return memoria.instrucao_com_memoria(instrucao, pode_registrar)


def _com_contexto(instrucao: str | None, contexto: str) -> str | None:
    return "\n\n".join(filter(None, [instrucao, contexto])) or None


def _montar_conteudo_gemini(pergunta: str, historico: list[dict] | None) -> list[types.Content]:
    conteudo = [
        types.Content(role="model" if turno["papel"] == "kora" else "user", parts=[types.Part(text=turno["conteudo"])])
        for turno in historico or []
    ]
    conteudo.append(types.Content(role="user", parts=[types.Part(text=pergunta)]))
    return conteudo


def _montar_mensagens(pergunta: str, system_instruction: str | None, historico: list[dict] | None = None) -> list[dict]:
    mensagens = []
    if system_instruction:
        mensagens.append({"role": "system", "content": system_instruction})
    for turno in historico or []:
        papel = "assistant" if turno["papel"] == "kora" else "user"
        mensagens.append({"role": papel, "content": turno["conteudo"]})
    mensagens.append({"role": "user", "content": pergunta})
    return mensagens


def _registrar_uso_fallback(modelo: str = MODELO_FALLBACK) -> None:
    global total_chamadas_fallback
    total_chamadas_fallback += 1
    logger.info("Fallback (%s): chamada #%d", modelo, total_chamadas_fallback)


class RespostaFallback:
    """Resposta de um modelo reserva, com a mesma interface minima (.text) usada no resto do KORA."""

    def __init__(self, text: str, consultas: list[types.Content] | None = None, le_notas: bool = False):
        self.text = text
        self.usage_metadata = None
        # Sem as que alteram algo; com `le_notas`, as de leitura funcionaram normalmente.
        self.sem_ferramentas = True
        self.le_notas = le_notas
        self.automatic_function_calling_history = consultas or []


def _perguntar_fallback(
    pergunta: str,
    system_instruction: str | None = None,
    historico: list[dict] | None = None,
    ferramentas: list | None = None,
    opcao: modelos.Opcao = modelos.Opcao(MODELO_FALLBACK, modelos.OPENROUTER),
) -> RespostaFallback:
    """`ferramentas`: so as de leitura (ver reserva.so_leitura)."""
    cliente = _get_client_ollama() if opcao.provedor == modelos.OLLAMA else _get_client_fallback()
    mensagens = _montar_mensagens(pergunta, system_instruction, historico)
    texto, consultas = reserva.conversar(cliente, opcao.nome, mensagens, ferramentas or [])
    _registrar_uso_fallback(opcao.nome)
    return RespostaFallback(texto, consultas, bool(ferramentas))


async def _perguntar_fallback_stream(
    pergunta: str, system_instruction: str | None = None, historico: list[dict] | None = None
) -> AsyncIterator[str]:
    cliente = _get_client_fallback_async()
    stream = await cliente.chat.completions.create(
        model=MODELO_FALLBACK, messages=_montar_mensagens(pergunta, system_instruction, historico), stream=True
    )
    async for chunk in stream:
        pedaco = chunk.choices[0].delta.content
        if pedaco:
            yield pedaco
    _registrar_uso_fallback()


def _perguntar_ao_gemini(
    modelo: str,
    pergunta: str,
    instrucao: str | None,
    tools: list | None,
    historico: list[dict] | None,
    foto: imagem.Foto | None,
) -> types.GenerateContentResponse:
    client = _get_client()
    cfg = types.GenerateContentConfig(tools=tools, system_instruction=instrucao)
    # Montado a cada tentativa: o SDK acrescenta a esta lista as chamadas de ferramenta.
    conteudo = _montar_conteudo_gemini(pergunta, historico)
    if foto:
        instrucao_foto = imagem.INSTRUCAO_FOTO
        if foto.anterior:
            instrucao_foto += f" {imagem.INSTRUCAO_FOTO_ANTERIOR}"
        cfg.system_instruction = _com_contexto(cfg.system_instruction, instrucao_foto)
        conteudo[-1].parts.append(types.Part.from_bytes(data=foto.dados, mime_type=foto.tipo))
    try:
        resposta = client.models.generate_content(model=modelo, contents=conteudo, config=cfg)
    except errors.ClientError as erro:
        if foto and erro.code == 400 and "image" in str(erro).lower():
            raise imagem.FotoInvalida(imagem.FOTO_ILEGIVEL) from erro
        raise
    uso.registrar_uso(resposta.usage_metadata)
    return resposta


def _perguntar_ao_reserva(
    opcao: modelos.Opcao,
    pergunta: str,
    system_instruction: str | None,
    tools: list | None,
    historico: list[dict] | None,
    foto: imagem.Foto | None,
    falada: bool,
    contexto: str,
) -> RespostaFallback:
    pode_ler = opcao.provedor == modelos.OLLAMA or config.RESERVA_LE_NOTAS
    ferramentas = reserva.so_leitura(tools) if pode_ler else []

    def tentar(ferramentas: list) -> RespostaFallback:
        instrucao = _resolver_instrucao(system_instruction, False, falada)
        if tools and system_instruction == INSTRUCAO_SISTEMA_PADRAO:
            leitura = reserva.INSTRUCAO_COM_LEITURA if ferramentas else reserva.INSTRUCAO_SEM_LEITURA
            instrucao = f"{instrucao}\n\n{reserva.INSTRUCAO}{leitura}"
        instrucao = _com_contexto(instrucao, contexto)
        if foto:
            instrucao = _com_contexto(instrucao, imagem.INSTRUCAO_SEM_VER_A_FOTO)
        extras = {"ferramentas": ferramentas} if ferramentas else {}
        if opcao.nome != MODELO_FALLBACK:
            extras["opcao"] = opcao
        return _perguntar_fallback(pergunta, instrucao, historico, **extras)

    try:
        return tentar(ferramentas)
    except (openai.BadRequestError, openai.NotFoundError):
        if not ferramentas:
            raise
        # E o que respondem quando o modelo nao aceita ferramentas.
        logger.warning("%s nao aceitou as ferramentas; tentando sem elas", opcao.nome)
        return tentar([])


def perguntar(
    pergunta: str,
    tools: list | None = None,
    system_instruction: str | None = INSTRUCAO_SISTEMA_PADRAO,
    model: str = MODELO_PADRAO,
    historico: list[dict] | None = None,
    foto: imagem.Foto | None = None,
    falada: bool = False,
    contexto: str = "",
    so_gemini: bool = False,
) -> types.GenerateContentResponse:
    """Envia uma pergunta ao Gemini (com Function Calling/Tools opcional) e retorna a resposta.

    `historico`, se informado, e uma lista de turnos anteriores (formato
    `{"papel": "usuario"|"kora", "conteudo": str}`, ver backend/brain/historico.py)
    incluida antes de `pergunta`, para o modelo manter contexto entre sessoes.

    `falada` pede uma resposta curta, boa de ouvir (vale para a instrucao padrao).

    Se `model` estiver sem cota, fora do ar, lento ou nao existir mais, tenta os
    proximos da fila (ver modelos.py). Os outros modelos do Gemini tem todas as
    ferramentas; OpenRouter e Ollama, so as de leitura, e devolvem uma
    `RespostaFallback`. Se alguma ferramenta ja alterou algo, ou deixou uma
    alteracao esperando o "sim", nao troca de modelo: outro poderia repetir.

    `foto` acompanha `pergunta`. OpenRouter e Ollama so leem texto: com foto
    nova, nem sao chamados, para nao responder como se tivessem visto a imagem.

    `contexto` vai no fim da instrucao de sistema, so nesta pergunta.

    `so_gemini`: para pedidos que so valem com todas as ferramentas. Sem nenhum
    modelo do Gemini, devolve uma `RespostaFallback` vazia, sem mandar nada aos outros.
    """
    uso.registrar_chamada()

    foto_nova = foto is not None and not foto.anterior
    fila = modelos.fila(model)
    if foto_nova or so_gemini:
        fila = [opcao for opcao in fila if opcao.provedor == modelos.GEMINI]
    rodada = modelos.Rodada(fila)
    causa = None
    while opcao := rodada.proxima():
        try:
            with rodada.prazo():
                if opcao.provedor == modelos.GEMINI:
                    instrucao = _com_contexto(_resolver_instrucao(system_instruction, bool(tools), falada), contexto)
                    resposta = _perguntar_ao_gemini(opcao.nome, pergunta, instrucao, tools, historico, foto)
                else:
                    resposta = _perguntar_ao_reserva(
                        opcao, pergunta, system_instruction, tools, historico, foto, falada, contexto
                    )
        except modelos.NaoConfigurado:
            rodada.nao_configurada(opcao)
        except imagem.FotoInvalida:
            raise
        except Exception as erro:
            if not rodada.falhou(opcao, erro):
                raise
            causa = causa or erro
            if modelos.algo_ja_foi_feito():
                raise rodada.erro_final() from causa
        else:
            rodada.respondeu(opcao)
            return resposta
    if foto_nova:
        return RespostaFallback(imagem.RESPOSTA_SEM_VER_A_FOTO)
    if so_gemini:
        return RespostaFallback("")
    raise rodada.erro_final() from causa


def perguntar_isolado(pergunta: str, instrucao: str, tempo: float) -> types.GenerateContentResponse:
    """Pergunta sem memoria, historico nem ferramentas: o modelo so recebe o que esta aqui.

    Usa a fila da conversa, mas so os modelos do Gemini.
    """
    uso.registrar_chamada()
    rodada = modelos.Rodada([o for o in modelos.fila(MODELO_PADRAO) if o.provedor == modelos.GEMINI], tempo)
    causa = None
    while opcao := rodada.proxima():
        try:
            with rodada.prazo():
                resposta = _perguntar_ao_gemini(opcao.nome, pergunta, instrucao, None, None, None)
        except Exception as erro:
            if not rodada.falhou(opcao, erro):
                raise
            causa = causa or erro
        else:
            rodada.respondeu(opcao)
            return resposta
    raise rodada.erro_final() from causa


async def perguntar_stream(
    pergunta: str,
    system_instruction: str | None = INSTRUCAO_SISTEMA_PADRAO,
    model: str = MODELO_PADRAO,
    historico: list[dict] | None = None,
) -> AsyncIterator[str]:
    """Envia uma pergunta ao Gemini e streama a resposta em pedacos de texto.

    `historico`, se informado, e uma lista de turnos anteriores (ver
    backend/brain/historico.py) incluida antes de `pergunta`, para o modelo
    manter contexto entre sessoes.

    Nao aceita `tools`: no SDK google-genai instalado, o Function Calling
    automatico perde a resposta da ferramenta quando combinado com streaming
    (o resultado da chamada e sobrescrito pelo chunk final vazio, e a
    resposta do modelo nunca chega). Para conversas que dependem das
    ferramentas do Vault, use perguntar().

    Se a cota do Gemini estiver esgotada (HTTP 429), cai automaticamente
    para o fallback (`MODELO_FALLBACK`, via OpenRouter).
    """
    uso.registrar_chamada()

    client = _get_client()
    system_instruction = _resolver_instrucao(system_instruction, pode_registrar=False)
    cfg = types.GenerateContentConfig(system_instruction=system_instruction)
    conteudo = _montar_conteudo_gemini(pergunta, historico)

    try:
        stream = await client.aio.models.generate_content_stream(model=model, contents=conteudo, config=cfg)
    except errors.ClientError as erro:
        if not _eh_erro_de_cota(erro):
            raise
        logger.warning("Gemini indisponivel (cota excedida); usando fallback %s em streaming", MODELO_FALLBACK)
        async for pedaco in _perguntar_fallback_stream(pergunta, system_instruction, historico):
            yield pedaco
        return

    ultima_metadata = None
    async for chunk in stream:
        if chunk.text:
            yield chunk.text
        ultima_metadata = chunk.usage_metadata
    uso.registrar_uso(ultima_metadata)
