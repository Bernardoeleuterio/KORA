// O volume da voz da KORA, medido no proprio audio que ela recebeu, para o globo se mexer junto com a fala.
// So le uma copia do audio: o que toca continua saindo pelo mesmo elemento, sem passar por aqui.
class VolumeDaVoz {
    static POR_SEGUNDO = 60;

    constructor(audio) {
        this.audio = audio;
        this.curva = null;
    }

    // bytes: o mp3 da frase que vai tocar. Enquanto a conta nao termina, ou se ela falhar, nivel() devolve null.
    async preparar(bytes) {
        this.curva = null;
        const vez = (this.vez = {});
        try {
            const som = await new OfflineAudioContext(1, 1, 24000).decodeAudioData(bytes.slice().buffer);
            if (vez === this.vez) this.curva = VolumeDaVoz.medir(som.getChannelData(0), som.sampleRate);
        } catch (erro) {
            console.warn("Sem o volume da voz:", erro);
        }
    }

    // De 0 a 1, no ponto em que o audio esta; null quando nao da para saber.
    nivel() {
        if (!this.curva) return null;
        return this.curva[Math.floor(this.audio.currentTime * VolumeDaVoz.POR_SEGUNDO)] ?? 0;
    }

    // Quanto som ha em cada pedacinho, comparado com os trechos mais altos da propria frase.
    static medir(amostras, taxa) {
        const passo = Math.max(1, Math.round(taxa / VolumeDaVoz.POR_SEGUNDO));
        const curva = new Float32Array(Math.ceil(amostras.length / passo));
        curva.forEach((_, i) => {
            const pedaco = amostras.subarray(i * passo, (i + 1) * passo);
            curva[i] = Math.sqrt(pedaco.reduce((soma, valor) => soma + valor * valor, 0) / pedaco.length);
        });
        const alto = curva.slice().sort()[Math.floor(curva.length * 0.95)] || 0;
        // Abaixo disso e silencio: nao vale aumentar o chiado.
        if (alto < 0.002) return curva.fill(0);
        return curva.map((valor) => Math.min(1, valor / alto) ** 0.8);
    }
}

if (typeof module !== "undefined") module.exports = VolumeDaVoz;
