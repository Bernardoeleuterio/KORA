// O centro da tela: a figura da KORA (figura.js) dentro de um mostrador de 24 horas com os compromissos do dia (2D).
class OrbeVisualizer {
    static ESTADOS = {
        ocioso: { cor: [224, 57, 60], quente: [255, 176, 150], forma: 0.55, agito: 0.05, giro: 0.35 },
        ouvindo: { cor: [255, 125, 110], quente: [255, 238, 232], forma: 0.35, agito: 0.3, giro: 0.5 },
        pensando: { cor: [255, 74, 58], quente: [255, 206, 170], forma: 1.0, agito: 0.35, giro: 2.4 },
        falando: { cor: [255, 58, 50], quente: [255, 186, 128], forma: 0.8, agito: 0.85, giro: 0.9 },
    };

    // figura: "holograma" ou "robo" (ver figura.js)
    constructor(canvas, { figura = "holograma" } = {}) {
        this.canvas = canvas;
        this.ctx = canvas.getContext("2d");
        this.atual = structuredClone(OrbeVisualizer.ESTADOS.ocioso);
        this.agenda = [];
        this.nivel = 0;
        this.extra = 0;
        this.fase = 0;
        this.relogio = 0;
        this.ultimo = 0;
        this.parado = matchMedia("(prefers-reduced-motion: reduce)");
        this.figura = null;
        // Montar a figura leva um instante: a tela aparece antes e ela entra em seguida.
        requestAnimationFrame(() => setTimeout(() => { this.figura = new FiguraKora(figura); }, 0));
        this.vida = { boca: 0, resp: 0, calor: 0.1, abre: 0.86, olhar: [0, 0], giro: [0, 0, 0] };
        this.surgir = 0;
        this.mira = [0, 0];
        this.abertura = 0.86;
        this.proximaPiscada = 2.5;
        if (matchMedia("(hover: hover)").matches) {
            window.addEventListener("pointermove", (e) => {
                const r = canvas.getBoundingClientRect();
                const perto = (d, tamanho) => Math.max(-1, Math.min(1, d / tamanho));
                this.mira = [perto(e.clientX - r.left - r.width / 2, innerWidth / 2), -perto(e.clientY - r.top - r.height * 0.42, innerHeight / 2)];
            }, { passive: true });
            document.addEventListener("pointerleave", () => { this.mira = [0, 0]; });
        }
        this.setEstado("ocioso");
        new ResizeObserver(() => this._ajustarTamanho()).observe(canvas);
        this._ajustarTamanho();
        requestAnimationFrame((t) => this._animar(t));
    }

    setEstado(estado) { this.estado = OrbeVisualizer.ESTADOS[estado] ? estado : "ocioso"; }
    setAgenda(eventos) { this.agenda = eventos; }
    setNivel(nivel) { this.nivelReal = nivel; }
    pulso() { this.extra = 1; }

