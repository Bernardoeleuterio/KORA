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
    getAttribute(nome) {
        return this.atributos[nome] ?? null;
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

function montar(t, { ligado = true, estreita = false, guardado = null } = {}) {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const [hud, topo, lateral, conversa, chat, faixa, campo, avisos, recadoDaFaixa, ligacao, chamado, orbe] = Array.from(
        { length: 12 }, () => new Elemento("div")
    );
    topo.append(avisos);
    ligacao.append(chamado);
    hud.append(topo, lateral, conversa);
    hud.achados = { ".topo": topo, ".lateral": lateral };
    faixa.achados = { p: recadoDaFaixa };
    faixa.hidden = true;
    const partes = { chat, "aviso-agenda": faixa, "botao-avisos": avisos, "campo-mensagem": campo, "ligacao-chamado": chamado, orbe };
    const cena = { hud, lateral, conversa, chamado, orbe, guardado, chat, campo, faixa, recadoDaFaixa, ligado, pedidos: [], teclas: {}, dialogo: null };
    globalThis.document = {
        createElement: (tipo) => new Elemento(tipo),
        getElementById: (id) => partes[id],
        querySelector: (seletor) => (seletor === ".hud" ? hud : cena.dialogo),
        documentElement: { dataset: { estado: "ocioso" } },
        activeElement: null,
    };
    globalThis.lerGuardado = () => cena.guardado;
    globalThis.guardar = (area, chave, valor) => (cena.guardado = valor);
    const largura = { matches: estreita, addEventListener: (_, funcao) => (cena.mudou = funcao) };
    globalThis.matchMedia = () => largura;
    cena.estreitar = (sim) => {
        largura.matches = sim;
        cena.mudou();
    };
    globalThis.ResizeObserver = class {
        constructor(funcao) {
            cena.mudarTamanho = funcao;
        }
        observe() {}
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
    cena.apertar = (key, tipo = "keydown", extras = {}) => {
        const evento = { key, type: tipo, ...extras, parou: false, preventDefault() {}, stopImmediatePropagation: () => (evento.parou = true) };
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

test("recolhida: abre por cima da conversa, na moldura fechada, e volta sem recarregar", async (t) => {
    const { tela, hud, conversa, campo, pedidos } = montar(t, { guardado: "nao" });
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
    cena.apertar("Escape", "keyup");
    await cena.tela.abrir();
    // So o keyup: o Esc comecou dentro do escritorio.
    assert.equal(cena.apertar("Escape", "keyup"), true);
    assert.equal(cena.tela.aberto, false);
});

test("recolhida, avisa do que chega na conversa so enquanto ele olha o escritorio", async (t) => {
    const cena = montar(t, { guardado: "nao" });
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

test("a conversa abre ao lado da sala, viva e sem aviso no alto", async (t) => {
    const cena = montar(t);
    const { tela, hud, conversa, lateral, campo, chat } = cena;
    await tela.abrir();
    assert.ok(hud.classList.contains("ao-lado"));
    assert.equal(conversa.inert, false);
    assert.equal(lateral.inert, true);
    assert.equal(campo.focado, 1);
    chat.achados = { ".pedido button:enabled": {} };
    cena.chegar("mensagem-kora", { ".mensagem-texto": {} });
    assert.equal(tela.recado.hidden, true);
    tela.fechar();
    assert.equal(hud.classList.contains("ao-lado"), false);
    assert.equal(lateral.inert, false);
    assert.equal(tela.botaoLado.hidden, true);
});

test("recolhe e abre pelo botao ou por Ctrl+B, e guarda a escolha", async (t) => {
    const cena = montar(t);
    const { tela, conversa, chat } = cena;
    assert.equal(cena.apertar("b", "keydown", { ctrlKey: true }), false);
    assert.equal(cena.guardado, null);
    await tela.abrir();
    chat.achados = { ".pedido button:enabled": {} };
    tela.botaoLado.ouvintes.click();
    assert.equal(cena.guardado, "nao");
    assert.equal(conversa.inert, true);
    assert.equal(tela.botaoLado.atributos["aria-pressed"], "false");
    assert.equal(tela.botaoLado.focado, 1);
    // O pedido que ja esperava nao some junto com a coluna.
    assert.equal(tela.recado.textContent, "Espera o seu sim ou não");
    cena.apertar("b", "keydown", { ctrlKey: true });
    assert.equal(cena.guardado, null);
    assert.equal(conversa.inert, false);
    assert.equal(tela.recado.hidden, true);
});

test("janela estreita: um de cada vez, sem mexer na escolha guardada", async (t) => {
    const cena = montar(t, { estreita: true });
    const { tela, conversa } = cena;
    await tela.abrir();
    assert.equal(conversa.inert, true);
    assert.equal(tela.botaoLado.hidden, true);
    assert.equal(tela.rotulo.textContent, "Voltar à conversa");
    cena.apertar("b", "keydown", { ctrlKey: true });
    cena.estreitar(false);
    assert.equal(conversa.inert, false);
    assert.equal(cena.guardado, null);
    // Encolheu enquanto ele escrevia: fica com a conversa.
    document.activeElement = cena.campo;
    cena.estreitar(true);
    assert.equal(tela.aberto, false);
});

test("o Esc que fecha outra coisa na conversa nao fecha o escritorio", async (t) => {
    const cena = montar(t);
    const { tela, chamado } = cena;
    await tela.abrir();
    cena.dialogo = {};
    cena.apertar("Escape");
    cena.dialogo = null;
    cena.apertar("Escape", "keyup");
    assert.equal(tela.aberto, true);

    chamado.getAttribute = () => "true";
    chamado.click = () => (chamado.getAttribute = () => "false");
    assert.equal(cena.apertar("Escape"), true);
    cena.apertar("Escape", "keyup");
    assert.equal(tela.aberto, true);
    // Desfazendo um acento ou uma sugestao do teclado.
    cena.apertar("Escape", "keydown", { isComposing: true });
    assert.equal(tela.aberto, true);
    cena.apertar("Escape");
    assert.equal(tela.aberto, false);
});

test("parar a voz so vale enquanto ela fala: senao abriria o microfone", async (t) => {
    const { tela, orbe } = montar(t);
    let toques = 0;
    orbe.click = () => (toques += 1);
    tela.parar.ouvintes.click();
    assert.equal(toques, 0);
    document.documentElement.dataset.estado = "falando";
    tela.parar.ouvintes.click();
    assert.equal(toques, 1);
});

test("a lista muda de tamanho e so quem estava no fim continua no fim", (t) => {
    const { chat, mudarTamanho } = montar(t);
    Object.assign(chat, { scrollHeight: 1000, clientHeight: 300, scrollTop: 100 });
    chat.ouvintes.scroll();
    mudarTamanho();
    assert.equal(chat.scrollTop, 100);
    chat.scrollTop = 690;
    chat.ouvintes.scroll();
    chat.scrollHeight = 1200;
    mudarTamanho();
    assert.equal(chat.scrollTop, 1200);
});
