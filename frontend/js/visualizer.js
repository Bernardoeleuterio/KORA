// O nucleo da KORA: um corpo de particulas com veios (WebGL), dentro de um
// hexagono e de um mostrador de 24 horas com os compromissos do dia (2D).
class OrbeVisualizer {
    static ESTADOS = {
        ocioso: { cor: [224, 57, 60], quente: [255, 176, 150], forma: 0.55, agito: 0.05, giro: 0.35 },
        ouvindo: { cor: [255, 125, 110], quente: [255, 238, 232], forma: 0.35, agito: 0.3, giro: 0.5 },
        pensando: { cor: [255, 74, 58], quente: [255, 206, 170], forma: 1.0, agito: 0.35, giro: 2.4 },
        falando: { cor: [255, 58, 50], quente: [255, 186, 96], forma: 0.8, agito: 0.85, giro: 0.9 },
    };

    constructor(canvas) {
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
        this._prepararParticulas();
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
        if (this.gl) {
            this.gl.canvas.width = this.gl.canvas.height = Math.round(this.lado * dpr);
            this.gl.viewport(0, 0, this.gl.canvas.width, this.gl.canvas.height);
        }
    }

    _prepararParticulas() {
        const gl = document.createElement("canvas").getContext("webgl", { alpha: true, antialias: false });
        if (!gl) return;
        const ruido = `
        vec4 perm(vec4 x){return mod(((x*34.)+1.)*x,289.);}
        float ruido(vec3 v){const vec2 C=vec2(1./6.,1./3.);vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);
        vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.-g;vec3 i1=min(g,l.zxy);vec3 i2=max(g,l.zxy);
        vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-.5;i=mod(i,289.);
        vec4 p=perm(perm(perm(i.z+vec4(0.,i1.z,i2.z,1.))+i.y+vec4(0.,i1.y,i2.y,1.))+i.x+vec4(0.,i1.x,i2.x,1.));
        vec4 j=p-49.*floor(p/49.);vec4 x_=floor(j/7.);vec4 y_=floor(j-7.*x_);
        vec4 x=x_*2./7.+.5/7.-1.;vec4 y=y_*2./7.+.5/7.-1.;vec4 h=1.-abs(x)-abs(y);
        vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);vec4 s0=floor(b0)*2.+1.;vec4 s1=floor(b1)*2.+1.;vec4 sh=-step(h,vec4(0.));
        vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
        vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
        vec4 n=1.79284291400159-.85373472095314*vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3));
        p0*=n.x;p1*=n.y;p2*=n.z;p3*=n.w;vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m=m*m;
        return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));}`;
        const vertice = `attribute vec3 p;uniform float t,forma,agito,escala;varying float brilho,veio;${ruido}
        void main(){
            float d=1.+ruido(p*1.05+t*.22)*.26*forma+ruido(p*2.6-t*.55)*.12*agito;
            veio=pow(1.-abs(ruido(p*1.7+vec3(0.,t*.10,t*.07))),16.)+.6*pow(1.-abs(ruido(p*3.4-t*.09)),20.);
            float a=t*.16,b=.42;vec3 q=p*d;
            q=vec3(q.x*cos(a)+q.z*sin(a),q.y,q.z*cos(a)-q.x*sin(a));
            q=vec3(q.x,q.y*cos(b)-q.z*sin(b),q.y*sin(b)+q.z*cos(b));
            float frente=q.z*.5+.5;float borda=pow(1.-min(abs(q.z)/d,1.),3.);
            brilho=(.10+veio*.85)*mix(.22,1.,frente)+borda*.34;
            gl_Position=vec4(q.xy*.335,0.,1.);gl_PointSize=(1.5+veio*1.5)*escala;}`;
        const fragmento = `precision mediump float;uniform vec3 cor,quente;varying float brilho,veio;
        void main(){float r=length(gl_PointCoord-.5)*2.;float a=smoothstep(1.,.1,r)*brilho;
            gl_FragColor=vec4(mix(cor,quente,clamp(veio*.75,0.,.9))*a,a);}`;
        const programa = gl.createProgram();
        for (const [tipo, codigo] of [[gl.VERTEX_SHADER, vertice], [gl.FRAGMENT_SHADER, fragmento]]) {
            const s = gl.createShader(tipo);
            gl.shaderSource(s, codigo);
            gl.compileShader(s);
            gl.attachShader(programa, s);
        }
        gl.linkProgram(programa);
        if (!gl.getProgramParameter(programa, gl.LINK_STATUS)) return;
        gl.useProgram(programa);

        this.quantas = innerWidth < 960 ? 9000 : 18000;
        const pontos = new Float32Array(this.quantas * 3);
        for (let i = 0; i < this.quantas; i++) {
            const y = 1 - (2 * (i + 0.5)) / this.quantas;
            const r = Math.sqrt(1 - y * y);
            const a = i * 2.399963;
            pontos.set([Math.cos(a) * r, y, Math.sin(a) * r], i * 3);
        }
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, pontos, gl.STATIC_DRAW);
        const lugar = gl.getAttribLocation(programa, "p");
        gl.enableVertexAttribArray(lugar);
        gl.vertexAttribPointer(lugar, 3, gl.FLOAT, false, 0, 0);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE);
        this.uniforme = Object.fromEntries(["t", "forma", "agito", "escala", "cor", "quente"].map((n) => [n, gl.getUniformLocation(programa, n)]));
        this.gl = gl;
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
        for (const [giro, a] of [[0.12, 0.55], [-0.09, 0.28]]) {
            ctx.beginPath();
            for (let i = 0; i < 6; i++) {
                const q = fase * giro + (i * Math.PI) / 3 + Math.PI / 6;
                ctx.lineTo(c + Math.cos(q) * c * 0.475, c + Math.sin(q) * c * 0.475);
            }
            ctx.closePath();
            ctx.lineWidth = fino;
            ctx.strokeStyle = cor(a);
            ctx.stroke();
        }

        if (this.gl) {
            const { gl, uniforme: u, atual } = this;
            const tom = (x) => x.map((v) => v / 255);
            gl.clearColor(0, 0, 0, 0);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.uniform1f(u.t, this.relogio + fase * 0.8);
            gl.uniform1f(u.forma, atual.forma);
            gl.uniform1f(u.agito, atual.agito * (0.4 + nivel) + this.extra * 0.6);
            gl.uniform1f(u.escala, (gl.canvas.width / 900) * (this.quantas < 10000 ? 1.35 : 1.1) + 0.35);
            gl.uniform3fv(u.cor, tom(atual.cor));
            gl.uniform3fv(u.quente, tom(atual.quente));
            gl.drawArrays(gl.POINTS, 0, this.quantas);
            ctx.save();
            ctx.globalCompositeOperation = "lighter";
            const z = 1 + nivel * 0.05 + this.extra * 0.08;
            ctx.translate(c, c);
            ctx.scale(z, z);
            ctx.drawImage(gl.canvas, -c, -c, lado, lado);
            ctx.restore();
        }
    }
}
