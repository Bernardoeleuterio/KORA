"""Entrar na KORA com Face ID, digital ou PIN do aparelho (passkey/WebAuthn), com a senha de reserva.

A senha (KORA_ACCESS_TOKEN) continua valendo sozinha, sem depender de nada daqui.
Um aparelho so e cadastrado por quem ja entrou. Depois de o aparelho provar quem
e, ele recebe uma sessao de 30 dias, aceita no lugar da senha pelas rotas e pelo
/ws. A conferencia da prova e toda da biblioteca webauthn, da Duo.

Sem KORA_ACCESS_TOKEN, nada disto existe.
"""

import functools
import hashlib
import hmac
import json
import logging
import secrets
import struct
import threading
import time
from urllib.parse import urlsplit

import webauthn
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url, options_to_json_dict
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from backend import aparelhos, config

logger = logging.getLogger("kora.entrada")

VALIDADE_SESSAO_S = 30 * 24 * 60 * 60
VALIDADE_DESAFIO_S = 2 * 60
MAX_CORPO = 64 * 1024
MAX_APELIDO = 40
# O mesmo para todos os aparelhos: cadastrar de novo troca a chave antiga em vez de juntar outra.
ID_DO_DONO = b"dono-da-kora"

RECUSADO = "Nao foi possivel entrar"
FORA_DO_AR = "Nao consegui ver os aparelhos cadastrados agora"
NAO_SALVOU = "Nao consegui salvar"


# --- Chaves e sessoes ---


@functools.lru_cache(maxsize=2)
def _chave_mestra(senha: str) -> bytes:
    # Lenta de proposito: quem achar uma sessao ou a lista guardada nao pode usa-la para adivinhar a senha rapido.
    return hashlib.scrypt(senha.encode(), salt=b"kora/entrada/v1", n=2**14, r=8, p=1, dklen=32)


def _chave(uso: str) -> bytes:
    """Uma chave para cada uso, todas saidas da senha: trocar a senha anula tudo o que elas assinaram."""
    return hmac.new(_chave_mestra(config.KORA_ACCESS_TOKEN), uso.encode(), hashlib.sha256).digest()


def _assinar_sessao(corpo: str) -> str:
    return hmac.new(_chave("sessao"), corpo.encode(), hashlib.sha256).hexdigest()


def _criar_sessao(id_aparelho: str) -> str:
    corpo = f"kora1.{id_aparelho}.{int(time.time()) + VALIDADE_SESSAO_S}"
    return f"{corpo}.{_assinar_sessao(corpo)}"


# Removidos que o repositorio ainda nao aceitou esquecer.
_bloqueados: set[str] = set()


def aparelho_da_sessao(token: str) -> str | None:
    """O aparelho dono da sessao, ou None se ela nao vale. Levanta aparelhos.Indisponivel."""
    corpo, _, assinatura = token.rpartition(".")
    if not corpo.startswith("kora1.") or not _iguais(assinatura, _assinar_sessao(corpo)):
        return None
    _, id_aparelho, vence = corpo.split(".")
    if time.time() >= int(vence) or id_aparelho in _bloqueados:
        return None
    return id_aparelho if aparelhos.listar(_chave("aparelhos")).por_id(id_aparelho) else None


def _iguais(recebido: str, certo: str) -> bool:
    return hmac.compare_digest(recebido.encode("utf-8", "replace"), certo.encode("utf-8", "replace"))


def liberado(token: str | None) -> bool:
    """O token e a senha ou uma sessao valida? Levanta aparelhos.Indisponivel, nunca para a senha."""
    if not config.KORA_ACCESS_TOKEN:
        return True
    if not token:
        return False
    return _iguais(token, config.KORA_ACCESS_TOKEN) or aparelho_da_sessao(token) is not None


