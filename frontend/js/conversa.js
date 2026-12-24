// Conversa por voz continua ("ligacao") e espera do "Ei, Cora". Aqui fica so a logica:
// a tela esta em ligacao.js e as decisoes de texto, em conversa-regras.js.
//
// `sincronizar` compara para que o microfone deveria estar aberto com para que ele
// esta, e corrige. Existe no maximo uma escuta por vez, e a seguinte so abre quando a
// anterior terminou de fechar: o navegador recusa duas.
//
// `app` liga ao resto da pagina:
//   estado()   {falando, falaACaminho, frase, pendente, bloqueado, pedidoAberto, oculta}
//   enviar(texto), pararFala(), prepararSom(), permissaoNegada()
//   mudou()    redesenha a pagina e chama `sincronizar`
//   ligou(), encerrou(motivo), desistiuDoChamado(motivo)
class Conversa {
    static PRAZOS = {
        silencio: 60000,
        // Ate a proxima frase chegar; depois disso ela nao vem mais.
        semFala: 20000,
        // Espera o fim da voz dela sair do alto-falante e do ar antes de abrir o microfone.
        eco: 350,
        // Com um pedido na tela, um eco ouvido como "pode fazer" executaria a acao.
        ecoComPedido: 700,
        restoDoEco: 1500,
        fechar: 1500,
    };
    static FRASES_COMPARADAS = 3;

    // `continua`: a escuta segue depois de cada frase. No Android ela repete resultados.
    constructor(app, Reconhecimento, { continua = true, interrompePorVoz = true } = {}) {
        this.app = app;
        this.Reconhecimento = Reconhecimento;
        this.continua = continua;
        this.interrompePorVoz = interrompePorVoz;
        this.ativa = false;
        this.esperaChamado = false;
        this.parcial = "";
        this.modo = null;
        this.sessao = null;
        this.falhas = 0;
        this.reabrirEm = 0;
        this.faladas = [];
        this.falando = false;
        this.fimDaFala = 0;
        this.cedido = false;
        this.aoLiberar = null;
    }

    // "abrindo", "ouvindo" ou "voltando" (depois de uma queda); null se nao e a vez dele.
    get escuta() {
        if (!this.ativa || this.modo !== "ouvir") return null;
        if (this.falhas) return "voltando";
        return this.jaOuviu ? "ouvindo" : "abrindo";
    }

    // Com o microfone aberto de verdade, e nao so com a opcao ligada.
    get esperandoChamado() {
        return this.modo === "chamado" && Boolean(this.sessao && this.sessao.inicio && !this.sessao.descartada);
    }

    ligar() {
        if (!this.Reconhecimento || this.ativa) return;
        this.ativa = true;
        this.jaOuviu = false;
        this.falhas = 0;
        this.reabrirEm = 0;
        this.parcial = "";
        this.ultimaAtividade = Date.now();
        this.relogio = setInterval(() => this._vigiar(), 1000);
        this.app.prepararSom();
        this.app.ligou();
        this.app.mudou();
    }

    encerrar(motivo = "Conversa encerrada") {
        if (!this.ativa) return;
        this.ativa = false;
        this.parcial = "";
        clearInterval(this.relogio);
        this.app.encerrou(motivo);
        this.app.pararFala();
        this.app.mudou();
    }

    mudarEsperaDoChamado(ligada) {
        this.esperaChamado = ligada;
        this.tentarDeNovo();
    }

    // Chamada tambem quando a pagina volta para a frente: vale tentar o microfone outra vez.
    tentarDeNovo() {
        this.falhas = 0;
        this.reabrirEm = 0;
        this.app.mudou();
    }

    // O botao de microfone usa outra escuta: `quandoLivre` roda assim que esta fechar.
    cederMicrofone(quandoLivre) {
        if (this.cedido) return;
        this.cedido = true;
        this.aoLiberar = quandoLivre;
        this.app.mudou();
        if (!this.sessao) this._liberar();
    }

    retomarMicrofone() {
        this.cedido = false;
        this.aoLiberar = null;
    }

    _liberar() {
        const quandoLivre = this.aoLiberar;
        this.aoLiberar = null;
        if (quandoLivre) quandoLivre();
    }

