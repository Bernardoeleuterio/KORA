const test = require("node:test");
const assert = require("node:assert/strict");

// Navegador de mentira, so com o que pesquisa.js usa.
class Elemento {
    constructor(tipo) {
        Object.assign(this, { tipo, filhos: [], atributos: {}, textContent: "", placeholder: "Escreva para a KORA" });
    }
    append(...filhos) {
        this.filhos.push(...filhos);
    }
    appendChild(filho) {
        this.filhos.push(filho);
    }
    setAttribute(nome, valor) {
        this.atributos[nome] = valor;
    }
    addEventListener() {}
    todos(tipo) {
        return this.filhos.flatMap((filho) => [...(filho.tipo === tipo ? [filho] : []), ...filho.todos(tipo)]);
    }
}
const daPagina = { "botao-pesquisa": new Elemento("button"), "campo-mensagem": new Elemento("input") };
const espera = new Elemento("span");
globalThis.document = {
    getElementById: (id) => daPagina[id],
    querySelector: () => espera,
    createElement: (tipo) => new Elemento(tipo),
};
const { lerFonte, montarFontes, mostrarAndamento, ligarPesquisa, oferecerPesquisa } = require("../../frontend/js/pesquisa.js");

const fonte = (n) => ({ titulo: `Página ${n}`, endereco: `https://exemplo.com/${n}`, site: "exemplo.com" });

test("so aceita enderecos http e https", () => {
    for (const endereco of ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,x", "file:///c:/x", "obsidian://open", "//exemplo.com", "", null, undefined, 3]) {
        assert.equal(lerFonte({ titulo: "x", endereco, site: "exemplo.com" }), null, String(endereco));
    }
    assert.equal(lerFonte(null), null);
    assert.equal(lerFonte({ titulo: "x", endereco: "http://exemplo.com/a" }).endereco, "http://exemplo.com/a");
});

test("o site mostrado e o do endereco, e nao o que veio escrito", () => {
    assert.equal(lerFonte({ titulo: "x", endereco: "https://banco.com@outro.com/a", site: "banco.com" }).site, "outro.com");
    assert.deepEqual(lerFonte({ endereco: "https://www.exemplo.com/a" }), {
        titulo: "exemplo.com",
        endereco: "https://www.exemplo.com/a",
        site: "exemplo.com",
    });
});

test("sem fontes que valham, nada aparece", () => {
    for (const fontes of [undefined, null, [], "texto", {}, [{ titulo: "x", endereco: "javascript:alert(1)" }]]) {
        assert.equal(montarFontes(fontes), null);
    }
});

test("cada fonte abre em outra aba sem contar de onde veio, e o titulo e so texto", () => {
    const [link] = montarFontes([{ ...fonte(1), titulo: "<img src=x onerror=alert(1)>" }]).todos("a");
    assert.deepEqual([link.target, link.rel, link.referrerPolicy], ["_blank", "noopener noreferrer", "no-referrer"]);
    assert.equal(link.todos("strong")[0].textContent, "<img src=x onerror=alert(1)>");
    assert.equal(link.todos("img").length, 0);
});

test("lista curta ja vem aberta, e a longa, recolhida", () => {
    assert.equal(montarFontes([1, 2, 3].map(fonte)).open, true);
    const longa = montarFontes([1, 2, 3, 4].map(fonte));
    assert.equal(longa.open, false);
    assert.equal(longa.todos("summary")[0].textContent, "Fontes (4)");
});

test("andamento troca o Pensando e volta", () => {
    mostrarAndamento("Lendo 5 páginas");
    assert.equal(espera.textContent, "Lendo 5 páginas");
    for (const vazio of ["", "  ", undefined, { a: 1 }]) {
        mostrarAndamento(vazio);
        assert.equal(espera.textContent, "Pensando");
    }
});

test("o botao diz se esta ligado, e nao so pela cor", () => {
    ligarPesquisa(true);
    assert.equal(daPagina["botao-pesquisa"].atributos["aria-pressed"], "true");
    assert.equal(daPagina["campo-mensagem"].placeholder, "Pesquisar na web");
    ligarPesquisa(false);
    assert.equal(daPagina["botao-pesquisa"].atributos["aria-pressed"], "false");
    assert.equal(daPagina["campo-mensagem"].placeholder, "Escreva para a KORA");
});

test("cada fonte guarda o numero citado no texto", () => {
    const itens = montarFontes([fonte(1), { titulo: "x", endereco: "javascript:alert(1)" }, fonte(3)]).todos("li");
    assert.deepEqual(itens.map((item) => item.value), [1, 3]);
});

test("o botao so aparece quando o servidor tem a pesquisa, e nunca fica ligado escondido", () => {
    const botao = daPagina["botao-pesquisa"];
    oferecerPesquisa(true);
    assert.equal(botao.hidden, false);
    ligarPesquisa(true);
    oferecerPesquisa(false);
    assert.deepEqual([botao.hidden, botao.atributos["aria-pressed"]], [true, "false"]);
    ligarPesquisa(true);
    assert.equal(botao.atributos["aria-pressed"], "false");
    assert.equal(daPagina["campo-mensagem"].placeholder, "Escreva para a KORA");
    oferecerPesquisa(true);
});
