// O escritorio 3D (outro programa deste PC, em outra porta) dentro da janela da KORA.
// So o aplicativo entrega este arquivo (ver ../servidor.py): o site nem sabe que ele existe.

class EscritorioNaTela {
    static ENDERECO = "http://127.0.0.1:8050";
    static PRAZO_MS = 5000;
    // Escondido, ele ja nao desenha. Depois disto, sai tambem da memoria.
    static GUARDADO_MS = 5 * 60 * 1000;

    constructor() {
        this.aberto = false;
        this.moldura = null;
        this.hud = document.querySelector(".hud");
        const topo = this.hud.querySelector(".topo");
        this.resto = [...this.hud.children].filter((parte) => parte !== topo);
        this.chat = document.getElementById("chat");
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
        document.getElementById("botao-avisos").before(anuncio, this.botao);

        this.lugar = this._criar("section", "escritorio");
        this.lugar.setAttribute("aria-label", "Escritório 3D");
        this.situacao = this._criar("p");
        this.situacao.setAttribute("role", "status");
        this.denovo = this._criar("button", "hud-botao", "Tentar de novo");
        this.lugar.append(this.situacao, this.denovo);
        this.hud.append(this.lugar);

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
        this._desenhar();
    }

    abrir() {
        this.aberto = true;
        clearTimeout(this.descarte);
        this._desenhar();
        return this.conferir();
    }

    // A conversa continua viva por baixo: so fica coberta.
    fechar() {
        this.aberto = false;
        this._avisar("");
        this._desenhar();
        this.descarte = setTimeout(() => this._tirarMoldura(), EscritorioNaTela.GUARDADO_MS);
        document.getElementById("campo-mensagem").focus();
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
        if (!this.aberto || evento.key !== "Escape" || document.querySelector("dialog[open]")) return;
        evento.preventDefault();
        evento.stopImmediatePropagation();
        this.fechar();
    }

    _novidade(mudancas) {
        const novas = mudancas.flatMap(({ addedNodes }) => [...addedNodes]).filter((no) => !no.classList.contains("mensagem-usuario"));
        if (!novas.length) return;
        if (this.chat.querySelector(".pedido button:enabled")) this._avisar("Espera o seu sim ou não");
        else this._avisar(novas.some((no) => no.querySelector(".mensagem-texto")) ? "A KORA respondeu" : "Há novidade na conversa");
    }

    _avisar(texto) {
        this.recado.textContent = this.aberto ? texto : "";
        this.recado.hidden = !this.recado.textContent;
    }

    _desenhar() {
        this.hud.classList.toggle("no-escritorio", this.aberto);
        this.lugar.hidden = !this.aberto;
        this.recado.hidden = !this.recado.textContent;
        this.resto.forEach((parte) => (parte.inert = this.aberto));
        this.rotulo.textContent = this.aberto ? "Voltar à conversa" : "Escritório";
        this.botao.title = this.aberto ? "Voltar à conversa (Esc)" : "Ver o escritório 3D";
        this.botao.setAttribute("aria-label", this.rotulo.textContent);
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
