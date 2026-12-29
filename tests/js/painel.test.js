const test = require("node:test");
const assert = require("node:assert/strict");

globalThis.MalhaDoGlobo = require("../../frontend/js/globo-malha.js");
const Painel = require("../../frontend/js/painel.js");

// Navegador de mentira, so com o que a lista de comodos usa.
class Elemento {
    constructor() {
        const classes = new Set();
        Object.assign(this, { filhos: [], textContent: "", title: "" });
        this.classList = {
            contains: (nome) => classes.has(nome),
            toggle: (nome, liga) => (liga ? classes.add(nome) : classes.delete(nome)),
        };
    }
    appendChild(filho) {
        this.filhos.push(filho);
        return filho;
    }
    replaceChildren() {
        this.filhos = [];
    }
}

function montar(t) {
    t.mock.timers.enable({ apis: ["setInterval"] });
    const partes = {};
    globalThis.document = {
        createElement: () => new Elemento(),
        getElementById: (id) => (partes[id] ??= new Elemento()),
    };
    const recebidas = [];
    const painel = new Painel({ setPastas: (pastas) => recebidas.push(pastas) }, "");
    const lista = () => partes.palacio.filhos.map(({ filhos }) => filhos.map((parte) => parte.textContent).join(" "));
    const acesas = () => partes.palacio.filhos.filter((linha) => linha.classList.contains("acesa")).map(({ filhos }) => filhos[0].textContent);
    return { painel, partes, recebidas, lista, acesas };
}
const usar = (...notas) => notas.map((nota) => ({ link: `obsidian://open?vault=x&file=${encodeURIComponent(nota)}` }));

test("a lista traz os comodos do maior para o menor, e o globo recebe a mesma conta", (t) => {
    const { painel, partes, recebidas, lista } = montar(t);
    painel._mostrarPastas([{ nome: "Estudos", total: 27 }, { nome: "Projetos", total: 34 }]);
    assert.deepEqual(lista(), ["Projetos 34", "Estudos 27"]);
    assert.equal(partes["palacio-total"].textContent, "61 notas");
    assert.equal(partes["palacio-uso"].textContent, "Cada ponto com aro é uma nota");
    assert.deepEqual(recebidas, [[{ nome: "Projetos", total: 34 }, { nome: "Estudos", total: 27 }]]);
});

test("a pasta Pessoal nunca aparece: nem o nome, nem a contagem, nem o uso", (t) => {
    const { painel, partes, recebidas, lista } = montar(t);
    painel._mostrarPastas([{ nome: "Pessoal", total: 9 }, { nome: " PESSOAL ", total: 9 }, { nome: "Projetos", total: 1 }]);
    painel.mostrarUso(usar("Pessoal/Segredo"));
    assert.deepEqual(lista(), ["Projetos 1"]);
    assert.equal(partes["palacio-total"].textContent, "1 nota");
    assert.deepEqual(recebidas, [[{ nome: "Projetos", total: 1 }]]);
    assert.equal(partes["palacio-uso"].textContent, "Cada ponto com aro é uma nota");
});

test("acende os comodos das notas usadas, e eles continuam acesos quando a lista se refaz", (t) => {
    const { painel, partes, acesas } = montar(t);
    const pastas = [{ nome: "Projetos", total: 34 }, { nome: "Estudos", total: 27 }];
    painel._mostrarPastas(pastas);
    painel.mostrarUso(usar("Estudos/Prova"));
    painel._mostrarPastas(pastas);
    assert.deepEqual(acesas(), ["Estudos"]);
    assert.equal(partes["palacio-uso"].textContent, "Usou Estudos/Prova");
    assert.ok(partes["painel-palacio"].classList.contains("em-uso"));
    painel.mostrarUso(usar("Estudos/Prova", "Projetos/KORA"));
    assert.deepEqual(acesas(), ["Projetos", "Estudos"]);
    assert.equal(partes["palacio-uso"].textContent, "Usou 2 notas");
    painel.mostrarUso();
    assert.deepEqual(acesas(), []);
});

test("sem notas e com notas demais, o texto diz a verdade", (t) => {
    const { painel, partes, lista } = montar(t);
    painel._mostrarPastas([]);
    assert.deepEqual(lista(), []);
    assert.equal(partes["palacio-total"].textContent, "");
    assert.equal(partes["palacio-uso"].textContent, "Não encontrei suas notas.");
    painel._mostrarPastas([{ nome: "Projetos", total: 900 }]);
    assert.equal(partes["palacio-uso"].textContent, "O globo mostra a proporção de cada um");
});

test("a figura antiga, que nao conhece as pastas, continua servindo", (t) => {
    const { painel, lista } = montar(t);
    painel.orbe = {};
    painel._mostrarPastas([{ nome: "Projetos", total: 2 }]);
    assert.deepEqual(lista(), ["Projetos 2"]);
});
