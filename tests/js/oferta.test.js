const test = require("node:test");
const assert = require("node:assert/strict");

class Elemento {
    constructor(tipo) {
        Object.assign(this, { tipo, filhos: [], ouvintes: {}, textContent: "" });
    }
    append(...filhos) {
        this.filhos.push(...filhos);
    }
    appendChild(filho) {
        this.filhos.push(filho);
    }
    setAttribute() {}
    addEventListener(nome, funcao) {
        this.ouvintes[nome] = funcao;
    }
    get todos() {
        return this.filhos.flatMap((filho) => [filho, ...filho.todos]);
    }
}
globalThis.document = { hidden: false, createElement: (tipo) => new Elemento(tipo) };
const guardados = {};
globalThis.lerGuardado = (_, chave) => guardados[chave] ?? null;
globalThis.guardar = (_, chave, valor) => (valor === null ? delete guardados[chave] : (guardados[chave] = valor));
const { OfertaDeResumo } = require("../../frontend/js/oferta.js");

const PRAZO = 720;
const MINUTO = 60000;
const NAO = { oferecer: false };
const SIM = { oferecer: true, ate: "2026-08-10T14:30:00+00:00" };

function montar(t) {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    document.hidden = false;
    Object.keys(guardados).forEach((chave) => delete guardados[chave]);
    const tela = { enviados: [], avisos: [], conectada: true, ocupado: false, guardou: 0 };
    const oferta = new OfertaDeResumo({
        enviar: (dados) => tela.conectada && Boolean(tela.enviados.push(dados)),
        guardar: () => (tela.guardou += 1),
        ocupada: () => tela.ocupado,
        colocar: (quadro) => {
            tela.avisos.push(quadro);
            return () => tela.avisos.splice(tela.avisos.indexOf(quadro), 1);
        },
    });
    const motivos = () => tela.enviados.splice(0).map((dados) => dados.motivo || dados.tipo);
    const tocar = (texto) => tela.avisos[0].todos.find((e) => e.textContent === texto).ouvintes.click();
    const pergunta = () => tela.avisos[0]?.filhos[0].textContent;
    return { oferta, tela, motivos, tocar, pergunta, passar: (ms) => t.mock.timers.tick(ms) };
}

// Ja passou pela abertura, sem nada a oferecer.
function montarEmUso(t) {
    const m = montar(t);
    m.oferta.aoConectar(PRAZO);
    m.oferta.receber(NAO);
    m.motivos();
    return m;
}

test("ao abrir pergunta uma vez; reconectar nao pergunta de novo", (t) => {
    const { oferta, motivos, pergunta } = montar(t);
    oferta.aoConectar(PRAZO);
    assert.deepEqual(motivos(), ["abertura"]);
    oferta.receber(SIM);
    assert.match(pergunta(), /última conversa ficou sem resumo/);
    const outra = montarEmUso({ mock: { timers: { enable() {}, tick() {} } } });
    outra.oferta.aoConectar(PRAZO);
    assert.deepEqual(outra.motivos(), []);
});

test("so pergunta depois do prazo parado, e o uso recomeca a conta", (t) => {
    const { oferta, tela, motivos, passar, pergunta } = montarEmUso(t);
    oferta.falou();
    passar(11 * MINUTO);
    oferta.uso();
    passar(11 * MINUTO);
    assert.deepEqual(motivos(), []);
    passar(MINUTO);
    assert.deepEqual(motivos(), ["parada"]);
    oferta.receber(SIM);
    assert.equal(pergunta(), "Quer que eu guarde um resumo desta conversa?");
    // Com o aviso na tela, nem o uso nem o tempo repetem a pergunta.
    oferta.uso();
    passar(60 * MINUTO);
    assert.deepEqual([motivos(), tela.avisos.length], [[], 1]);
});

test("servidor diz quanto falta, ou que nao ha o que guardar", (t) => {
    const { oferta, motivos, passar } = montarEmUso(t);
    oferta.receber({ ...NAO, em: 30 });
    passar(30000);
    assert.deepEqual(motivos(), ["parada"]);
    oferta.receber(NAO);
    passar(600 * MINUTO);
    assert.deepEqual(motivos(), []);
});

test("ocupada, espera sem falar com o servidor", (t) => {
    const { oferta, tela, motivos, passar } = montarEmUso(t);
    oferta.falou();
    tela.ocupado = true;
    passar(30 * MINUTO);
    assert.deepEqual(motivos(), []);
    tela.ocupado = false;
    passar(MINUTO);
    assert.deepEqual(motivos(), ["parada"]);
    // Ficou ocupada enquanto a resposta vinha.
    tela.ocupado = true;
    oferta.receber(SIM);
    assert.equal(tela.avisos.length, 0);
    tela.ocupado = false;
    passar(MINUTO);
    oferta.receber(SIM);
    assert.equal(tela.avisos.length, 1);
});

test("escondida, so pergunta quando a pessoa volta", (t) => {
    const { oferta, motivos, passar } = montarEmUso(t);
    oferta.falou();
    document.hidden = true;
    passar(60 * MINUTO);
    assert.deepEqual(motivos(), []);
    document.hidden = false;
    oferta.aoVoltar();
    oferta.aoVoltar();
    assert.deepEqual(motivos(), ["parada"]);
});

test("Guardar so envia o pedido; mandar mensagem tira o aviso", (t) => {
    const { oferta, tela, motivos, tocar } = montar(t);
    oferta.aoConectar(PRAZO);
    oferta.receber(SIM);
    motivos();
    tocar("Guardar");
    assert.deepEqual([tela.guardou, tela.avisos.length, motivos()], [1, 1, []]);
    oferta.falou();
    assert.equal(tela.avisos.length, 0);
});

test("Agora nao sem conexao vai depois, e so com o horario", (t) => {
    const { oferta, tela, tocar } = montar(t);
    oferta.aoConectar(PRAZO);
    oferta.receber(SIM);
    tela.conectada = false;
    tocar("Agora não");
    assert.equal(tela.avisos.length, 0);
    assert.deepEqual(guardados, { kora_oferta_dispensada: SIM.ate });
    tela.conectada = true;
    tela.enviados = [];
    oferta.aoConectar(PRAZO);
    assert.deepEqual(tela.enviados, [{ tipo: "dispensar_oferta", ate: SIM.ate }]);
    assert.deepEqual(guardados, {});
});

test("ao reconectar com o aviso na tela, confere; se ja nao vale, tira", (t) => {
    const { oferta, tela, motivos } = montar(t);
    oferta.aoConectar(PRAZO);
    oferta.receber(SIM);
    motivos();
    oferta.aoConectar(PRAZO);
    assert.deepEqual(motivos(), ["conferir"]);
    oferta.receber(SIM);
    assert.equal(tela.avisos.length, 1);
    oferta.receber(NAO);
    assert.equal(tela.avisos.length, 0);
});

test("pergunta perdida na queda vai de novo; servidor antigo desliga tudo", (t) => {
    const { oferta, tela, motivos, passar } = montarEmUso(t);
    oferta.falou();
    tela.conectada = false;
    passar(12 * MINUTO);
    tela.conectada = true;
    oferta.aoConectar(PRAZO);
    assert.deepEqual(motivos(), ["parada"]);
    oferta.receber(NAO);
    oferta.aoConectar(undefined);
    oferta.falou();
    passar(60 * MINUTO);
    assert.deepEqual(motivos(), []);
});
