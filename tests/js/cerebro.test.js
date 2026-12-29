const test = require("node:test");
const assert = require("node:assert/strict");

// Navegador de mentira, so com o que aplicativo/tela/cerebro.js usa.
class Elemento {
    constructor(tipo) {
        Object.assign(this, { tipo, filhos: [], atributos: {}, ouvintes: {}, dataset: {}, classes: new Set(), textContent: "", open: false });
        this.classList = {
            contains: (nome) => this.classes.has(nome),
            toggle: (nome, liga) => (liga ? this.classes.add(nome) : this.classes.delete(nome)),
        };
    }
    set className(nomes) {
        nomes.split(" ").filter(Boolean).forEach((nome) => this.classes.add(nome));
    }
    append(...filhos) {
        this.filhos.push(...filhos);
    }
    replaceChildren(...filhos) {
        this.filhos = filhos;
    }
    after(novo) {
        this.depois = novo;
    }
    contains(alvo) {
        return alvo === this || this.filhos.some((filho) => filho.contains(alvo));
    }
    querySelectorAll(tipo) {
        return this.filhos.flatMap((filho) => [...(filho.tipo === tipo ? [filho] : []), ...filho.querySelectorAll(tipo)]);
    }
    get texto() {
        return [this.textContent, ...this.filhos.map((filho) => filho.texto)].filter(Boolean).join(" ");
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
        globalThis.document.activeElement = this;
    }
    show() {
        this.open = true;
    }
    close() {
        this.open = false;
    }
}
const EscolhaDoCerebro = require("../../aplicativo/tela/cerebro.js");

const MODELOS = [{ id: "sonnet", nome: "Sonnet" }, { id: "opus", nome: "Opus" }];
function estado(mudancas = {}, claude = {}) {
    const vazio = { modelos: [], motivo: "", descanso: "", avisar: "" };
    return {
        cerebro: "gemini", modelo: "",
        cerebros: [
            { ...vazio, id: "claude", nome: "Claude", detalhe: "Usa o seu plano", modelos: MODELOS, avisar: "Vai para a Anthropic.\nNão volta.", ...claude },
            { ...vazio, id: "antigravity", nome: "Antigravity", detalhe: "Usa o seu plano", motivo: "Em espera: contas suspensas." },
            { ...vazio, id: "gemini", nome: "Gemini", detalhe: "Grátis" },
        ],
        ...mudancas,
    };
}

async function montar(dados = estado()) {
    const conexao = new Elemento("p");
    const chat = new Elemento("main");
    const cena = { dados, pedidos: [], resposta: null, observados: new Map(), conexao, chat };
    globalThis.tokenDeAcesso = "abc";
    globalThis.document = {
        createElement: (tipo) => new Elemento(tipo),
        getElementById: (id) => ({ "status-conexao": conexao, chat })[id],
        addEventListener: (nome, funcao) => (cena[nome] = funcao),
        activeElement: null,
    };
    globalThis.window = { addEventListener: (nome, funcao) => (cena[nome] = funcao) };
    globalThis.MutationObserver = class {
        constructor(funcao) {
            this.funcao = funcao;
        }
        observe(alvo) {
            cena.observados.set(alvo, this.funcao);
        }
    };
    globalThis.fetch = async (endereco, { method, headers, body }) => {
        assert.equal(endereco, "/cerebro");
        assert.equal(headers.Authorization, "Bearer abc");
        if (method === "POST") cena.pedidos.push(JSON.parse(body));
        const { status = 200, corpo = cena.dados } = (method === "POST" && cena.resposta) || cena.leitura || {};
        return { ok: status === 200, status, json: async () => corpo };
    };
    const avisar = console.warn;
    console.warn = () => {};
    cena.tela = new EscolhaDoCerebro();
    cena.esperar = () => new Promise(setImmediate);
    await cena.esperar();
    console.warn = avisar;
    cena.botao = (texto) => cena.tela._botoes().find((botao) => botao.texto.startsWith(texto));
    cena.apertar = (key) => {
        const evento = { key, preventDefault: () => (evento.usado = true), stopPropagation() {} };
        cena.tela.painel.ouvintes.keydown(evento);
        return evento.usado === true;
    };
    cena.clicar = async (texto) => {
        const botao = cena.botao(texto);
        botao.focus();
        botao.ouvintes.click();
        await cena.esperar();
    };
    return cena;
}
const foco = () => document.activeElement.texto;

test("o botao diz quem pensa agora", async () => {
    const cena = await montar();
    assert.equal(cena.tela.caixa.hidden, false);
    assert.equal(cena.tela.rotulo.textContent, "Gemini");
    cena.dados = estado({ cerebro: "claude", modelo: "opus" });
    cena.observados.get(cena.chat)();
    await cena.esperar();
    assert.equal(cena.tela.rotulo.textContent, "Claude · Opus");
    // De lado depois de uma queda: o botao nao pode dizer que o Claude esta respondendo.
    cena.dados = estado({ cerebro: "claude", modelo: "opus" }, { descanso: "O limite acabou" });
    cena.observados.get(cena.chat)();
    await cena.esperar();
    assert.equal(cena.tela.rotulo.textContent, "Gemini no lugar do Claude");
});

