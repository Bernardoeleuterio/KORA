"""Trava contra ordens escondidas em texto escrito por outras pessoas (ex: um convite na agenda).

Se o modelo recebeu esse tipo de texto no turno, ou se a acao apaga ou troca
algo que o usuario ja tinha (`antes`, em exige_confirmacao), as ferramentas que
alteram algo nao executam: viram um pedido guardado aqui, e so a mensagem seguinte do
usuario (botao ou um "sim" sozinho) faz o codigo executar, com os argumentos
guardados e sem passar pelo modelo. O estado fica so na memoria do processo: se
ele reiniciar, o pedido se perde e nada e executado.
"""

import functools
import inspect
import logging
import re
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from backend.brain import explicacoes

logger = logging.getLogger("kora.confirmacao")

VALIDADE_SEGUNDOS = 5 * 60
MAX_CARACTERES_NA_PERGUNTA = 120
MAX_ACOES_NA_PERGUNTA = 3
# Em um turno de etapas a pergunta diz tudo o que o "sim" libera, ate este tanto.
MAX_ACOES_EM_ETAPAS = 6
ROTULO_DA_EXPLICACAO = "O que acontece"

AGUARDANDO = "aguardando_confirmacao"
RESPOSTA_AO_MODELO = {
    "situacao": AGUARDANDO,
    "aviso": (
        "Nada foi feito ainda: neste turno o usuario precisa confirmar o que altera algo. "
        "O sistema ja vai mostrar o pedido e perguntar a ele. Nao diga que foi feito e nao tente de novo."
    ),
}
RESPOSTA_AO_MUDAR = {
    "situacao": AGUARDANDO,
    "aviso": (
        "Nada foi feito ainda: apagar ou mudar algo que ja existe sempre precisa do sim do usuario. O sistema ja vai "
        "mostrar o que muda e perguntar a ele: nao diga que foi feito, nao peca confirmacao voce mesma e nao tente de "
        'novo. Escreva so o que faltar do pedido; se nada faltar, escreva apenas "Certo".'
    ),
}
RESPOSTA_EM_ETAPAS = {
    "situacao": AGUARDANDO,
    "aviso": (
        "Nada foi feito ainda: num pedido de varias etapas, o usuario confirma todas as alteracoes de uma vez. "
        "O sistema ja vai mostrar a lista e perguntar a ele. Siga com os outros passos, nao diga que foi feito e nao "
        "tente de novo."
    ),
}
# Uma ferramenta devolve {"situacao": NAO_FEITO, "mensagem": ...} quando decidiu nao fazer
# (ex: horario ocupado). A mensagem e para o usuario: apos um "sim", ela e a propria resposta.
NAO_FEITO = "nao_feito"
PEDIDO_SEM_EFEITO = "Esse pedido já foi respondido ou não vale mais. Se ainda quiser, é só pedir de novo."

# So a frase inteira conta: "sim, mas muda o horario" e uma mensagem normal.
CONFIRMACOES = {
    "sim", "sim sim", "pode", "pode sim", "sim pode", "pode fazer", "sim pode fazer", "pode fazer sim",
    "pode fazer isso", "pode ser", "confirmo", "sim confirmo", "confirma", "sim confirma", "confirmar",
    "confirmado", "pode confirmar", "sim pode confirmar", "claro", "claro que sim", "sim claro", "com certeza",
    "sim por favor", "quero", "sim quero", "faz", "sim faz", "faca", "faz isso", "sim faz isso",
}  # fmt: skip
RECUSAS = {
    "nao", "nao nao", "nao pode", "nao faz", "nao faca", "nao faz isso", "nao quero", "nao precisa",
    "nao obrigado", "nao obrigada", "melhor nao", "claro que nao", "cancela", "nao cancela", "cancelar",
    "pode cancelar", "deixa", "deixa pra la", "esquece", "negativo",
}  # fmt: skip
# Tambem so a frase inteira. Nenhuma confirma nem cancela: a KORA explica e continua esperando.
DUVIDAS = {
    "o que e isso", "que isso", "que e isso", "o que que e isso", "o que e", "o que e isso ai", "o que isso faz",
    "o que isso significa", "o que quer dizer isso", "o que isso quer dizer", "o que vai acontecer", "o que acontece",
    "o que pode dar errado", "qual o risco", "qual e o risco", "tem risco", "e perigoso", "da para desfazer",
    "da pra desfazer", "como assim", "explica", "me explica", "explica isso", "me explica isso", "explica melhor",
    "me explica melhor", "explica isso melhor", "explica de novo", "me explica de novo", "explique", "explique melhor",
    "pode explicar", "pode me explicar", "pode explicar melhor", "nao entendi", "nao entendi nada", "nao entendi isso",
    "nao entendi direito", "eu nao entendi", "repete", "repete por favor",
}  # fmt: skip
# Sem as que terminam em " por favor": o fim da expressao ja as aceita, e ler de dois jeitos a faz travar.
_UMA_DUVIDA = "|".join(sorted((d for d in DUVIDAS if not d.endswith(" por favor")), key=len, reverse=True))
_SO_DUVIDAS = re.compile(rf"(?:(?:mas|espera|calma) )*(?:{_UMA_DUVIDA})(?: (?:{_UMA_DUVIDA}|por favor))*")


