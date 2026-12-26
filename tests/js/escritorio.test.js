const test = require("node:test");
const assert = require("node:assert/strict");

// Navegador de mentira, so com o que aplicativo/tela/escritorio.js usa.
class Elemento {
    constructor(tipo) {
        const classes = new Set();
        Object.assign(this, { tipo, filhos: [], atributos: {}, ouvintes: {}, textContent: "", hidden: false, inert: false, focado: 0 });
        this.classList = {
            contains: (nome) => classes.has(nome),
            toggle: (nome, liga) => (liga ? classes.add(nome) : classes.delete(nome)),
        };
        Object.defineProperty(this, "className", { set: (nomes) => nomes.split(" ").filter(Boolean).forEach((nome) => classes.add(nome)) });
    }
    get children() {
        return this.filhos;
    }
    append(...filhos) {
        filhos.forEach((filho) => (filho.pai = this));
        this.filhos.push(...filhos);
    }
    before(...novos) {
        novos.forEach((novo) => (novo.pai = this.pai));
        this.pai.filhos.splice(this.pai.filhos.indexOf(this), 0, ...novos);
    }
    remove() {
        this.pai.filhos = this.pai.filhos.filter((filho) => filho !== this);
    }
    setAttribute(nome, valor) {
        this.atributos[nome] = valor;
    }
    addEventListener(nome, funcao) {
        this.ouvintes[nome] = funcao;
    }
    focus() {
        this.focado += 1;
    }
    querySelector(seletor) {
        return this.achados?.[seletor] ?? null;
    }
}
const EscritorioNaTela = require("../../aplicativo/tela/escritorio.js");

function montar(t, { ligado = true } = {}) {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const [hud, topo, conversa, chat, faixa, campo, avisos, recadoDaFaixa] = Array.from({ length: 8 }, () => new Elemento("div"));
    topo.append(avisos);
    hud.append(topo, conversa);
    hud.achados = { ".topo": topo };
    faixa.achados = { p: recadoDaFaixa };
    faixa.hidden = true;
    const partes = { chat, "aviso-agenda": faixa, "botao-avisos": avisos, "campo-mensagem": campo };
    const cena = { hud, conversa, chat, campo, faixa, recadoDaFaixa, ligado, pedidos: [], teclas: {}, dialogo: null };
    globalThis.document = {
        createElement: (tipo) => new Elemento(tipo),
        getElementById: (id) => partes[id],
        querySelector: (seletor) => (seletor === ".hud" ? hud : cena.dialogo),
    };
    globalThis.window = { addEventListener: (tipo, funcao) => (cena.teclas[tipo] = funcao) };
    const observados = new Map();
    globalThis.MutationObserver = class {
        constructor(funcao) {
            this.funcao = funcao;
        }
        observe(alvo) {
            observados.set(alvo, this.funcao);
        }
    };
    globalThis.fetch = async (endereco, opcoes) => {
        cena.pedidos.push([endereco, opcoes.mode, opcoes.credentials]);
        if (!cena.ligado) throw new TypeError("recusado");
    };
    cena.tela = new EscritorioNaTela();
    cena.chegar = (classe, achados) => {
        const bolha = Object.assign(new Elemento("div"), { className: classe, achados });
        observados.get(chat)([{ addedNodes: [bolha] }]);
    };
    cena.mudarFaixa = () => observados.get(faixa)();
    cena.apertar = (key, tipo = "keydown") => {
        const evento = { key, parou: false, preventDefault() {}, stopImmediatePropagation: () => (evento.parou = true) };
        cena.teclas[tipo](evento);
        return evento.parou;
    };
    return cena;
}

test("nada do escritorio carrega antes do clique", (t) => {
    const { tela, pedidos, conversa } = montar(t);
    assert.deepEqual(pedidos, []);
    assert.equal(tela.moldura, null);
    assert.equal(tela.lugar.hidden, true);
    assert.equal(conversa.inert, false);
    assert.equal(tela.rotulo.textContent, "Escritório");
});

