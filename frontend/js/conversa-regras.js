// Decisoes da conversa por voz que nao dependem da tela nem do microfone (ver conversa.js).
const RegrasConversa = (() => {
    const NOMES = new Set(["cora", "kora", "corah", "korah", "corra"]);
    const CHAMADOS = [["ei"], ["hey"], ["hei"], ["ey"], ["oi"], ["ola"], ["eai"], ["e", "ai"]];

    // "para" fica de fora: quase toda frase tem um "para" que nao e ordem.
    const COMANDOS_CLAROS = new Set(["cora", "kora", "espera", "espere", "perai", "pare", "chega"]);
    const COMPLEMENTOS = new Set(["para", "de", "falar", "por", "favor", "com", "isso", "ai", "um", "pouco", "ta", "bom", "ok", "ja"]);

    // O reconhecimento escreve "dez" ou "10" como quer: numero nunca prova que e outra pessoa falando.
    const NUMEROS = new Set([
        "uma", "dois", "duas", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze",
        "treze", "quatorze", "catorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove", "vinte", "trinta",
        "quarenta", "cinquenta", "meia", "hora", "horas", "minuto", "minutos",
    ]);
    const ESCRITA_FALADA = { pra: "para", pro: "para", ta: "esta", to: "estou" };

    const DESPEDIDAS = [
        /^(tchau )+(cora|kora)$/,
        /^(tchau )*tchau$/,
        /^(pode )?(encerrar?|terminar?|desligar?|finalizar?)( a)? (conversa|ligacao|chamada)( cora| kora)?$/,
    ];

    const semAcento = (texto) => texto.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

    // Cada palavra como foi escrita e como e comparada.
    function separar(texto) {
        return texto
            .split(/[\s\-–—]+/)
            .map((original) => ({ original, normal: semAcento(original).replace(/[^a-z0-9]/g, "") }))
            .filter(({ normal }) => normal);
    }

    const normais = (texto) => separar(texto).map(({ normal }) => normal);
    const juntar = (palavras) => palavras.map(({ original }) => original).join(" ");

    // O que veio depois do ultimo "Ei, Cora" ("" se nada), ou null se ela nao foi chamada.
    function depoisDoChamado(texto) {
        const palavras = separar(texto);
        for (let i = palavras.length - 1; i > 0; i--) {
            if (!NOMES.has(palavras[i].normal)) continue;
            const chamada = CHAMADOS.some(
                (chamado) =>
                    chamado.length <= i &&
                    chamado.every((parte, j) => palavras[i - chamado.length + j].normal === parte)
            );
            if (chamada) return juntar(palavras.slice(i + 1));
        }
        return null;
    }

    const ehDespedida = (texto) => DESPEDIDAS.some((forma) => forma.test(normais(texto).join(" ")));

    // Ex: "para", "espera, Cora", "para de falar": so manda parar, nao ha o que responder.
    function soComando(texto) {
        const palavras = normais(texto);
        return (
            palavras.some((p) => p === "para" || COMANDOS_CLAROS.has(p)) &&
            palavras.every((p) => COMANDOS_CLAROS.has(p) || COMPLEMENTOS.has(p))
        );
    }

    function distancia(a, b) {
        let linha = Array.from({ length: b.length + 1 }, (_, i) => i);
        for (let i = 1; i <= a.length; i++) {
            const nova = [i];
            for (let j = 1; j <= b.length; j++) {
                nova[j] = Math.min(linha[j] + 1, nova[j - 1] + 1, linha[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
            }
            linha = nova;
        }
        return linha[b.length];
    }

    // Diz se uma palavra ouvida pode ser a propria KORA saindo pelo alto-falante.
    function comparador(falado) {
        const ditas = new Set(normais(falado).flatMap((p) => [p, ESCRITA_FALADA[p] || p]));
        return (palavra) => {
            const p = ESCRITA_FALADA[palavra] || palavra;
            if (ditas.has(p)) return true;
            if (p === "cora" || p === "kora") return ditas.has("cora") || ditas.has("kora");
            // Palavra curta parecida e outra palavra ("cora" e "hora").
            if (p.length <= 4) return false;
            return [...ditas].some((d) => d.length > 3 && distancia(p, d) / Math.max(p.length, d.length) <= 0.34);
        };
    }

    // Decide se o que o microfone ouviu durante a fala da KORA e alguem interrompendo.
    // Na duvida, nao: pior que repetir "para" e ela se cortar sozinha.
    function deveInterromper(ouvido, falado, final) {
        const palavras = normais(ouvido);
        const eco = comparador(falado);
        if (palavras.some((p) => COMANDOS_CLAROS.has(p) && !eco(p))) return true;
        if (palavras.includes("para") && soComando(ouvido) && !eco("para")) return true;
        if (!falado.trim()) return false;
        const longas = palavras.filter((p) => p.length > 2 && !/\d/.test(p) && !NUMEROS.has(p));
        const novas = longas.filter((p) => !eco(p));
        return final
            ? novas.length >= 3 && novas.length / longas.length >= 0.6
            : novas.length >= 4 && novas.length / longas.length >= 0.7;
    }

    // Tira de uma interrupcao o pedaco que era a KORA e a ordem de parar. "" se nao sobrar pedido.
    function semEco(ouvido, falado) {
        const palavras = separar(ouvido);
        const eco = comparador(falado);
        const comando = palavras.findIndex(({ normal }) => COMANDOS_CLAROS.has(normal) && !eco(normal));
        let resto = palavras.slice(comando + 1);
        if (comando < 0) {
            if (soComando(ouvido)) return "";
            const primeira = palavras.findIndex(({ normal }) => !eco(normal));
            if (primeira < 0) return "";
            if (primeira > 1) resto = palavras.slice(primeira);
        }
        while (resto.length && COMANDOS_CLAROS.has(resto[0].normal)) resto.shift();
        const texto = juntar(resto);
        return resto.every(({ normal }) => eco(normal)) || soComando(texto) ? "" : texto;
    }

    // Para que o microfone deve estar aberto agora: "ouvir" (vez dele), "interromper"
    // (ela falando), "chamado" (esperando "Ei, Cora") ou null (fechado).
    function modoDoMicrofone(s) {
        if (s.oculta || s.bloqueado || s.cedido) return null;
        if (s.ligada) {
            if (s.falando) return s.interrompePorVoz ? "interromper" : null;
            return s.pendente || s.falaACaminho ? null : "ouvir";
        }
        return s.esperaChamado && !s.pendente && !s.falando && !s.falaACaminho ? "chamado" : null;
    }

    const MAX_FALHAS = 6;

    // O navegador encerra a escuta sozinho, e isso e normal depois de um silencio. Queda
    // rapida ou de rede espera cada vez mais e, depois de MAX_FALHAS seguidas, desiste.
    function depoisDaQueda({ durou, ouviu, erro, falhas }) {
        if (erro === "audio-capture" || erro === "language-not-supported") return { falhas, desistir: true };
        const problema = erro && erro !== "no-speech";
        if (!problema && (ouviu || durou >= 3000)) return { falhas: 0, espera: 250, desistir: false };
        const total = falhas + 1;
        return { falhas: total, espera: Math.min(500 * 2 ** falhas, 15000), desistir: total > MAX_FALHAS };
    }

    return {
        depoisDoChamado, ehDespedida, soComando, deveInterromper, semEco, modoDoMicrofone, depoisDaQueda, MAX_FALHAS,
    };
})();

if (typeof module !== "undefined") module.exports = RegrasConversa;
