// Os paineis em volta da conversa: relogio, agenda de hoje, mapa das notas e
// notas recentes. Os dados vem de GET /painel e podem ter texto de outras
// pessoas (o titulo de um convite), entao so textContent.

class Painel {
    static CENTRO = { x: 138, y: 150 };
    static MAX_PONTOS = 40;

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

    // Acende no mapa as pastas das notas usadas na resposta.
    mostrarUso(acoes = []) {
        const notas = acoes.map((acao) => this._notaDoLink(acao.link)).filter(Boolean);
        const usadas = new Set(notas.map((nota) => nota.split("/")[0]));
        let acendeu = false;
        this.pastas.forEach((grupo, nome) => {
            grupo.classList.toggle("acesa", usadas.has(nome));
            acendeu ||= usadas.has(nome);
        });
        this.partes["painel-palacio"].classList.toggle("em-uso", acendeu);
        let texto = "Cada ponto é uma nota sua";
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

    _mostrarPastas(pastas) {
        const mapa = this.partes.palacio;
        const { x: cx, y: cy } = Painel.CENTRO;
        const acesas = new Set([...this.pastas].filter(([, g]) => g.classList.contains("acesa")).map(([nome]) => nome));
        mapa.replaceChildren();
        this.pastas.clear();
        const muitas = pastas.length > 6;
        pastas.forEach(({ nome, total }, i) => {
            const angulo = (i / pastas.length) * Math.PI * 2 - Math.PI / 2;
            const x = cx + Math.cos(angulo) * 100;
            const y = cy + Math.sin(angulo) * 104;
            const grupo = this._svg("g", { class: acesas.has(nome) ? "acesa" : "" }, mapa);
            this._svg("line", { x1: cx, y1: cy, x2: x, y2: y }, grupo);
            const pontos = Math.min(total, Painel.MAX_PONTOS);
            const abertura = muitas ? 2.3 : 3.6;
            let raio = 10;
            for (let n = 0; n < pontos; n++) {
                raio = (muitas ? 8 : 10) + Math.sqrt(n) * abertura;
                const a = n * 2.4;
                this._svg("circle", { class: "nota", cx: x + Math.cos(a) * raio, cy: y + Math.sin(a) * raio, r: 1.3 }, grupo);
            }
            this._svg("circle", { class: "pasta", cx: x, cy: y, r: muitas ? 4.5 : 5.5 }, grupo);
            const acima = Math.sin(angulo) < -0.1;
            this._svg("text", { x, y: y + (acima ? -raio - 6 : raio + 16) }, grupo).textContent = nome;
            this.pastas.set(nome, grupo);
        });
        if (pastas.length) this._svg("circle", { class: "nucleo", cx, cy, r: 4 }, mapa);
        const soma = pastas.reduce((parcial, { total }) => parcial + total, 0);
        this.partes["palacio-total"].textContent = soma ? `${soma} notas` : "";
        if (!acesas.size) this.partes["palacio-uso"].textContent = soma ? "Cada ponto é uma nota sua" : "Não encontrei suas notas.";
    }

    _svg(tag, atributos, pai) {
        const elemento = document.createElementNS("http://www.w3.org/2000/svg", tag);
        Object.entries(atributos).forEach(([nome, valor]) => elemento.setAttribute(nome, valor));
        return pai.appendChild(elemento);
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
