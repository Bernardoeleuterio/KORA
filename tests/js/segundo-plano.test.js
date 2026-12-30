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

async function montar(dados = {}, hash = "") {
    dados = { ligado: false, ouvir: false, sem_ouvir: "", ...dados };
    const partes = { "status-conexao": new Elemento("p"), "botao-avisos": new Elemento("button"), "ligacao-botao": new Elemento("button") };
    const cena = { dados, pedidos: [], recusa: null, partes };
    globalThis.tokenDeAcesso = "abc";
    globalThis.avisos = { porFora: false };
    globalThis.document = {
        createElement: (tipo) => new Elemento(tipo),
        getElementById: (id) => partes[id],
        addEventListener: (nome, funcao) => (cena[nome] = funcao),
    };
    globalThis.window = { addEventListener: (nome, funcao) => (cena[nome] = funcao), location: { hash, pathname: "/" } };
    globalThis.history = { replaceState: (_, __, endereco) => (cena.endereco = endereco) };
    globalThis.conversa = { ativa: false };
    cena.ligacoes = 0;
    partes["ligacao-botao"].click = () => (cena.ligacoes += 1);
    globalThis.MutationObserver = class {
        constructor(funcao) {
            cena.mudouConexao = funcao;
        }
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
    assert.deepEqual(pedidos, [{ ligado: true, ouvir: false }]);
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

test("sem detector escolhido, ouvir o nome aparece apagado, com o motivo", async () => {
    const { tela } = await montar({ ligado: true, sem_ouvir: "Falta escolher." });
    assert.deepEqual([tela.ouvir.disabled, tela.ouvir.checked, tela.sobreOuvir.textContent], [true, false, "Falta escolher."]);
});

test("ouvir so com a KORA ligada em segundo plano, e desligar uma desliga a outra", async () => {
    const cena = await montar();
    assert.equal(cena.tela.ouvir.disabled, true);
    cena.tela.ligado.checked = true;
    cena.tela.ligado.ouvintes.change();
    await assentar();
    assert.equal(cena.tela.ouvir.disabled, false);
    assert.match(cena.tela.sobreOuvir.textContent, /sem gravar nem enviar/);
    cena.tela.ouvir.checked = true;
    cena.tela.ouvir.ouvintes.change();
    await assentar();
    cena.tela.ligado.checked = false;
    cena.tela.ligado.ouvintes.change();
    await assentar();
    assert.deepEqual(cena.pedidos.slice(1), [{ ligado: true, ouvir: true }, { ligado: false, ouvir: false }]);
});

test("aberta pelo nome, comeca a conversa uma vez, so depois de conectar", async (t) => {
    t.mock.timers.enable({ apis: ["Date"], now: 0 });
    const cena = await montar({}, "#ei-cora");
    const conexao = cena.partes["status-conexao"];
    assert.equal(cena.endereco, "/");
    conexao.classes.add("conectando");
    cena.mudouConexao();
    assert.equal(cena.ligacoes, 0);
    conexao.classes.delete("conectando");
    cena.mudouConexao();
    cena.mudouConexao();
    assert.equal(cena.ligacoes, 1);

    const comum = await montar();
    comum.mudouConexao();
    assert.equal(comum.ligacoes, 0);

    const demorada = await montar({}, "#ei-cora");
    t.mock.timers.setTime(61 * 1000);
    demorada.mudouConexao();
    assert.equal(demorada.ligacoes, 0);
});