@dataclass
class Acao:
    nome: str
    funcao: Callable
    argumentos: dict
    # O que aparece para o usuario: {"resumo", "titulo", "detalhes": [{"rotulo", "valor"}]}.
    # "explicacao", se houver, e o caso de explicacoes.py; sem ela vale o nome da ferramenta.
    # "falado", se houver, sao frases inteiras que so a pergunta diz (ex: o que sai e o que entra na nota).
    descricao: dict
    # Ver exige_confirmacao: como ler o que ele ja tinha, e o que havia na hora da pergunta.
    antes: Callable | None = None
    foto: object = None

    @property
    def explicacao(self) -> explicacoes.Explicacao:
        return explicacoes.achar(self.descricao.get("explicacao", self.nome))

    def mudou(self) -> bool:
        """Se o que ele viu na pergunta ja nao e o que existe agora. Sem conseguir conferir, vale como mudado."""
        try:
            return self.antes is not None and self.antes(**self.argumentos) != self.foto
        except Exception as erro:
            logger.warning("Nao consegui conferir %s antes de executar (%s)", self.nome, type(erro).__name__)
            return True


@dataclass
class Turno:
    tem_texto_de_terceiros: bool = False
    # Rotina ou pedido de varias etapas (ver rotinas.py): tambem pede o "sim", um so para tudo.
    em_etapas: bool = False
    eventos: dict[str, dict] = field(default_factory=dict)
    acoes: list[Acao] = field(default_factory=list)
    # Horarios com conflito que o usuario ainda nao conhece (ver agenda.py).
    conflitos_novos: set[tuple] = field(default_factory=set)
    # O que ja mudou de verdade neste turno: (ferramenta, argumentos, resultado).
    feitas: list[tuple[str, dict, object]] = field(default_factory=list)
    # Alguma ferramenta que altera algo chegou a rodar, mesmo que tenha dado erro no meio.
    alterou: bool = False
    # O modelo recebeu notas, agenda ou lembretes: uma pesquisa na web poderia levar trechos deles para fora.
    leu_dados: bool = False
    # O pesquisa.Resultado deste turno, no maximo um. Ele e mostrado pelo codigo, inteiro.
    pesquisa: object | None = None
    falada: bool = False


