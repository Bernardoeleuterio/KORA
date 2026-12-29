// O escritorio 3D (outro programa deste PC, em outra porta) dentro da janela da KORA.
// So o aplicativo entrega este arquivo (ver ../servidor.py): o site nem sabe que ele existe.

class EscritorioNaTela {
    static ENDERECO = "http://127.0.0.1:8050";
    static PRAZO_MS = 5000;
    // Escondido, ele ja nao desenha. Depois disto, sai tambem da memoria.
    static GUARDADO_MS = 5 * 60 * 1000;
    static CHAVE_AO_LADO = "kora_conversa_ao_lado";
    // A mesma largura em que a tela da KORA vira uma coluna so: abaixo dela, um de cada vez.
    static ESTREITA = "(max-width: 959px)";

    constructor() {
        this.aberto = false;
        this.moldura = null;
        this.hud = document.querySelector(".hud");
        const topo = this.hud.querySelector(".topo");
        this.resto = [...this.hud.children].filter((parte) => parte !== topo);
        this.lateral = this.hud.querySelector(".lateral");
        this.chat = document.getElementById("chat");
        this.campo = document.getElementById("campo-mensagem");
        this.faixa = document.getElementById("aviso-agenda");

        this.botao = this._criar("button", "botao-escritorio");
        this.botao.innerHTML =
            '<svg class="icone" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l8 4.300v8.400l-8 4.300-8-4.300V7.800zM4 7.800l8 4.300 8-4.300M12 12.100v8.400" /></svg>';
        this.rotulo = this._criar("span");
        this.botao.append(this.rotulo);
        // Fora do botao, para o leitor de tela anunciar quando aparece.
        const anuncio = this._criar("div", "escritorio-anuncio");
        anuncio.setAttribute("role", "status");
        this.recado = this._criar("button", "escritorio-recado");
        this.recado.title = "Voltar à conversa";
        anuncio.append(this.recado);
        this.botaoLado = this._criar("button", "botao-escritorio botao-ao-lado");
        this.botaoLado.innerHTML =
            '<svg class="icone" viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 5h17v14h-17zM14.5 5v14M17 9h1M17 12h1" /></svg><span>Conversa ao lado</span>';
        document.getElementById("botao-avisos").before(anuncio, this.botaoLado, this.botao);

        // Sem o rosto para tocar, e este que cala a voz.
        this.parar = this._criar("button", "botao-parar", "Parar a voz");
        document.getElementById("ligacao-chamado").before(this.parar);

        this.lugar = this._criar("section", "escritorio");
        this.lugar.setAttribute("aria-label", "Escritório 3D");
        this.situacao = this._criar("p");
        this.situacao.setAttribute("role", "status");
        this.denovo = this._criar("button", "hud-botao", "Tentar de novo");
        this.lugar.append(this.situacao, this.denovo);
        this.hud.append(this.lugar);

        this.quer = lerGuardado("localStorage", EscritorioNaTela.CHAVE_AO_LADO) !== "nao";
        this.estreita = matchMedia(EscritorioNaTela.ESTREITA);
        this.estreita.addEventListener("change", () => this._mudouLargura());

        this.botaoLado.addEventListener("click", () => this.alternarLado());
        this.parar.addEventListener("click", () => {
            // Se a fala acabou agora, o toque no rosto abriria o microfone.
            if (document.documentElement.dataset.estado === "falando") document.getElementById("orbe").click();
        });
        this.botao.addEventListener("click", () => (this.aberto ? this.fechar() : this.abrir()));
        this.recado.addEventListener("click", () => this.fechar());
        this.denovo.addEventListener("click", () => this.conferir());
        // Na captura: o Esc que volta para a conversa nao mexe em mais nada. O keyup e do Esc que
        // comecou dentro do escritorio, se ele devolver o teclado para esta janela.
        for (const tipo of ["keydown", "keyup"]) window.addEventListener(tipo, (evento) => this._tecla(evento), true);
        new MutationObserver((mudancas) => this._novidade(mudancas)).observe(this.chat, { childList: true });
        new MutationObserver(() => this.faixa.hidden || this._avisar(this.faixa.querySelector("p").textContent)).observe(
            this.faixa, { attributes: true, attributeFilter: ["hidden"] }
        );
        // A lista muda de tamanho com a coluna: quem estava na ultima mensagem continua nela.
        let noFim = true;
        this.chat.addEventListener("scroll", () => {
            noFim = this.chat.scrollHeight - this.chat.scrollTop - this.chat.clientHeight < 40;
        });
        new ResizeObserver(() => noFim && (this.chat.scrollTop = this.chat.scrollHeight)).observe(this.chat);
        this._desenhar();
    }

    // A conversa ao lado da sala e a mesma de sempre: so muda de lugar na tela (ver escritorio.css).
    get aoLado() {
        return this.aberto && this.quer && !this.estreita.matches;
    }

    alternarLado() {
        this.quer = !this.quer;
        guardar("localStorage", EscritorioNaTela.CHAVE_AO_LADO, this.quer ? null : "nao");
        this._desenhar();
        this._lembrarDoPedido();
        (this.quer ? this.campo : this.botaoLado).focus();
    }

    _mudouLargura() {
        // Quem estava escrevendo continua escrevendo, na conversa cheia.
        if (this.aberto && this.quer && this.estreita.matches && document.activeElement === this.campo) this.fechar();
        this._desenhar();
        this._lembrarDoPedido();
    }

