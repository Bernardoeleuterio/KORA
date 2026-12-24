const test = require("node:test");
const assert = require("node:assert/strict");
globalThis.RegrasConversa = require("../../frontend/js/conversa-regras.js");
const Conversa = require("../../frontend/js/conversa.js");

// Navegador de mentira: avisa por eventos, depois, como o de verdade.
class Reconhecimento extends EventTarget {
    static todas = [];
    static erroAoAbrir = null;

    static get aberta() {
        const abertas = this.todas.filter((r) => r.situacao === "aberta");
        assert.ok(abertas.length <= 1, "duas escutas ao mesmo tempo");
        return abertas[0];
    }

    start() {
        assert.equal(Reconhecimento.aberta, undefined, "abriu antes de a anterior fechar");
        Reconhecimento.todas.push(this);
        this.situacao = "aberta";
        this.results = [];
        setTimeout(() => {
            if (Reconhecimento.erroAoAbrir) this.cair(Reconhecimento.erroAoAbrir);
            else this.emitir("start");
        }, 10);
    }

    emitir(tipo, dados = {}) {
        this.dispatchEvent(Object.assign(new Event(tipo), dados));
    }

    abort() {
        setTimeout(() => this.cair("aborted"), 10);
    }

    cair(error) {
        if (this.situacao !== "aberta") return;
        this.situacao = "fechada";
        if (error) this.emitir("error", { error });
        this.emitir("end");
    }

    ouvir(transcript, isFinal = true) {
        const anterior = this.results.at(-1);
        if (anterior && !anterior.isFinal) this.results.pop();
        this.results.push(Object.assign([{ transcript }], { isFinal }));
        this.emitir("result", { results: this.results, resultIndex: this.results.length - 1 });
    }
}

function montar(t, opcoes) {
    t.mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"], now: 1_000_000 });
    Reconhecimento.todas = [];
    Reconhecimento.erroAoAbrir = null;
    const pagina = { falando: false, falaACaminho: false, frase: "", pendente: false, bloqueado: false, pedidoAberto: false, oculta: false };
    const feito = { enviadas: [], calou: 0, motivos: [], negada: 0, desistiu: [] };
    const mudou = () => conversa.sincronizar();
    const conversa = new Conversa(
        {
            estado: () => ({ ...pagina }),
            enviar(texto) {
                feito.enviadas.push(texto);
                pagina.pendente = true;
                mudou();
            },
            pararFala() {
                if (pagina.falando) feito.calou += 1;
                pagina.falando = pagina.falaACaminho = false;
                mudou();
            },
            prepararSom() {},
            permissaoNegada() {
                feito.negada += 1;
                pagina.bloqueado = true;
            },
            mudou,
            ligou() {},
            encerrou: (motivo) => feito.motivos.push(motivo),
            desistiuDoChamado: (motivo) => feito.desistiu.push(motivo),
        },
        Reconhecimento,
        opcoes
    );
    // Aos poucos: em um salto so, o relogio de mentira ja estaria no fim quando cada espera vence.
    const passar = (ms) => {
        for (let i = 0; i < ms; i += 10) t.mock.timers.tick(10);
    };
    const mudar = (novo) => {
        Object.assign(pagina, novo);
        mudou();
    };
    const falar = (frase, extra) => mudar({ pendente: false, falando: true, frase, ...extra });
    return { conversa, feito, passar, mudar, falar };
}

