// A figura do centro: cabeca e ombros feitos em codigo (nenhum modelo baixado).
// O corpo e uma pilha de aneis (frente, lado e costas em cada altura) com o
// relevo do rosto somado por cima. "holograma" desenha pontos e fios de luz;
// "robo" desenha placas. Medidas: olhos em y=0, topo em 1.08, queixo em -1.09.
(() => {
    // yFrente, yLado, yCostas, meiaLargura, zFrente, zLado, zCostas
    const ANEIS = [
        [1.08, 1.08, 1.08, 0.0, -0.12, -0.12, -0.12],
        [1.052, 1.052, 1.04, 0.24, 0.14, -0.12, -0.42],
        [0.97, 0.97, 0.95, 0.44, 0.38, -0.12, -0.69],
        [0.82, 0.82, 0.79, 0.6, 0.575, -0.12, -0.87],
        [0.62, 0.62, 0.58, 0.675, 0.705, -0.12, -0.98],
        [0.38, 0.38, 0.33, 0.708, 0.77, -0.1, -1.01],
        [0.18, 0.18, 0.1, 0.7, 0.79, -0.06, -0.97],
        [0.0, 0.0, -0.1, 0.69, 0.765, -0.03, -0.88],
        [-0.2, -0.18, -0.28, 0.672, 0.765, 0.0, -0.76],
        [-0.42, -0.37, -0.44, 0.635, 0.775, 0.03, -0.64],
        [-0.64, -0.55, -0.58, 0.585, 0.775, 0.08, -0.565],
        [-0.84, -0.71, -0.68, 0.498, 0.755, 0.17, -0.53],
        [-0.99, -0.84, -0.76, 0.385, 0.735, 0.27, -0.515],
        [-1.07, -0.915, -0.82, 0.298, 0.66, 0.28, -0.51],
        [-1.085, -0.955, -0.88, 0.25, 0.5, 0.15, -0.51],
        [-1.06, -1.0, -0.95, 0.268, 0.3, -0.08, -0.515],
        [-1.12, -1.08, -1.03, 0.277, 0.185, -0.17, -0.52],
        [-1.3, -1.25, -1.2, 0.275, 0.15, -0.19, -0.53],
        [-1.5, -1.43, -1.38, 0.31, 0.15, -0.2, -0.55],
        [-1.63, -1.545, -1.5, 0.45, 0.17, -0.2, -0.58],
        [-1.72, -1.63, -1.58, 0.74, 0.23, -0.2, -0.6],
        [-1.82, -1.74, -1.68, 1.03, 0.31, -0.18, -0.61],
        [-1.98, -1.92, -1.84, 1.23, 0.4, -0.16, -0.62],
        [-2.25, -2.2, -2.1, 1.32, 0.5, -0.14, -0.62],
        [-2.75, -2.75, -2.6, 1.34, 0.56, -0.14, -0.62],
    ];

    // Interpolacao cubica monotona: passa pelos aneis sem inventar ondulacao.
    const POSICAO = [0];
    for (let i = 1; i < ANEIS.length; i++) {
        const [a, b] = [ANEIS[i - 1], ANEIS[i]];
        POSICAO.push(POSICAO[i - 1] + 0.6 * Math.hypot(a[0] - b[0], a[4] - b[4]) + 0.4 * Math.hypot(a[1] - b[1], a[3] - b[3]));
    }
    const FIM = POSICAO.at(-1);
    const INCLINACAO = ANEIS[0].map((_, k) => {
        const d = POSICAO.slice(1).map((s, i) => (ANEIS[i + 1][k] - ANEIS[i][k]) / (s - POSICAO[i]));
        return ANEIS.map((_, i) => {
            if (i === 0) return d[0];
            if (i === d.length) return d.at(-1);
            return d[i - 1] * d[i] <= 0 ? 0 : (2 * d[i - 1] * d[i]) / (d[i - 1] + d[i]);
        });
    });
    function anel(s) {
        let i = 0;
        while (i < ANEIS.length - 2 && s > POSICAO[i + 1]) i++;
        const h = POSICAO[i + 1] - POSICAO[i];
        const t = Math.min(1, Math.max(0, (s - POSICAO[i]) / h));
        const [t2, t3] = [t * t, t * t * t];
        return ANEIS[0].map((_, k) =>
            (2 * t3 - 3 * t2 + 1) * ANEIS[i][k] + (t3 - 2 * t2 + t) * h * INCLINACAO[k][i] +
            (3 * t2 - 2 * t3) * ANEIS[i + 1][k] + (t3 - t2) * h * INCLINACAO[k][i + 1]);
    }

    const sino = (d, l) => Math.exp(-(d * d) / (l * l));
    const degrau = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

    // Quanto a pele avanca ou recua em cada ponto do rosto.
    function relevo(x, y, robo) {
        const X = Math.abs(x);
        let d = 0;
        // nariz: dorso, ponta, asas e a base que volta para o labio
        const ao = degrau(robo ? -0.1 : 0.12, -0.33, y) * degrau(-0.445, -0.375, y);
        const larg = (robo ? 0.06 : 0.052) + 0.03 * degrau(0.0, -0.36, y);
        d += ((robo ? 0 : 0.045) * degrau(0.2, 0.02, y) * degrau(-0.445, -0.375, y) + (robo ? 0.045 : 0.2) * Math.pow(ao, 1.15)) * Math.exp(-Math.pow(X / larg, robo ? 2 : 2.3));
        d += (robo ? 0 : 0.075) * Math.exp(-Math.pow(Math.hypot((X - 0.092) / 0.042, (y + 0.375) / 0.048), 2.2));
        // orbitas, globo do olho e arco da sobrancelha
        d -= (robo ? 0.02 : 0.105) * Math.exp(-((X - (robo ? 0.3 : 0.27)) ** 2) / (robo ? 0.026 : 0.021) - ((y - 0.035) ** 2) / 0.0085);
        d += (robo ? 0.012 : 0.068) * Math.exp(-((X - 0.29) ** 2) / 0.0125 - ((y + 0.002) ** 2) / 0.0052);
        d += (robo ? 0.012 : 0.026) * sino(X - 0.3, 0.2) * sino(y - 0.175, 0.055);
        // macas do rosto e a cavidade logo abaixo
        d += 0.05 * sino(X - 0.44, 0.17) * sino(y + 0.2, 0.13);
        d -= (robo ? 0.022 : 0.04) * sino(X - 0.42, 0.15) * sino(y + 0.52, 0.17);
        // boca
        const f = robo ? 0 : 1;
        d += (robo ? 0.012 : 0.032) * sino(x, 0.21) * sino(y + 0.655, 0.13);
        d += f * 0.052 * Math.exp(-Math.pow(X / 0.155, 2.6)) * sino(y + 0.615, 0.032);
        d += f * 0.062 * Math.exp(-Math.pow(X / 0.14, 2.6)) * sino(y + 0.703, 0.038);
        d -= f * 0.034 * Math.exp(-Math.pow(X / 0.2, 4)) * sino(y + 0.655, 0.013);
        d -= f * 0.009 * sino(X - 0.205, 0.03) * sino(y + 0.652, 0.03);
        d -= f * 0.014 * sino(x, 0.022) * sino(y + 0.5, 0.05);
        d -= (robo ? 0.006 : 0.035) * sino(x, 0.17) * sino(y + 0.8, 0.045);
        d += (robo ? 0.022 : 0.052) * sino(x, 0.14) * sino(y + 0.945, 0.095);
        return d;
    }

    // Cada fileira usa o mesmo anel centenas de vezes: guarda os ultimos.
    const guardados = new Map();
    function anelGuardado(s) {
        let a = guardados.get(s);
        if (!a) {
            if (guardados.size > 4000) guardados.clear();
            guardados.set(s, (a = anel(s)));
        }
        return a;
    }

    function superficie(s, angulo, robo) {
        const [yf, yl, yc, w, zf, zl, zc] = anelGuardado(s);
        const [sen, cos] = [Math.sin(angulo), Math.cos(angulo)];
        const frente = cos > 0;
        const rosto = degrau(0.75, 0.3, yf) * degrau(-1.12, -0.95, yf);
        const a = 1 - 0.1 * rosto;
        const x = w * Math.sign(sen) * Math.pow(Math.abs(sen), a);
        const c = Math.pow(Math.abs(cos), frente ? 1 - 0.16 * rosto : 1);
        const y = frente ? yl + (yf - yl) * c * c : yl + (yc - yl) * c;
        let z = zl + ((frente ? zf : zc) - zl) * c;
        if (frente && y > -1.12) z += relevo(x, y, robo) * degrau(0.05, 0.42, cos);
        if (y < -1.1 && frente) {
            // tendoes do pescoco e claviculas
            const X = Math.abs(x);
            z += 0.03 * sino(X - (0.06 + 0.5 * degrau(-1.62, -1.05, y) * 0.36), 0.05) * degrau(-1.68, -1.55, y);
            z -= 0.05 * sino(x, 0.07) * sino(y + 1.62, 0.07);
            z += 0.05 * sino(y - (-1.735 + 0.1 * X), 0.035) * degrau(0.05, 0.14, X) * degrau(1.05, 0.75, X);
            z -= 0.03 * sino(y - (-1.64 + 0.1 * X), 0.05) * degrau(0.12, 0.3, X) * degrau(0.9, 0.6, X);
        }
        return [x, y, z];
    }

    function orelha(u, v, lado, robo) {
        // u em volta, v do centro para a borda; a concha afunda no meio e a borda dobra.
        const [a, b] = [Math.cos(u), Math.sin(u)];
        if (robo) {
            const r = 0.17 * Math.min(1, v * 1.25);
            const fora = v < 0.8 ? 0.075 - 0.02 * degrau(0.45, 0.55, v) + 0.02 * degrau(0.62, 0.68, v) : 0.075 * (1 - (v - 0.8) / 0.2) - 0.03;
            return [lado * (0.685 + fora), -0.12 + b * r, -0.08 + a * r];
        }
        const alto = 0.215;
        const fundo = 0.125 - 0.035 * degrau(0, -1, b);
        const borda = degrau(0.5, 0.82, v) * (1 - degrau(0.88, 1, v));
        return [
            lado * (0.675 + 0.055 * borda + 0.045 * v * (a < 0 ? -a : 0) + 0.02 * (1 - v)),
            -0.13 + b * alto * v,
            -0.1 + a * fundo * v - 0.04 * b * v,
        ];
    }

    const cruz = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const menos = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
    const unit = (a) => { const n = Math.hypot(...a) || 1; return a.map((v) => v / n); };
    function normal(f, u, v, e = 0.004) {
        return unit(cruz(menos(f(u + e, v), f(u - e, v)), menos(f(u, v + e), f(u, v - e))));
    }

    function malha(robo) {
        const [linhas, colunas] = [230, 210];
        const dados = [];
        const indices = [];
        const corpo = (s, a) => superficie(Math.min(FIM, Math.max(0.0005, s)), a, robo);
        const juntar = (f, us, vs, inverter) => {
            const base = dados.length / 6;
            for (const u of us) for (const v of vs) {
                let n = normal(f, u, v);
                if (inverter) n = n.map((k) => -k);
                dados.push(...f(u, v), ...n);
            }
            for (let i = 0; i < us.length - 1; i++) for (let j = 0; j < vs.length - 1; j++) {
                const a = base + i * vs.length + j;
                indices.push(a, a + vs.length, a + 1, a + 1, a + vs.length, a + vs.length + 1);
            }
        };
        // Mais aneis e colunas onde esta o rosto.
        const ss = [];
        const inicio = POSICAO[5], fimRosto = POSICAO[13];
        for (let i = 0; i < 30; i++) ss.push((inicio * i) / 30);
        for (let i = 0; i < 145; i++) ss.push(inicio + ((fimRosto - inicio) * i) / 145);
        for (let i = 0; i < linhas - 175; i++) ss.push(fimRosto + ((FIM - fimRosto) * i) / (linhas - 176));
        const angulos = Array.from({ length: colunas }, (_, i) => { const t = (2 * i) / (colunas - 1) - 1; return Math.PI * (0.42 * t + 0.58 * t ** 3); });
        juntar(corpo, ss, angulos, false);
        for (const lado of [1, -1]) {
            const us = Array.from({ length: 41 }, (_, i) => (i / 40) * Math.PI * 2);
            const vs = Array.from({ length: 19 }, (_, i) => 0.02 + (i / 18) * 0.98);
            juntar((u, v) => orelha(u, v, lado, robo), us, vs, lado < 0);
        }
        return { dados: new Float32Array(dados), indices: new Uint16Array(indices) };
    }

    // Pontos em fileiras horizontais, com o mesmo espaco entre eles na pele.
    function pontos(passo) {
        const dados = [];
        const corpo = (s, a) => superficie(Math.min(FIM, Math.max(0.0005, s)), a, false);
        let s = 0.02, linha = 0;
        while (s < FIM) {
            const y = corpo(s, 0)[1];
            const p = y < -1.2 ? passo * 1.25 : passo;
            let a = -Math.PI + (linha % 2) * 0.01;
            while (a < Math.PI) {
                const q = corpo(s, a);
                const r = corpo(s, a + 0.01);
                dados.push(...q, ...normal(corpo, s, a));
                a += Math.min(0.5, (0.01 * p) / Math.max(1e-4, Math.hypot(...menos(r, q))));
            }
            const [q, r] = [corpo(s, 0.5), corpo(s + 0.004, 0.5)];
            s += Math.min(0.06, (0.004 * p) / Math.max(5e-4, Math.hypot(...menos(r, q))));
            linha++;
        }
        for (const lado of [1, -1]) for (let v = 0.35; v <= 1; v += 0.16) for (let i = 0; i < 46; i++) {
            const f = (u, k) => orelha(u, k, lado, false);
            const n = normal(f, (i / 46) * 6.2832, v);
            dados.push(...f((i / 46) * 6.2832, v), ...(lado < 0 ? n.map((k) => -k) : n));
        }
        return new Float32Array(dados);
    }

    // Veios de energia: nascem no peito, sobem pelo pescoco e se abrem na cabeca.
    function veios() {
        let semente = 7;
        const acaso = () => ((semente = (semente * 16807) % 2147483647) / 2147483647) * 2 - 1;
        const dados = [];
        const dentro = (p) => (p[0] / 0.56) ** 2 + ((p[1] - 0.58) / 0.34) ** 2 + ((p[2] + 0.12) / 0.72) ** 2 < 1;
        function ramo(p, dir, dist, vida, forca) {
            for (let i = 0; i < vida; i++) {
                dir = unit([dir[0] + acaso() * 0.2, dir[1] + acaso() * 0.2, dir[2] + acaso() * 0.2]);
                const q = p.map((v, k) => v + dir[k] * 0.036);
                if (!dentro(q)) { const volta = unit(menos([0, 0.5, -0.12], p)); dir = unit(dir.map((v, k) => v + volta[k] * 0.5)); if (acaso() > 0.6) return; continue; }
                dados.push(...p, dist, forca, ...q, dist + 0.036, forca);
                p = q;
                dist += 0.036;
                if (forca > 0.35 && acaso() > 0.72) ramo(p, [dir[0] + acaso(), dir[1] + acaso(), dir[2] + acaso()], dist, vida * 0.55, forca * 0.62);
            }
        }
        for (let k = 0; k < 7; k++) {
            let p = [acaso() * 0.5, -2.2, acaso() * 0.1];
            let dist = 0;
            const alvo = [acaso() * 0.08, 0.3, -0.25 + acaso() * 0.08];
            while (p[1] < 0.28) {
                const falta = menos(alvo, p);
                const puxa = p[1] < -1.6 ? [falta[0] * 1.2, 0.6, falta[2]] : [falta[0] * 1.6, 0.8, falta[2] * 1.4];
                const d = unit([puxa[0] + acaso() * 0.4, puxa[1], puxa[2] + acaso() * 0.3]);
                const q = p.map((v, i) => v + d[i] * 0.045);
                dados.push(...p, dist, 0.6, ...q, dist + 0.045, 0.6);
                p = q;
                dist += 0.045;
            }
            for (let r = 0; r < 3; r++) {
                const nasce = [acaso() * 0.42, 0.5 + acaso() * 0.22, 0.05 + acaso() * 0.4];
                if (dentro(nasce)) ramo(nasce, [nasce[0] + acaso() * 0.5, acaso(), acaso()], dist + acaso(), 20, 0.8);
            }
        }
        return new Float32Array(dados);
    }

    // Cabelo: fios que saem da risca, passam por tras da orelha e caem nas costas.
    function fios() {
        // Anel do cranio na altura y, e a altura do topo em cada profundidade z.
        const acima = (testa) => { let [a, b] = [0, POSICAO[8]]; for (let i = 0; i < 22; i++) { const m = (a + b) / 2; if (testa(anel(m))) a = m; else b = m; } return anel(a); };
        const topoEm = (z) => acima(z > -0.12 ? (r) => r[4] < z : (r) => r[6] > z)[0];
        function paraFora(p, folga) {
            if (p[1] < -0.35 || p[1] > 1.07) return p;
            const [, , , w, zf, zl, zc] = acima((r) => r[1] > p[1]);
            const n = Math.hypot(p[0] / w, (p[2] - zl) / (p[2] > zl ? zf - zl : zl - zc));
            const alvo = 1 + folga;
            if (n >= alvo || n < 0.05) return p;
            return [(p[0] * alvo) / n, p[1], zl + ((p[2] - zl) * alvo) / n];
        }
        let semente = 11;
        const acaso = () => (semente = (semente * 16807) % 2147483647) / 2147483647;
        const dados = [];
        for (const lado of [1, -1]) for (let i = 0; i < 150; i++) {
            const q = Math.pow((i + acaso() * 0.8) / 150, 0.9);
            const m = (a, b) => a + (b - a) * q;
            const folga = 0.012 + 0.05 * acaso();
            const solto = acaso();
            const topo = topoEm(m(0.655, -0.75)) + folga * 0.4 - 0.012;
            const nos = [
                [0.012 + 0.02 * acaso(), topo, m(0.655, -0.75)],
                [m(0.3, 0.42), m(0.735, 0.9) + folga, m(0.57, -0.7)],
                [m(0.575, 0.64), m(0.5, 0.55), m(0.33, -0.66) + folga],
                [0.71 + folga, m(0.14, 0.2), m(0.03, -0.72)],
                [0.735 + folga + 0.05 * solto, m(-0.28, -0.25), m(-0.2, -0.74)],
                [0.66 + 0.12 * solto + folga, -0.8, m(-0.26, -0.7)],
                [0.56 + 0.26 * solto, -1.32, m(-0.2, -0.72)],
                [0.52 + 0.36 * solto, -1.95 - 0.25 * acaso(), m(-0.3, -0.85)],
            ];
            const forca = 0.35 + 0.65 * acaso() ** 2;
            const fase = acaso() * 6;
            const n = 60;
            let antes = null;
            for (let k = 0; k <= n; k++) {
                const u = (k / n) * (nos.length - 1);
                const j = Math.min(nos.length - 2, Math.floor(u));
                const f = u - j;
                const [a, b, c, d] = [nos[Math.max(0, j - 1)], nos[j], nos[j + 1], nos[Math.min(nos.length - 1, j + 2)]];
                const p = b.map((v, e) => 0.5 * (2 * v + (c[e] - a[e]) * f + (2 * a[e] - 5 * v + 4 * c[e] - d[e]) * f * f + (3 * v - a[e] - 3 * c[e] + d[e]) * f ** 3));
                const fora = paraFora(p, folga + 0.012);
                fora[0] *= lado;
                const ponto = [...fora, fase + u * 0.8, forca];
                if (antes) dados.push(...antes, ...ponto);
                antes = ponto;
            }
        }
        return new Float32Array(dados);
    }

    const COMUM = `
    precision highp float;
    uniform float t,boca,resp,nivel,calor,abre;uniform vec2 olhar;uniform vec3 giro,cor,quente;uniform float pena,perto;
    float linhaBoca(float X){return -.662+.85*X*X;}`;
    const VERTICE = `${COMUM}
    uniform float escala;uniform vec2 centro;
    mat3 rot(vec3 g){float a=cos(g.y),b=sin(g.y),c=cos(g.x),d=sin(g.x),e=cos(g.z),f=sin(g.z);
        return mat3(e,f,0.,-f,e,0.,0.,0.,1.)*mat3(1.,0.,0.,0.,c,d,0.,-d,c)*mat3(a,0.,-b,0.,1.,0.,b,0.,a);}
    float cabeca(float y){return smoothstep(-1.62,-.98,y);}
    vec3 mexe(vec3 p){
        float X=abs(p.x),l=p.y-linhaBoca(X),faixa=mix(.012,.30,smoothstep(.10,.27,X));
        float m=smoothstep(faixa,-faixa,l)*smoothstep(-.05,.5,p.z)*smoothstep(-1.4,-1.05,p.y);
        p.y-=boca*.072*m;p.z-=boca*.02*m;
        p.y+=boca*.012*exp(-pow(X/.16,2.)-pow((p.y+.61)/.05,2.));
        float o=smoothstep(-1.35,-1.8,p.y);p.y+=resp*.016*o;p.z+=resp*.02*o;
        vec3 eixo=vec3(0.,-1.12,-.16);return eixo+rot(giro*cabeca(p.y))*(p-eixo);}
    vec4 tela(vec3 p){float w=1./(1.-p.z*.085);vec2 q=(p.xy-centro)*escala*w;return vec4(q,-p.z*.2,1.);}`;
    // Riscos do rosto, no espaco da pele: palpebras, iris, sobrancelhas e labios.
    const TRACOS = `
    float risco(float d,float l){return exp(-d*d/(l*l));}
    vec2 palpebras(float x){float k=clamp(1.-pow(abs(x)/.146,2.),0.,1.);float g=.009*x/.146;
        float baixo=-.036*k+g;return vec2(mix(baixo+.002,.070*pow(k,.72)+g,abre),baixo);}`;

    class Figura {
        constructor(tipo) {
            this.tipo = tipo === "robo" ? "robo" : "holograma";
            const gl = document.createElement("canvas").getContext("webgl", { alpha: true, antialias: true, depth: true });
            if (!gl) return;
            this.gl = gl;
            const robo = this.tipo === "robo";
            const m = malha(robo);
            this.malha = { vertices: this._buffer(m.dados), indices: this._buffer(m.indices, gl.ELEMENT_ARRAY_BUFFER), total: m.indices.length };
            this.programas = { pele: this._programa(...(robo ? PELE_ROBO : PELE_LUZ)) };
            if (!robo) {
                this.malhasDePontos = {}; // uma por espacamento, feitas quando o tamanho pede
                const v = veios();
                this.veios = { vertices: this._buffer(v), total: v.length / 5 };
                this.programas.pontos = this._programa(...PONTOS);
                this.programas.veios = this._programa(...VEIOS);
                const c = fios();
                this.fios = { vertices: this._buffer(c), total: c.length / 5 };
                this.programas.fios = this._programa(...FIOS);
            }
            this.pronta = Object.values(this.programas).every(Boolean);
        }

        _buffer(dados, alvo = this.gl.ARRAY_BUFFER) {
            const b = this.gl.createBuffer();
            this.gl.bindBuffer(alvo, b);
            this.gl.bufferData(alvo, dados, this.gl.STATIC_DRAW);
            return b;
        }

        _programa(vertice, fragmento, atributos) {
            const gl = this.gl;
            const programa = gl.createProgram();
            for (const [tipo, codigo] of [[gl.VERTEX_SHADER, vertice], [gl.FRAGMENT_SHADER, fragmento]]) {
                const s = gl.createShader(tipo);
                gl.shaderSource(s, codigo);
                gl.compileShader(s);
                if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(s));
                gl.attachShader(programa, s);
            }
            atributos.forEach(([nome], i) => gl.bindAttribLocation(programa, i, nome));
            gl.linkProgram(programa);
            if (!gl.getProgramParameter(programa, gl.LINK_STATUS)) return null;
            const uniformes = {};
            const n = gl.getProgramParameter(programa, gl.ACTIVE_UNIFORMS);
            for (let i = 0; i < n; i++) { const u = gl.getActiveUniform(programa, i); uniformes[u.name] = gl.getUniformLocation(programa, u.name); }
            return { programa, uniformes, atributos };
        }

        _usar(nome, vertices, v) {
            const { gl } = this;
            const { programa, uniformes, atributos } = this.programas[nome];
            gl.useProgram(programa);
            gl.bindBuffer(gl.ARRAY_BUFFER, vertices);
            const passo = atributos.reduce((s, a) => s + a[1], 0) * 4;
            let onde = 0;
            atributos.forEach(([, tamanho], i) => {
                gl.enableVertexAttribArray(i);
                gl.vertexAttribPointer(i, tamanho, gl.FLOAT, false, passo, onde);
                onde += tamanho * 4;
            });
            for (const [u, lugar] of Object.entries(uniformes)) {
                const valor = v[u];
                if (Array.isArray(valor)) gl[`uniform${valor.length}fv`](lugar, valor);
                else gl.uniform1f(lugar, valor);
            }
        }

        // Quanto menor a imagem, mais aberta a malha: os pontos nunca viram mancha.
        _pontosPara(lado) {
            const passo = lado < 330 ? 0.056 : lado < 620 ? 0.038 : lado < 800 ? 0.031 : 0.0245;
            if (!this.malhasDePontos[passo]) {
                const p = pontos(passo);
                this.malhasDePontos[passo] = { vertices: this._buffer(p), total: p.length / 6 };
            }
            return this.malhasDePontos[passo];
        }

        // v: t, boca, resp, nivel, calor, abre, olhar, giro, cor, quente
        desenhar(final, v) {
            const { gl } = this;
            const lado = Math.round(Math.max(final, Math.min(900, final * 1.6)));
            if (gl.canvas.width !== lado) gl.canvas.width = gl.canvas.height = lado;
            gl.viewport(0, 0, lado, lado);
            gl.depthMask(true); // o clear so limpa a profundidade com a mascara ligada
            gl.clearColor(0, 0, 0, 0);
            gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
            // Pequena, a camera chega perto do rosto e os tracos ganham forca.
            const tudo = { ...v, escala: 0.46 + 0.12 * v.perto, centro: [0, -0.435 + 0.2 * v.perto], pena: Math.max(0.006, 1.5 / (lado * 0.235)), px: lado / 900 };
            gl.enable(gl.DEPTH_TEST);
            gl.depthFunc(gl.LEQUAL);
            gl.disable(gl.BLEND);
            this._usar("pele", this.malha.vertices, tudo);
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.malha.indices);
            gl.drawElements(gl.TRIANGLES, this.malha.total, gl.UNSIGNED_SHORT, 0);
            if (this.tipo === "robo") return gl.canvas;
            gl.enable(gl.BLEND);
            gl.blendFunc(gl.ONE, gl.ONE);
            gl.depthMask(false);
            gl.disable(gl.DEPTH_TEST);
            this._usar("veios", this.veios.vertices, tudo);
            gl.drawArrays(gl.LINES, 0, this.veios.total);
            gl.enable(gl.DEPTH_TEST);
            const grade = this._pontosPara(final);
            this._usar("pontos", grade.vertices, tudo);
            gl.drawArrays(gl.POINTS, 0, grade.total);
            this._usar("fios", this.fios.vertices, tudo);
            gl.drawArrays(gl.LINES, 0, this.fios.total);
            return gl.canvas;
        }
    }

    const VERTICE_PELE = `${VERTICE}
    attribute vec3 p,n;varying vec3 vp,vn;
    void main(){vp=p;vn=rot(giro*cabeca(p.y))*n;gl_Position=tela(mexe(p));}`;
    const ATRIBUTOS = [["p", 3], ["n", 3]];
    const SOME = `float cabelo(vec3 p){float X=abs(p.x);float h=.70-.62*pow(X/.62,2.6);return smoothstep(h-.02,h+.05,p.y)*smoothstep(-1.,-.6,p.y)*(1.-step(.662,X)*step(p.y,.09));}float some(vec3 p){return smoothstep(-2.28+.42*perto,-1.66+.22*perto,p.y-.16*p.x*p.x);}`;

    const PELE_LUZ = [VERTICE_PELE, `${COMUM}${TRACOS}${SOME}
    varying vec3 vp,vn;
    void main(){
        vec3 n=normalize(vn);float X=abs(vp.x),lado=sign(vp.x);
        float rosto=step(.2,vp.z);
        float borda=pow(1.-clamp(n.z,0.,1.),2.6);
        float luz=max(dot(n,normalize(vec3(-.28,.40,.88))),0.);
        float claro=(.05+.30*luz*luz*luz+.28*borda)*(1.-.55*cabelo(vp));
        // olhos
        vec2 q=vec2(X-.292,vp.y+.002);vec2 l=palpebras(q.x);
        float noOlho=smoothstep(.152,.140,abs(q.x))*rosto;
        float fio=max(pena*.75,.0065);
        float cima=risco(q.y-l.x,fio*1.35)*noOlho,baixo=risco(q.y-l.y,fio*.8)*noOlho*.55;
        float vao=smoothstep(l.y,l.y+.006,q.y)*smoothstep(l.x,l.x-.006,q.y)*noOlho;
        vec2 iris=q-vec2(olhar.x*lado,olhar.y+.012);float r=length(iris);
        float olho=vao*(risco(r-.050,fio)*.62+smoothstep(.052,.030,r)*smoothstep(.014,.026,r)*.30+risco(length(iris-vec2(-.014*lado,.016)),.009)*.9+.035);
        float dobra=risco(q.y-(.060*pow(clamp(1.-pow(abs(q.x)/.165,2.),0.,1.),.7)+.036+.02*q.x/.146),fio)*smoothstep(.165,.09,abs(q.x))*.22*rosto;
        // sobrancelha
        float ys=.186-1.0*pow(X-.30,2.)-.012*(X-.3);
        float sob=risco(vp.y-ys,mix(.017,.006,smoothstep(.2,.47,X)))*smoothstep(.12,.17,X)*smoothstep(.49,.42,X)*rosto;
        // labios
        float lb=linhaBoca(X);float k=clamp(1.-pow(X/.195,1.7),0.,1.);
        float topo=lb+.056*k-.013*exp(-pow(X/.03,2.)),fundo=lb-.075*pow(clamp(1.-pow(X/.18,2.),0.,1.),.8);
        float naBoca=smoothstep(.2,.185,X)*rosto;
        float labio=smoothstep(fundo,fundo+.012,vp.y)*smoothstep(topo,topo-.010,vp.y)*naBoca;
        float aberta=smoothstep(.013,.006,abs(vp.y-lb))*naBoca*smoothstep(.02,.2,boca);
        float traco=risco(vp.y-lb,fio)*naBoca*(1.-aberta);
        float beira=(risco(vp.y-topo,fio*.8)+risco(vp.y-fundo,fio*.8)*.8)*smoothstep(.195,.15,X)*rosto*.32;
        vec3 c=cor*claro;
        c+=(cor*sob*.6+quente*(cima*.62+baixo*.30)+mix(cor,quente,.55)*(olho*(.8+.7*calor)+dobra))*(1.+.5*perto);
        c+=cor*(labio*(.20+.36*luz)+beira)+mix(cor,quente,.5)*traco*.5;
        float fundoBoca=smoothstep(.2,.0,X)*smoothstep(-.012,.010,lb-vp.y);
        c=mix(c,cor*(.05+.16*fundoBoca*(.5+nivel)),aberta);
        float nariz=smoothstep(.12,.0,vp.y)*smoothstep(-.43,-.36,vp.y);
        c+=mix(cor,quente,.35)*(risco(vp.x+.006,.014+.012*smoothstep(-.2,-.38,vp.y))*nariz*.20+risco(length(vec2(vp.x+.01,vp.y+.345)),.040)*.22)*rosto;
        float asa=risco(length(vec2((X-.088)*1.05,(vp.y+.385)*.95))-.045,fio*1.1)*smoothstep(.085,.115,X)*rosto;
        c+=cor*asa*.26;
        c=mix(c,cor*.03,.85*smoothstep(.026,.010,length(vec2((X-.050)*.7,vp.y+.432+.3*(X-.05))))*rosto);
        float a=some(vp);gl_FragColor=vec4(c*a,.86*a);}`, ATRIBUTOS];

    const PONTOS = [`${VERTICE}
    attribute vec3 p,n;uniform float px;varying vec4 c;${SOME}
    void main(){
        vec3 m=rot(giro*cabeca(p.y))*n;float X=abs(p.x);
        float borda=pow(1.-clamp(m.z,0.,1.),2.);
        float luz=pow(max(dot(m,normalize(vec3(-.26,.36,.90))),0.),2.6);
        float f=step(.2,p.z);
        float olho=smoothstep(1.15,.85,length(vec2((X-.292)/.152,(p.y-.012)/.066)))*f;
        float lb=p.y-linhaBoca(X);float boq=smoothstep(.2,.17,X)*f;
        float labio=smoothstep(.062,.045,lb)*smoothstep(-.082,-.066,lb)*boq;
        float vao=smoothstep(.016,.008,abs(lb))*boq;
        float onda=.5+.5*sin(p.y*9.-t*2.2);
        float b=.16+1.9*luz+.8*borda+.12*onda*onda*onda+labio*.35;
        b*=(1.-olho)*(1.-vao*smoothstep(.02,.15,boca))*step(-.05,m.z)*(1.-.8*cabelo(p));
        vec3 tom=mix(cor,quente,clamp(luz*.34+borda*.40+calor*.06*luz,0.,.7));
        c=vec4(tom*b*some(p),1.);
        gl_Position=tela(mexe(p)+vec3(0.,0.,.03));gl_PointSize=(1.55+1.15*luz+1.2*borda)*max(px,.62)*1.12;}`,
    `precision mediump float;varying vec4 c;void main(){float r=length(gl_PointCoord-.5)*2.;gl_FragColor=vec4(c.rgb*smoothstep(1.,.25,r),0.);}`, ATRIBUTOS];

    const VEIOS = [`${VERTICE}
    attribute vec3 p;attribute vec2 d;varying vec3 c;${SOME}
    void main(){float pulso=pow(.5+.5*sin(d.x*5.5-t*3.2),10.);
        float b=(.02+.16*calor*calor*calor+pulso*(.08+.80*calor*calor*calor))*d.y*(1.-smoothstep(-1.15,-.95,p.y)*smoothstep(.32,.16,p.y));
        c=mix(cor,quente,.35+.6*pulso)*b*some(p);gl_Position=tela(mexe(p));}`,
    `precision mediump float;varying vec3 c;void main(){gl_FragColor=vec4(c,0.);}`, [["p", 3], ["d", 2]]];

    const FIOS = [`${VERTICE}
    attribute vec3 p;attribute vec2 d;varying vec3 c;
    void main(){
        // Brilho em faixa, como luz em cabelo liso, e um reflexo que escorre devagar.
        float faixa=exp(-pow(abs(p.y-.74)/.13,2.))*.62+exp(-pow(abs(p.y+.35)/.4,2.))*.16;
        float corre=pow(.5+.5*sin(d.x*1.3-t*.9),8.);
        float b=(.13+.5*faixa+corre*(.22+.4*calor+.3*nivel))*d.y*smoothstep(-2.05,-.9,p.y)*smoothstep(-1.05,.0,p.z+.25*step(p.y,.2));
        vec3 q=p;q.x+=sin(t*.7+d.x+p.y*2.)*.012*smoothstep(-.3,-1.6,p.y);
        c=mix(cor,quente,clamp(faixa*.55+corre*.4,0.,.9))*b*(1.-.45*perto);gl_Position=tela(mexe(q)+vec3(0.,0.,.02));}`,
    `precision mediump float;varying vec3 c;void main(){gl_FragColor=vec4(c,0.);}`, [["p", 3], ["d", 2]]];

    const PELE_ROBO = [VERTICE_PELE, `${COMUM}${TRACOS}${SOME}
    varying vec3 vp,vn;
    // Estudio: uma caixa de luz clara no alto a esquerda, contraluz vermelha dos dois lados.
    float contorno;
    float X_(vec3 n){return abs(n.x);}
    vec3 estudio(vec3 n,vec3 base,float polido){
        vec3 r=reflect(vec3(0.,0.,-1.),n);
        float chave=max(dot(n,normalize(vec3(-.32,.42,.85)))*.78+.22,0.);
        float caixa=smoothstep(.55,.95,dot(r,normalize(vec3(-.55,.66,.52))));
        float faixa=smoothstep(.80,.97,dot(r,normalize(vec3(.62,.35,.70))));
        float contra=pow(1.-clamp(n.z,0.,1.),2.4);
        vec3 c=base*(chave*chave*vec3(.96,.92,.93)*.92+cor*(.05+.12*max(-n.y,0.)+.16*smoothstep(.2,.9,X_(n))));
        c+=polido*(caixa*vec3(1.,.9,.86)*.55+faixa*mix(cor,vec3(1.),.35)*.30);
        c+=mix(cor,quente,.18)*contra*(.75+.45*abs(n.x))*(.8+.5*calor)*contorno;
        return c;}
    void main(){
        vec3 n=normalize(vn);float X=abs(vp.x),y=vp.y,lado=sign(vp.x);
        // no nariz e na boca o contraluz ficaria como um ferimento
        contorno=mix(1.,.12,smoothstep(.42,.30,X)*smoothstep(-1.0,-.85,y)*smoothstep(.75,.6,y)*step(.2,vp.z));
        vec3 louca=vec3(.80,.76,.77),grafite=vec3(.075,.045,.048);
        float luz=0.;
        // mascara do rosto: louca clara; o resto do cranio e grafite polido
        float m=pow(X/.60,3.)+pow(abs(y+.215)/.885,3.)-1.;
        float noRosto=smoothstep(.05,-.05,m)*step(0.,vp.z)*step(-1.09,y);
        float emenda=risco(m,.075)*step(.0,vp.z)*step(-1.09,y);
        vec3 c=mix(estudio(n,grafite,.75),estudio(n,louca,.42),noRosto);
        c*=1.-.85*emenda;
        float volta=atan(vp.x,y+.2);
        luz+=risco(m,.026)*step(.0,vp.z)*step(-1.09,y)*(.30+.35*calor+.9*pow(.5+.5*sin(abs(volta)*3.-t*3.),12.)*(.3+calor));
        // gomos do cranio
        float g=risco(abs(X-.24-.10*y),.007)*smoothstep(.70,.78,y);c*=1.-.8*g*(1.-noRosto);
        // orelhas: disco com aro de luz
        float re=length(vec2(y+.12,vp.z+.08));float noDisco=smoothstep(.672,.70,X)*step(-.35,y)*step(y,.12);
        c=mix(c,estudio(n,vec3(.11,.07,.07),.8),noDisco);
        luz+=noDisco*(risco(re-.098,.008)*1.1+risco(re,.03)*.5);
        // pescoco em gomos e a gola
        float noPesc=smoothstep(-1.03,-1.09,y)*smoothstep(-1.68,-1.56,y+.05*X)*step(.0,1.);
        float gomo=fract((y+.05*vp.z)*11.);
        vec3 tubo=estudio(normalize(n+vec3(0.,(gomo-.5)*1.1,0.)),grafite*1.5,.55)*(.45+.55*smoothstep(0.,.18,gomo)*smoothstep(1.,.82,gomo));
        c=mix(c,tubo,noPesc);
        float gola=y+1.70-.05*X-.10*smoothstep(.28,.0,X)*-1.;
        float noOmbro=smoothstep(.012,-.012,gola);
        c=mix(c,estudio(n,louca*.92,.42),noOmbro);
        c*=1.-.8*risco(gola,.02);
        luz+=risco(gola,.007)*(.45+.5*calor)*step(-1.9,y);
        float ombro=risco(X-.80-.12*(y+1.9),.008)*noOmbro;c*=1.-.8*ombro;
        float centro=risco(vp.x,.006)*noOmbro*step(0.,vp.z);c*=1.-.75*centro;

        float rosto=step(.2,vp.z);
        // visor: vidro escuro de lado a lado, com dois olhos de luz por tras
        vec2 vq=vec2(X/.615,(y-.005-.05*X*X)/.185);
        float vf=pow(vq.x,4.)+pow(abs(vq.y),2.6)-1.;
        float noVisor=smoothstep(.06,-.06,vf)*step(0.,vp.z);
        vec3 r=reflect(vec3(0.,0.,-1.),n);
        vec3 vidro=vec3(.020,.008,.010)+cor*.07*smoothstep(.9,.0,abs(vq.y))+vec3(1.,.86,.84)*.22*smoothstep(.15,.75,vq.y+.45*vp.x)*smoothstep(1.,.5,vq.y);
        vidro+=mix(cor,quente,.2)*.55*pow(1.-clamp(n.z,0.,1.),2.2);
        c*=1.-.8*risco(vf-.10,.10)*step(0.,vp.z);
        c=mix(c,vidro,noVisor);
        vec2 q=vec2(X-.262,y+.004)-vec2(olhar.x*lado*1.5,olhar.y*1.4);
        float ab=clamp(abre,0.,1.1);
        q.y+=1.3*q.x*q.x;
        float alt=.009+.050*ab;
        vec2 e=vec2(.098,alt*1.12);float kk=length(q/e);float d=(kk-1.)*min(e.x,e.y)*.9;
        float dentro=smoothstep(.006,-.006,d);
        luz+=noVisor*(dentro*(.50+.42*smoothstep(.0,-.045,d))+.30*smoothstep(.0,.6,ab)*exp(-max(d,0.)/.030)*(1.-dentro));
        // boca: um fio de luz em sorriso leve que ondula com a voz
        float lb=-.672+.75*X*X,yb=y-lb,meia=.150+.05*boca,fim=smoothstep(meia,meia*.62,X)*rosto;
        float env=pow(clamp(1.-pow(X/.200,2.),0.,1.),1.3)*boca;
        float o1=env*.046*sin(vp.x*48.-t*11.)*(.65+.35*sin(vp.x*13.+t*5.));
        float o2=env*.034*sin(vp.x*31.+t*8.+1.);
        float fino=max(.0065,pena*.9);
        c*=1.-.35*risco(yb,.030+.05*env)*fim;
        luz+=fim*(risco(yb-o1,fino)*(.75+.35*calor)+risco(yb-o2,fino)*.55*smoothstep(.05,.3,boca)+risco(yb,.035+.045*env)*(.10+.30*boca)*(1.-.6*perto));
        // fio de luz na testa: a luz de estado
        luz+=risco(vp.x,.0055)*smoothstep(.30,.36,y)*smoothstep(.60,.52,y)*rosto*(.55+.6*calor*(.6+.4*sin(t*4.)));
        vec3 tom=mix(cor,quente,.40+.45*noVisor);c=mix(c,tom,min(luz*.6,.85))+tom*luz*.62;
        float a=some(vp);gl_FragColor=vec4(min(c,1.)*a,a);}`, ATRIBUTOS];

    window.FiguraKora = Figura;
})();
