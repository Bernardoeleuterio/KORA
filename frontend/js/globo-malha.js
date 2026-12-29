// A malha do globo (ver globo.js): onde fica cada ponto e por onde passa cada fio. So contas, sem tela.
// Cada ponto com aro e uma nota, cada comodo (pasta do cofre) e um ponto redondo um pouco mais vivo, e os
// pontos lisos sao so tecido, para o globo ficar cheio mesmo com poucas notas. Os fios sao desenho: nao
// dizem que uma nota esta ligada a outra.
const MalhaDoGlobo = (() => {
    // Acima de MAX_NOTAS, os pontos mostram a proporcao entre os comodos, e nao uma nota cada.
    const MAX_NOTAS = 420, PONTOS = 940, MAX_SALAS = 24;

    // A pasta Pessoal ja nao sai do servidor (ver obsidian_tool.py). A tela barra de novo, por garantia.
    const limpo = (nome) => String(nome).normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().toLowerCase();
    const ehPessoal = (nome) => limpo(nome) === "pessoal";
    const semPessoal = (pastas) => (pastas || []).filter((pasta) => !ehPessoal(pasta.nome));

    const V = {
        soma: (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k],
        tam: (a) => Math.hypot(a[0], a[1], a[2]),
        raio: (a, r) => { const t = Math.hypot(a[0], a[1], a[2]) || 1; return [(a[0] / t) * r, (a[1] / t) * r, (a[2] / t) * r]; },
        dist: (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]),
        meio: (a, b, k) => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k],
    };
    // Raio dos dois pontos de controle para o fio acompanhar a casca da esfera em vez de cortar caminho.
    const arcoNaCasca = (L) => { const o = Math.asin(Math.min(0.999, L / 2)) * 2; return (1 - Math.cos(o / 2) / 4) / (0.75 * Math.cos(o / 6)); };
    function tecer(pastas) {
        let s = 20261; const sorte = () => ((s = (s * 16807) % 2147483647) / 2147483647), entre = (a, b) => a + (b - a) * sorte();
        const solto = () => { const z = entre(-1, 1), a = entre(0, 2 * Math.PI), r = Math.sqrt(1 - z * z); return [r * Math.cos(a), z, r * Math.sin(a)]; };
        const salas = semPessoal(pastas).filter((p) => p.total > 0).slice(0, MAX_SALAS).map((p) => ({ nome: p.nome, total: p.total }));
        const K = salas.length, todas = salas.reduce((a, p) => a + p.total, 0) || 1, corte = Math.min(1, MAX_NOTAS / todas);
        // comodos espalhados por igual na casca
        salas.forEach((p, i) => { const y = K > 1 ? 0.80 - (1.60 * i) / (K - 1) : 0.3, a = i * 2.39996 + 0.5, r = Math.sqrt(1 - y * y); p.p = V.raio([r * Math.cos(a), y, r * Math.sin(a)], 0.985); });
        const nos = [{ p: [0, 0, 0], tipo: 0, sala: -1, cam: 0, filhos: [] }];
        // Lista plana dos pontos ja postos: a conta de "quem esta mais longe" fica rapida ate no celular.
        const novos = [], postos = new Float32Array(3 * 1600); let feitos = 0; const por = (q) => { postos.set(q, feitos * 3); feitos++; return q; }; por(nos[0].p); salas.forEach((p) => por(p.p));
        const longeDe = (q, parar) => { let m = 81; for (let i = 0; i < feitos * 3; i += 3) { const x = q[0] - postos[i], y = q[1] - postos[i + 1], z = q[2] - postos[i + 2], d = x * x + y * y + z * z; if (d < m) { m = d; if (m <= parar) break; } } return m; };
        const melhor = (fazer, tentativas) => { let b, bd = -1; for (let i = 0; i < tentativas; i++) { const q = fazer(), d = longeDe(q, bd); if (d > bd) { bd = d; b = q; } } return por(b); };
        salas.forEach((p, i) => {
            novos.push({ p: p.p, tipo: 2, sala: i });
            const n = Math.max(1, Math.round(p.total * corte)), abre = Math.min(0.95, 0.30 + 0.085 * Math.sqrt(n));
            for (let k = 0; k < n; k++) novos.push({ p: melhor(() => V.raio(V.soma(p.p, solto(), abre * Math.sqrt(entre(0.06, 1)) * 1.05), entre(0.90, 1.0)), 5), tipo: 1, sala: i });
        });
        const vazios = Math.max(230, PONTOS - novos.length);
        for (let k = 0; k < vazios; k++) { const dentro = k % 5 === 0; novos.push({ p: melhor(() => V.raio(solto(), dentro ? entre(0.32, 0.82) : entre(0.93, 1.005)), 7), tipo: 0, sala: -1, dentro }); }
        // A malha: cada ponto se liga ao vizinho mais perto, sem raiz forte e sem virar estrela.
        const N = novos.length, X = new Float32Array(N * 3), M = new Float32Array(N).fill(99), falta = Int32Array.from(novos, (_, i) => i); let resta = N;
        novos.forEach((n, i) => X.set(n.p, i * 3));
        const olhar = (base) => {
            const [bx, by, bz] = base.p, extra = 0.06 * base.cam + (base.filhos.length > 2 ? 0.25 : 0); let j = -1, m = 98;
            for (let k = 0; k < resta; k++) { const i = falta[k], x = X[i * 3] - bx, y = X[i * 3 + 1] - by, z = X[i * 3 + 2] - bz, c = Math.sqrt(x * x + y * y + z * z) + extra; if (c < M[i]) { M[i] = c; novos[i].pai = base; } if (M[i] < m) { m = M[i]; j = k; } }
            return j;
        };
        let prox = olhar(nos[0]);
        while (prox >= 0) { const n = novos[falta[prox]]; falta[prox] = falta[--resta]; n.d = V.dist(n.p, n.pai.p); n.cam = n.pai.cam + n.d; n.filhos = []; n.pai.filhos.push(n); nos.push(n); prox = olhar(n); }
        nos.forEach((n, i) => { n.i = i; n.grau = n.filhos.length + (n.pai ? 1 : 0); n.fios = []; });
        const fios = [], linhas = [];
        const fio = (a, c, d, b, w) => { const k = linhas.length; linhas.push({ a: a.i, b: b.i, P: [a.p, c, d, b.p], L: V.dist(a.p, b.p) }); a.fios.push(k); b.fios.push(k); fios.push(...a.p, w, ...c, sorte(), ...d, 0, ...b.p, 0); };
        const casca = (q, a, b) => (V.tam(a) > 0.8 && V.tam(b) > 0.8 ? V.raio(q, (V.tam(a) + V.tam(b)) / 2) : q);
        for (const n of nos) if (n.pai) {
            const a = n.pai, L = n.d, reto = V.soma(n.p, a.p, -1), segue = n.filhos[0];
            const vem = a.pai ? V.raio(V.soma(a.p, a.pai.p, -1), L) : reto, vai = segue ? V.raio(V.soma(segue.p, n.p, -1), L) : reto, torto = (k) => V.raio(solto(), L * k);
            const t0 = V.soma(V.meio(reto, vem, 0.5), torto(0.36)), t1 = V.soma(V.meio(reto, vai, 0.5), torto(0.40));
            fio(a, casca(V.soma(a.p, t0, 0.38), a.p, n.p), casca(V.soma(n.p, t1, -0.38), a.p, n.p), n, entre(0.55, 0.85));
        }
        // Fios compridos, um a um e com poucas chegadas por ponto: cruzam o globo sem formar feixe nem no.
        const livre = () => { let n, t = 0; do { n = nos[1 + Math.floor(sorte() * (nos.length - 1))]; t++; } while (n.grau > 4 && t < 30); return n; };
        for (let k = 0; k < 210; k++) {
            const jeito = k % 5, porDentro = jeito === 0, min = porDentro ? 0.9 : jeito < 4 ? 0.28 : 0.75, max = porDentro ? 1.75 : jeito < 4 ? 0.80 : 1.45; let a, b, t = 0;
            do { a = livre(); b = livre(); t++; } while (t < 60 && (V.dist(a.p, b.p) < min || V.dist(a.p, b.p) > max || (!porDentro && (a.dentro || b.dentro))));
            a.grau++; b.grau++;
            const L = V.dist(a.p, b.p), r = porDentro ? null : arcoNaCasca(L), j = porDentro ? 0.58 : 0.30, dobra = (q) => { const x = V.soma(q, V.raio(solto(), L * j)); return r ? V.raio(x, r) : V.tam(x) > 1 ? V.raio(x, 1) : x; };
            fio(a, dobra(V.meio(a.p, b.p, 0.33)), dobra(V.meio(a.p, b.p, 0.67)), b, entre(0.45, 0.75));
        }
        const pontos = []; for (const n of nos) if (n.pai) pontos.push(...n.p, n.tipo, n.tipo === 2 ? n.sala : -1, sorte(), n.tipo === 1 ? entre(0.8, 1.2) : n.tipo === 2 ? 1 : entre(0.7, 1.15), 0);
        return { salas, nos, linhas, fios: new Float32Array(fios), pontos: new Float32Array(pontos) };
    }

    return { tecer, ehPessoal, semPessoal, MAX_NOTAS };
})();

if (typeof module !== "undefined") module.exports = MalhaDoGlobo;
