// Quando a tela de entrada abre: o app.js de verdade, com navegador e servidor de mentira.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PASTA = path.join(__dirname, "../../frontend/js");
const APP = fs.readFileSync(path.join(PASTA, "app.js"), "utf8");
const { perguntarAcesso } = require(path.join(PASTA, "entrada.js"));

const daKora = (status) => () => new Response("{}", { status, headers: { "Content-Type": "application/json" } });
const doRender = (status) => () => new Response("<html>", { status, headers: { "Content-Type": "text/html" } });
const semRede = () => {
    throw new TypeError("Failed to fetch");
};
const passar = () => new Promise((pronto) => setImmediate(pronto));

// Aceita qualquer uso: o resto da pagina nao importa aqui.
function qualquer(proprios = {}) {
    return new Proxy(function () {}, {
        get: (_, nome) => (nome in proprios ? proprios[nome] : nome === Symbol.toPrimitive ? () => "" : qualquer()),
        set: (_, nome, valor) => ((proprios[nome] = valor), true),
        apply: () => qualquer(),
        construct: () => qualquer(),
    });
}

// `responder` e o que o servidor diz a /entrada/aparelhos; pode mudar no meio do teste.
function abrir(t, { guardado = {}, responder }) {
    const tela = { responder, pedidos: [], sockets: [], entrada: [], esperas: [], ouvintes: {}, guardado };
    const status = { textContent: "", classList: { toggle() {} } };
    class WebSocket extends EventTarget {
        static CONNECTING = 0;
        static OPEN = 1;
        constructor(endereco) {
            super();
            Object.assign(this, { endereco, readyState: 0, bufferedAmount: 0 });
            tela.sockets.push(this);
        }
        send() {}
        close() {
            this.fechadoPelaTela = true;
        }
        // O servidor, ou o caminho ate ele.
        cair(code) {
            this.readyState = 3;
            this.dispatchEvent(Object.assign(new Event("close"), { code }));
        }
        ola() {
            this.readyState = 1;
            this.dispatchEvent(Object.assign(new Event("message"), { data: '{"tipo":"ola","servidor":"s1"}' }));
        }
    }
    const area = {
        getItem: (chave) => tela.guardado[chave] ?? null,
        setItem: (chave, valor) => (tela.guardado[chave] = valor),
        removeItem: (chave) => delete tela.guardado[chave],
    };
    const janela = {
        location: { protocol: "https:", host: "kora.exemplo", search: "" },
        localStorage: area,
        sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
        addEventListener: (tipo, ouvinte) => (tela.ouvintes[tipo] = ouvinte),
    };
    const proprios = {
        window: janela,
        document: qualquer({ hidden: false, getElementById: (id) => (id === "status-conexao" ? status : qualquer()) }),
        navigator: { onLine: true },
        console: { warn() {}, error() {} },
        URLSearchParams,
        WebSocket,
        perguntarAcesso,
        setTimeout: (fazer, prazo) => tela.esperas.push({ fazer, prazo }),
        clearTimeout: (numero) => numero && (tela.esperas[numero - 1] = null),
        setInterval() {},
        Entrada: class {
            constructor(usarToken) {
                tela.entrar = usarToken;
            }
            pedir(haviaToken) {
                tela.entrada.push(haviaToken ? "de novo" : "pedir");
            }
            semConferir() {
                tela.entrada.push("sem conferir");
            }
            aoConectar() {
                tela.entrada.push("entrou");
            }
        },
    };
    const antes = globalThis.fetch;
    t.after(() => (globalThis.fetch = antes));
    globalThis.fetch = proprios.fetch = async (endereco, opcoes) => {
        if (endereco === "/health") return tela.responder === semRede ? semRede() : daKora(200)();
        tela.pedidos.push({ endereco, ...opcoes });
        return tela.responder();
    };
    // O que o app.js usar dos outros arquivos vira um objeto que aceita tudo.
    const nativos = vm.runInNewContext("Object.getOwnPropertyNames(globalThis)");
    const global = new Proxy(proprios, {
        has: (_, nome) => nome in proprios || !nativos.includes(nome),
        get: (_, nome) => (nome in proprios || typeof nome === "symbol" ? proprios[nome] : qualquer()),
    });
    // So nos testes: `with` entrega ao app.js as pecas de mentira sem mudar uma linha dele.
    vm.runInThisContext(`(function (pecas) { with (pecas) { ${APP} } })`)(global);
    tela.status = () => status.textContent;
    tela.socket = () => tela.sockets.at(-1);
    // Passa a espera ate a proxima tentativa.
    tela.tentarDeNovo = () => {
        const espera = tela.esperas.findLast(Boolean);
        tela.esperas[tela.esperas.indexOf(espera)] = null;
        espera.fazer();
    };
    return tela;
}

test("sem senha guardada: a entrada abre com o 401, sem esperar a conexao cair", async (t) => {
    const tela = abrir(t, { responder: daKora(401) });
    assert.equal(tela.status(), "Acordando a KORA…");
    await passar();
    assert.deepEqual(tela.entrada, ["pedir"]);
    assert.equal(tela.status(), "Sem acesso");
    assert.ok(tela.socket().fechadoPelaTela);
    // O fim da conexao, 20 s depois, nao abre a tela de novo nem tenta outra vez.
    for (const codigo of [1006, 1008]) tela.socket().cair(codigo);
    assert.deepEqual(tela.entrada, ["pedir"]);
    assert.equal(tela.sockets.length, 1);
    assert.equal(tela.status(), "Sem acesso");
});

