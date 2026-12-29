// Escolher quem pensa pela KORA neste computador. So o aplicativo entrega este arquivo (ver ../servidor.py): o
// site nem sabe que ele existe. Quem confere e guarda a escolha e o servidor (ver backend/brain/cerebros.py).

class EscolhaDoCerebro {
    static SETA = '<svg class="icone" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10l5 5 5-5" /></svg>';
    static CERTO = '<svg class="icone" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.500l4.500 4.500L19 7.500" /></svg>';

    constructor() {
        this.dados = null;
        this.expandido = "";
        // O cerebro que espera o dono ler para onde vao as notas: {cerebro, modelo}.
        this.avisando = null;
        this.ocupada = false;

        this.caixa = this._criar("div", "cerebro");
        this.caixa.hidden = true;
        this.botao = this._criar("button", "cerebro-botao");
        this.botao.setAttribute("aria-haspopup", "dialog");
        this.rotulo = this._criar("span", "cerebro-atual");
        this.botao.append(this.rotulo, this._desenho(EscolhaDoCerebro.SETA));
        // <dialog>: com ele aberto, o Esc nao fecha o escritorio (ver escritorio.js).
        this.painel = this._criar("dialog", "cerebro-painel");
        this.painel.setAttribute("aria-label", "Quem pensa pela KORA");
        this.corpo = this._criar("div", "cerebro-corpo");
        this.erro = this._criar("p", "cerebro-erro");
        this.erro.setAttribute("role", "status");
        this.painel.append(this.corpo, this.erro);
        this.caixa.append(this.botao, this.painel);
        const conexao = document.getElementById("status-conexao");
        conexao.after(this.caixa);

        this.botao.addEventListener("click", () => (this.painel.open ? this.fechar() : this.abrir()));
        this.painel.addEventListener("keydown", (evento) => this._tecla(evento));
        document.addEventListener("pointerdown", (evento) => this.painel.open && !this.caixa.contains(evento.target) && this.fechar(false));
        // Um clique dentro do escritorio, que e outra pagina, so aparece aqui como perda de foco.
        window.addEventListener("blur", () => this.painel.open && !this.avisando && this.fechar(false));
        // So depois de conectar a senha esta certa; e, a cada resposta, o cerebro pode ter ficado de lado.
        new MutationObserver(() => conexao.classList.contains("conectando") || this.conferir()).observe(conexao, {
            attributes: true, attributeFilter: ["class"],
        });
        new MutationObserver(() => this.conferir()).observe(document.getElementById("chat"), { childList: true });
        this.conferir();
    }

