// Os paineis em volta da conversa: relogio, agenda de hoje, comodos do palacio e
// notas recentes. Os dados vem de GET /painel e podem ter texto de outras
// pessoas (o titulo de um convite), entao so textContent.

class Painel {
    constructor(orbe, token) {
        this.orbe = orbe;
        this.token = token;
        this.nome = "";
        this.agenda = [];
        this.pastas = new Map();
        this.partes = Object.fromEntries(
            ["saudacao", "hora", "data", "agenda", "hoje-total", "proximo", "palacio", "palacio-total", "palacio-uso", "painel-palacio", "notas"]
                .map((id) => [id, document.getElementById(id)])
        );
        this._mostrarHora();
        setInterval(() => this._mostrarHora(), 5000);
    }

    async atualizar() {
        this.atualizadoEm = Date.now();
        try {
            const resposta = await fetch("/painel", { headers: { Authorization: `Bearer ${this.token}` } });
            if (!resposta.ok) throw new Error(`status ${resposta.status}`);
            const dados = await resposta.json();
            this.nome = dados.nome;
            this.cofre = dados.cofre;
            this.agenda = dados.agenda && dados.agenda.map((evento) => this._lerEvento(evento));
            this._mostrarPastas(dados.pastas);
            this._mostrarNotas(dados.notas);
            this._mostrarHora();
            this._mostrarAgenda();
        } catch (erro) {
            // Os paineis sao extras: a conversa funciona sem eles.
            console.warn("Paineis sem atualizar:", erro);
        }
    }

    atualizarSeVelho() {
        if (this.atualizadoEm && Date.now() - this.atualizadoEm > 5 * 60 * 1000) this.atualizar();
    }

    // Acende na lista os comodos das notas usadas na resposta.
    mostrarUso(acoes = []) {
        const notas = acoes.map((acao) => this._notaDoLink(acao.link)).filter((nota) => nota && !MalhaDoGlobo.ehPessoal(nota.split("/")[0]));
        const usadas = new Set(notas.map((nota) => nota.split("/")[0]));
        let acendeu = false;
        this.pastas.forEach((linha, nome) => {
            linha.classList.toggle("acesa", usadas.has(nome));
            acendeu ||= usadas.has(nome);
        });
        this.partes["painel-palacio"].classList.toggle("em-uso", acendeu);
        let texto = this.semUso || "";
        if (acendeu) texto = notas.length === 1 ? `Usou ${notas[0]}` : `Usou ${notas.length} notas`;
        this.partes["palacio-uso"].textContent = texto;
    }

    _notaDoLink(link) {
        return link ? new URLSearchParams(link.split("?")[1]).get("file") : null;
    }

