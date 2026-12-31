// O que a KORA faz neste computador depois que a janela fecha. So o aplicativo entrega este arquivo (ver
// ../servidor.py). Quem guarda a escolha e o servidor, e quem avisa e o icone perto do relogio (ver ../iniciador.py).

class SegundoPlano {
    static ROTA = "/aplicativo/segundo-plano";
    // Como o iniciador conta que ele chamou pela voz (ver ../iniciador.py).
    static CHAMADA = "#ei-cora";
    // Se ele ainda precisar digitar a senha, o microfone nao abre sozinho muito depois.
    static ESPERA_DA_CHAMADA_MS = 60 * 1000;

    constructor() {
        this.dados = null;
        this.ocupado = false;
        this.caixa = this._criar("div", "segundo-plano");
        this.caixa.hidden = true;
        this.botao = this._criar("button", "segundo-plano-botao");
        this.botao.innerHTML =
            '<svg class="icone" viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 5h17v11h-17zM9 20h6M12 16v4M9 10.5l2.200 2.200L15.5 8.5" /></svg>';
        this.botao.setAttribute("aria-haspopup", "dialog");
        this.painel = this._montarPainel();
        this.caixa.append(this.botao, this.painel);
        document.getElementById("botao-avisos").before(this.caixa);

        this.botao.addEventListener("click", () => (this.painel.open ? this.fechar() : this.abrir()));
        this.painel.addEventListener("keydown", (evento) => {
            if (evento.key !== "Escape") return;
            evento.stopPropagation();
            this.fechar();
        });
        document.addEventListener("pointerdown", (evento) => this.painel.open && !this.caixa.contains(evento.target) && this.fechar(false));
        const conexao = document.getElementById("status-conexao");
        // So depois de conectar a senha esta certa.
        new MutationObserver(() => {
            if (conexao.classList.contains("conectando")) return;
            this.conferir();
            this._atenderChamada();
        }).observe(conexao, { attributes: true, attributeFilter: ["class"] });
        this.chamadaAte = 0;
        if (window.location.hash === SegundoPlano.CHAMADA) {
            this.chamadaAte = Date.now() + SegundoPlano.ESPERA_DA_CHAMADA_MS;
            // Recarregar a pagina nao pode abrir o microfone de novo.
            history.replaceState(null, "", window.location.pathname);
        }
        // Desligado pelo icone com a janela aberta: ela percebe quando volta para a frente.
        window.addEventListener("focus", () => this.conferir());
        this.conferir();
    }

    _montarPainel() {
        // <dialog>: com ele aberto, o Esc nao fecha o escritorio (ver escritorio.js).
        const painel = this._criar("dialog", "segundo-plano-painel");
        painel.setAttribute("aria-label", "Com a janela fechada");
        const linha = this._criar("label");
        this.ligado = this._caixa(linha, "Continuar ligada e me avisar");
        const linhaOuvir = this._criar("label");
        this.ouvir = this._caixa(linhaOuvir, "Ouvir “Ei, Cora”");
        this.sobreOuvir = this._criar("p");
        this.erro = this._criar("p", "segundo-plano-erro");
        this.erro.setAttribute("role", "status");
        painel.append(
            this._criar("h2", "", "Com a janela fechada"),
            linha,
            this._criar("p", "", "Avisa uns 10 minutos antes de um compromisso, quando um agente termina e quando o resumo da manhã está pronto. O aviso não diz o assunto."),
            this._criar("p", "", "Das 22h às 7h, nenhum aviso. O que precisa do seu “sim” espera você abrir a janela."),
            this._criar("p", "", "Ligada, fica um ícone da KORA perto do relógio do Windows, às vezes atrás da setinha. Por ele você abre, desliga ou fecha."),
            linhaOuvir,
            this.sobreOuvir,
            this.erro
        );
        return painel;
    }

    _caixa(linha, texto) {
        const caixa = this._criar("input");
        caixa.type = "checkbox";
        caixa.addEventListener("change", () =>
            this.escolher({ ligado: this.ligado.checked, ouvir: this.ligado.checked && this.ouvir.checked })
        );
        linha.append(caixa, this._criar("span", "", texto));
        return caixa;
    }

    // "Ei, Cora" com a janela fechada: ela abriu, e a conversa por voz de sempre comeca.
    _atenderChamada() {
        if (Date.now() >= this.chamadaAte) return;
        this.chamadaAte = 0;
        if (!conversa.ativa) document.getElementById("ligacao-botao").click();
    }

    async _pedir(corpo) {
        const resposta = await fetch(SegundoPlano.ROTA, {
            method: corpo ? "POST" : "GET",
            cache: "no-store",
            headers: { Authorization: `Bearer ${tokenDeAcesso}`, ...(corpo && { "Content-Type": "application/json" }) },
            body: corpo && JSON.stringify(corpo),
        });
        const dados = await resposta.json();
        if (!resposta.ok) throw new Error(typeof dados.detail === "string" ? dados.detail : `Erro ${resposta.status}`);
        return dados;
    }

    async conferir() {
        try {
            this._receber(await this._pedir());
        } catch (erro) {
            console.warn("Nao deu para ver o segundo plano:", erro);
        }
    }

    async escolher(corpo) {
        if (this.ocupado) return;
        this.ocupado = true;
        this.erro.textContent = "";
        try {
            this._receber(await this._pedir(corpo));
        } catch (erro) {
            this.erro.textContent = erro instanceof TypeError ? "Sem conexão com a KORA. Tente de novo." : erro.message;
            // A caixa volta a mostrar o que vale de verdade.
            this._receber(this.dados);
        } finally {
            this.ocupado = false;
        }
    }

    _receber(dados) {
        this.dados = dados;
        this.caixa.hidden = false;
        this.ligado.checked = dados.ligado;
        this.ouvir.checked = dados.ouvir;
        this.ouvir.disabled = !dados.ligado || Boolean(dados.sem_ouvir);
        this.sobreOuvir.textContent =
            dados.sem_ouvir ||
            "O microfone fica ligado enquanto a janela estiver fechada, e o ícone ganha uma bola vermelha. O som é conferido aqui no computador, sem gravar nem enviar. Depois do nome, a conversa usa o serviço de voz do Edge, pela internet, como hoje.";
        this.botao.classList.toggle("ligado", dados.ligado);
        this.botao.title = dados.ligado ? "Com a janela fechada, continuo ligada e aviso você" : "Com a janela fechada, eu desligo";
        this.botao.setAttribute("aria-label", `${this.botao.title}. Mudar`);
        // Um aviso so de cada coisa: com o icone avisando, a pagina nao avisa pelo Windows tambem.
        avisos.porFora = dados.ligado;
    }

    abrir() {
        this.erro.textContent = "";
        this.painel.show();
        this.botao.setAttribute("aria-expanded", "true");
        this.ligado.focus();
        this.conferir();
    }

    fechar(devolverFoco = true) {
        this.painel.close();
        this.botao.setAttribute("aria-expanded", "false");
        if (devolverFoco) this.botao.focus();
    }

    _criar(tipo, classe = "", texto = "") {
        const elemento = document.createElement(tipo);
        if (tipo === "button") elemento.type = "button";
        elemento.className = classe;
        elemento.textContent = texto;
        return elemento;
    }
}

if (typeof module !== "undefined") module.exports = SegundoPlano;
// Numa aba comum do navegador, mesmo com o aplicativo ligado, nada aparece.
else if (!matchMedia("(display-mode: browser)").matches) new SegundoPlano();