@dataclass
class Pedido:
    acoes: list[Acao]
    em_etapas: bool = False
    # O que so criava algo ja foi feito neste turno: "nao fiz nada" seria mentira.
    parcial: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    expira_em: float = field(default_factory=lambda: time.monotonic() + VALIDADE_SEGUNDOS)

    def pergunta(self) -> str:
        """Escrita pelo codigo: o texto do modelo pode ter sido induzido a descrever outra coisa."""
        pedido = f"{self._abertura}: preciso da sua confirmação para {self.resumir(self.acoes)}."
        falado = [] if len(self.acoes) > self._maximo else self._falado(self.acoes)
        return " ".join([pedido, *falado, *self._explicar_por_alto(), "Posso fazer?"])

    def explicar(self) -> str:
        """A resposta a "o que é isso?": o mesmo pedido, com tudo o que se sabe de cada acao."""
        partes = [f"{self._abertura}. Vou explicar melhor."]
        for explicacao, acoes in self._por_explicacao().items():
            falado = [] if len(acoes) > MAX_ACOES_EM_ETAPAS else self._falado(acoes)
            pedido = " ".join([f"O pedido é {_resumir(acoes, MAX_ACOES_EM_ETAPAS)}.", *falado])
            partes.append(f"{pedido}\n\n{explicacao.inteira()}")
        return "\n\n".join([*partes, "Na dúvida, diga “não”. Posso fazer?"])

    @property
    def _abertura(self) -> str:
        return "Esta parte ainda não fiz" if self.parcial else "Ainda não fiz nada"

    @staticmethod
    def _falado(acoes: list[Acao]) -> list[str]:
        return [acao.descricao["falado"] for acao in acoes if acao.descricao.get("falado")]

    def _por_explicacao(self) -> dict[explicacoes.Explicacao, list[Acao]]:
        """As acoes juntas pela explicacao, para nao repetir a mesma frase."""
        grupos = {}
        for acao in self.acoes:
            grupos.setdefault(acao.explicacao, []).append(acao)
        return grupos

    def _explicar_por_alto(self) -> list[str]:
        """Vem depois dos nomes, que podem ser de outras pessoas. Se a lista so esta na tela, os avisos serios ficam."""
        so_na_tela = len(self.acoes) > self._maximo
        frases = []
        for explicacao, acoes in self._por_explicacao().items():
            if explicacao.seria:
                quais = f", em {'uma' if len(acoes) == 1 else len(acoes)} delas" if so_na_tela else ""
                frases.append(f"Atenção{quais}: {explicacao.frase}.")
            elif not so_na_tela:
                frases.append(f"{explicacoes.maiuscula(explicacao.frase)}.")
        return [*frases, "Para ouvir melhor cada uma, diga “explica”."] if so_na_tela else frases

    @property
    def _maximo(self) -> int:
        return MAX_ACOES_EM_ETAPAS if self.em_etapas else MAX_ACOES_NA_PERGUNTA

    def resumir(self, acoes: list[Acao]) -> str:
        return _resumir(acoes, self._maximo)

    def perguntar_depois_de(self, texto: str | None) -> str:
        if not texto:
            return self.pergunta()
        # Um bloco de codigo aberto no fim engoliria a pergunta na tela e na voz.
        fecho = "\n```" if texto.count("```") % 2 else ""
        return f"{texto}{fecho}\n\n{self.pergunta()}"

    def para_tela(self) -> dict:
        return {
            "id": self.id,
            "acoes": [
                {
                    "titulo": acao.descricao["titulo"],
                    # Por ultimo, perto dos botoes e depois do que outras pessoas escreveram.
                    "detalhes": [
                        *acao.descricao["detalhes"],
                        {"rotulo": ROTULO_DA_EXPLICACAO, "valor": acao.explicacao.inteira()},
                    ],
                }
                for acao in self.acoes
            ],
        }


@dataclass
class Decisao:
    """O que fazer com a mensagem do usuario. Sem `texto`, ela segue para o modelo."""

    texto: str | None = None
    feitas: list[tuple[str, dict, object]] = field(default_factory=list)
    pedido: Pedido | None = None
    desconfiar: bool = False


# As ferramentas rodam na mesma thread de _responder (o Function Calling sincrono
# do google-genai chama a funcao direto), e cada turno tem o proprio contexto.
_turno: ContextVar[Turno | None] = ContextVar("turno", default=None)

_trava = threading.Lock()
_pedidos: dict[str, Pedido] = {}
# Como terminou o ultimo pedido ("feito" ou "sem_efeito"), ate o modelo responder outra mensagem.
_ultimo_pedido: str | None = None


@contextmanager
def novo_turno(desconfiar: bool = False, em_etapas: bool = False) -> Iterator[Turno]:
    # As etapas leem notas no caminho, e o texto delas pode ser de outra pessoa.
    turno = Turno(tem_texto_de_terceiros=desconfiar or em_etapas, em_etapas=em_etapas)
    ficha = _turno.set(turno)
    try:
        yield turno
    finally:
        _turno.reset(ficha)


def turno_atual() -> Turno | None:
    return _turno.get()


def registrar_eventos(eventos: list[dict]) -> None:
    """Anota os eventos que o modelo vai receber neste turno."""
    turno = _turno.get()
    if turno is None:
        return
    turno.eventos.update({evento["id"]: evento for evento in eventos})
    if eventos:
        turno.leu_dados = True
    if any(evento["de_terceiros"] for evento in eventos):
        turno.tem_texto_de_terceiros = True


def registrar_leitura() -> None:
    """Toda ferramenta que mostra dados do usuario ao modelo chama isto (ver tools.pesquisar_na_web)."""
    turno = _turno.get()
    if turno is not None:
        turno.leu_dados = True


def exigir_neste_turno() -> None:
    """Faz as ferramentas que alteram algo pedirem o "sim" ate o fim do turno."""
    turno = _turno.get()
    if turno is not None:
        turno.tem_texto_de_terceiros = True