test("ciclo: escuta, pensa, fala e volta a escutar sozinha", (t) => {
    const { conversa, feito, passar, mudar, falar } = montar(t);
    conversa.ligar();
    passar(10);
    assert.equal(conversa.escuta, "ouvindo");
    Reconhecimento.aberta.ouvir("que dia", false);
    assert.equal(conversa.parcial, "que dia");
    assert.deepEqual(feito.enviadas, []);
    Reconhecimento.aberta.ouvir("que dia é hoje");
    assert.deepEqual(feito.enviadas, ["que dia é hoje"]);
    passar(20);
    assert.equal(Reconhecimento.aberta, undefined);
    mudar({ pendente: false, falaACaminho: true });
    passar(1000);
    assert.equal(Reconhecimento.aberta, undefined);
    falar("Hoje é quinta.");
    passar(20);
    assert.equal(conversa.modo, "interromper");
    mudar({ falando: false, falaACaminho: false });
    passar(300);
    assert.equal(Reconhecimento.aberta, undefined, "abriu com a voz dela ainda no ar");
    assert.equal(conversa.escuta, "abrindo", "disse que ouvia com o microfone fechado");
    passar(100);
    assert.equal(conversa.escuta, "ouvindo");
});

test("eco nao interrompe nem vira mensagem; comando interrompe e aproveita o pedido", (t) => {
    const { conversa, feito, passar, falar } = montar(t);
    conversa.ligar();
    falar("Você tem uma reunião amanhã.");
    passar(20);
    const escuta = Reconhecimento.aberta;
    escuta.ouvir("você tem uma", false);
    escuta.ouvir("você tem uma reunião amanhã");
    assert.equal(feito.calou, 0);
    escuta.ouvir("Cora", false);
    assert.equal(feito.calou, 1);
    escuta.ouvir("Cora, que horas são?");
    assert.deepEqual(feito.enviadas, ["que horas são?"]);
    assert.equal(Reconhecimento.todas.length, 2, "trocou de escuta no meio da frase");
});

test("o resto do eco que chega depois da interrupcao e ignorado", (t) => {
    const { conversa, feito, passar, falar } = montar(t);
    conversa.ligar();
    falar("Você tem uma reunião amanhã.");
    passar(20);
    Reconhecimento.aberta.ouvir("espera");
    Reconhecimento.aberta.ouvir("reunião amanhã");
    assert.deepEqual(feito.enviadas, []);
    passar(2000);
    Reconhecimento.aberta.ouvir("reunião amanhã");
    assert.deepEqual(feito.enviadas, ["reunião amanhã"]);
});

test("com pedido aberto, nada ouvido por cima da voz dela vale como resposta", (t) => {
    const { conversa, feito, passar, mudar, falar } = montar(t);
    conversa.ligar();
    falar("Preciso da sua confirmação. Posso fazer?", { pedidoAberto: true });
    passar(20);
    const porCima = Reconhecimento.aberta;
    porCima.ouvir("pode fazer");
    porCima.ouvir("sim");
    assert.equal(feito.calou, 0);
    porCima.ouvir("Cora, sim");
    assert.equal(feito.calou, 1);
    porCima.ouvir("pode fazer");
    assert.deepEqual(feito.enviadas, []);
    passar(600);
    assert.equal(Reconhecimento.aberta, undefined);
    passar(200);
    assert.notEqual(Reconhecimento.aberta, porCima);
    Reconhecimento.aberta.ouvir("sim");
    assert.deepEqual(feito.enviadas, ["sim"]);
    mudar({});
});

test("sem interrupcao por voz, o microfone fica fechado enquanto ela fala", (t) => {
    const { conversa, passar, falar } = montar(t, { continua: false, interrompePorVoz: false });
    conversa.ligar();
    falar("Uma resposta comprida.");
    passar(5000);
    assert.equal(Reconhecimento.aberta, undefined);
});

test("Ei, Cora: ignora o resto, abre a conversa e envia so o pedido", (t) => {
    const { conversa, feito, passar } = montar(t);
    conversa.mudarEsperaDoChamado(true);
    passar(10);
    assert.ok(conversa.esperandoChamado);
    Reconhecimento.aberta.ouvir("a senha do cofre é 1234");
    Reconhecimento.aberta.ouvir("ei Cora", false);
    assert.equal(conversa.ativa, false);
    assert.equal(conversa.parcial, "");
    Reconhecimento.aberta.ouvir("segredo ei Cora que dia é hoje");
    assert.ok(conversa.ativa);
    assert.deepEqual(feito.enviadas, ["que dia é hoje"]);
});

