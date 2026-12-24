"""O que a KORA confere na agenda antes de marcar ou mudar um evento, e a procura de horarios livres.

O choque de horario e decidido aqui, nao pelo modelo: com conflito nada e
gravado, e volta uma mensagem pronta para o usuario. Ela precisa se bastar,
porque uma acao confirmada pela trava (ver confirmacao.py) nao passa pelo modelo.
"""

import logging
from datetime import date, datetime, timedelta

from backend.brain import confirmacao, google_agenda, horarios
from backend.brain.llm import DIAS_DA_SEMANA
from backend.brain.memoria import FUSO_BRASILIA

logger = logging.getLogger("kora.agenda")

MAX_DIAS_DA_PROCURA = 31
MAX_CONFLITOS_NA_FRASE = 3
CAMPOS_PARA_O_MODELO = ("id", "titulo", "inicio", "fim", "de_terceiros")

AVISO_AO_MODELO = "Nada foi alterado. Conte isso ao usuario e espere a resposta dele; nao tente de novo agora."

# Horarios (inicio, fim) cujo conflito ja apareceu em alguma resposta.
_ja_avisados: set[horarios.Intervalo] = set()


def _agora() -> datetime:
    return datetime.now(FUSO_BRASILIA)


def _recusar(mensagem: str, **dados) -> dict:
    return {"situacao": confirmacao.NAO_FEITO, "mensagem": mensagem, "aviso": AVISO_AO_MODELO, **dados}


def _para_o_modelo(eventos: list[dict]) -> list[dict]:
    """Sem a descricao, que nao faz falta aqui; o titulo ja pode ter sido escrito por outra pessoa."""
    confirmacao.registrar_eventos(eventos)
    return [{campo: evento[campo] for campo in CAMPOS_PARA_O_MODELO} for evento in eventos]


def _nome(evento: dict) -> str:
    return f"“{confirmacao.nome_curto(evento['titulo'])}”"


def _juntar(partes: list[str], ligacao: str = "e") -> str:
    return f" {ligacao} ".join(filter(None, [", ".join(partes[:-1]), partes[-1]]))


def _listar_nomes(eventos: list[dict], dia: date) -> str:
    nomes = [
        f"{_nome(evento)} {horarios.periodo_falado(*horarios.limites(evento), dia)}"
        for evento in eventos[:MAX_CONFLITOS_NA_FRASE]
    ]
    if len(eventos) > MAX_CONFLITOS_NA_FRASE:
        nomes.append(f"mais {len(eventos) - MAX_CONFLITOS_NA_FRASE}")
    return _juntar(nomes)


def _registrar_aviso(horario: horarios.Intervalo) -> None:
    turno = confirmacao.turno_atual()
    if turno is not None and horario not in _ja_avisados:
        turno.conflitos_novos.add(horario)
    _ja_avisados.add(horario)


def _usuario_pode_ter_autorizado(horario: horarios.Intervalo) -> bool:
    """Falso se o conflito so apareceu neste turno: o usuario ainda nao soube dele."""
    turno = confirmacao.turno_atual()
    return turno is None or horario not in turno.conflitos_novos


def _conferir(
    nao_fiz: str, inicio: datetime, fim: datetime, marcar_mesmo: bool, ignorar_id: str = ""
) -> tuple[dict | None, dict]:
    """Devolve a recusa, se houver, e o que contar ao usuario caso a acao siga em frente."""
    horario = (inicio, fim)
    forcar = marcar_mesmo and _usuario_pode_ter_autorizado(horario)
    try:
        eventos = google_agenda.listar_compromissos(inicio, max(fim, horarios.dia_seguinte(inicio)))
    except google_agenda.GoogleAgendaError:
        # Agenda nao configurada: a gravacao tambem falharia, com esta mesma explicacao.
        raise
    except Exception as erro:
        logger.warning("Falha ao conferir conflito na agenda (%s)", type(erro).__name__)
        if forcar:
            return None, {"aviso": "Nao deu para conferir se havia conflito neste horario; diga isso ao usuario."}
        _registrar_aviso(horario)
        return _recusar(
            f"{nao_fiz}: não consegui conferir se esse horário está livre. "
            "Peça de novo daqui a pouco, ou me diga para marcar assim mesmo."
        ), {}

    dia = inicio.astimezone(FUSO_BRASILIA).date()
    choques = horarios.conflitos(eventos, inicio, fim, ignorar_id)
    do_dia = horarios.de_dia_inteiro(eventos, inicio, fim, ignorar_id)
    dados = {}
    if do_dia:
        dados["eventos_de_dia_inteiro"] = _para_o_modelo(do_dia)
    if choques:
        dados["conflitos"] = _para_o_modelo(choques)
    if not choques or forcar:
        if choques:
            dados["aviso"] = "Ficou no mesmo horario dos eventos em conflitos; diga isso ao usuario."
        return None, dados

    _registrar_aviso(horario)
    vagas = horarios.sugerir(eventos, inicio, fim, _agora(), ignorar_id)
    frases = [f"{nao_fiz}: você já tem {_listar_nomes(choques, dia)}."]
    if do_dia:
        nomes = _juntar([_nome(evento) for evento in do_dia[:MAX_CONFLITOS_NA_FRASE]])
        frases.append(f"O dia também tem {nomes}, de dia inteiro.")
    # Sem pergunta de sim ou nao: depois de uma confirmacao, um "sim" sozinho nao chega ao modelo.
    if vagas:
        opcoes = _juntar([f"às {horarios.hora_falada(comeco)}" for comeco, _ in vagas], "ou")
        frases.append(f"No mesmo dia dá {opcoes}. Me diga qual prefere, ou para marcar assim mesmo.")
    else:
        frases.append(
            "Não achei outro horário livre no mesmo dia depois desse. Me diga outro dia, ou para marcar assim mesmo."
        )
    dados["horarios_livres"] = [{"inicio": c.isoformat(), "fim": f.isoformat()} for c, f in vagas]
    return _recusar(" ".join(frases), **dados), {}


