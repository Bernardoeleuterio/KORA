// O service worker de verdade, com rede e cache de mentira.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FONTE = fs.readFileSync(path.join(__dirname, "../../frontend/sw.js"), "utf8")
    .replace("__VERSAO__", "teste")
    .replace('["__ARQUIVOS__"]', '["/", "/icons/icon-192.png"]');

function ligar(rede) {
    const ouvintes = {};
    const guardados = { "/": "pagina guardada", "/icons/icon-192.png": "icone guardado" };
    vm.runInNewContext(FONTE, {
        URL,
        fetch: rede,
        caches: { match: async (caminho) => guardados[caminho] },
        self: { location: { origin: "https://kora.test" }, addEventListener: (nome, funcao) => { ouvintes[nome] = funcao; } },
    });
    return (endereco) => {
        let resposta = null;
        const request = { method: "GET", url: `https://kora.test${endereco}` };
        ouvintes.fetch({ request, respondWith: (promessa) => { resposta = promessa; } });
        return resposta;
    };
}

test("sem internet, o icone sai da copia com e sem o ?v=", async () => {
    const pedir = ligar(async () => { throw new TypeError("sem rede"); });
    for (const endereco of ["/icons/icon-192.png", "/icons/icon-192.png?v=2", "/icons/icon-192.png?v=3"]) {
        assert.equal(await pedir(endereco), "icone guardado", endereco);
    }
    assert.equal(await pedir("/"), "pagina guardada");
});

test("com internet, o pedido vai para a rede com o ?v= inteiro", async () => {
    const vistos = [];
    const pedir = ligar(async (pedido) => { vistos.push(pedido.url); return { status: 200 }; });
    assert.deepEqual(await pedir("/icons/icon-192.png?v=2"), { status: 200 });
    assert.deepEqual(vistos, ["https://kora.test/icons/icon-192.png?v=2"]);
});

test("o que nao e da tela passa direto, com ou sem ?v=", () => {
    const pedir = ligar(async () => ({ status: 200 }));
    assert.equal(pedir("/painel?v=2"), null);
    assert.equal(pedir("/chat"), null);
});
