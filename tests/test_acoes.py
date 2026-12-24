from google.genai import types

from backend.brain import acoes


class FakeResposta:
    def __init__(self, *chamadas):
        self.automatic_function_calling_history = [types.UserContent(parts=[types.Part(text="oi")])]
        for nome, args, retorno in chamadas:
            self.automatic_function_calling_history += [
                types.ModelContent(parts=[types.Part.from_function_call(name=nome, args=args)]),
                types.UserContent(parts=[types.Part.from_function_response(name=nome, response=retorno)]),
            ]


def test_lista_notas_lidas_com_link_e_evento_criado(monkeypatch):
    monkeypatch.setattr(acoes.config, "OBSIDIAN_VAULT_NOME", "Meu Vault")

    resultado = acoes.listar(
        FakeResposta(
            ("ler_nota", {"caminho_relativo": "Faculdade/SQL básico.md"}, {"result": "..."}),
            ("ler_nota", {"caminho_relativo": "Faculdade/SQL básico.md"}, {"result": "..."}),
            ("criar_evento_agenda", {"titulo": "Dentista"}, {"result": {}}),
        )
    )

    assert [a["texto"] for a in resultado] == ["Leu Faculdade/SQL básico", "Criou o evento Dentista"]
    assert resultado[0]["link"] == "obsidian://open?vault=Meu%20Vault&file=Faculdade%2FSQL%20b%C3%A1sico"
    assert "link" not in resultado[1]


def test_busca_mostra_as_notas_consultadas_sem_repetir():
    trechos = [{"caminho": "a.md", "secao": "1"}, {"caminho": "a.md", "secao": "2"}, {"caminho": "b.md", "secao": ""}]
    resultado = acoes.listar(FakeResposta(("buscar_notas_por_significado", {"consulta": "x"}, {"result": trechos})))

    assert [a["texto"] for a in resultado] == ["Consultou a", "Consultou b"]


def test_nao_mostra_acao_que_falhou_nem_memoria_recusada():
    resultado = acoes.listar(
        FakeResposta(
            ("criar_evento_agenda", {"titulo": "Dentista"}, {"error": "sem permissao"}),
            ("registrar_memoria", {"tipo": "fato", "texto": "senha"}, {"result": "Nao registrei: parece segredo"}),
        )
    )

    assert resultado == []


def test_resposta_sem_ferramentas_nao_tem_acoes():
    assert acoes.listar(object()) == []