def conferir_evento_novo(titulo: str, inicio: str, fim: str, marcar_mesmo: bool = False) -> tuple[dict | None, dict]:
    comeco, termino = horarios.ler_data_hora(inicio), horarios.ler_data_hora(fim)
    if termino <= comeco:
        raise ValueError("O fim precisa ser depois do inicio")
    quando = f"{comeco.astimezone(FUSO_BRASILIA):%d/%m} às {horarios.hora_falada(comeco)}"
    nao_fiz = f"Não marquei “{confirmacao.nome_curto(titulo)}” em {quando}"
    return _conferir(nao_fiz, comeco, termino, marcar_mesmo)


def criar(titulo: str, inicio: str, fim: str, descricao: str, marcar_mesmo: bool) -> dict:
    recusa, avisos = conferir_evento_novo(titulo, inicio, fim, marcar_mesmo)
    if recusa:
        return recusa
    evento = google_agenda.criar_evento(titulo, horarios.ler_data_hora(inicio), horarios.ler_data_hora(fim), descricao)
    return {**evento, **avisos} if avisos else evento


def descrever_mudanca(antes: dict, depois: dict) -> str:
    """A parte da frase que diz o que muda, ex: "para 11/08/2026 às 14:00"."""
    partes = []
    if depois["inicio"] != antes["inicio"]:
        partes.append(f"para {horarios.data_do_evento(depois['inicio'])}")
    elif depois["fim"] != antes["fim"]:
        partes.append(f"para terminar em {horarios.data_do_evento(depois['fim'])}")
    if depois["titulo"] != antes["titulo"]:
        partes.append(f"com o nome “{confirmacao.nome_curto(depois['titulo'])}”")
    return ", ".join(partes)


def aplicar_mudanca(antes: dict, novo_inicio: str, novo_fim: str, novo_titulo: str) -> dict:
    """O evento como vai ficar. Levanta HorarioInvalido se o pedido nao fizer sentido."""
    inicio, fim = horarios.novo_horario(antes, novo_inicio.strip(), novo_fim.strip())
    depois = {**antes, "inicio": inicio, "fim": fim, "titulo": novo_titulo.strip() or antes["titulo"]}
    if horarios.limites(depois) == horarios.limites(antes):
        # O mesmo horario escrito de outro jeito (ex: em outro fuso) nao e mudanca.
        depois |= {"inicio": antes["inicio"], "fim": antes["fim"]}
    return depois


def _planejar_mudanca(
    evento_id: str, novo_inicio: str, novo_fim: str, novo_titulo: str, marcar_mesmo: bool
) -> tuple[dict | None, dict, dict, dict]:
    """Devolve a recusa, se houver, o evento como esta, como vai ficar e o que contar ao usuario."""
    antes = google_agenda.buscar_evento(evento_id)
    confirmacao.registrar_eventos([antes])
    nao_fiz = f"Não mudei {_nome(antes)}"
    if antes["impedimento"]:
        return _recusar(f"{nao_fiz}: {antes['impedimento']}."), antes, antes, {}
    try:
        depois = aplicar_mudanca(antes, novo_inicio, novo_fim, novo_titulo)
    except horarios.HorarioInvalido as erro:
        return _recusar(f"{nao_fiz}: {erro}."), antes, antes, {}
    if depois == antes:
        return _recusar(f"{nao_fiz}: ele já está assim."), antes, antes, {}
    recusa, avisos = None, {}
    mudou_horario = (depois["inicio"], depois["fim"]) != (antes["inicio"], antes["fim"])
    if mudou_horario and antes["ocupa"] and not horarios.dia_inteiro(antes):
        recusa, avisos = _conferir(
            f"{nao_fiz} {descrever_mudanca(antes, depois)}", *horarios.limites(depois), marcar_mesmo, evento_id
        )
    return recusa, antes, depois, avisos


