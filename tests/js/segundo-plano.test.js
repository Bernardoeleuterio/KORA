const test = require("node:test");
const assert = require("node:assert/strict");

// Navegador de mentira, so com o que aplicativo/tela/segundo-plano.js usa.
class Elemento {
    constructor(tipo) {
        Object.assign(this, { tipo, filhos: [], atributos: {}, ouvintes: {}, classes: new Set(), textContent: "", open: false, checked: false });
        this.classList = {
            contains: (nome) => this.classes.has(nome),
            toggle: (nome, liga) => (liga ? this.classes.add(nome) : this.classes.delete(nome)),
        };
    }
    append(...filhos) {
        this.filhos.push(...filhos);
    }
    before(novo) {
        this.antes = novo;
    }
    contains(alvo) {
        return alvo === this || this.filhos.some((filho) => filho.contains(alvo));
    }
    setAttribute(nome, valor) {
        this.atributos[nome] = valor;
    }
    addEventListener(nome, funcao) {
        this.ouvintes[nome] = funcao;
    }
    focus() {}
    show() {
        this.open = true;
    }
    close() {
        this.open = false;
    }
}
const SegundoPlano = require("../../aplicativo/tela/segundo-plano.js");

async function montar(dados = { ligado: false }) {
    const partes = { "status-conexao": new Elemento("p"), "botao-avisos": new Elemento("button") };
    const cena = { dados, pedidos: [], recusa: null, partes };
    globalThis.tokenDeAcesso = "abc";
    globalThis.avisos = { porFora: false };
    globalThis.document = {
        createElement: (tipo) => new Elemento(tipo),
        getElementById: (id) => partes[id],
        addEventListener: (nome, funcao) => (cena[nome] = funcao),
    };
    globalThis.window = { addEventListener: (nome, funcao) => (cena[nome] = funcao) };
    globalThis.MutationObserver = class {
        observe() {}
    };
    globalThis.fetch = async (endereco, { method, headers, body }) => {
        assert.equal(endereco, "/aplicativo/segundo-plano");
        assert.equal(headers.Authorization, "Bearer abc");
        if (method === "POST") {
            cena.pedidos.push(JSON.parse(body));
            if (cena.recusa) return { ok: false, status: 500, json: async () => ({ detail: cena.recusa }) };
            Object.assign(cena.dados, JSON.parse(body));
        }
        return { ok: true, json: async () => ({ ...cena.dados }) };
    };
    cena.tela = new SegundoPlano();
    await assentar();
    return cena;
}
const assentar = () => new Promise((resolver) => setImmediate(resolver));

test("nasce desligado e so muda com o clique dele", async () => {
    const { tela, pedidos, partes } = await montar();
    assert.equal(partes["botao-avisos"].antes, tela.caixa);
    assert.equal(tela.caixa.hidden, false);
    assert.equal(tela.ligado.checked, false);
    tela.abrir();
    await assentar();
    assert.deepEqual([pedidos, avisos.porFora, tela.painel.open], [[], false, true]);

    tela.ligado.checked = true;
    tela.ligado.ouvintes.change();
    await assentar();
    assert.deepEqual(pedidos, [{ ligado: true }]);
    assert.equal(avisos.porFora, true);
    assert.ok(tela.botao.classes.has("ligado"));
});

test("desligado pelo icone do Windows, a tela percebe ao voltar", async () => {
    const cena = await montar({ ligado: true });
    assert.equal(avisos.porFora, true);
    cena.dados.ligado = false;
    cena.focus();
    await assentar();
    assert.deepEqual([cena.tela.ligado.checked, avisos.porFora], [false, false]);
});

test("se nao deu para guardar, a caixa volta e diz o motivo", async () => {
    const cena = await montar();
    cena.recusa = "Não consegui guardar a escolha neste computador.";
    cena.tela.ligado.checked = true;
    await cena.tela.escolher({ ligado: true });
    assert.equal(cena.tela.ligado.checked, false);
    assert.equal(cena.tela.erro.textContent, cena.recusa);
    assert.equal(avisos.porFora, false);
});