def evento_listado(evento_id: str) -> dict:
    """O evento que o modelo viu neste turno; sem isso, o usuario confirmaria um id sem saber qual e."""
    turno = _turno.get()
    if turno is None or evento_id not in turno.eventos:
        raise ValueError("Evento nao encontrado: use listar_eventos_agenda antes e passe o id devolvido por ela")
    return turno.eventos[evento_id]


def foi_recusada(resultado: object) -> bool:
    return isinstance(resultado, dict) and resultado.get("situacao") == NAO_FEITO


def exige_confirmacao(
    descrever: Callable[..., dict],
    conferir: Callable[..., dict | None] | None = None,
    antes: Callable[..., object] | None = None,
) -> Callable:
    """Decorator das ferramentas que alteram algo. `descrever` recebe os mesmos argumentos e levanta erro se forem invalidos.

    `conferir`, se dado, devolve a recusa que a ferramenta daria agora: melhor
    dizer isso ja do que pedir um "sim" para algo que nao vai ser feito.

    `antes`, se dado, devolve o que o usuario ja tem e que a acao apagaria ou
    trocaria, ou None se ela so acrescenta. Havendo algo, a pergunta e feita
    sempre, mesmo a pedido direto; e, no "sim", se isso mudou, nada e feito.
    """

    def decorar(ferramenta: Callable) -> Callable:
        # wraps mantem nome, assinatura e docstring, que o Gemini le.
        @functools.wraps(ferramenta)
        def executar_ou_pedir(*args, **kwargs):
            turno = _turno.get()
            if turno is None:
                return ferramenta(*args, **kwargs)
            ligados = inspect.signature(ferramenta).bind(*args, **kwargs)
            ligados.apply_defaults()
            argumentos = dict(ligados.arguments)
            foto = antes(**argumentos) if antes else None
            if foto is not None:
                exigir_neste_turno()
            if not turno.tem_texto_de_terceiros:
                ja_alterou, turno.alterou = turno.alterou, True
                resultado = ferramenta(*args, **kwargs)
                if foi_recusada(resultado):
                    turno.alterou = ja_alterou
                else:
                    turno.feitas.append((ferramenta.__name__, argumentos, resultado))
                return resultado
            if not any(a.nome == ferramenta.__name__ and a.argumentos == argumentos for a in turno.acoes):
                recusa = conferir(**argumentos) if conferir else None
                if recusa:
                    return recusa
                descricao = descrever(**argumentos)
                turno.acoes.append(Acao(ferramenta.__name__, ferramenta, argumentos, descricao, antes, foto))
            if turno.em_etapas:
                return dict(RESPOSTA_EM_ETAPAS)
            return dict(RESPOSTA_AO_MODELO if foto is None else RESPOSTA_AO_MUDAR)

        return executar_ou_pedir

    return decorar


def concluir_turno(turno: Turno) -> Pedido | None:
    """Chamada quando o modelo respondeu: so ai o pedido passa a valer, porque so ai o usuario fica sabendo dele."""
    global _ultimo_pedido
    with _trava:
        _ultimo_pedido = None
        if not turno.acoes:
            return None
        pedido = Pedido(turno.acoes, em_etapas=turno.em_etapas, parcial=bool(turno.feitas))
        _pedidos[pedido.id] = pedido
        return pedido


def sem_inversao(texto: str) -> str:
    """Troca os caracteres invisiveis que invertem a ordem das letras na tela e fariam ler outra coisa."""
    return re.sub(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "\ufffd", texto)


def nome_curto(texto: str) -> str:
    """Prepara um nome para a frase da pergunta, que e falada e passa pelo Markdown."""
    limpo = " ".join(re.sub(r"[*_`~<>()\[\]|#\\“”]", " ", sem_inversao(texto)).split())
    return f"{limpo[:MAX_CARACTERES_NA_PERGUNTA]}…" if len(limpo) > MAX_CARACTERES_NA_PERGUNTA else limpo


def _resumir(acoes: list[Acao], maximo: int = MAX_ACOES_NA_PERGUNTA) -> str:
    if len(acoes) > maximo:
        return f"fazer {len(acoes)} alterações, listadas na tela"
    return "; ".join(acao.descricao["resumo"] for acao in acoes)


def _normalizar(texto: str) -> str:
    """Tira acentos, pontuacao simples e o nome dela. O resto ("?", emoji) fica, e ai a frase nao confirma."""
    decomposto = unicodedata.normalize("NFD", texto.casefold())
    sem_acentos = "".join(letra for letra in decomposto if not unicodedata.combining(letra))
    palavras = re.sub(r"[.,;:!…]", " ", sem_acentos).split()
    return " ".join(palavra for palavra in palavras if palavra not in ("kora", "cora"))  # "Cora" vem da fala