    async _pedir(corpo) {
        const resposta = await fetch("/cerebro", {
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
            // Sem a senha certa ou sem servidor: fica como estava.
            console.warn("Nao deu para ver o cerebro escolhido:", erro);
        }
    }

    _receber(dados) {
        const mudou = JSON.stringify(dados) !== JSON.stringify(this.dados);
        this.dados = dados;
        this.caixa.hidden = false;
        const atual = this._achar(dados.cerebro);
        const modelo = atual.modelos.find(({ id }) => id === dados.modelo);
        const deLado = Boolean(atual.motivo || atual.descanso);
        this.rotulo.textContent = deLado ? `Gemini no lugar do ${atual.nome}` : [atual.nome, modelo && modelo.nome].filter(Boolean).join(" · ");
        this.botao.classList.toggle("de-lado", deLado);
        this.botao.title = "Escolher quem pensa pela KORA neste computador";
        this.botao.setAttribute("aria-label", `Quem pensa pela KORA: ${this.rotulo.textContent}. Trocar`);
        // Redesenhar a toa tiraria o foco de quem esta escolhendo.
        if (mudou && this.painel.open && !this.avisando) this._desenhar();
    }

    _achar(id) {
        return this.dados.cerebros.find((cerebro) => cerebro.id === id);
    }

    abrir() {
        const { cerebro } = this.dados;
        this.expandido = this._achar(cerebro).modelos.length ? cerebro : "";
        this.avisando = null;
        this.erro.textContent = "";
        this._desenhar();
        this.painel.show();
        this.botao.setAttribute("aria-expanded", "true");
        this._focar((botao) => botao.getAttribute("aria-checked") === "true");
        this.conferir();
    }

    fechar(devolverFoco = true) {
        this.painel.close();
        this.avisando = null;
        this.botao.setAttribute("aria-expanded", "false");
        if (devolverFoco) this.botao.focus();
    }

    async escolher(cerebro, modelo = "", ciente = false) {
        if (this.ocupada) return;
        if (this._achar(cerebro).avisar && !ciente) {
            this.avisando = { cerebro, modelo };
            this._desenhar();
            this._focar();
            return;
        }
        this.ocupada = true;
        this.erro.textContent = "";
        try {
            const dados = await this._pedir({ cerebro, modelo, ciente });
            this.avisando = null;
            this._receber(dados);
            this.fechar();
        } catch (erro) {
            this.erro.textContent = erro instanceof TypeError ? "Sem conexão com a KORA. Tente de novo." : erro.message;
        } finally {
            this.ocupada = false;
        }
    }

    _desenhar() {
        this.corpo.replaceChildren(...(this.avisando ? this._montarAviso() : this._montarLista()));
    }

    _montarLista() {
        const lista = this._criar("div", "cerebro-lista");
        lista.setAttribute("role", "radiogroup");
        lista.setAttribute("aria-label", "Quem pensa pela KORA");
        lista.append(...this.dados.cerebros.flatMap((cerebro) => this._montarCerebro(cerebro)));
        return [
            this._criar("h2", "", "Quem pensa pela KORA"),
            lista,
            this._criar("p", "cerebro-nota", "Vale só neste computador, a partir da próxima mensagem. O site continua com o Gemini."),
        ];
    }

    _montarCerebro(cerebro) {
        const escolhido = this.dados.cerebro === cerebro.id;
        const temModelos = cerebro.modelos.length > 0;
        const aberto = this.expandido === cerebro.id;
        const linha = this._linha(cerebro.nome, "cerebro-item", cerebro.motivo || cerebro.descanso || cerebro.detalhe);
        linha.dataset.cerebro = cerebro.id;
        linha.classList.toggle("fora", Boolean(cerebro.motivo));
        linha.classList.toggle("de-lado", Boolean(cerebro.descanso));
        if (temModelos) {
            // Quem tem modelos so abre a lista: a escolha e do modelo.
            linha.setAttribute("aria-expanded", String(aberto));
            linha.append(this._desenho(EscolhaDoCerebro.SETA, "cerebro-seta"));
            linha.addEventListener("click", () => this._expandir(aberto ? "" : cerebro.id));
        } else {
            this._marcar(linha, escolhido, cerebro.motivo);
            linha.addEventListener("click", () => cerebro.motivo || this.escolher(cerebro.id));
        }
        if (!aberto) return [linha];
        const modelos = this._criar("div", "cerebro-modelos");
        modelos.setAttribute("role", "group");
        modelos.setAttribute("aria-label", `Modelos do ${cerebro.nome}`);
        cerebro.modelos.forEach(({ id, nome }) => {
            const modelo = this._linha(nome, "cerebro-modelo");
            modelo.dataset.modelo = id;
            this._marcar(modelo, escolhido && this.dados.modelo === id, cerebro.motivo);
            modelo.addEventListener("click", () => cerebro.motivo || this.escolher(cerebro.id, id));
            modelos.append(modelo);
        });
        return [linha, modelos];
    }

    _marcar(botao, escolhido, motivo) {
        botao.setAttribute("role", "radio");
        botao.setAttribute("aria-checked", String(escolhido));
        // Continua no caminho do teclado: assim o leitor de tela diz o motivo.
        if (motivo) botao.setAttribute("aria-disabled", "true");
        if (escolhido) botao.append(this._desenho(EscolhaDoCerebro.CERTO, "cerebro-certo"));
    }

    _montarAviso() {
        const cerebro = this._achar(this.avisando.cerebro);
        const modelo = this.avisando.modelo;
        const botoes = this._criar("div", "cerebro-botoes");
        const voltar = this._criar("button", "hud-botao", "Agora não");
        voltar.addEventListener("click", () => {
            this.avisando = null;
            this._desenhar();
            this._focar((botao) => botao.dataset.modelo === modelo);
        });
        const usar = this._criar("button", "hud-botao cerebro-usar", `Usar o ${cerebro.nome}`);
        usar.addEventListener("click", () => this.escolher(cerebro.id, modelo, true));
        botoes.append(voltar, usar);
        return [
            this._criar("h2", "", `Antes de usar o ${cerebro.nome}`),
            ...cerebro.avisar.split("\n").map((texto) => this._criar("p", "cerebro-aviso", texto)),
            botoes,
        ];
    }

    _expandir(id) {
        const foco = document.activeElement && document.activeElement.dataset.cerebro;
        this.expandido = id;
        this._desenhar();
        this._focar((botao) => botao.dataset.cerebro === foco);
    }

    _botoes() {
        return [...this.corpo.querySelectorAll("button")];
    }

    _focar(qual = () => true) {
        const botoes = this._botoes();
        (botoes.find(qual) || botoes[0]).focus();
    }

    _tecla(evento) {
        const botoes = this._botoes();
        const aqui = botoes.indexOf(document.activeElement);
        const { cerebro } = (botoes[aqui] && botoes[aqui].dataset) || {};
        const passos = { ArrowDown: aqui + 1, ArrowUp: aqui - 1, Home: 0, End: botoes.length - 1 };
        if (evento.key === "Escape") {
            this.fechar();
        } else if (evento.key in passos) {
            botoes[(passos[evento.key] + botoes.length) % botoes.length].focus();
        } else if (cerebro && evento.key === "ArrowRight" && this._achar(cerebro).modelos.length) {
            this._expandir(cerebro);
        } else if (cerebro && evento.key === "ArrowLeft" && this.expandido === cerebro) {
            this._expandir("");
        } else return;
        evento.preventDefault();
        evento.stopPropagation();
    }

    _linha(nome, classe, detalhe = "") {
        const linha = this._criar("button", classe);
        const textos = this._criar("span", "cerebro-textos");
        textos.append(this._criar("strong", "", nome));
        if (detalhe) textos.append(this._criar("small", "", detalhe));
        linha.append(textos);
        return linha;
    }

    _desenho(svg, classe = "") {
        const lugar = this._criar("span", classe);
        lugar.innerHTML = svg;
        return lugar;
    }

    _criar(tipo, classe = "", texto = "") {
        const elemento = document.createElement(tipo);
        if (tipo === "button") elemento.type = "button";
        elemento.className = classe;
        elemento.textContent = texto;
        return elemento;
    }
}

if (typeof module !== "undefined") module.exports = EscolhaDoCerebro;
// Numa aba comum do navegador, mesmo com o aplicativo ligado, nada aparece.
else if (!matchMedia("(display-mode: browser)").matches) new EscolhaDoCerebro();
