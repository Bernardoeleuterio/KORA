const test = require("node:test");
const assert = require("node:assert/strict");

// Navegador de mentira: duas "abas" dividem o mesmo armazenamento e a mesma trava.
const guardados = new Map();
globalThis.lerGuardado = (_, chave) => guardados.get(chave) ?? null;
globalThis.guardar = (_, chave, valor) => (valor === null ? guardados.delete(chave) : guardados.set(chave, String(valor)));
let canais = [];
globalThis.BroadcastChannel = class {
    constructor() {
        canais.push(this);
    }
    postMessage(data) {
        canais.filter((canal) => canal !== this).forEach((canal) => canal.onmessage({ data }));
    }
};
let fila = Promise.resolve();
Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: { locks: { request: (_, tarefa) => (fila = fila.then(tarefa)) } },
});
const Avisos = require("../../frontend/js/avisos.js");

const MINUTO = 60000;
const hora = (texto) => new Date(`2030-03-05T${texto}:00-03:00`);
const evento = (titulo, inicio) => ({ titulo, inicio: hora(inicio), fim: new Date(+hora(inicio) + 60 * MINUTO) });

let notificadas, pedidos;
function comecar(t, agora, { permissao = "granted", ligado = true } = {}) {
    t.mock.timers.enable({ apis: ["Date", "setInterval", "setTimeout"], now: hora(agora) });
    guardados.clear();
    canais = [];
    globalThis.window = new EventTarget();
    globalThis.document = Object.assign(new EventTarget(), { hidden: false });
    if (ligado) guardados.set("kora_avisos", "ligado");
    [notificadas, pedidos] = [[], 0];
    globalThis.Notification = window.Notification = class {
        static permission = permissao;
        static async requestPermission() {
            pedidos += 1;
            return (this.permission = "granted");
        }
        constructor(titulo, { body }) {
            notificadas.push(`${titulo}: ${body}`);
        }
    };
}

function aba(agenda) {
    const partes = {};
    document.getElementById = (id) => (partes[id] ??= Object.assign(new EventTarget(), { hidden: true, textContent: "", setAttribute() {} }));
    const painel = {
        agenda,
        atualizadoEm: Date.now(),
        buscas: 0,
        atualizar() {
            this.buscas += 1;
            this.atualizadoEm = Date.now();
        },
    };
    const avisos = new Avisos(painel);
    const faixa = () => (partes["aviso-agenda"].hidden ? null : partes["aviso-agenda-texto"].textContent);
    return { avisos, painel, faixa };
}

const assentar = () => new Promise((resolver) => setImmediate(resolver));
async function passar(t, minutos) {
    for (let i = 0; i < minutos * 2; i++) {
        t.mock.timers.tick(MINUTO / 2);
        await assentar();
    }
}
function esconder(sim) {
    document.hidden = sim;
    document.dispatchEvent(new Event("visibilitychange"));
}

test("avisa uma vez so, com varias abas e depois de recarregar", async (t) => {
    comecar(t, "13:40");
    const agenda = [evento("Aula", "14:00"), { titulo: "Feriado", diaInteiro: true }];
    aba(agenda);
    aba(agenda);
    await passar(t, 9);
    assert.deepEqual(notificadas, []);
    await passar(t, 2);
    assert.deepEqual(notificadas, ["Compromisso às 14:00: Aula"]);
    aba(agenda);
    await passar(t, 30);
    assert.equal(notificadas.length, 1);
});

test("desligado por padrao: nao pede permissao, nao avisa e nao busca", async (t) => {
    comecar(t, "13:55", { permissao: "default", ligado: false });
    const { avisos, painel, faixa } = aba([evento("Aula", "14:00")]);
    await passar(t, 3);
    assert.deepEqual([notificadas, pedidos, painel.buscas, faixa()], [[], 0, 0, null]);

    await avisos.alternar();
    await assentar();
    assert.equal(pedidos, 1);
    assert.equal(notificadas.length, 1);
    await avisos.alternar();
    assert.equal(guardados.has("kora_avisos"), false);
});

test("nada entre 22h e 7h; o das 7h05 sai as 7h", async (t) => {
    comecar(t, "06:50");
    aba([evento("Cedo", "07:05"), evento("Noite", "22:15")]);
    await passar(t, 9);
    assert.deepEqual(notificadas, []);
    await passar(t, 2);
    assert.deepEqual(notificadas, ["Compromisso às 07:05: Cedo"]);

    t.mock.timers.setTime(+hora("22:01"));
    await passar(t, 14);
    assert.equal(notificadas.length, 1);
});

test("sem permissao, avisa na pagina quando ela estiver a vista, e junta os do mesmo horario", async (t) => {
    comecar(t, "13:50", { permissao: "denied" });
    esconder(true);
    const { faixa } = aba([evento("Aula", "14:00"), evento("Entrega", "14:00")]);
    await passar(t, 3);
    assert.equal(faixa(), null);
    esconder(false);
    await assentar();
    assert.equal(faixa(), "Às 14:00: Aula\nÀs 14:00: Entrega");
    await passar(t, 8);
    assert.equal(faixa(), null);
    assert.deepEqual(notificadas, []);
});

test("rele a agenda a cada 10 min, uma vez so para todas as abas", async (t) => {
    comecar(t, "09:00");
    const abas = [aba([]), aba([]), aba([])];
    const [{ painel }] = abas;
    const nova = [evento("Aula", "12:00")];
    painel.atualizar = function () {
        this.buscas += 1;
        this.atualizadoEm = Date.now();
        this.agenda = nova;
    };
    await passar(t, 61);
    assert.equal(abas.reduce((total, { painel }) => total + painel.buscas, 0), 6);
    assert.ok(abas.every(({ painel }) => painel.agenda === nova));
});

test("escondida ha muito tempo quase nao busca, e de noite nao busca", async (t) => {
    comecar(t, "09:00");
    const { painel } = aba([]);
    esconder(true);
    await passar(t, 35);
    const antes = painel.buscas;
    assert.ok(antes <= 3);
    await passar(t, 170);
    assert.equal(painel.buscas, antes);
    await passar(t, 20);
    assert.equal(painel.buscas, antes + 1);

    t.mock.timers.setTime(+hora("22:00"));
    esconder(false);
    await passar(t, 60);
    assert.equal(painel.buscas, antes + 1);
});

test("no computador, avisa que terminou so com a janela fora de foco; no site, nunca", async (t) => {
    comecar(t, "13:00");
    const { avisos } = aba([]);
    let foco = false;
    document.hasFocus = () => foco;
    window.location = { hostname: "kora.exemplo.com" };
    await avisos.avisarPronto("A resposta está pronta.");
    window.location.hostname = "localhost";
    foco = true;
    await avisos.avisarPronto("A resposta está pronta.");
    assert.deepEqual(notificadas, []);
    foco = false;
    await avisos.avisarPronto("A resposta está pronta.");
    assert.deepEqual(notificadas, ["KORA: A resposta está pronta."]);
    avisos.ligado = false;
    await avisos.avisarPronto("A resposta está pronta.");
    assert.equal(notificadas.length, 1);
});

test("com o segundo plano do aplicativo ligado, o Windows nao avisa em dobro: aqui fica so a faixa", async (t) => {
    comecar(t, "13:55");
    const { avisos, faixa } = aba([evento("Aula", "14:00")]);
    avisos.porFora = true;
    await passar(t, 1);
    assert.deepEqual(notificadas, []);
    assert.equal(faixa(), "Às 14:00: Aula");
});