def exigir_acesso(authorization: str | None) -> None:
    esquema, _, token = (authorization or "").partition(" ")
    try:
        if liberado(token if esquema == "Bearer" else None):
            return
    except aparelhos.Indisponivel:
        # Nao e um "nao": a tela guarda a sessao e tenta de novo.
        raise HTTPException(status_code=503, detail=FORA_DO_AR) from None
    raise HTTPException(status_code=401, detail="Token de acesso invalido ou ausente")


class SemTokenNoLog(logging.Filter):
    """O uvicorn escreve no log o endereco inteiro de cada /ws, que leva o token."""

    def filter(self, registro: logging.LogRecord) -> bool:
        if isinstance(registro.args, tuple):
            registro.args = tuple(
                f"{valor.partition('?')[0]}?..." if isinstance(valor, str) and "token=" in valor else valor
                for valor in registro.args
            )
        return True


for _nome in ("uvicorn.error", "uvicorn.access"):
    logging.getLogger(_nome).addFilter(SemTokenNoLog())


# --- Desafios ---

# O desafio leva o prazo e a assinatura dentro dele: o servidor nao guarda os que entrega, e um
# estranho pedindo milhares nao empurra o do dono para fora. A chave e deste processo.
_CHAVE_DOS_DESAFIOS = secrets.token_bytes(32)
_gastos: dict[bytes, float] = {}
_trava_gastos = threading.Lock()


def _assinar_desafio(corpo: bytes, operacao: str, origem: str) -> bytes:
    return hmac.new(_CHAVE_DOS_DESAFIOS, f"{operacao}\0{origem}\0".encode() + corpo, hashlib.sha256).digest()


def _criar_desafio(operacao: str, origem: str) -> bytes:
    corpo = secrets.token_bytes(24) + struct.pack(">d", time.time() + VALIDADE_DESAFIO_S)
    return corpo + _assinar_desafio(corpo, operacao, origem)


def _conferir_desafio(texto: str, operacao: str, origem: str) -> bytes:
    desafio = base64url_to_bytes(texto)
    corpo, assinatura = desafio[:32], desafio[32:]
    if not hmac.compare_digest(assinatura, _assinar_desafio(corpo, operacao, origem)):
        raise ValueError("desafio de outra operacao, origem ou servidor")
    if time.time() >= struct.unpack(">d", corpo[24:])[0]:
        raise ValueError("desafio vencido")
    return desafio


def _gastar_desafio(desafio: bytes) -> None:
    """Chamado so depois de a prova conferir: um estranho nao enche a lista."""
    agora = time.time()
    with _trava_gastos:
        for velho in [d for d, vence in _gastos.items() if vence <= agora]:
            del _gastos[velho]
        if desafio in _gastos:
            raise ValueError("desafio repetido")
        _gastos[desafio] = agora + VALIDADE_DESAFIO_S


# --- Limite de tentativas ---


class Limite:
    """No maximo `total` tentativas com aparelho desconhecido a cada `janela` segundos.

    Quem apresenta um aparelho cadastrado passa sempre, e a senha nem chega aqui: um estranho
    insistindo nao tranca o dono do lado de fora. Contar por endereco nao serviria, porque atras
    do Render ele vem de um cabecalho que qualquer um escreve.
    """

    def __init__(self, total: int, janela: float) -> None:
        self.total, self.janela = total, janela
        self._quando: list[float] = []
        self._trava = threading.Lock()

    def permite(self) -> bool:
        agora = time.monotonic()
        with self._trava:
            self._quando = [quando for quando in self._quando if agora - quando < self.janela]
            if len(self._quando) >= self.total:
                return False
            self._quando.append(agora)
            return True


_limite = Limite(total=20, janela=60)


# --- Rotas ---


def _so_com_senha(resposta: Response) -> None:
    resposta.headers["Cache-Control"] = "no-store"
    if not config.KORA_ACCESS_TOKEN:
        raise HTTPException(status_code=404)


def _exigir_acesso(authorization: str | None = Header(default=None)) -> None:
    exigir_acesso(authorization)