    sincronizar() {
        if (!this.Reconhecimento) return;
        const agora = this.app.estado();
        this._acompanharFala(agora);
        const modo = RegrasConversa.modoDoMicrofone({
            ...agora,
            ligada: this.ativa,
            esperaChamado: this.esperaChamado,
            interrompePorVoz: this.interrompePorVoz,
            cedido: this.cedido,
        });
        if (modo !== this.modo) {
            this.modo = modo;
            // Quem chamou ou interrompeu pode estar no meio da frase: trocar de escuta perderia o resto.
            if (!(modo === "ouvir" && this.sessao && this.sessao.emprestada)) {
                // A tela so diz "pode falar" com o microfone aberto: um "sim" antes disso se perderia.
                this.jaOuviu = false;
                this._largar();
            }
        }
        this._agendar(agora);
    }

    _acompanharFala({ falando, falaACaminho, frase, pendente }) {
        if (falando || falaACaminho || pendente) this.ultimaAtividade = Date.now();
        if (falando) {
            if (!this.falando) this.faladas = [];
            if (this.faladas.at(-1) !== frase) {
                this.faladas = [...this.faladas, frase].slice(-Conversa.FRASES_COMPARADAS);
            }
        } else if (this.falando) {
            this.fimDaFala = Date.now();
        }
        this.falando = falando;
        const esperaFrase = falaACaminho && !pendente;
        this.esperaFraseDesde = esperaFrase ? this.esperaFraseDesde || Date.now() : 0;
    }

    _agendar({ pedidoAberto }) {
        clearTimeout(this.temporizador);
        if (!this.modo || this.sessao) return;
        const { eco, ecoComPedido } = Conversa.PRAZOS;
        const silencioDela = this.modo === "interromper" ? 0 : this.fimDaFala + (pedidoAberto ? ecoComPedido : eco);
        const falta = Math.max(this.reabrirEm, silencioDela) - Date.now();
        if (falta > 0) this.temporizador = setTimeout(() => this._abrir(), falta);
        else this._abrir();
    }

    _abrir() {
        if (!this.modo || this.sessao) return;
        const reconhecimento = new this.Reconhecimento();
        const sessao = { reconhecimento, aberta: Date.now(), inicio: 0, ouviu: false, erro: null, desde: 0 };
        this.sessao = sessao;
        reconhecimento.lang = "pt-BR";
        reconhecimento.continuous = this.continua;
        reconhecimento.interimResults = true;
        reconhecimento.maxAlternatives = 1;
        reconhecimento.addEventListener("start", () => {
            sessao.inicio = Date.now();
            if (sessao.descartada) return;
            if (this.modo === "ouvir") this.jaOuviu = true;
            this.app.mudou();
        });
        reconhecimento.addEventListener("result", (evento) => this._ouvir(sessao, evento));
        reconhecimento.addEventListener("error", ({ error }) => {
            sessao.erro = error;
            const negada = error === "not-allowed" || error === "service-not-allowed";
            if (!negada || sessao.descartada) return;
            sessao.descartada = true;
            this.app.permissaoNegada();
            this.encerrar("Sem acesso ao microfone");
        });
        reconhecimento.addEventListener("end", () => this._fechou(sessao));
        try {
            reconhecimento.start();
        } catch (erro) {
            console.warn("Microfone ocupado:", erro);
            sessao.erro = "aborted";
            setTimeout(() => this._fechou(sessao));
        }
    }

    _largar() {
        const { sessao } = this;
        if (!sessao || sessao.descartada) return;
        sessao.descartada = true;
        this.parcial = "";
        sessao.reconhecimento.abort();
        // Se o navegador nao avisar que fechou, a conversa nao pode ficar presa.
        setTimeout(() => this._fechou(sessao), Conversa.PRAZOS.fechar);
    }

    _fechou(sessao) {
        if (this.sessao !== sessao) return;
        this.sessao = null;
        this.parcial = "";
        if (!sessao.descartada) {
            const queda = RegrasConversa.depoisDaQueda({
                durou: Date.now() - sessao.aberta,
                ouviu: sessao.ouviu,
                erro: sessao.erro,
                falhas: this.falhas,
            });
            this.falhas = queda.falhas;
            if (queda.desistir) this._desistir(sessao.erro);
            else this.reabrirEm = Date.now() + queda.espera;
        }
        this._liberar();
        this.app.mudou();
    }

