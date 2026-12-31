// Avisos de compromisso: com a pagina aberta, avisa uns 10 minutos antes de comecar.
// Os titulos vem da agenda e podem ter sido escritos por outras pessoas: so textContent.

class Avisos {
    // Guardados em cada aparelho: "ligado", os compromissos ja avisados e a ultima busca, que valem para todas as abas.
    static CHAVE_LIGADO = "kora_avisos";
    static CHAVE_FEITOS = "kora_avisos_feitos";
    static CHAVE_BUSCA = "kora_avisos_busca";
    static ANTES_MS = 10 * 60 * 1000;
    static CONFERIR_MS = 30 * 1000;
    // Silencio das 22h as 7h, no horario de Brasilia.
    static COMECO = 7;
    static FIM = 22;
    // A agenda e relida a cada 10 min. Todas as abas juntas, nunca antes dos 5 min do cache do resumo do dia.
    static RELER_MS = 10 * 60 * 1000;
    static ENTRE_ABAS_MS = 5 * 60 * 1000;
    // Escondida ha mais de meia hora, a pagina quase nao chama o servidor: ele precisa poder dormir.
    static ESCONDIDA_MS = 30 * 60 * 1000;
    static RELER_ESCONDIDA_MS = 3 * 60 * 60 * 1000;
    static RECADO_MS = 8000;
    static MAX_TITULO = 160;
    static NESTE_PC = ["localhost", "127.0.0.1"];

    constructor(painel) {
        this.painel = painel;
        this.agenda = [];
        this.feitos = {};
        // No aplicativo do computador, com o segundo plano ligado, quem avisa e o icone da KORA (ver aplicativo/avisos.py).
        this.porFora = false;
        this.escondidaDesde = document.hidden ? Date.now() : null;
        this.botao = document.getElementById("botao-avisos");
        this.faixa = document.getElementById("aviso-agenda");
        this.texto = document.getElementById("aviso-agenda-texto");
        this.ligado = lerGuardado("localStorage", Avisos.CHAVE_LIGADO) === "ligado";

        this.botao.addEventListener("click", () => this.alternar());
        document.getElementById("aviso-agenda-fechar").addEventListener("click", () => this._esconderFaixa());
        document.addEventListener("visibilitychange", () => {
            this.escondidaDesde = document.hidden ? Date.now() : null;
            if (!document.hidden) this.conferir();
        });
        window.addEventListener("storage", ({ key, newValue }) => {
            if (key !== Avisos.CHAVE_LIGADO) return;
            this.ligado = newValue === "ligado";
            this._desenharBotao();
        });
        // Quem releu a agenda passa para as outras abas, que assim nao precisam reler.
        this.abas = new BroadcastChannel(Avisos.CHAVE_BUSCA);
        this.abas.onmessage = ({ data }) => Object.assign(this.painel, { agenda: data, atualizadoEm: Date.now() });
        setInterval(() => this.conferir(), Avisos.CONFERIR_MS);
        this._desenharBotao();
    }

    async alternar() {
        this.ligado = !this.ligado;
        guardar("localStorage", Avisos.CHAVE_LIGADO, this.ligado ? "ligado" : null);
        this._desenharBotao();
        if (!this.ligado) {
            this._esconderFaixa();
            return;
        }
        // So aqui, no clique dele, o navegador pede a permissao.
        if (window.Notification?.permission === "default") await Notification.requestPermission();
        if (!this.ligado) return;
        this._mostrarFaixa(
            this._temPermissao()
                ? "Avisos ligados: uns 10 minutos antes, com esta página aberta."
                : "Avisos ligados, mas sem notificação do navegador: aparecem só aqui na página.",
            Avisos.RECADO_MS
        );
        this.conferir();
    }

    async conferir() {
        if (!this.ligado || this._emSilencio()) return;
        this._reler();
        // Se a agenda falhar numa leitura, vale a ultima que chegou.
        this.agenda = this.painel.agenda || this.agenda;
        // Sem notificacao, o aviso so existe na pagina: espera a pessoa olhar para ela.
        if (!this._temPermissao() && document.hidden) return;
        const agora = Date.now();
        for (const evento of this.agenda) {
            const falta = evento.diaInteiro ? 0 : evento.inicio - agora;
            if (falta > 0 && falta <= Avisos.ANTES_MS && (await this._reservar(evento))) await this._avisar(evento);
        }
    }

    _temPermissao() {
        return window.Notification?.permission === "granted";
    }