def _origem(origin: str | None = Header(default=None)) -> str:
    """A pagina que fez o pedido, se estiver na lista fixa da configuracao."""
    if origin not in config.KORA_ENTRADA_ORIGENS:
        raise HTTPException(status_code=404)
    return origin


rotas = APIRouter(prefix="/entrada", dependencies=[Depends(_so_com_senha)])
DE_QUEM_ENTROU = [Depends(_exigir_acesso)]


async def _corpo(request: Request) -> dict:
    """O JSON do pedido, sem ler mais do que o necessario: a rota e publica."""
    dados = bytearray()
    async for pedaco in request.stream():
        dados += pedaco
        if len(dados) > MAX_CORPO:
            raise HTTPException(status_code=413)
    try:
        corpo = json.loads(dados)
    except (ValueError, RecursionError):
        corpo = None
    if not isinstance(corpo, dict):
        raise HTTPException(status_code=400)
    return corpo


def _site(origem: str) -> str:
    return urlsplit(origem).hostname or ""


@rotas.post("/desafio")
def desafio_para_entrar(origem: str = Depends(_origem)) -> dict:
    # Sem limite: nao guarda nada, custa menos que o /health, e um limite aqui so serviria para
    # um estranho gastar a vez do dono. Tambem nao diz quais aparelhos existem.
    return options_to_json_dict(
        webauthn.generate_authentication_options(
            rp_id=_site(origem),
            challenge=_criar_desafio("entrar", origem),
            timeout=VALIDADE_DESAFIO_S * 1000,
            user_verification=UserVerificationRequirement.REQUIRED,
        )
    )


def _entrar(corpo: dict, origem: str) -> str:
    chave = _chave("aparelhos")
    lista = aparelhos.listar(chave)
    credencial = corpo.get("credencial")
    id_credencial = credencial.get("id") if isinstance(credencial, dict) else None
    aparelho = lista.itens.get(id_credencial) if isinstance(id_credencial, str) else None
    if aparelho is None or aparelho.id in _bloqueados:
        if not _limite.permite():
            raise HTTPException(status_code=429, detail=RECUSADO)
        raise ValueError("aparelho desconhecido")
    desafio = _conferir_desafio(corpo["desafio"], "entrar", origem)
    prova = webauthn.verify_authentication_response(
        credential=credencial,
        expected_challenge=desafio,
        expected_rp_id=_site(origem),
        expected_origin=origem,
        credential_public_key=base64url_to_bytes(aparelho.chave),
        credential_current_sign_count=aparelho.contador,
        require_user_verification=True,
    )
    _gastar_desafio(desafio)
    if prova.new_sign_count != aparelho.contador:
        aparelhos.contar_uso(aparelho.credencial, prova.new_sign_count, chave)
    return _criar_sessao(aparelho.id)


def _recusar(erro: Exception, status: int) -> HTTPException:
    # A mesma resposta para tudo; no log, so o tipo: a mensagem da biblioteca pode trazer dados do pedido.
    logger.info("Entrada por aparelho recusada (%s)", type(erro).__name__)
    return HTTPException(status_code=status, detail=RECUSADO)


@rotas.post("/entrar")
async def entrar(request: Request, origem: str = Depends(_origem)) -> dict:
    corpo = await _corpo(request)
    try:
        return {"sessao": await run_in_threadpool(_entrar, corpo, origem)}
    except HTTPException:
        raise
    except aparelhos.Indisponivel:
        raise HTTPException(status_code=503, detail=FORA_DO_AR) from None
    except Exception as erro:
        # Qualquer erro e um "nao": o pedido vem de fora e pode ter qualquer forma.
        raise _recusar(erro, 401) from None


