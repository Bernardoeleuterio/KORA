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
const { lerFonte, montarFontes, montarSugestoes, mostrarAndamento, ligarPesquisa } = require("../../frontend/js/pesquisa.js");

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

test("sugestoes do Google so em quadro isolado, sem mudar o HTML", () => {
    const html = '<style>.chip{color:red}</style><a class="chip" href="https://www.google.com/search?q=a">a</a><script>x()</script>';
    const [quadro] = montarSugestoes([html]).filhos;
    assert.equal(quadro.tipo, "iframe");
    assert.equal(quadro.atributos.sandbox, "allow-popups allow-popups-to-escape-sandbox");
    assert.equal(quadro.referrerPolicy, "no-referrer");
    assert.equal(quadro.title, "Sugestões de busca do Google");
    assert.ok(quadro.srcdoc.endsWith(html));
    const [cabecalho] = quadro.srcdoc.split(html);
    assert.match(cabecalho, /Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"/);
    assert.match(cabecalho, /<base target="_blank">/);
});

test("sem sugestoes, nada aparece, e no maximo cinco", () => {
    for (const nada of [undefined, null, [], "<b>x</b>", {}, ["", "  ", 3, null]]) assert.equal(montarSugestoes(nada), null);
    const quadros = montarSugestoes(Array(7).fill("<b>x</b>")).filhos;
    assert.equal(quadros.length, 5);
    assert.equal(quadros[1].title, "Sugestões de busca do Google (2 de 5)");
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