test("senha trocada, sessao vencida ou aparelho removido: pede de novo e esquece o que guardou", async (t) => {
    for (const token of ["senha-antiga", "kora1.aparelho.1.assinatura"]) {
        const tela = abrir(t, { guardado: { kora_token: token }, responder: daKora(401) });
        await passar();
        assert.deepEqual(tela.entrada, ["de novo"]);
        assert.equal("kora_token" in tela.guardado, false);
        // O token vai no cabecalho, nunca no endereco da pergunta.
        const [{ endereco, headers }] = tela.pedidos;
        assert.equal(endereco, "/entrada/aparelhos");
        assert.equal(headers.Authorization, `Bearer ${token}`);
    }
});

test("a sessao que cai com a tela aberta tambem abre a entrada, mesmo com 1006", async (t) => {
    const tela = abrir(t, { guardado: { kora_token: "sessao" }, responder: daKora(200) });
    tela.socket().ola();
    await passar();
    tela.responder = daKora(401);
    tela.socket().cair(1006);
    assert.deepEqual(tela.entrada, ["entrou"]);
    tela.tentarDeNovo();
    await passar();
    assert.deepEqual(tela.entrada, ["entrou", "de novo"]);
});

test("outra aba ja guardou uma senha nova: ela fica", async (t) => {
    const tela = abrir(t, { guardado: { kora_token: "velha" }, responder: daKora(401) });
    tela.guardado.kora_token = "nova";
    await passar();
    assert.equal(tela.guardado.kora_token, "nova");
});

test("servidor acordando ou sem internet: segue tentando, com a senha guardada", async (t) => {
    for (const responder of [doRender(502), doRender(503), semRede]) {
        const tela = abrir(t, { guardado: { kora_token: "senha" }, responder });
        for (let vez = 1; vez <= 3; vez++) {
            await passar();
            tela.socket().cair(1006);
            await passar();
            assert.equal(tela.status(), responder === semRede ? "Sem internet" : "Acordando a KORA…");
            tela.tentarDeNovo();
            assert.equal(tela.sockets.length, vez + 1);
        }
        assert.deepEqual(tela.entrada, []);
        assert.equal(tela.guardado.kora_token, "senha");
        // Acordou.
        tela.responder = daKora(200);
        tela.socket().ola();
        await passar();
        assert.deepEqual(tela.entrada, ["entrou"]);
        assert.equal(tela.status(), "Conectada");
    }
});

test("servidor acordando em um aparelho novo: a entrada abre quando ele responde", async (t) => {
    let acordar;
    const tela = abrir(t, { responder: () => new Promise((pronto) => (acordar = pronto)) });
    await passar();
    assert.deepEqual(tela.entrada, []);
    assert.equal(tela.status(), "Acordando a KORA…");
    acordar(daKora(401)());
    await passar();
    assert.deepEqual(tela.entrada, ["pedir"]);
});

test("KORA sem senha configurada: abre direto", async (t) => {
    const tela = abrir(t, { responder: daKora(404) });
    await passar();
    tela.socket().ola();
    assert.deepEqual(tela.entrada, ["entrou"]);
});

test("senha errada e depois a certa: a resposta atrasada da errada nao vale para a certa", async (t) => {
    const tela = abrir(t, { responder: daKora(401) });
    await passar();
    let atrasada;
    tela.responder = () => new Promise((pronto) => (atrasada = pronto));
    tela.entrar("errada");
    tela.socket().cair(1008);
    tela.responder = daKora(200);
    tela.entrar("certa");
    atrasada(daKora(401)());
    await passar();
    tela.socket().ola();
    assert.deepEqual(tela.entrada, ["pedir", "de novo", "entrou"]);
    assert.equal(tela.guardado.kora_token, "certa");
});

test("a KORA nao conseguiu ler os aparelhos: oferece a senha, sem apagar a sessao", async (t) => {
    const tela = abrir(t, { guardado: { kora_token: "sessao" }, responder: daKora(503) });
    await passar();
    // Com a senha guardada a conexao ainda pode abrir: so vale depois que ela cai.
    assert.deepEqual(tela.entrada, []);
    tela.socket().cair(1006);
    assert.deepEqual(tela.entrada, ["sem conferir"]);
    assert.equal(tela.guardado.kora_token, "sessao");
});

test("senha que nao cabe no cabecalho: quem decide e a conexao", async (t) => {
    for (const senha of ["com-😀", "espaco-no-fim "]) {
        const tela = abrir(t, { guardado: { kora_token: senha }, responder: daKora(401) });
        await passar();
        assert.deepEqual([tela.entrada, tela.pedidos], [[], []]);
        tela.socket().cair(1006);
        assert.deepEqual(tela.entrada, ["sem conferir"]);
        assert.equal(tela.guardado.kora_token, senha);
    }
});
