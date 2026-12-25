// Aviso discreto para guardar o resumo da conversa, quando a pessoa para de usar ou volta depois. Quem decide se
// ha o que guardar e o servidor (ver backend/brain/oferta.py); aqui fica so o relogio de uso e o aviso. "Guardar"
// ainda nao grava: mostra o texto e pede o sim. O navegador so anota ate que horario foi dispensado, sem texto.

const PEDIDO_DE_RESUMO = "Guardar um resumo desta conversa";
const CHAVE_DISPENSADA = "kora_oferta_dispensada";
const ESPERA_OCUPADA_MS = 60 * 1000;
const PERGUNTA_DA_OFERTA = {
    parada: "Quer que eu guarde um resumo desta conversa?",
    abertura: "A última conversa ficou sem resumo. Quer que eu guarde?",
};

function montarOferta(motivo, guardarResumo, dispensar) {
    const quadro = document.createElement("section");
    quadro.className = "oferta";
    quadro.setAttribute("aria-label", "Guardar a conversa");
    const pergunta = document.createElement("p");
    pergunta.textContent = PERGUNTA_DA_OFERTA[motivo];
    const botoes = document.createElement("div");
    botoes.className = "pedido-botoes";
    [["Guardar", guardarResumo], ["Agora não", dispensar]].forEach(([texto, acao]) => {
        const botao = document.createElement("button");
        botao.type = "button";
        botao.className = "hud-botao";
        botao.textContent = texto;
        botao.addEventListener("click", acao);
        botoes.appendChild(botao);
    });
    quadro.append(pergunta, botoes);
    return quadro;
}

class OfertaDeResumo {
    // `tela`: enviar(dados) devolve false sem conexao; guardar() envia o pedido e devolve false se nao deu;
    // ocupada() diz se ha algo em andamento; colocar(quadro) poe o aviso na conversa e devolve como tirar.
    constructor(tela) {
        this.tela = tela;
        this.prazo = 0;
        this.espera = null;
        this.motivo = "abertura";
        this.ate = null;
        this.tirar = null;
        // Pergunta ao servidor ainda sem resposta, e a que espera a pessoa voltar para a tela.
        this.perguntando = null;
        this.adiada = false;
    }

    aoConectar(segundos) {
        this.prazo = (segundos || 0) * 1000;
        const dispensada = lerGuardado("localStorage", CHAVE_DISPENSADA);
        if (dispensada && this.tela.enviar({ tipo: "dispensar_oferta", ate: dispensada })) {
            guardar("localStorage", CHAVE_DISPENSADA, null);
        }
        // O servidor pode ter perdido a conversa, ou ela ter sido resolvida em outro aparelho.
        if (this.tirar) this.perguntar("conferir");
        else if (this.perguntando || this.motivo === "abertura") this.tentar();
    }

    // Tocou, digitou ou rolou: o tempo parado comeca de novo.
    uso() {
        if (!this.tirar) this.armar(this.prazo);
    }

    // Mandou uma mensagem: isso responde ao aviso, e a conversa andou.
    falou() {
        this.motivo = "parada";
        this.adiada = false;
        this.recolher();
        this.armar(this.prazo);
    }

    aoVoltar() {
        if (this.adiada) this.tentar();
    }

    armar(ms) {
        clearTimeout(this.espera);
        if (this.prazo) this.espera = setTimeout(() => this.tentar(), ms);
    }

    tentar() {
        clearTimeout(this.espera);
        // Na tela escondida, a pergunta fica para quando ela voltar: outro aparelho pode estar em uso.
        this.adiada = document.hidden;
        if (this.adiada || this.tirar || !this.prazo) return;
        if (this.tela.ocupada()) this.armar(ESPERA_OCUPADA_MS);
        else this.perguntar(this.motivo);
    }

    perguntar(motivo) {
        // Sem conexao, vai no proximo aoConectar.
        this.perguntando = motivo;
        this.tela.enviar({ tipo: "oferta", motivo });
    }

    receber({ oferecer, ate, em }) {
        this.perguntando = null;
        if (!oferecer) {
            this.recolher();
            this.motivo = "parada";
            if (em) this.armar(em * 1000);
            return;
        }
        this.ate = ate;
        if (this.tirar) return;
        if (this.tela.ocupada()) {
            this.armar(ESPERA_OCUPADA_MS);
            return;
        }
        clearTimeout(this.espera);
        this.tirar = this.tela.colocar(montarOferta(this.motivo, () => this.tela.guardar(), () => this.dispensar()));
        this.motivo = "parada";
    }

    dispensar() {
        this.recolher();
        if (!this.tela.enviar({ tipo: "dispensar_oferta", ate: this.ate })) {
            guardar("localStorage", CHAVE_DISPENSADA, this.ate);
        }
    }

    recolher() {
        if (this.tirar) this.tirar();
        this.tirar = null;
    }
}

if (typeof module !== "undefined") module.exports = { OfertaDeResumo, PEDIDO_DE_RESUMO };