test("abre por cima da conversa, na moldura fechada, e volta sem recarregar", async (t) => {
    const { tela, hud, conversa, campo, pedidos } = montar(t);
    await tela.abrir();
    const { moldura } = tela;
    assert.deepEqual(pedidos, [["http://127.0.0.1:8050/telas.js", "no-cors", "omit"]]);
    assert.equal(moldura.src, "http://127.0.0.1:8050/");
    assert.deepEqual(moldura.atributos, { sandbox: "allow-scripts allow-same-origin" });
    assert.equal(tela.lugar.hidden, false);
    assert.equal(conversa.inert, true);
    assert.ok(hud.classList.contains("no-escritorio"));
    assert.equal(tela.rotulo.textContent, "Voltar à conversa");

    tela.botao.ouvintes.click();
    assert.equal(tela.lugar.hidden, true);
    assert.equal(conversa.inert, false);
    assert.equal(campo.focado, 1);
    assert.equal(tela.moldura, moldura);
    await tela.abrir();
    assert.equal(tela.moldura, moldura);
});

test("fechado: avisa, e so tenta de novo quando ele pede", async (t) => {
    const cena = montar(t, { ligado: false });
    const { tela } = cena;
    await tela.abrir();
    assert.equal(tela.situacao.textContent, "O escritório está fechado");
    assert.equal(tela.denovo.hidden, false);
    assert.equal(tela.moldura, null);
    t.mock.timers.tick(60000);
    assert.equal(cena.pedidos.length, 1);

    cena.ligado = true;
    await tela.denovo.ouvintes.click();
    await new Promise(setImmediate);
    assert.ok(tela.moldura);
    assert.equal(tela.situacao.textContent, "");

    // Fechou com a moldura guardada: ela nao volta velha.
    tela.fechar();
    cena.ligado = false;
    await tela.abrir();
    assert.equal(tela.moldura, null);
});

test("quem volta antes da resposta nao carrega o escritorio escondido", async (t) => {
    const { tela } = montar(t);
    const abrindo = tela.abrir();
    tela.fechar();
    await abrindo;
    assert.equal(tela.moldura, null);
});

test("Esc volta, e sem o escritorio aberto nao e com ele", async (t) => {
    const cena = montar(t);
    assert.equal(cena.apertar("Escape"), false);
    await cena.tela.abrir();
    assert.equal(cena.apertar("a"), false);
    cena.dialogo = {};
    assert.equal(cena.apertar("Escape"), false);
    cena.dialogo = null;
    assert.equal(cena.apertar("Escape"), true);
    assert.equal(cena.tela.aberto, false);
    await cena.tela.abrir();
    assert.equal(cena.apertar("Escape", "keyup"), true);
    assert.equal(cena.tela.aberto, false);
});

test("avisa do que chega na conversa so enquanto ele olha o escritorio", async (t) => {
    const cena = montar(t);
    const { tela, chat } = cena;
    const recado = () => (tela.recado.hidden ? null : tela.recado.textContent);
    cena.chegar("mensagem-kora", { ".mensagem-texto": {} });
    assert.equal(recado(), null);
    await tela.abrir();
    cena.chegar("mensagem-usuario");
    assert.equal(recado(), null);
    cena.chegar("mensagem-kora", { ".mensagem-texto": {} });
    assert.equal(recado(), "A KORA respondeu");
    cena.chegar("mensagem-sistema");
    assert.equal(recado(), "Há novidade na conversa");
    chat.achados = { ".pedido button:enabled": {} };
    cena.chegar("mensagem-kora", { ".mensagem-texto": {} });
    assert.equal(recado(), "Espera o seu sim ou não");
    cena.recadoDaFaixa.textContent = "Às 15h: Dentista";
    cena.faixa.hidden = false;
    cena.mudarFaixa();
    assert.equal(recado(), "Às 15h: Dentista");
    tela.recado.ouvintes.click();
    assert.equal(tela.aberto, false);
    assert.equal(recado(), null);
});

test("escondido por muito tempo, sai da memoria; voltando antes, fica", async (t) => {
    const { tela } = montar(t);
    await tela.abrir();
    tela.fechar();
    t.mock.timers.tick(EscritorioNaTela.GUARDADO_MS - 1);
    await tela.abrir();
    t.mock.timers.tick(EscritorioNaTela.GUARDADO_MS);
    assert.ok(tela.moldura);
    tela.fechar();
    t.mock.timers.tick(EscritorioNaTela.GUARDADO_MS);
    assert.equal(tela.moldura, null);
});