test("Ei, Cora sem pedido: continua a mesma escuta", (t) => {
    const { conversa, feito, passar } = montar(t);
    conversa.mudarEsperaDoChamado(true);
    passar(10);
    Reconhecimento.aberta.ouvir("Ei, Cora");
    assert.equal(conversa.escuta, "ouvindo");
    assert.deepEqual(feito.enviadas, []);
    Reconhecimento.aberta.ouvir("que dia é hoje");
    assert.deepEqual(feito.enviadas, ["que dia é hoje"]);
    assert.equal(Reconhecimento.todas.length, 1);
});

test("despedida e silencio encerram; pensar demorado nao", (t) => {
    const { conversa, feito, passar, mudar } = montar(t);
    conversa.ligar();
    passar(10);
    Reconhecimento.aberta.ouvir("Tchau, Cora");
    assert.equal(conversa.ativa, false);
    assert.deepEqual(feito.enviadas, []);
    passar(20);
    conversa.ligar();
    mudar({ pendente: true });
    passar(90_000);
    assert.ok(conversa.ativa);
    mudar({ pendente: false });
    passar(58_000);
    assert.ok(conversa.ativa);
    passar(5000);
    assert.equal(conversa.ativa, false);
    assert.equal(feito.motivos.length, 2);
    passar(20);
    assert.equal(Reconhecimento.aberta, undefined);
});

test("queda reabre; rede fora desiste sem laco infinito", (t) => {
    const { conversa, feito, passar } = montar(t);
    conversa.mudarEsperaDoChamado(true);
    conversa.ligar();
    passar(4000);
    Reconhecimento.aberta.cair("no-speech");
    passar(300);
    assert.equal(conversa.escuta, "ouvindo");
    Reconhecimento.erroAoAbrir = "network";
    Reconhecimento.aberta.cair("network");
    passar(50_000);
    assert.equal(conversa.ativa, false);
    assert.equal(feito.desistiu.length, 1);
    const tentativas = Reconhecimento.todas.length;
    assert.ok(tentativas <= 9, `${tentativas} tentativas`);
    passar(600_000);
    assert.equal(Reconhecimento.todas.length, tentativas);
});

test("permissao negada encerra e nao insiste", (t) => {
    const { conversa, feito, passar } = montar(t);
    Reconhecimento.erroAoAbrir = "not-allowed";
    conversa.ligar();
    passar(60_000);
    assert.equal(feito.negada, 1);
    assert.equal(conversa.ativa, false);
    assert.equal(Reconhecimento.todas.length, 1);
});

test("pagina escondida fecha o microfone e a volta reabre", (t) => {
    const { conversa, passar, mudar } = montar(t);
    conversa.mudarEsperaDoChamado(true);
    passar(10);
    mudar({ oculta: true });
    passar(5000);
    assert.equal(Reconhecimento.aberta, undefined);
    assert.equal(conversa.esperandoChamado, false);
    mudar({ oculta: false });
    passar(20);
    assert.ok(conversa.esperandoChamado);
});

test("botao de microfone so usa o aparelho depois que a espera fechou", (t) => {
    const { conversa, passar } = montar(t);
    conversa.mudarEsperaDoChamado(true);
    passar(10);
    let livre = 0;
    conversa.cederMicrofone(() => {
        assert.equal(Reconhecimento.aberta, undefined);
        livre += 1;
    });
    assert.equal(livre, 0);
    passar(5000);
    assert.equal(livre, 1);
    assert.equal(Reconhecimento.aberta, undefined);
    conversa.retomarMicrofone();
    conversa.sincronizar();
    passar(20);
    assert.ok(conversa.esperandoChamado);
});

test("fala que nunca chega nao prende a conversa", (t) => {
    const { conversa, passar, mudar } = montar(t);
    conversa.ligar();
    mudar({ falaACaminho: true });
    passar(25_000);
    assert.equal(conversa.escuta, "ouvindo");
});
