// Cartao "Bom dia" / "Resumo de hoje", no comeco da conversa (ver backend/brain/resumo_do_dia.py).
// Os textos vem da agenda e das notas, e podem ter sido escritos por outras pessoas: so textContent.

class BomDia {
    // Guardados em cada aparelho: o ultimo dia em que apareceu sozinho, e "desligado".
    static CHAVE_DIA = "kora_resumo_dia";
    static CHAVE_LIGADO = "kora_resumo_automatico";
    static COMECO_DO_DIA = 5;
    // Uma tela esquecida aberta reconecta sozinha de madrugada: sem alguem por perto, ela nao fala.
    static PRESENCA_MS = 3 * 60 * 1000;
    static ESPERA_DO_CLIMA_MS = 5000;
    // O servidor pode reler a agenda (8 s) antes de devolver o resumo com o clima.
    static ESPERA_DO_SERVIDOR_MS = 10000;

    constructor(token) {
        this.token = token;
        this.cartao = null;
        this.buscando = false;
        this.diaMostrado = null;
        this.idDaFala = null;
        this.presenteEm = Date.now();
        ["pointerdown", "keydown"].forEach((tipo) =>
            document.addEventListener(tipo, () => (this.presenteEm = Date.now()), { passive: true })
        );
        document.addEventListener("visibilitychange", () => {
            if (document.hidden) return;
            this.presenteEm = Date.now();
            if (conectado) this.aoAbrir();
        });
        document.querySelectorAll("[data-resumo]").forEach((botao) =>
            botao.addEventListener("click", (evento) => {
                // As sugestoes tratam os proprios botoes; este nao envia mensagem.
                evento.stopPropagation();
                this.buscar({ pedido: true });
            })
        );
        // Ligar a voz com o "Bom dia" ainda na tela e sem conversa: e a hora de ele ser lido.
        botaoVoz.addEventListener("click", () => {
            if (this.cartao?.dataset.manha && !this.idDaFala && !chat.querySelector(".mensagem")) this.falarSozinha();
        });
    }

    get ligado() {
        return lerGuardado("localStorage", BomDia.CHAVE_LIGADO) !== "desligado";
    }

    // Chamado quando a conexao abre e quando a tela volta a aparecer.
    aoAbrir() {
        // Dia e hora de Brasilia (UTC-3), como no servidor, seja qual for o fuso do aparelho.
        const [dia, hora] = new Date(Date.now() - 3 * 3600000).toISOString().split("T");
        if (!this.ligado || document.hidden || Number(hora.slice(0, 2)) < BomDia.COMECO_DO_DIA || this._jaMostrou(dia)) return;
        this.buscar({ pedido: false });
    }

    _jaMostrou(dia) {
        return this.diaMostrado === dia || lerGuardado("localStorage", BomDia.CHAVE_DIA) === dia;
    }

    async buscar({ pedido }) {
        if (this.buscando) return;
        this.buscando = true;
        try {
            const resposta = await fetch("/resumo-do-dia", { headers: { Authorization: `Bearer ${this.token}` } });
            if (!resposta.ok) throw new Error(`status ${resposta.status}`);
            const resumo = await this._completarClima(await resposta.json());
            // O relogio do aparelho pode estar errado: quem decide o dia e o servidor.
            if (!pedido && this._jaMostrou(resumo.dia)) return;
            this.diaMostrado = resumo.dia;
            guardar("localStorage", BomDia.CHAVE_DIA, resumo.dia);
            this.mostrar(resumo, pedido);
            if (!pedido && resumo.manha) this.falarSozinha();
        } catch (erro) {
            console.warn("Resumo do dia sem carregar:", erro);
            if (pedido) adicionarMensagem("Não consegui montar o resumo agora. Tente de novo daqui a pouco.", "sistema");
        } finally {
            this.buscando = false;
        }
    }

    // O servico de clima recusa o servidor quando muitos sites dividem o endereco dele; este aparelho consegue.
    async _completarClima(resumo) {
        if (!resumo.clima_direto) return resumo;
        try {
            const previsao = await fetch(resumo.clima_direto, {
                credentials: "omit",
                referrerPolicy: "no-referrer",
                signal: AbortSignal.timeout(BomDia.ESPERA_DO_CLIMA_MS),
            });
            if (!previsao.ok) throw new Error(`status ${previsao.status}`);
            const resposta = await fetch("/resumo-do-dia/clima", {
                method: "POST",
                headers: { Authorization: `Bearer ${this.token}`, "Content-Type": "application/json" },
                body: JSON.stringify(await previsao.json()),
                signal: AbortSignal.timeout(BomDia.ESPERA_DO_SERVIDOR_MS),
            });
            if (!resposta.ok) throw new Error(`status ${resposta.status}`);
            return await resposta.json();
        } catch (erro) {
            // Sem a mensagem de rede do navegador, que traz as coordenadas no endereco.
            console.warn("Resumo do dia sem o clima:", erro.name);
            return resumo;
        }
    }