def conferir_mudanca(
    evento_id: str, novo_inicio: str, novo_fim: str, novo_titulo: str, marcar_mesmo: bool
) -> dict | None:
    return _planejar_mudanca(evento_id, novo_inicio, novo_fim, novo_titulo, marcar_mesmo)[0]


def mudar(evento_id: str, novo_inicio: str, novo_fim: str, novo_titulo: str, marcar_mesmo: bool) -> dict:
    """Muda o evento e devolve `antes` e `depois`, no formato de listar_eventos."""
    recusa, antes, depois, avisos = _planejar_mudanca(evento_id, novo_inicio, novo_fim, novo_titulo, marcar_mesmo)
    if recusa:
        return recusa
    titulo = depois["titulo"] if depois["titulo"] != antes["titulo"] else ""
    novo = google_agenda.mudar_evento(evento_id, depois["inicio"], depois["fim"], titulo)
    resultado = {
        "antes": {campo: antes[campo] for campo in novo},
        "depois": novo,
        "mudanca": descrever_mudanca(antes, depois),
        **avisos,
    }
    if antes["repete"]:
        resultado["repeticao"] = "So esta ocorrencia mudou; as outras do evento que se repete continuam iguais."
    if antes["tem_convidados"]:
        resultado["convidados"] = "O evento tem convidados, e a mudanca aparece na agenda deles tambem."
    return resultado


def _ler_hora(texto: str, fim_do_dia: bool = False) -> timedelta:
    if fim_do_dia and texto in ("24:00", "00:00"):
        return timedelta(days=1)
    momento = datetime.strptime(texto, "%H:%M")
    return timedelta(hours=momento.hour, minutes=momento.minute)


def procurar_livres(
    data_inicial: str, data_final: str, duracao_minutos: int, hora_inicial: str, hora_final: str
) -> dict:
    primeiro = date.fromisoformat(data_inicial)
    ultimo = date.fromisoformat(data_final or data_inicial)
    janela = (_ler_hora(hora_inicial), _ler_hora(hora_final, fim_do_dia=True))
    agora = _agora()
    if duracao_minutos <= 0:
        raise ValueError("A duracao precisa ser maior que zero")
    if ultimo < primeiro or janela[1] <= janela[0]:
        raise ValueError("O fim do periodo precisa ser depois do inicio; para virar a noite, consulte cada dia")
    if ultimo < agora.date():
        raise ValueError("Esse periodo ja passou")
    primeiro = max(primeiro, agora.date())
    if (ultimo - primeiro).days >= MAX_DIAS_DA_PROCURA:
        raise ValueError(f"Periodo longo demais: consulte ate {MAX_DIAS_DA_PROCURA} dias por vez")

    comeco, termino = horarios.meia_noite(primeiro), horarios.meia_noite(ultimo + horarios.UM_DIA)
    eventos = google_agenda.listar_compromissos(comeco, termino)
    dias = horarios.livres_por_dia(eventos, primeiro, ultimo, janela, timedelta(minutes=duracao_minutos), agora)
    resultado = {
        "dias": [
            {
                "dia": f"{DIAS_DA_SEMANA[dia.weekday()]}, {dia.isoformat()}",
                "livre": [
                    f"{inicio:%H:%M} às {'24:00' if fim == horarios.dia_seguinte(inicio) else f'{fim:%H:%M}'}"
                    for inicio, fim in livres
                ],
            }
            for dia, livres in dias
        ]
    }
    if not any(dia["livre"] for dia in resultado["dias"]):
        resultado["aviso"] = "Nenhum horario livre com essa duracao no periodo e nas horas pedidas."
    do_dia = horarios.de_dia_inteiro(eventos, comeco, termino)
    if do_dia:
        # Nao tiram o horario da lista, mas uma viagem interessa a quem pergunta.
        resultado["eventos_de_dia_inteiro"] = _para_o_modelo(do_dia)
    return resultado