    _mostrarHora() {
        const agora = new Date();
        const hora = agora.getHours();
        const saudacao = hora < 5 || hora >= 18 ? "Boa noite" : hora < 12 ? "Bom dia" : "Boa tarde";
        const data = agora.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });
        this.partes.saudacao.textContent = this.nome ? `${saudacao}, ${this.nome}` : saudacao;
        this.partes.hora.textContent = this._horario(agora);
        this.partes.data.textContent = data[0].toUpperCase() + data.slice(1);
        const minuto = agora.getMinutes();
        if (minuto !== this.minuto) {
            this.minuto = minuto;
            if (this.atualizadoEm) this._mostrarAgenda();
        }
    }

    _horario(data) {
        return data.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
    }

    _lerEvento({ titulo, inicio, fim }) {
        // Evento de dia inteiro vem so com a data ("2026-08-10"), sem hora.
        if (!inicio.includes("T")) return { titulo, diaInteiro: true };
        return { titulo, inicio: new Date(inicio), fim: new Date(fim) };
    }

    _mostrarAgenda() {
        const lista = this.partes.agenda;
        lista.replaceChildren();
        this.partes.proximo.textContent = "";
        if (!this.agenda) {
            this.partes["hoje-total"].textContent = "";
            this._vazio(lista, "Não consegui abrir a agenda agora.");
            return;
        }
        const total = this.agenda.length;
        this.partes["hoje-total"].textContent = total ? `${total} ${total === 1 ? "compromisso" : "compromissos"}` : "";
        if (!total) this._vazio(lista, "Nada marcado para hoje.");

        const agora = new Date();
        const comHora = this.agenda.filter((evento) => !evento.diaInteiro);
        this.agenda.forEach((evento) => {
            const emCurso = !evento.diaInteiro && evento.inicio <= agora && agora < evento.fim;
            const linha = document.createElement("li");
            if (emCurso) linha.className = "agora";
            else if (!evento.diaInteiro && evento.fim <= agora) linha.className = "passou";
            this._partes(linha, [
                ["time", evento.diaInteiro ? "" : this._horario(evento.inicio)],
                ["strong", evento.titulo],
                ["small", evento.diaInteiro ? "dia todo" : emCurso ? "agora" : `até ${this._horario(evento.fim)}`],
            ]);
            lista.appendChild(linha);
        });
        lista.querySelector("li:not(.passou)")?.scrollIntoView({ block: "nearest" });

        const proximo = comHora.find((evento) => evento.fim > agora);
        if (proximo) {
            const quando = proximo.inicio <= agora ? "Agora:" : this._horario(proximo.inicio);
            this.partes.proximo.textContent = `${quando} ${proximo.titulo}`;
        }
        this.orbe.setAgenda(this._horasDeHoje(comHora));
    }

    // Em horas do dia (14.5 = 14h30), cortando o que comeca ontem ou acaba amanha.
    _horasDeHoje(eventos) {
        const meiaNoite = new Date().setHours(0, 0, 0, 0);
        const emHoras = (data) => Math.min(24, Math.max(0, (data - meiaNoite) / 3600000));
        return eventos.map(({ inicio, fim }) => ({ inicio: emHoras(inicio), fim: emHoras(fim) }));
    }

    _mostrarNotas(notas) {
        this.partes.notas.replaceChildren();
        if (!notas.length) this._vazio(this.partes.notas, "Nenhuma nota por aqui ainda.");
        notas.forEach(({ caminho, alterada_em }) => {
            const nota = caminho.replace(/\.md$/, "");
            const linha = document.createElement("li");
            const [nome] = this._partes(linha, [
                [this.cofre ? "a" : "span", nota.split("/").pop()],
                ["span", this._quando(new Date(alterada_em * 1000))],
            ]);
            nome.title = nota;
            if (this.cofre) {
                nome.href = `obsidian://open?vault=${encodeURIComponent(this.cofre)}&file=${encodeURIComponent(nota)}`;
            }
            this.partes.notas.appendChild(linha);
        });
    }

    _quando(data) {
        const dias = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(data).setHours(0, 0, 0, 0)) / 86400000);
        if (dias <= 0) return "hoje";
        if (dias === 1) return "ontem";
        if (dias < 7) return data.toLocaleDateString("pt-BR", { weekday: "short" }).replace(".", "");
        return data.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
    }

    // Os comodos do palacio, do maior para o menor. O mesmo total vira ponto no globo (ver globo-malha.js).
    _mostrarPastas(recebidas) {
        const pastas = MalhaDoGlobo.semPessoal(recebidas).sort((a, b) => b.total - a.total);
        const acesas = new Set([...this.pastas].filter(([, linha]) => linha.classList.contains("acesa")).map(([nome]) => nome));
        this.partes.palacio.replaceChildren();
        this.pastas.clear();
        pastas.forEach(({ nome, total }) => {
            const linha = document.createElement("li");
            linha.classList.toggle("acesa", acesas.has(nome));
            this._partes(linha, [["span", nome], ["span", String(total)]])[0].title = nome;
            this.partes.palacio.appendChild(linha);
            this.pastas.set(nome, linha);
        });
        const soma = pastas.reduce((parcial, { total }) => parcial + total, 0);
        this.partes["palacio-total"].textContent = soma ? `${soma} ${soma === 1 ? "nota" : "notas"}` : "";
        this.semUso = !soma
            ? "Não encontrei suas notas."
            : soma > MalhaDoGlobo.MAX_NOTAS
              ? "O globo mostra a proporção de cada um"
              : "Cada ponto com aro é uma nota";
        if (!acesas.size) this.partes["palacio-uso"].textContent = this.semUso;
        this.orbe.setPastas?.(pastas);
    }

    _partes(pai, partes) {
        return partes.map(([tag, texto]) => {
            const elemento = document.createElement(tag);
            elemento.textContent = texto;
            return pai.appendChild(elemento);
        });
    }

    _vazio(lista, texto) {
        const linha = document.createElement("li");
        linha.className = "vazio";
        linha.textContent = texto;
        lista.appendChild(linha);
    }
}

if (typeof module !== "undefined") module.exports = Painel;