    mostrar(resumo, pedido) {
        const cartao = document.createElement("details");
        cartao.className = "bom-dia";
        if (resumo.manha) cartao.dataset.manha = "sim";
        // De tarde ele so se anuncia, fechado; a pessoa abre se quiser.
        cartao.open = pedido || resumo.manha;

        const titulo = this._criar("summary", "", cartao);
        this._criar("strong", resumo.titulo, titulo);
        this._criar("span", this._emUmaLinha(resumo), titulo);
        if (resumo.frase) this._criar("p", resumo.frase, cartao).className = "bom-dia-frase";
        if (resumo.clima) this._mostrarClima(resumo.clima, cartao);

        // Antes das listas: no fim, com muitos compromissos, os botoes ficariam fora da tela.
        const botoes = this._criar("div", "", cartao);
        botoes.className = "pedido-botoes";
        this.botaoOuvir = this._botao("Ouvir", botoes, () => this.ouvir());
        this.botaoOuvir.title = "Liga a voz e lê o resumo";
        this._botao(resumo.manha && !pedido ? "Agora não" : "Fechar", botoes, () => this.fechar());

        if (resumo.compromissos) this._mostrarCompromissos(resumo, cartao);
        if (resumo.pendencias) this._mostrarPendencias(resumo.pendencias, cartao);
        if (resumo.faltou.length) {
            const aviso = this._criar("p", `Não consegui ver ${this._juntar(resumo.faltou)} agora. `, cartao);
            aviso.className = "aviso";
            this._botao("Tentar de novo", aviso, () => this.buscar({ pedido: true })).className = "bom-dia-link";
        }

        const automatico = this._botao("", cartao, () => {
            guardar("localStorage", BomDia.CHAVE_LIGADO, this.ligado ? "desligado" : null);
            escreverAutomatico();
        });
        const escreverAutomatico = () => {
            automatico.textContent = this.ligado
                ? "Aparece sozinho uma vez por dia. Desligar"
                : "Não aparece mais sozinho. Ligar de novo";
        };
        automatico.className = "bom-dia-link";
        escreverAutomatico();

        // No celular, a conversa so toma a tela quando o cartao esta aberto.
        cartao.addEventListener("toggle", () => this._arrumarTela());
        this.cartao?.remove();
        this.cartao = cartao;
        // Um pedido no meio da conversa aparece no fim dela, onde a pessoa esta olhando.
        chat.appendChild(cartao);
        this._arrumarTela();
        chat.scrollTop += cartao.getBoundingClientRect().top - chat.getBoundingClientRect().top - 16;
    }

    _arrumarTela() {
        const comConversa = Boolean(this.cartao?.open || chat.querySelector(".mensagem"));
        document.documentElement.classList.toggle("com-conversa", comConversa);
    }

    fechar() {
        if (this._falando()) pararFala();
        this.cartao.remove();
        this.cartao = null;
        this._arrumarTela();
    }

    // Sem um pedido da pessoa: so com a voz ligada (o que ja liberou o som), alguem por perto e nada acontecendo.
    falarSozinha() {
        const presente = !document.hidden && Date.now() - this.presenteEm < BomDia.PRESENCA_MS;
        if (vozAtiva && presente && !fala && !pendente && !escutando) this._pedirFala();
    }

    ouvir() {
        if (this._falando()) {
            pararFala();
            return;
        }
        if (!conectado) {
            adicionarMensagem("Estou sem conexão agora. Tente de novo em instantes.", "sistema");
            return;
        }
        // No modo silencioso nada fala: "Ouvir" liga a voz, e o botao do topo mostra isso.
        vozAtiva = true;
        atualizarBotaoVoz();
        if (escutando) reconhecimentoDeVoz.abort();
        pararFala();
        liberarAudio();
        this._pedirFala();
    }

    _falando() {
        return fala !== null && fala.id === this.idDaFala;
    }