@rotas.get("/aparelhos", dependencies=DE_QUEM_ENTROU)
def ver_aparelhos(authorization: str = Header()) -> dict:
    try:
        lista = aparelhos.listar(_chave("aparelhos"))
        este = aparelho_da_sessao(authorization.partition(" ")[2])
    except aparelhos.Indisponivel:
        raise HTTPException(status_code=503, detail=FORA_DO_AR) from None
    return {
        "origens": config.KORA_ENTRADA_ORIGENS,
        "aparelhos": [{"id": a.id, "apelido": a.apelido, "este": a.id == este} for a in lista.itens.values()],
    }


@rotas.post("/aparelhos/desafio", dependencies=DE_QUEM_ENTROU)
def desafio_para_cadastrar(origem: str = Depends(_origem)) -> dict:
    try:
        lista = aparelhos.listar(_chave("aparelhos"))
    except aparelhos.Indisponivel:
        # Antes de a pessoa por o dedo: sem o repositorio, o cadastro se perderia.
        raise HTTPException(status_code=503, detail=NAO_SALVOU) from None
    return options_to_json_dict(
        webauthn.generate_registration_options(
            rp_id=_site(origem),
            rp_name="KORA",
            user_id=ID_DO_DONO,
            user_name=config.NOME_USUARIO or "KORA",
            challenge=_criar_desafio("cadastrar", origem),
            timeout=VALIDADE_DESAFIO_S * 1000,
            authenticator_selection=AuthenticatorSelectionCriteria(
                authenticator_attachment=AuthenticatorAttachment.PLATFORM,
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
            exclude_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(credencial)) for credencial in lista.itens
            ],
        )
    )


def _apelido(texto: object, lista: aparelhos.Lista) -> str:
    limpo = " ".join("".join(letra for letra in str(texto or "") if letra.isprintable()).split())
    base = limpo[:MAX_APELIDO] or "Aparelho"
    usados = {aparelho.apelido for aparelho in lista.itens.values()}
    nomes = (base if n == 1 else f"{base} {n}" for n in range(1, len(usados) + 2))
    return next(nome for nome in nomes if nome not in usados)


def _cadastrar(corpo: dict, origem: str) -> aparelhos.Aparelho:
    desafio = _conferir_desafio(corpo["desafio"], "cadastrar", origem)
    prova = webauthn.verify_registration_response(
        credential=corpo["credencial"],
        expected_challenge=desafio,
        expected_rp_id=_site(origem),
        expected_origin=origem,
        require_user_verification=True,
    )
    _gastar_desafio(desafio)
    chave = _chave("aparelhos")
    aparelho = aparelhos.Aparelho(
        credencial=bytes_to_base64url(prova.credential_id),
        chave=bytes_to_base64url(prova.credential_public_key),
        apelido=_apelido(corpo.get("apelido"), aparelhos.listar(chave)),
        contador=prova.sign_count,
    )
    aparelhos.adicionar(aparelho, chave)
    return aparelho


@rotas.post("/aparelhos", dependencies=DE_QUEM_ENTROU)
async def cadastrar(request: Request, origem: str = Depends(_origem)) -> dict:
    corpo = await _corpo(request)
    try:
        aparelho = await run_in_threadpool(_cadastrar, corpo, origem)
    except aparelhos.Indisponivel:
        raise HTTPException(status_code=503, detail=NAO_SALVOU) from None
    except Exception as erro:
        raise _recusar(erro, 400) from None
    return {"id": aparelho.id, "apelido": aparelho.apelido}


@rotas.delete("/aparelhos/{id_aparelho}", dependencies=DE_QUEM_ENTROU)
def remover(id_aparelho: str) -> dict:
    """As sessoes do aparelho param de valer na hora, mesmo que o repositorio esteja fora do ar."""
    try:
        if aparelhos.listar(_chave("aparelhos")).por_id(id_aparelho) is None:
            raise HTTPException(status_code=404)
        _bloqueados.add(id_aparelho)
        aparelhos.remover(id_aparelho, _chave("aparelhos"))
    except aparelhos.Indisponivel:
        raise HTTPException(status_code=503, detail=NAO_SALVOU) from None
    return {"removido": True}
