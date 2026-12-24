from backend.brain import pedacos

NOTA = """---
tipo: projeto
---

# Projeto

Texto de abertura do projeto com alguma informacao.

## Etapa 1

Primeira etapa com detalhes suficientes.

### Notas

Detalhe da primeira etapa que fica junto.

## Etapa 2

```bash
# isto e um comentario, nao um titulo
```

Segunda etapa com detalhes suficientes.
"""


def test_dividir_separa_por_secao_e_junta_subsecoes_curtas():
    resultado = pedacos.dividir(NOTA)

    assert [p.secao for p in resultado] == ["Projeto", "Projeto > Etapa 1", "Projeto > Etapa 2"]
    assert "Detalhe da primeira etapa" in resultado[1].texto
    assert "# isto e um comentario" in resultado[2].texto
    assert "tipo: projeto" not in "".join(p.texto for p in resultado)


def test_dividir_nao_junta_secoes_diferentes_nem_guarda_as_vazias():
    diario = "# Dia\n\n## Faculdade\n\n- \n\n## Trabalho\n\n- Reuniao com o cliente sobre o prazo.\n"

    assert [p.secao for p in pedacos.dividir(diario)] == ["Dia > Trabalho"]


def test_dividir_corta_secao_longa_com_sobreposicao_e_sem_perder_texto():
    linhas = [f"- item numero {i:04d} da lista" for i in range(400)]
    resultado = pedacos.dividir("## Lista\n" + "\n".join(linhas))

    assert len(resultado) > 1
    assert all(len(p.texto) <= pedacos.MAX_CARACTERES for p in resultado)
    assert all(any(linha in p.texto for p in resultado) for linha in linhas)
    assert resultado[1].texto.split("\n")[0] in resultado[0].texto
    assert {p.secao for p in resultado} == {"Lista"}


def test_dividir_corta_linha_gigante():
    resultado = pedacos.dividir("palavra " * 2000)

    assert all(len(p.texto) <= pedacos.MAX_CARACTERES for p in resultado)
    assert sum(p.texto.count("palavra") for p in resultado) >= 2000
    assert all(len(p.texto) <= pedacos.MAX_CARACTERES for p in pedacos.dividir("x" * 5000))


def test_ler_secao_inclui_subsecoes_e_para_na_proxima():
    texto = pedacos.ler_secao(NOTA, "Etapa 1")

    assert "Primeira etapa" in texto and "Detalhe da primeira" in texto
    assert "Segunda etapa" not in texto
    assert pedacos.ler_secao(NOTA, "projeto > etapa 1") == texto
    assert pedacos.ler_secao(NOTA, "## Etapa 1") == texto


def test_ler_secao_prefere_titulo_exato_e_devolve_none_se_nao_achar():
    nota = "## Etapa 10\ndez\n\n## Etapa 1\num"

    assert pedacos.ler_secao(nota, "Etapa 1") == "## Etapa 1\num"
    assert pedacos.ler_secao(nota, "Etapa 7") is None
    assert pedacos.ler_secao(nota, " ") is None
