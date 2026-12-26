const test = require("node:test");
const assert = require("node:assert/strict");

// Navegador de mentira, so com o que agentes.js usa.
class Elemento {
    constructor(tipo) {
        Object.assign(this, { tipo, filhos: [], atributos: {}, ouvintes: {}, className: "", textContent: "", pai: null });
    }
    append(...filhos) {
        filhos.forEach((filho) => (filho.pai = this));
        this.filhos.push(...filhos);
    }
    appendChild(filho) {
        this.append(filho);
    }
    setAttribute(nome, valor) {
        this.atributos[nome] = valor;
    }
    addEventListener(nome, funcao) {
        this.ouvintes[nome] = funcao;
    }
    replaceWith(outro) {
        outro.pai = this.pai;
        this.pai.filhos[this.pai.filhos.indexOf(this)] = outro;
    }
    remove() {
        this.pai.filhos = this.pai.filhos.filter((filho) => filho !== this);
    }
    get todos() {
        return this.filhos.flatMap((filho) => [filho, ...filho.todos]);
    }
    querySelector(seletor) {
        return this.todos.find((filho) => filho.className.split(" ").includes(seletor.slice(1)));
    }
    get texto() {
        return this.textContent + this.filhos.map((filho) => filho.texto).join("");
    }
}
globalThis.document = { createElement: (tipo) => new Elemento(tipo) };
const guardados = {};
globalThis.lerGuardado = (_, chave) => guardados[chave] ?? null;
globalThis.guardar = (_, chave, valor) => (guardados[chave] = valor);
const { AgenteNaTela, montarCartaoDoAgente, tempoDoAgente, classeDaLinha } = require("../../frontend/js/agentes.js");

const tarefa = (extras) => ({
    id: "a1", agente: "Claude", projeto: "Site", modo: "Só ler", pedido: "arruma", estado: "rodando", segundos: 65,
    mensagem: "", resposta: "", arquivos: [], mais_arquivos: 0, diff: "", copia: "", ...extras,
});
const pronta = (extras) => tarefa({ estado: "terminou", mensagem: "Terminou.", ...extras });

function montarTela(aoTerminar) {
    const chat = new Elemento("main");
    const tela = new AgenteNaTela("t", (quadro) => {
        const bolha = new Elemento("div");
        bolha.append(quadro);
        chat.append(bolha);
        return bolha;
    }, aoTerminar);
    return { chat, tela };
}

test.afterEach(() => Object.keys(guardados).forEach((chave) => delete guardados[chave]));

test("tempo e linhas do diff", () => {
    assert.equal(tempoDoAgente(65.9), "1:05");
    assert.equal(tempoDoAgente(0), "0:00");
    assert.deepEqual(
        ["+++ b/a", "+a", "-a", "--- a/a", "@@ -1 +1 @@", " a", ""].map(classeDaLinha),
        ["diff-arquivo", "diff-mais", "diff-menos", "diff-arquivo", "diff-lugar", "", ""]
    );
});

test("tudo o que vem do agente entra como texto puro", () => {
    const mau = "<img src=x onerror=alert(1)>";
    const quadro = montarCartaoDoAgente(
        pronta({ agente: mau, projeto: mau, pedido: mau, mensagem: mau, resposta: mau, arquivos: [{ nome: mau, tipo: mau }], diff: `+${mau}`, copia: mau })
    );
    const tipos = new Set(quadro.todos.map((filho) => filho.tipo));
    assert.ok(!tipos.has("img"));
    assert.ok(quadro.todos.every((filho) => filho.innerHTML === undefined));
    assert.ok(quadro.texto.split(mau).length > 8);
});

test("andando mostra Cancelar; no fim, os arquivos e o que mudou", () => {
    let cancelou = 0;
    const andando = montarCartaoDoAgente(tarefa(), () => cancelou++);
    const botao = andando.todos.find((filho) => filho.tipo === "button");
    botao.ouvintes.click();
    assert.equal(cancelou, 1);
    assert.equal(botao.disabled, true);
    assert.match(andando.texto, /1:05.*Trabalhando/s);

    const fim = montarCartaoDoAgente(pronta({ arquivos: [{ nome: "a.html", tipo: "mudado" }], mais_arquivos: 2, diff: "+a", copia: "C:/copia" }));
    assert.ok(!fim.todos.some((filho) => filho.tipo === "button"));
    assert.match(fim.texto, /Arquivos mudados \(3\).*a\.html.*e mais 2.*O que foi alterado.*C:\/copia/s);
});

test("um cartao por tarefa, e o fim vai para o fim da conversa", () => {
    const { chat, tela } = montarTela();
    tela.mostrar(tarefa({ estado: "preparando" }));
    chat.append(new Elemento("div"));
    tela.mostrar(tarefa());
    assert.equal(chat.filhos.length, 2);
    assert.match(chat.filhos[0].texto, /Trabalhando/);
    tela.mostrar(pronta());
    tela.mostrar(pronta());
    assert.equal(chat.filhos.length, 2);
    assert.match(chat.filhos[1].texto, /Terminou/);
});

test("ao reabrir a pagina, so volta o que ainda nao foi visto", () => {
    montarTela().tela.mostrar(pronta());
    const { chat, tela } = montarTela();
    tela.mostrar(pronta());
    assert.equal(chat.filhos.length, 0);
    tela.mostrar(pronta({ id: "b2" }));
    assert.equal(chat.filhos.length, 1);
});

test("desligado nao pergunta nada ao servidor; ligado manda o token", async () => {
    const pedidos = [];
    globalThis.fetch = async (caminho, opcoes) => {
        pedidos.push([caminho, opcoes.method, opcoes.headers.Authorization]);
        return { ok: true, json: async () => ({ tarefa: null }) };
    };
    const { tela } = montarTela();
    await tela.conferir();
    assert.deepEqual(pedidos, []);
    tela.ligado = true;
    await tela.conferir("/agentes/cancelar", "POST");
    assert.deepEqual(pedidos, [["/agentes/cancelar", "POST", "Bearer t"]]);
});

test("avisa o fim so da tarefa que acabou com a tela aberta", () => {
    let fins = 0;
    const nova = () => montarTela(() => (fins += 1)).tela;
    nova().mostrar(pronta({}));
    assert.equal(fins, 0);
    delete guardados.kora_agente_visto;
    const tela = nova();
    tela.mostrar(pronta({ estado: "rodando" }));
    tela.mostrar(pronta({}));
    tela.mostrar(pronta({}));
    assert.equal(fins, 1);
});
