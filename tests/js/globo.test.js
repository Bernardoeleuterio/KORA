const test = require("node:test");
const assert = require("node:assert/strict");

const MalhaDoGlobo = require("../../frontend/js/globo-malha.js");
const VolumeDaVoz = require("../../frontend/js/volume.js");

const PASTAS = [{ nome: "Projetos", total: 34 }, { nome: "Estudos", total: 27 }, { nome: "Vazia", total: 0 }];
const PESSOAIS = ["Pessoal", "pessoal", " PESSOAL ", "Pessoál"].map((nome) => ({ nome, total: 9 }));
// Oito numeros por ponto; o quarto e o tipo: 0 liso, 1 nota (com aro), 2 comodo.
const contar = ({ pontos }, tipo) => pontos.filter((valor, i) => i % 8 === 3 && valor === tipo).length;

test("cada nota e um ponto com aro, e cada comodo com notas e um ponto", () => {
    const malha = MalhaDoGlobo.tecer(PASTAS);
    assert.deepEqual(malha.salas.map(({ nome, total }) => [nome, total]), [["Projetos", 34], ["Estudos", 27]]);
    assert.equal(contar(malha, 1), 61);
    assert.equal(contar(malha, 2), 2);
});

test("a pasta Pessoal nao entra no globo, nem na contagem", () => {
    assert.deepEqual(MalhaDoGlobo.semPessoal([...PESSOAIS, ...PASTAS]), PASTAS);
    const [com, sem] = [[...PESSOAIS, ...PASTAS], PASTAS].map((pastas) => MalhaDoGlobo.tecer(pastas));
    assert.deepEqual(com, sem);
    assert.equal(contar(MalhaDoGlobo.tecer(PESSOAIS), 1), 0);
    // So o nome exato: uma pasta parecida continua aparecendo.
    assert.equal(MalhaDoGlobo.ehPessoal("Desenvolvimento pessoal"), false);
});

test("com notas demais, os pontos guardam a proporcao", () => {
    const malha = MalhaDoGlobo.tecer([{ nome: "A", total: 3000 }, { nome: "B", total: 1000 }]);
    assert.equal(contar(malha, 1), MalhaDoGlobo.MAX_NOTAS);
    assert.equal(malha.salas[0].total, 3000);
});

test("o globo se forma sem nenhuma nota e com muitos comodos", () => {
    for (const pastas of [undefined, [], Array.from({ length: 40 }, (_, i) => ({ nome: `Pasta ${i}`, total: 50 }))]) {
        const { pontos, fios, linhas, nos } = MalhaDoGlobo.tecer(pastas);
        assert.ok(pontos.length / 8 >= 900);
        assert.ok([...pontos, ...fios].every(Number.isFinite));
        // Todo ponto esta preso a malha.
        assert.ok(nos.slice(1).every((no) => no.fios.length > 0));
        assert.equal(fios.length, linhas.length * 16);
    }
});

test("o volume acompanha a fala e fica em zero no silencio", () => {
    const taxa = 24000;
    const som = Float32Array.from({ length: taxa }, (_, i) => (i < taxa / 2 ? 0 : 0.3 * Math.sin(i / 10)));
    const curva = VolumeDaVoz.medir(som, taxa);
    assert.equal(curva.length, VolumeDaVoz.POR_SEGUNDO);
    assert.equal(curva[10], 0);
    assert.ok(curva[45] > 0.9);
    assert.ok(curva.every((valor) => valor >= 0 && valor <= 1));
    assert.ok(VolumeDaVoz.medir(new Float32Array(taxa).fill(0.0005), taxa).every((valor) => valor === 0));
    assert.equal(VolumeDaVoz.medir(new Float32Array(0), taxa).length, 0);
});

test("o volume segue o ponto em que o audio esta, e so o da frase atual", async (t) => {
    t.mock.method(console, "warn", () => {});
    const esperas = [];
    globalThis.OfflineAudioContext = class {
        decodeAudioData(copia) {
            return new Promise((pronto, falhou) => esperas.push({ copia, pronto, falhou }));
        }
    };
    const audio = { currentTime: 0.5 };
    const volume = new VolumeDaVoz(audio);
    const som = (valor) => ({ sampleRate: 6000, getChannelData: () => new Float32Array(6000).fill(valor) });
    assert.equal(volume.nivel(), null);

    const bytes = Uint8Array.of(1, 2, 3);
    const primeira = volume.preparar(bytes);
    const segunda = volume.preparar(bytes);
    // Uma copia: o audio que toca fica inteiro.
    assert.notEqual(esperas[0].copia, bytes.buffer);
    esperas[1].pronto(som(0.4));
    await segunda;
    assert.equal(volume.nivel(), 1);
    esperas[0].pronto(som(0));
    await primeira;
    assert.equal(volume.nivel(), 1);
    audio.currentTime = 9;
    assert.equal(volume.nivel(), 0);

    const ruim = volume.preparar(bytes);
    esperas[2].falhou(new Error("audio estragado"));
    await ruim;
    assert.equal(volume.nivel(), null);
});
