const test = require("node:test");
const assert = require("node:assert/strict");
const regras = require("../../frontend/js/conversa-regras.js");

test("chamado: aceita as variacoes e devolve so o que veio depois", () => {
    for (const chamado of ["Ei, Cora", "ei cora", "hey Cora", "ei Kora", "oi cora", "E aí, Cora", "olá Cora!"]) {
        assert.equal(regras.depoisDoChamado(chamado), "", chamado);
        assert.equal(regras.depoisDoChamado(`${chamado}, que dia é hoje?`), "que dia é hoje?", chamado);
    }
    assert.equal(regras.depoisDoChamado("conversa particular ei Cora que dia é hoje"), "que dia é hoje");
});

test("chamado: conversa comum nao chama", () => {
    for (const texto of ["", "Cora", "e agora", "a Cora chegou", "ei, que hora é", "oi, decora isso", "ei você, Cora"]) {
        assert.equal(regras.depoisDoChamado(texto), null, texto);
    }
});

test("despedida: so a frase inteira", () => {
    for (const texto of ["Tchau, Cora", "tchau", "Encerrar conversa", "pode encerrar a conversa", "Encerra a ligação, Cora"]) {
        assert.ok(regras.ehDespedida(texto), texto);
    }
    for (const texto of ["anota que o tchau foi às 10", "quando vai encerrar a conversa do grupo", "não encerrar conversa"]) {
        assert.ok(!regras.ehDespedida(texto), texto);
    }
});

const FALA = "Você tem uma reunião às dez pra falar do projeto. Depois, o almoço com a equipe.";

test("eco da propria voz nao interrompe", () => {
    for (const ouvido of [
        "você tem uma reunião",
        "você tem uma reunião às 10 para falar do projeto",
        "para falar do projeto",
        "para",
        "você tem uma reunião às 10 para falar do projeto depois o almoço com a equipe",
        "reuniões às 10:30 projetos",
        "almoço com equipes",
    ]) {
        assert.ok(!regras.deveInterromper(ouvido, FALA, false), ouvido);
        assert.ok(!regras.deveInterromper(ouvido, FALA, true), ouvido);
    }
    assert.ok(!regras.deveInterromper("pode fazer", "Preciso da sua confirmação. Posso fazer?", true));
    assert.ok(!regras.deveInterromper("espera", "A encomenda espera por você.", true));
});

test("comando interrompe na hora, tambem misturado com o eco", () => {
    for (const ouvido of ["Cora", "espera", "pare", "você tem uma reunião espera", "para, Cora"]) {
        assert.ok(regras.deveInterromper(ouvido, FALA, false), ouvido);
    }
    assert.ok(regras.deveInterromper("para", "Hoje faz sol.", false));
    assert.ok(regras.deveInterromper("para de falar", "Hoje faz sol.", false));
    assert.ok(!regras.deveInterromper("sol para amanhã", "Hoje faz sol.", false));
});

test("outra fala precisa ser claramente diferente", () => {
    assert.ok(regras.deveInterromper("quero mudar aquele compromisso", FALA, true));
    assert.ok(regras.deveInterromper("quero mudar aquele compromisso amanhã", FALA, false));
    assert.ok(!regras.deveInterromper("quero mudar", FALA, true));
    assert.ok(!regras.deveInterromper("sim", FALA, true));
    assert.ok(!regras.deveInterromper("quero mudar aquele compromisso amanhã", "", true));
});

test("interrupcao: sobra so o pedido", () => {
    assert.equal(regras.semEco("você tem uma reunião espera, que horas são?", FALA), "que horas são?");
    assert.equal(regras.semEco("Cora, muda para as nove", FALA), "muda para as nove");
    assert.equal(regras.semEco("você tem uma quero mudar aquele compromisso", FALA), "quero mudar aquele compromisso");
    for (const texto of ["para", "espera, Cora", "para de falar", "você tem uma reunião"]) {
        assert.equal(regras.semEco(texto, FALA), "", texto);
    }
});

test("microfone: aberto so quando deve", () => {
    const base = { ligada: true, interrompePorVoz: true };
    const modo = (s) => regras.modoDoMicrofone({ ...base, ...s });
    assert.equal(modo({}), "ouvir");
    assert.equal(modo({ falando: true }), "interromper");
    assert.equal(modo({ falando: true, interrompePorVoz: false }), null);
    for (const s of [{ pendente: true }, { falaACaminho: true }, { oculta: true }, { bloqueado: true }, { cedido: true }]) {
        assert.equal(modo(s), null);
        assert.equal(modo({ ...s, ligada: false, esperaChamado: true }), null);
    }
    assert.equal(modo({ ligada: false }), null);
    assert.equal(modo({ ligada: false, esperaChamado: true }), "chamado");
    assert.equal(modo({ ligada: false, esperaChamado: true, falando: true }), null);
});

test("queda: silencio reabre logo, falha espera cada vez mais e desiste", () => {
    assert.deepEqual(regras.depoisDaQueda({ durou: 8000, erro: "no-speech", falhas: 2 }), { falhas: 0, espera: 250, desistir: false });
    let falhas = 0;
    const esperas = [];
    for (;;) {
        const queda = regras.depoisDaQueda({ durou: 9000, erro: "network", falhas });
        falhas = queda.falhas;
        if (queda.desistir) break;
        esperas.push(queda.espera);
    }
    assert.deepEqual(esperas, [500, 1000, 2000, 4000, 8000, 15000]);
    assert.ok(regras.depoisDaQueda({ durou: 1, erro: "audio-capture", falhas: 0 }).desistir);
});