    _emSilencio() {
        // Brasilia (UTC-3), como no resumo do dia, seja qual for o fuso do aparelho.
        const hora = new Date(Date.now() - 3 * 3600000).getUTCHours();
        return hora < Avisos.COMECO || hora >= Avisos.FIM;
    }

    async _reler() {
        const agora = Date.now();
        const escondida = this.escondidaDesde !== null && agora - this.escondidaDesde > Avisos.ESCONDIDA_MS;
        const intervalo = escondida ? Avisos.RELER_ESCONDIDA_MS : Avisos.RELER_MS;
        // Antes da primeira conexao, quem busca e o app.js.
        if (!this.painel.atualizadoEm || agora - this.painel.atualizadoEm < intervalo) return;
        const passou = agora - Number(lerGuardado("localStorage", Avisos.CHAVE_BUSCA));
        // Negativo: o relogio do aparelho foi atrasado.
        if (passou >= 0 && passou < Avisos.ENTRE_ABAS_MS) return;
        guardar("localStorage", Avisos.CHAVE_BUSCA, String(agora));
        await this.painel.atualizar();
        if (this.painel.agenda) this.abas.postMessage(this.painel.agenda);
    }

    // true so para a primeira aba que chegar; recarregar a pagina tambem nao repete.
    async _reservar({ titulo, inicio }) {
        const chave = `${inicio.getTime()} ${titulo}`;
        const tentar = () => {
            const feitos = { ...this.feitos, ...this._lerFeitos() };
            if (feitos[chave]) return false;
            feitos[chave] = inicio.getTime();
            // O que ja comecou nao avisa mais, entao nao precisa ficar guardado.
            this.feitos = Object.fromEntries(Object.entries(feitos).filter(([, quando]) => quando > Date.now()));
            guardar("localStorage", Avisos.CHAVE_FEITOS, JSON.stringify(this.feitos));
            return true;
        };
        // A trava do navegador vale entre as abas.
        return navigator.locks ? navigator.locks.request(Avisos.CHAVE_FEITOS, tentar) : tentar();
    }

    _lerFeitos() {
        try {
            return JSON.parse(lerGuardado("localStorage", Avisos.CHAVE_FEITOS)) || {};
        } catch {
            return {};
        }
    }

    async _avisar({ titulo, inicio }) {
        const hora = inicio.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" });
        const nome = titulo.slice(0, Avisos.MAX_TITULO);
        const notificou = !this.porFora && this._temPermissao() && (await this._notificar(`Compromisso às ${hora}`, nome));
        if (notificou) return;
        // Dois compromissos juntos: o segundo nao pode apagar o primeiro.
        const anterior = this.compromissoNaFaixa ? `${this.texto.textContent}\n` : "";
        this._mostrarFaixa(`${anterior}Às ${hora}: ${nome}`, inicio - Date.now());
        this.compromissoNaFaixa = true;
    }

    // No aplicativo do computador: avisa que terminou quando a janela nao esta em uso, sem mostrar o conteudo.
    async avisarPronto(corpo) {
        if (!Avisos.NESTE_PC.includes(window.location.hostname) || document.hasFocus()) return;
        if (this.ligado && this._temPermissao()) await this._notificar("KORA", corpo, { renotify: true });
    }

    async _notificar(titulo, corpo, extras = {}) {
        const opcoes = {
            body: corpo, icon: "icons/icon-192.png", lang: "pt-BR", dir: "auto", tag: `${titulo} ${corpo}`, ...extras,
        };
        try {
            // O Android so aceita pelo service worker, que tambem trata o toque (ver sw.js).
            const registro = await navigator.serviceWorker?.getRegistration();
            if (registro?.active) await registro.showNotification(titulo, opcoes);
            else new Notification(titulo, opcoes).onclick = () => window.focus();
            return true;
        } catch (erro) {
            console.warn("Notificacao recusada:", erro);
            return false;
        }
    }

    _mostrarFaixa(texto, duracao) {
        clearTimeout(this.temporizador);
        this.compromissoNaFaixa = false;
        this.faixa.hidden = false;
        this.texto.textContent = texto;
        this.temporizador = setTimeout(() => this._esconderFaixa(), duracao);
    }

    _esconderFaixa() {
        clearTimeout(this.temporizador);
        this.compromissoNaFaixa = false;
        this.faixa.hidden = true;
    }

    _desenharBotao() {
        this.botao.setAttribute("aria-pressed", String(this.ligado));
        this.botao.title = this.ligado
            ? "Avisos de compromisso ligados (clique para desligar)"
            : "Avisar uns 10 minutos antes de cada compromisso";
    }
}

if (typeof module !== "undefined") module.exports = Avisos;
