"""O que cada acao faz, em palavras simples, para o usuario ouvir e ler antes do "sim" (ver confirmacao.py).

Tudo aqui e fixo: nenhum nome de nota, convite, arquivo ou ferramenta entra nestes textos, e o modelo nao os
escreve. Quem descreve a acao pode so escolher um caso daqui (descricao["explicacao"]); sem isso vale o nome dela.
Acao nova sem texto aqui cai em SEM_EXPLICACAO, que manda desconfiar.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Explicacao:
    # O que muda, para onde vai e se da para desfazer: dita em toda pergunta, entao uma frase curta.
    frase: str
    # O resto: fica na tela e e dito quando ele pede para explicar.
    detalhe: str
    # Envia para fora, apaga ou poe outro para trabalhar: o aviso e dito mesmo quando a lista e grande.
    seria: bool = False

    def inteira(self) -> str:
        return f"{maiuscula(self.frase)}. {self.detalhe}"


def maiuscula(frase: str) -> str:
    return frase[0].upper() + frase[1:]


SEM_EXPLICACAO = Explicacao(
    "não sei explicar bem esta ação; na dúvida, diga não",
    "Não sei dizer o que ela muda, para onde vai nem se dá para desfazer.",
    seria=True,
)

_DESFAZ_NOTA = "Para voltar atrás, diga “desfaz isso”; só não funciona se a nota mudar de novo antes."
_DESFAZ_AGENDA = "Para voltar atrás, diga “desfaz isso”. Se eu reiniciar antes, aí só na própria agenda."
_AGENTE = (
    "O projeto original não muda: nada da cópia volta sozinho. Ele gasta o uso da sua conta nesse agente. Dá para "
    "mandar parar no meio, mas o que ele já leu não volta."
)
_ENVIO = (
    "Vão só os arquivos da lista, em um branch novo; o principal não muda no GitHub. Eu não sei desfazer o envio: "
    "para tirar, é preciso apagar o branch no site do GitHub"
)

EXPLICACOES = {
    # Notas e memoria
    "criar_nota": Explicacao(
        "cria uma nota nova no seu cofre, e dá para desfazer",
        f"Nenhuma outra nota muda. Ela vai também para a cópia do cofre no GitHub. {_DESFAZ_NOTA}",
    ),
    "trocar_nota": Explicacao(
        "o que sai é apagado dessa nota, e ela fica só com o texto que está na tela; dá para desfazer",
        f"Confira na tela se o texto novo tem tudo o que você quer manter. {_DESFAZ_NOTA}",
        seria=True,
    ),
    "acrescentar_na_nota": Explicacao(
        "o que já está nessa nota continua, e entra um texto novo; dá para desfazer",
        f"Nada do que você escreveu é apagado. {_DESFAZ_NOTA}",
    ),
    "registrar_memoria": Explicacao(
        "fica nas suas notas e eu passo a levar isso em conta sempre; dá para desfazer",
        f"Confira se é verdade, porque muda as minhas respostas daqui para a frente. {_DESFAZ_NOTA}",
    ),
    "_guardar_conversa": Explicacao(
        "vai só para as suas notas, e dá para desfazer",
        f"Só o texto que está na tela é guardado, e nada do que já existe é apagado. {_DESFAZ_NOTA}",
    ),
    "desfazer_mudanca": Explicacao(
        "volta ao que era antes dessa mudança, e dá para refazer",
        "O que essa mudança tinha criado some, e o que ela tinha apagado volta. Se você se arrepender, peça para "
        "refazer; na agenda, isso só funciona enquanto eu não reiniciar.",
    ),
    # Agenda
    "criar_evento_agenda": Explicacao(
        "entra só na sua Google Agenda, e dá para desfazer",
        f"Ninguém é convidado nem avisado. {_DESFAZ_AGENDA}",
    ),
    "mudar_evento_agenda": Explicacao(
        "muda na sua Google Agenda, e dá para desfazer",
        f"Se o evento se repete, muda só esse dia. {_DESFAZ_AGENDA}",
    ),
    "mudar_evento_com_convidados": Explicacao(
        "a mudança aparece também na agenda dos convidados; dá para desfazer, mas eles podem já ter visto",
        f"Se o evento se repete, muda só esse dia. {_DESFAZ_AGENDA}",
        seria=True,
    ),
    "remover_evento_agenda": Explicacao(
        "o evento sai da sua agenda, e também da agenda dos convidados se for seu; só dá para desfazer enquanto eu "
        "não reiniciar",
        "Para voltar atrás, diga “desfaz isso” logo em seguida. Ele pode voltar sem os convidados, sem o link da "
        "chamada e sem os anexos.",
        seria=True,
    ),
    # Lembretes e rotinas
    "criar_lembrete_por_assunto": Explicacao(
        "eu aviso quando você falar desse assunto, e dá para cancelar quando quiser",
        "Fica guardado nas suas notas e não envia nada a ninguém.",
    ),
    "concluir_lembrete": Explicacao(
        "eu paro de avisar sobre isso, e dá para desfazer",
        f"O lembrete continua escrito na sua nota, marcado como encerrado. {_DESFAZ_NOTA}",
    ),
    "silenciar_lembretes": Explicacao(
        "eu paro de lembrar por esse tempo e depois volto sozinha",
        "Nenhum lembrete é apagado, e os avisos de compromissos continuam. Para voltar antes, é só pedir.",
    ),
    "voltar_lembretes": Explicacao(
        "eu volto a lembrar agora, e dá para silenciar de novo",
        "Nenhum lembrete muda.",
    ),
    "_salvar_rotina": Explicacao(
        "fica nas suas notas e só age quando você chamar; dá para mudar ou apagar depois",
        "Quando você chamar, eu ainda peço o seu “sim” antes de alterar algo.",
    ),
    "mudar_rotina": Explicacao(
        "os passos de hoje saem e entram os novos; dá para desfazer",
        f"Ela só age quando você chamar, e eu ainda peço o seu “sim” antes de alterar algo. {_DESFAZ_NOTA}",
    ),
    "_apagar_rotina": Explicacao(
        "a rotina deixa de existir e a frase dela não faz mais nada; dá para desfazer",
        f"O que ela já fez antes continua feito. {_DESFAZ_NOTA}",
        seria=True,
    ),
    # Internet e computador
    "_pesquisar_com_sim": Explicacao(
        "essa pergunta sai para a internet, e isso não dá para desfazer",
        "Ela vai para o serviço de pesquisa e para o Gemini. Nada seu é alterado. Se tiver nome, saúde, dinheiro ou "
        "outro dado pessoal nela, diga não.",
        seria=True,
    ),
    "_abrir_aplicativo": Explicacao(
        "só abre o programa neste computador; para voltar atrás, é só fechar",
        "Eu não mexo em nada dentro dele, e só abro os programas da sua lista.",
    ),
    "_abrir_site": Explicacao(
        "esse site recebe o endereço inteiro que está na tela, e isso não dá para desfazer; se não conhece o site, "
        "diga não",
        "Ele abre no seu navegador, com as contas em que você já entrou. Eu não leio a página nem clico nela.",
        seria=True,
    ),
    "controlar_midia": Explicacao(
        "só mexe no som ou no vídeo deste computador, e dá para mudar de volta",
        "É como apertar a tecla de mídia do teclado. Nada é apagado nem enviado.",
    ),
    # Agentes
    "agente_so_le": Explicacao(
        "ele lê uma cópia do projeto, e o que ele lê vai para a empresa dele; isso não dá para desfazer",
        f"Nesta tarefa ele não pode alterar arquivos. {_AGENTE}",
        seria=True,
    ),
    "agente_altera": Explicacao(
        "ele trabalha sozinho em uma cópia do projeto e pode errar; o que ele lê vai para a empresa dele, e isso não "
        "dá para desfazer",
        f"Confira o que ele fez antes de usar. {_AGENTE}",
        seria=True,
    ),
    # Projetos
    "enviar_projeto_publico": Explicacao(
        "o repositório é PÚBLICO: qualquer pessoa vai poder ver e copiar esses arquivos, e não dá para desfazer de "
        "verdade",
        f"{_ENVIO}, e quem já copiou continua com eles.",
        seria=True,
    ),
    "enviar_projeto_privado": Explicacao(
        "os arquivos saem deste computador para um repositório privado no GitHub, e eu não sei desfazer isso",
        f"Só vê quem tem acesso a esse repositório. {_ENVIO}.",
        seria=True,
    ),
    "enviar_projeto_nao_sei": Explicacao(
        "não consegui conferir se o repositório é público: qualquer pessoa pode acabar vendo esses arquivos, e não dá "
        "para desfazer de verdade",
        f"Se não tiver certeza de que ele é privado, diga não. {_ENVIO}, e quem já copiou continua com eles.",
        seria=True,
    ),
    "_guardar_resumo_do_projeto": Explicacao(
        "o resumo vai só para as suas notas, e dá para desfazer",
        f"Nada do que já existe na nota é apagado. {_DESFAZ_NOTA}",
    ),
    "_puxar_projeto": Explicacao(
        "os arquivos do projeto neste computador passam a ser os do GitHub, e eu não sei desfazer isso",
        "Se houver mudança sua ainda não salva, ou se os dois lados forem diferentes, eu paro sem mexer em nada.",
        seria=True,
    ),
    # Conectores: a KORA nao sabe o que cada ferramenta de fora faz.
    "conector": Explicacao(
        "isto manda dados para um serviço de fora, e eu não sei explicar bem esta ação; na dúvida, diga não",
        "Vai para esse serviço tudo o que está nos campos da tela, e pode não dar para desfazer. Os nomes da ferramenta "
        "e dos campos foram escritos por ele, não por mim.",
        seria=True,
    ),
}


def achar(chave: str) -> Explicacao:
    return EXPLICACOES.get(chave, SEM_EXPLICACAO)