    abrir() {
        this.aberto = true;
        clearTimeout(this.descarte);
        this._desenhar();
        this._lembrarDoPedido();
        if (this.aoLado) this.campo.focus();
        return this.conferir();
    }

    // A conversa continua viva o tempo todo: ao lado da sala ou, recolhida, por baixo dela.
    fechar() {
        this.aberto = false;
        this._avisar("");
        this._desenhar();
        this.descarte = setTimeout(() => this._tirarMoldura(), EscritorioNaTela.GUARDADO_MS);
        this.campo.focus();
    }

    async conferir() {
        this.denovo.hidden = true;
        this.situacao.textContent = this.moldura ? "" : "Abrindo o escritório…";
        let ligado = true;
        try {
            // Sem ler a resposta: so interessa se ha alguem na porta.
            await fetch(`${EscritorioNaTela.ENDERECO}/telas.js`, {
                mode: "no-cors", cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(EscritorioNaTela.PRAZO_MS),
            });
        } catch {
            ligado = false;
        }
        if (!this.aberto) return;
        this.situacao.textContent = ligado ? "" : "O escritório está fechado";
        this.denovo.hidden = ligado;
        if (!ligado) this._tirarMoldura();
        else if (!this.moldura) this._porMoldura();
    }

    // Outro endereco, sem `allow` e com sandbox: sem microfone, camera, janelas novas nem como trocar esta pagina.
    _porMoldura() {
        this.moldura = document.createElement("iframe");
        this.moldura.title = "Escritório 3D";
        this.moldura.setAttribute("sandbox", "allow-scripts allow-same-origin");
        this.moldura.referrerPolicy = "no-referrer";
        this.moldura.src = `${EscritorioNaTela.ENDERECO}/`;
        this.lugar.append(this.moldura);
    }

    _tirarMoldura() {
        this.moldura?.remove();
        this.moldura = null;
    }

    _tecla(evento) {
        // O keyup de um Esc que ja fez outra coisa aqui (fechar uma janela, por exemplo) nao conta.
        const resolvido = evento.type === "keyup" && this.escAqui;
        if (evento.key === "Escape") this.escAqui = evento.type === "keydown";
        if (!this.aberto || evento.isComposing) return;
        if (evento.key !== "Escape") {
            const atalho = evento.ctrlKey && !evento.shiftKey && !evento.altKey && evento.key.toLowerCase() === "b";
            if (!atalho || evento.type !== "keydown" || evento.repeat || this.estreita.matches) return;
            evento.preventDefault();
            this.alternarLado();
            return;
        }
        if (resolvido || document.querySelector("dialog[open]")) return;
        evento.preventDefault();
        evento.stopImmediatePropagation();
        const chamado = document.getElementById("ligacao-chamado");
        if (this.aoLado && chamado.getAttribute("aria-expanded") === "true") {
            chamado.click();
            chamado.focus();
        } else this.fechar();
    }

    _novidade(mudancas) {
        const novas = mudancas.flatMap(({ addedNodes }) => [...addedNodes]).filter((no) => !no.classList.contains("mensagem-usuario"));
        if (!novas.length) return;
        if (!this._lembrarDoPedido()) this._avisar(novas.some((no) => no.querySelector(".mensagem-texto")) ? "A KORA respondeu" : "Há novidade na conversa");
    }

    _lembrarDoPedido() {
        const espera = this.chat.querySelector(".pedido button:enabled") !== null;
        if (espera) this._avisar("Espera o seu sim ou não");
        return espera;
    }

    _avisar(texto) {
        this.recado.textContent = this.aberto && !this.aoLado ? texto : "";
        this.recado.hidden = !this.recado.textContent;
    }

    _desenhar() {
        const aoLado = this.aoLado;
        this.hud.classList.toggle("no-escritorio", this.aberto);
        this.hud.classList.toggle("ao-lado", aoLado);
        this.lugar.hidden = !this.aberto;
        if (aoLado) this.recado.textContent = "";
        this.recado.hidden = !this.recado.textContent;
        this.resto.forEach((parte) => (parte.inert = this.aberto && !(aoLado && parte !== this.lateral)));
        this.rotulo.textContent = aoLado ? "Fechar escritório" : this.aberto ? "Voltar à conversa" : "Escritório";
        this.botao.title = this.aberto ? `${this.rotulo.textContent} (Esc)` : "Ver o escritório 3D";
        this.botao.setAttribute("aria-label", this.rotulo.textContent);
        this.botaoLado.hidden = !this.aberto || this.estreita.matches;
        this.botaoLado.title = `${this.quer ? "Recolher" : "Abrir"} a conversa ao lado (Ctrl+B)`;
        this.botaoLado.setAttribute("aria-label", "Conversa ao lado");
        this.botaoLado.setAttribute("aria-pressed", String(this.quer));
    }

    _criar(tipo, classe = "", texto = "") {
        const elemento = document.createElement(tipo);
        if (tipo === "button") elemento.type = "button";
        elemento.className = classe;
        elemento.textContent = texto;
        return elemento;
    }
}

if (typeof module !== "undefined") module.exports = EscritorioNaTela;
// Numa aba comum do navegador, mesmo com o aplicativo ligado, nada aparece.
else if (!matchMedia("(display-mode: browser)").matches) new EscritorioNaTela();