    _desistir(erro) {
        const motivo =
            erro === "audio-capture"
                ? "Não encontrei um microfone neste aparelho."
                : "O reconhecimento de voz do navegador parou de responder.";
        this.falhas = 0;
        const esperava = this.esperaChamado;
        // Antes de encerrar: senao a espera do "Ei, Cora" abriria o microfone de novo.
        this.esperaChamado = false;
        if (this.ativa) this.encerrar(motivo);
        if (esperava) this.app.desistiuDoChamado(motivo);
    }

    _ouvir(sessao, { results, resultIndex }) {
        for (let i = resultIndex; i < results.length; i++) {
            if (sessao.descartada || i < sessao.desde) continue;
            const texto = results[i][0].transcript.trim();
            if (!texto) continue;
            sessao.ouviu = true;
            this.falhas = 0;
            if (this.modo === "chamado") this._ouvirChamado(sessao, texto, results[i].isFinal);
            else if (this.modo === "interromper") this._ouvirPorCima(sessao, texto, results[i].isFinal, i);
            else if (this.modo === "ouvir") this._ouvirPedido(sessao, texto, results[i].isFinal, i);
        }
    }

    // So o resultado final conta, e o que nao tem "Ei, Cora" morre aqui: nao aparece, nao e
    // enviado e nao e guardado.
    _ouvirChamado(sessao, texto, final) {
        const pedido = final ? RegrasConversa.depoisDoChamado(texto) : null;
        if (pedido === null) return;
        sessao.emprestada = true;
        this.ligar();
        this.jaOuviu = true;
        this._responder(pedido);
    }

    _ouvirPorCima(sessao, texto, final, indice) {
        const falado = this.faladas.join(" ");
        if (!RegrasConversa.deveInterromper(texto, falado, final)) return;
        // Com um pedido esperando o "sim", nada do que foi ouvido por cima da voz dela vale
        // como resposta: ela se cala e uma escuta nova comeca.
        const aproveitar = !this.app.estado().pedidoAberto;
        sessao.emprestada = aproveitar;
        sessao.desde = sessao.interrompida = indice;
        sessao.falado = falado;
        this.app.pararFala();
        if (aproveitar) this._ouvirPedido(sessao, texto, final, indice);
    }

    _ouvirPedido(sessao, texto, final, indice) {
        let limpo = texto;
        if (sessao.falado) {
            const semEco = RegrasConversa.semEco(texto, sessao.falado);
            if (indice === sessao.interrompida) limpo = semEco;
            // O reconhecimento atrasa: a frase seguinte ainda pode ser so o resto da voz dela.
            else if (!semEco && Date.now() - this.fimDaFala < Conversa.PRAZOS.restoDoEco) return;
        }
        this.ultimaAtividade = Date.now();
        this.jaOuviu = true;
        this.parcial = final ? "" : limpo;
        if (final) this._responder(limpo);
        else this.app.mudou();
    }

    _responder(texto) {
        const chamado = RegrasConversa.depoisDoChamado(texto);
        // "Oi, Cora, ..." no comeco e so cumprimento; no meio da frase pode ser parte do pedido.
        const comecaChamando = chamado !== null && RegrasConversa.depoisDoChamado(texto.split(/\s+/).slice(0, 3).join(" ")) !== null;
        const pedido = comecaChamando ? chamado : texto;
        if (RegrasConversa.ehDespedida(pedido)) this.encerrar("Até logo!");
        else if (pedido && !RegrasConversa.soComando(pedido)) this.app.enviar(pedido);
        else this.app.mudou();
    }

    _vigiar() {
        const { silencio, semFala } = Conversa.PRAZOS;
        this._acompanharFala(this.app.estado());
        if (this.esperaFraseDesde && Date.now() - this.esperaFraseDesde > semFala) this.app.pararFala();
        else if (Date.now() - this.ultimaAtividade > silencio) this.encerrar("Encerrei porque ficou em silêncio");
    }
}

if (typeof module !== "undefined") module.exports = Conversa;