def _tem_duvida(frase: str) -> bool:
    """`frase` ja normalizada. So aqui o "?" nao conta: "sim?" continua sem confirmar."""
    return _SO_DUVIDAS.fullmatch(" ".join(frase.replace("?", " ").split())) is not None


def decidir(mensagem: str, escolha: dict | None = None, opcao: dict | None = None) -> Decisao:
    """Resolve o pedido pendente com a mensagem do usuario ou com o botao da tela (`escolha`: {"id", "aceita"}).

    `opcao` ({"de_terceiros"}) marca o toque em um botao de resposta (ver opcoes.py): o texto dele foi
    escolhido pelo modelo, entao nunca confirma um pedido.
    """
    global _ultimo_pedido
    with _trava:
        # Quem retira o pedido da lista e o unico que pode executa-lo.
        if escolha is None:
            frase = _normalizar(mensagem) if opcao is None else ""
            aceita, recusa, duvida = frase in CONFIRMACOES, frase in RECUSAS, _tem_duvida(frase)
            pedidos = list(_pedidos.values())
            _pedidos.clear()
        else:
            aceita = escolha.get("aceita") is True
            recusa, duvida = not aceita, False
            retirado = _pedidos.pop(str(escolha.get("id")), None)
            pedidos = [retirado] if retirado else []
        validos = [pedido for pedido in pedidos if pedido.expira_em > time.monotonic()]

        if validos and (duvida or (aceita and len(validos) > 1)):
            # Uma duvida nao decide nada. E, com dois turnos ao mesmo tempo, um "sim" nao diz a qual deles.
            # Mostra tudo e pergunta de novo, em um pedido novo: o botao do anterior deixa de valer.
            junto = Pedido(
                [acao for pedido in validos for acao in pedido.acoes],
                em_etapas=any(p.em_etapas for p in validos),
                parcial=any(p.parcial for p in validos),
            )
            _pedidos[junto.id] = junto
            return Decisao(texto=junto.explicar() if duvida else junto.pergunta(), pedido=junto)
        if pedidos:
            _ultimo_pedido = "feito" if aceita and validos else "sem_efeito"
        ultimo = _ultimo_pedido

    if pedidos and (aceita or recusa or duvida):
        if not validos:
            return Decisao(texto=PEDIDO_SEM_EFEITO)
        if recusa:
            return Decisao(texto=f"Tudo bem, não vou {_resumir([a for pedido in validos for a in pedido.acoes])}.")
        return _executar(validos[0])
    if escolha is not None or (aceita and ultimo):
        # Um "sim" repetido nao pode chegar ao modelo, que poderia repetir a acao.
        return Decisao(texto=PEDIDO_SEM_EFEITO)
    # O historico ainda cita o pedido abandonado: neste turno o modelo tambem nao age sozinho.
    # O mesmo vale para um botao escrito em um turno com texto de terceiros, que pode ter ditado o que ele diz.
    return Decisao(desconfiar=ultimo == "sem_efeito" or (opcao is not None and opcao.get("de_terceiros") is not False))


def _executar(pedido: Pedido) -> Decisao:
    feitas, falhas, recusas, resultados = [], [], [], []
    # Todas antes da primeira: duas acoes do mesmo pedido podem mexer na mesma nota.
    mudaram = [acao for acao in pedido.acoes if acao.mudou()]
    for acao in pedido.acoes:
        if any(acao is mudada for mudada in mudaram):
            continue
        try:
            resultado = acao.funcao(**acao.argumentos)
        except Exception as erro:
            # So o tipo: a mensagem do Git pode trazer o endereco com o token.
            logger.warning("Falha ao executar %s confirmada (%s)", acao.nome, type(erro).__name__)
            falhas.append(acao)
            continue
        if foi_recusada(resultado):
            recusas.append(resultado["mensagem"])
            continue
        feitas.append(acao)
        resultados.append((acao.nome, acao.argumentos, resultado))
    partes = []
    if feitas:
        partes.append(f"Pronto, acabei de {pedido.resumir(feitas)}.")
    if falhas:
        partes.append(f"Deu erro ao {pedido.resumir(falhas)}. Confira antes de pedir de novo.")
    if mudaram:
        partes.append(
            f"Faltou {pedido.resumir(mudaram)}: isso mudou depois da minha pergunta, ou não consegui conferir, então não "
            "mexi. Peça de novo e eu mostro como está agora."
        )
    partes += recusas
    return Decisao(texto=" ".join(partes), feitas=resultados)