    _pedirFala() {
        if (!conectado) return;
        // Ler o resumo nao e uma pergunta: o microfone nao abre sozinho no fim.
        conversaPorVoz = false;
        this.idDaFala = novoId();
        fala = { id: this.idDaFala, fila: [], tocando: false, comecou: false, completa: false };
        socket.send(JSON.stringify({ tipo: "ouvir_resumo", id: this.idDaFala }));
        this._acompanharFala();
    }

    _acompanharFala() {
        clearTimeout(this.temporizador);
        const falando = this._falando();
        this.botaoOuvir.textContent = !falando ? "Ouvir" : fala.comecou ? "Parar" : "Preparando… (parar)";
        if (falando) this.temporizador = setTimeout(() => this._acompanharFala(), 250);
    }

    _emUmaLinha({ compromissos, pendencias, clima }) {
        const partes = [];
        if (compromissos) partes.push(this._contar(compromissos.length, "compromisso", "compromissos"));
        if (pendencias) partes.push(this._contar(pendencias.total, "pendência", "pendências"));
        if (clima) partes.push(`${clima.minima}° a ${clima.maxima}°`);
        return partes.join(" · ");
    }

    _mostrarCompromissos({ compromissos, dia }, cartao) {
        this._criar("h3", "Compromissos", cartao);
        if (!compromissos.length) {
            this._criar("p", "Nada marcado para hoje.", cartao).className = "vazio";
            return;
        }
        const lista = this._criar("ol", "", cartao);
        lista.className = "agenda";
        const [comeco, agora] = [new Date(`${dia}T00:00:00-03:00`), new Date()];
        compromissos.forEach(({ titulo, inicio, fim }) => {
            const linha = this._criar("li", "", lista);
            // Evento de dia inteiro vem so com a data.
            const diaTodo = !inicio.includes("T");
            const emCurso = !diaTodo && new Date(inicio) <= agora && agora < new Date(fim);
            if (emCurso) linha.className = "agora";
            else if (!diaTodo && new Date(fim) <= agora) linha.className = "passou";
            const veioDeOntem = !diaTodo && new Date(inicio) < comeco;
            this._criar("time", diaTodo ? "" : veioDeOntem ? "ontem" : this._horario(inicio), linha);
            this._criar("strong", titulo, linha).dir = "auto";
            this._criar("small", diaTodo ? "dia todo" : emCurso ? "agora" : `até ${this._horario(fim)}`, linha);
        });
    }

    _mostrarPendencias({ itens, total }, cartao) {
        this._criar("h3", total > itens.length ? `Pendências (${itens.length} de ${total})` : "Pendências", cartao);
        if (!itens.length) {
            this._criar("p", "Nenhuma pendência aberta nas notas.", cartao).className = "vazio";
            return;
        }
        const lista = this._criar("ul", "", cartao);
        lista.className = "bom-dia-pendencias";
        itens.forEach(({ texto, nota, prazo }) => {
            const linha = this._criar("li", "", lista);
            this._criar("span", texto, linha).dir = "auto";
            const origem = this._criar("small", prazo ? `${prazo} · ${nota.split("/").pop()}` : nota.split("/").pop(), linha);
            if (prazo) origem.className = "com-prazo";
        });
    }

    _mostrarClima({ minima, maxima, chuva, frase }, cartao) {
        const partes = [frase, `${minima}° a ${maxima}°`, chuva === null ? "" : `${chuva}% de chance de chuva`];
        const linha = this._criar("p", `${partes.filter(Boolean).join(", ")}. `, cartao);
        // A licenca dos dados (CC BY 4.0) pede este link ao lado deles.
        const fonte = this._criar("a", "Dados: Open-Meteo.com", linha);
        fonte.href = "https://open-meteo.com/";
        fonte.target = "_blank";
        fonte.rel = "noreferrer";
    }

    _horario(texto) {
        return new Date(texto).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" });
    }

    _contar(total, singular, plural) {
        return `${total} ${total === 1 ? singular : plural}`;
    }

    _juntar(partes) {
        return partes.length > 1 ? `${partes.slice(0, -1).join(", ")} e ${partes.at(-1)}` : partes[0];
    }

    _botao(texto, pai, aoTocar) {
        const botao = this._criar("button", texto, pai);
        botao.type = "button";
        botao.className = "hud-botao";
        botao.addEventListener("click", aoTocar);
        return botao;
    }

    _criar(tag, texto, pai) {
        const elemento = document.createElement(tag);
        elemento.textContent = texto;
        return pai.appendChild(elemento);
    }
}