test("sem a senha certa nada aparece, e aparece ao conectar", async () => {
    const cena = await montar();
    cena.tela.caixa.hidden = true;
    cena.conexao.classes.add("conectando");
    cena.observados.get(cena.conexao)();
    await cena.esperar();
    assert.equal(cena.tela.caixa.hidden, true);
    cena.conexao.classes.delete("conectando");
    cena.observados.get(cena.conexao)();
    await cena.esperar();
    assert.equal(cena.tela.caixa.hidden, false);
});

test("clicar em um cerebro com modelos abre a lista dele, sem escolher nada", async () => {
    const cena = await montar();
    cena.tela.abrir();
    assert.equal(foco(), "Gemini Grátis");
    assert.equal(cena.botao("Sonnet"), undefined);
    await cena.clicar("Claude");
    assert.ok(cena.botao("Sonnet") && cena.botao("Opus"));
    assert.equal(cena.botao("Claude").atributos["aria-expanded"], "true");
    assert.equal(document.activeElement, cena.botao("Claude"));
    assert.deepEqual(cena.pedidos, []);
    await cena.clicar("Claude");
    assert.equal(cena.botao("Sonnet"), undefined);
});

test("a primeira vez mostra o aviso antes de escolher", async () => {
    const cena = await montar();
    cena.tela.abrir();
    await cena.clicar("Claude");
    await cena.clicar("Opus");
    assert.deepEqual(cena.pedidos, []);
    assert.match(cena.tela.corpo.texto, /Antes de usar o Claude Vai para a Anthropic\. Não volta\./);
    // O foco comeca no "nao": um Enter distraido nao autoriza.
    assert.equal(foco(), "Agora não");
    await cena.clicar("Agora não");
    assert.deepEqual(cena.pedidos, []);
    assert.equal(foco(), "Opus");

    await cena.clicar("Opus");
    cena.resposta = { corpo: estado({ cerebro: "claude", modelo: "opus" }, { avisar: "" }) };
    await cena.clicar("Usar o Claude");
    assert.deepEqual(cena.pedidos, [{ cerebro: "claude", modelo: "opus", ciente: true }]);
    assert.equal(cena.tela.painel.open, false);
    assert.equal(document.activeElement, cena.tela.botao);
});

test("fechar no aviso nao autoriza", async () => {
    const cena = await montar();
    cena.tela.abrir();
    await cena.clicar("Claude");
    await cena.clicar("Opus");
    cena.apertar("Escape");
    assert.equal(cena.tela.painel.open, false);
    cena.tela.abrir();
    assert.equal(cena.tela.avisando, null);
    assert.deepEqual(cena.pedidos, []);
});

test("indisponivel aparece apagado, com o motivo, e nao e escolhido", async () => {
    const cena = await montar(estado({}, { motivo: "Falta o primeiro teste." }));
    cena.tela.abrir();
    const antigravity = cena.botao("Antigravity");
    assert.equal(antigravity.texto, "Antigravity Em espera: contas suspensas.");
    assert.equal(antigravity.atributos["aria-disabled"], "true");
    assert.ok(antigravity.classes.has("fora"));
    await cena.clicar("Antigravity");
    assert.match(cena.botao("Claude").texto, /Falta o primeiro teste/);
    await cena.clicar("Claude");
    await cena.clicar("Opus");
    assert.equal(cena.tela.avisando, null);
    assert.deepEqual(cena.pedidos, []);
});

test("tudo funciona pelo teclado", async () => {
    const cena = await montar();
    cena.tela.abrir();
    cena.apertar("Home");
    assert.match(foco(), /^Claude/);
    cena.apertar("ArrowRight");
    cena.apertar("ArrowDown");
    assert.equal(foco(), "Sonnet");
    cena.apertar("ArrowUp");
    cena.apertar("ArrowLeft");
    assert.equal(cena.botao("Sonnet"), undefined);
    cena.apertar("ArrowUp");
    assert.match(foco(), /^Gemini/);
    // O que nao e daqui segue o caminho normal (Tab, Enter).
    assert.equal(cena.apertar("Tab"), false);
    assert.equal(cena.apertar("Escape"), true);
    assert.equal(document.activeElement, cena.tela.botao);
    assert.equal(cena.tela.botao.atributos["aria-expanded"], "false");
});

test("a recusa do servidor aparece e nada muda", async () => {
    const cena = await montar(estado({}, { avisar: "" }));
    cena.tela.abrir();
    await cena.clicar("Claude");
    cena.resposta = { status: 409, corpo: { detail: "O Claude não está instalado." } };
    await cena.clicar("Opus");
    assert.equal(cena.tela.erro.textContent, "O Claude não está instalado.");
    assert.equal(cena.tela.painel.open, true);
    assert.equal(cena.tela.rotulo.textContent, "Gemini");
});

test("clicar fora ou no escritorio fecha", async () => {
    const cena = await montar();
    cena.tela.abrir();
    cena.pointerdown({ target: cena.tela.botao });
    assert.equal(cena.tela.painel.open, true);
    cena.pointerdown({ target: cena.chat });
    assert.equal(cena.tela.painel.open, false);
    cena.tela.abrir();
    cena.blur();
    assert.equal(cena.tela.painel.open, false);
});