    _ajustarTamanho() {
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        this.lado = this.canvas.clientWidth;
        this.canvas.width = this.canvas.height = Math.round(this.lado * dpr);
        this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    _animar(agora) {
        const real = Math.min((agora - this.ultimo) / 1000, 1);
        const passo = Math.min(real, 0.05);
        this.ultimo = agora;
        const alvo = OrbeVisualizer.ESTADOS[this.estado];
        const k = 1 - Math.exp(-real * 4);
        for (const nome of ["forma", "agito", "giro"]) this.atual[nome] += (alvo[nome] - this.atual[nome]) * k;
        for (const nome of ["cor", "quente"]) for (let i = 0; i < 3; i++) this.atual[nome][i] += (alvo[nome][i] - this.atual[nome][i]) * k;
        const ritmo = this.parado.matches ? 0.08 : 1;
        this.relogio += passo * ritmo;
        this.fase += passo * this.atual.giro * ritmo;
        this.extra *= Math.exp(-passo * 5);
        const t = this.relogio;
        const fala = Math.abs(Math.sin(t * 7.3) * Math.sin(t * 2.9 + 1)) * 0.8 + 0.2 * Math.abs(Math.sin(t * 17));
        const nivel = this.nivelReal ?? (this.estado === "falando" || this.estado === "ouvindo" ? fala : 0);
        this.nivel += (nivel - this.nivel) * Math.min(1, passo * 14);
        this._viver(passo);
        if (this.lado) this._desenhar();
        requestAnimationFrame((x) => this._animar(x));
    }

    _desenhar() {
        const { ctx, lado, fase, nivel } = this;
        const c = lado / 2;
        const cor = (a, tom = this.atual.cor) => `rgba(${tom.map(Math.round).join(",")},${a})`;
        const arco = (r, de, ate, largura, tinta) => {
            ctx.beginPath();
            ctx.arc(c, c, r * c, de, ate);
            ctx.lineWidth = largura;
            ctx.strokeStyle = tinta;
            ctx.stroke();
        };
        const fino = Math.max(1, lado / 460);
        const pequeno = lado < 260;
        ctx.clearRect(0, 0, lado, lado);
        ctx.lineCap = "round";

        const luz = ctx.createRadialGradient(c, c, 0, c, c, c * 0.72);
        luz.addColorStop(0, cor(0.34 + nivel * 0.2 + this.extra * 0.2));
        luz.addColorStop(0.5, cor(0.1 + nivel * 0.06));
        luz.addColorStop(1, cor(0));
        ctx.fillStyle = luz;
        ctx.fillRect(0, 0, lado, lado);

        // Mostrador de 24 horas: meio-dia em cima, meia-noite embaixo.
        const angulo = (hora) => ((hora - 12) / 24) * Math.PI * 2 - Math.PI / 2;
        arco(0.955, 0, Math.PI * 2, 1, cor(0.22));
        for (let i = 0; i < 96; i++) {
            const a = angulo(i / 4);
            const longo = i % 12 === 0;
            if (pequeno && i % 4) continue;
            const dentro = longo ? 0.885 : i % 4 === 0 ? 0.915 : 0.932;
            ctx.beginPath();
            ctx.moveTo(c + Math.cos(a) * c * dentro, c + Math.sin(a) * c * dentro);
            ctx.lineTo(c + Math.cos(a) * c * 0.955, c + Math.sin(a) * c * 0.955);
            ctx.lineWidth = longo ? fino * 1.6 : 1;
            ctx.strokeStyle = cor(longo ? 0.85 : i % 4 === 0 ? 0.45 : 0.22);
            ctx.stroke();
        }
        if (!pequeno) {
            ctx.font = `500 ${Math.max(11, lado * 0.024)}px Saira, sans-serif`;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillStyle = "rgba(236,234,242,.62)";
            for (const h of [0, 6, 12, 18]) ctx.fillText(`${h}h`, c + Math.cos(angulo(h)) * c * 0.835, c + Math.sin(angulo(h)) * c * 0.835);
        }
        const agora = this.horaFixa ?? new Date().getHours() + new Date().getMinutes() / 60;
        for (const e of this.agenda) {
            const passou = e.fim <= agora;
            ctx.save();
            if (!passou) { ctx.shadowColor = cor(1); ctx.shadowBlur = 12; }
            arco(0.955, angulo(e.inicio), angulo(e.fim), fino * 4.4, cor(passou ? 0.38 : 1));
            ctx.restore();
        }
        ctx.save();
        ctx.shadowColor = "#fff";
        ctx.shadowBlur = 10;
        ctx.fillStyle = "#fff";
        ctx.beginPath();
        ctx.arc(c + Math.cos(angulo(agora)) * c * 0.955, c + Math.sin(angulo(agora)) * c * 0.955, fino * 3.6, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        // Aneis do JOEL, que aceleram quando ela pensa e abrem com a voz.
        const abre = nivel * 0.012;
        arco(0.74, 0, Math.PI * 2, 1, cor(0.13));
        [[0.74, 0.5, 3, 0.34, 0], [0.685, -0.8, 2, 0.55, 1], [0.625, 0.32, 3, 0.2, 2.2]].forEach(([r, vel, n, tamanho, inicio], i) => {
            for (let j = 0; j < n; j++) {
                const a = fase * vel + inicio + (j * Math.PI * 2) / n;
                arco(r + abre * (3 - i), a, a + tamanho * Math.PI, fino * (i === 0 ? 2.6 : 1.4), cor(i === 0 ? 0.9 : 0.55));
            }
        });
        if (this.estado === "ouvindo") {
            for (let i = 0; i < 120; i++) {
                const a = (i / 120) * Math.PI * 2;
                const v = Math.abs(Math.sin(i * 0.9 + this.relogio * 5) * Math.sin(i * 0.23 - this.relogio * 3)) * nivel;
                ctx.beginPath();
                ctx.moveTo(c + Math.cos(a) * c * 0.53, c + Math.sin(a) * c * 0.53);
                ctx.lineTo(c + Math.cos(a) * c * (0.535 + v * 0.085), c + Math.sin(a) * c * (0.535 + v * 0.085));
                ctx.lineWidth = fino * 1.3;
                ctx.strokeStyle = cor(0.8);
                ctx.stroke();
            }
        }
        this._desenharFigura();
    }

    _desenharFigura() {
        if (!this.figura?.pronta) return;
        const { ctx, lado } = this;
        const v = this.vida;
        const tom = (x) => x.map((k) => k / 255);
        const imagem = this.figura.desenhar(this.canvas.width, { ...v, perto: Math.max(0, Math.min(1, (330 - lado) / 90)), t: this.relogio + this.fase * 0.6, nivel: this.nivel, cor: tom(this.atual.cor), quente: tom(this.atual.quente) });
        ctx.save();
        ctx.globalAlpha = this.surgir;
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(imagem, 0, 0, lado, lado);
        ctx.restore();
    }

    // Respira, pisca, olha e mexe a boca; tudo parte do estado e do nivel da voz.
    _viver(passo) {
        const v = this.vida;
        const t = this.relogio;
        if (this.figura?.pronta) this.surgir = Math.min(1, this.surgir + passo * 2.5);
        const e = this.estado;
        const quieto = this.parado.matches ? 0.15 : 1;
        const ir = (de, para, rapidez) => de + (para - de) * (1 - Math.exp(-passo * rapidez));
        v.resp = Math.sin(t * 1.25) * quieto;
        this.proximaPiscada -= passo;
        if (this.proximaPiscada < -0.17) this.proximaPiscada = 2.6 + Math.random() * 3.6;
        const fechado = this.proximaPiscada < 0 && !this.parado.matches ? Math.sin((-this.proximaPiscada / 0.17) * Math.PI) : 0;
        this.abertura = ir(this.abertura, { ocioso: 0.86, ouvindo: 0.99, pensando: 0.8, falando: 0.92 }[e], 5);
        v.abre = this.abertura * (1 - fechado);
        const mira = e === "pensando" ? [Math.sin(t * 0.9) * 0.7, 0.75 + Math.sin(t * 0.6) * 0.15] : this.mira;
        v.olhar[0] = ir(v.olhar[0], mira[0] * 0.03 * quieto, 7);
        v.olhar[1] = ir(v.olhar[1], mira[1] * 0.017 * quieto, 7);
        const pose = { ocioso: [0.02, 0, 0], ouvindo: [0.05, 0.1, -0.085], pensando: [-0.07, 0.16, 0.035], falando: [0.02, 0, 0] }[e];
        const vivo = e === "falando" ? 1.8 : 1;
        const alvo = [
            pose[0] - mira[1] * 0.06 + Math.sin(t * 0.62) * 0.012 * vivo + (e === "falando" ? this.nivel * 0.03 : 0),
            pose[1] + mira[0] * 0.16 + Math.sin(t * 0.43 + 1) * 0.03 * vivo,
            pose[2] + Math.sin(t * 0.37) * 0.012 * vivo,
        ];
        for (let i = 0; i < 3; i++) v.giro[i] = ir(v.giro[i], alvo[i] * (i === 2 ? 1 : quieto || 1), 3);
        v.boca = ir(v.boca, e === "falando" ? Math.min(1, this.nivel * 1.15) : 0, 18);
        v.calor = ir(v.calor, { ocioso: 0.1, ouvindo: 0.35, pensando: 0.95, falando: 0.65 }[e], 3);
    }
}
