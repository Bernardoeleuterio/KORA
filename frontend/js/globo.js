// O centro da tela: o globo de neuronios da KORA, desenhado em WebGL. Tem os mesmos encaixes do OrbeVisualizer
// (visualizer.js), que continua aqui: abrir a pagina com ?figura=holograma volta para ele.
const GloboKora = (() => {
    // CAMPO: quanto de tela ha em volta do globo, em raios, para a luz nao ser cortada. LONGE: distancia da camera.
    const CAMPO = 1.27, LONGE = 4.4;
    // A luz, o tom vizinho dos fios finos e o quase branco das faiscas.
    const COR = [[1, 0.30, 0.025], [1, 0.47, 0.09], [1, 0.84, 0.68]];

    // Um desenho, tres camadas: r = luz, g = luz quente (quase branca), b = desvio leve do tom.
    // R = distancia do meio do globo como a gente ve na tela (0 = meio, 1 = beira). As ondas andam por ela.
    const COMUM = `#version 300 es
precision highp float;precision highp sampler2D;
uniform float uT,uV,uL,uO,uP,uS,uX,uQ,uPx;uniform mat3 uB;uniform sampler2D uH;uniform vec2 uAp;
float eco(float x){return x>1.?0.:textureLod(uH,vec2(max(x,0.)*.98+.01,.5),0.).r;}
float falar(float R){return eco(R*.42);}
float ouvir(float R){return eco((1.-min(R,1.))*.42);}
vec4 ver(vec3 p,out float R){
    p=uB*(p+.013*uQ*sin(p.yzx*3.1+uT*vec3(.53,.41,.37)));R=length(p.xy);
    p*=1.+.012*sin(uT*.85)*uQ-.12*uO-.02*uP+uS*(.010+.055*falar(R)*R)+uO*.03*ouvir(R)+.02*uX;
    float s=${LONGE}/(${LONGE}-p.z);return vec4(p.xy*s,s,smoothstep(-1.,.95,p.z));}
`;
    const VFIO = COMUM + `
in vec2 q;in vec4 a0,a1,a2,a3;
out float vR,vLado,vMeia,vForca;flat out float vJ;
vec3 curva(float t){float u=1.-t;return a0.xyz*u*u*u+a1.xyz*3.*u*u*t+a2.xyz*3.*u*t*t+a3.xyz*t*t*t;}
void main(){
    float t=q.x,R,R2;vec4 A=ver(curva(t),R),B=ver(curva(t+(t>.5?-.02:.02)),R2);
    vec2 d=(B.xy-A.xy)*(t>.5?-1.:1.);d/=max(length(d),1e-5);
    float w=a0.w*uPx/300.*mix(.75,1.2,A.w),meia=max(w,.62),ext=meia*2.2+.5;
    gl_Position=vec4((A.xy+vec2(-d.y,d.x)*q.y*ext/uPx)/${CAMPO},0.,1.);
    vR=R;vLado=q.y*ext;vMeia=meia;vJ=a1.w;
    // frente viva, fundo apagado; a beira do globo se fecha num contorno
    vForca=min(1.,w/.62)*mix(.10,1.05,A.w*A.w)*(1.+.55*smoothstep(.86,1.,length(A.xy)));
}`;
    const FFIO = COMUM + `
in float vR,vLado,vMeia,vForca;flat in float vJ;out vec4 cor;
void main(){
    float corpo=exp(-vLado*vLado/(vMeia*vMeia)),R=vR,calma=1.-uO-uP-uS,quente=0.;
    float luz=(.25+.32*vJ*vJ)*(calma*(1.+.10*sin(uT*.85))+uP*.42+uS*(.80+.35*uL)+uO*mix(1.5,.22,smoothstep(.1,.95,R)));
    // ouvindo: aneis de luz fecham da beira para o meio, mais fortes com o volume
    float o=ouvir(R),anel=pow(.5+.5*sin(6.2832*(R*1.35+uT*.80)),7.);
    luz+=uO*(o*.75+anel*(.75+.9*uL))*(1.1-.35*R);quente+=uO*(o*o*.45+anel*(.30+.40*uL))*(1.-.7*R);
    // falando: ondas abrem do meio para a beira; so a luz muda, o fio continua fino
    float f=falar(R);luz+=uS*f*.95;quente+=uS*f*f*.38;
    luz+=uX*.3;
    cor=vec4(luz*corpo*vForca,quente*corpo*min(1.,vForca),luz*corpo*vForca*.62,1.);
}`;
    const VPONTO = COMUM + `
in vec4 a0,a1;out float vL,vH,vT,vTom;flat out float vTipo;
void main(){
    float R,tipo=a0.w,calma=1.-uO-uP-uS;vec4 A=ver(a0.xyz,R);
    float ap=tipo>1.5&&uAp.x==a1.x?uAp.y:0.,base=tipo>1.5?8.2:tipo>.5?10.2:5.6;
    float t=base*a1.z*uPx/300.*mix(.75,1.2,A.w)*(1.+.9*ap);t=max(t,tipo>1.5?5.5:tipo>.5?6.:3.2);
    gl_Position=vec4(A.xy/${CAMPO},0.,1.);gl_PointSize=t+1.;vT=t;vTipo=tipo;vTom=tipo>1.5?.35:fract(a1.y*9.7);
    float pisca=.85+.15*sin(uT*(.6+a1.y)+a1.y*40.),o=ouvir(R),f=falar(R);
    vL=(tipo>1.5?2.4:tipo>.5?1.9:1.6)*(calma*pisca+uO*(mix(.75,.25,R)+1.2*o)+uP*.48+uS*(.75+1.3*f))+uX*.4+ap*2.;
    vH=(tipo>1.5?.42:0.)*(1.-.4*uP)+step(.5,tipo)*(uS*f*.6+uO*o*.35)+ap*1.6;
    float k=mix(.20,1.,A.w*A.w);k=max(k,ap*.8);vL*=k;vH*=k;
}`;
    const FPONTO = COMUM + `
in float vL,vH,vT,vTom;flat in float vTipo;out vec4 cor;
void main(){
    float d=length(gl_PointCoord-.5)*(vT+1.),m=vT*.5,g;
    if(vTipo>.5&&vTipo<1.5){float n=m*.36;g=smoothstep(n+.6,n-.6,d)*1.25+smoothstep(1.05,.25,abs(d-m*.80))*.55;}
    else g=smoothstep(m*.66+.7,m*.66-.7,d);
    cor=vec4(vL*g,vH*g,vL*g*vTom,1.);
}`;
    // Impulsos: faiscas pequenas que correm pelos fios, com um rastro curto.
    const VFAISCA = COMUM + `
in vec4 a0;out float vL,vT;
void main(){
    float R;vec4 A=ver(a0.xyz,R);float c=a0.w-floor(a0.w),forca=floor(a0.w)/100.;
    float t=max(mix(1.5,3.9,c*c)*uPx/300.*mix(.8,1.2,A.w),1.6);gl_Position=vec4(A.xy/${CAMPO},0.,1.);gl_PointSize=t+1.;vT=t;
    vL=forca*mix(.03,.75,c*c)*mix(.18,1.,A.w*A.w);
}`;
    const FFAISCA = COMUM + `
in float vL,vT;out vec4 cor;
void main(){float d=length(gl_PointCoord-.5)*(vT+1.),g=smoothstep(vT*.5+.5,vT*.5-1.2,d);cor=vec4(vL*g*1.1,vL*g*1.5,vL*g*.5,1.);}`;
    const VTELA = `#version 300 es
in vec2 q;void main(){gl_Position=vec4(q,0.,1.);}`;
    const FTELA = `#version 300 es
precision highp float;precision highp sampler2D;
uniform sampler2D uGlobo;uniform vec3 uCor,uTom,uQuente;uniform float uLado,uL,uP,uS,uSurgir;out vec4 saida;
float graos(vec2 p){return fract(52.9829189*fract(dot(p,vec2(.06711056,.00583715))));}
void main(){
    vec2 u=gl_FragCoord.xy/uLado,p=(u-.5)*${2 * CAMPO},k=1.-smoothstep(vec2(1.10),vec2(${CAMPO}),abs(p));float m=k.x*k.y,r=length(p);
    vec3 f=textureLod(uGlobo,u,0.).rgb;
    f+=(textureLod(uGlobo,u,1.7).rgb*.16+textureLod(uGlobo,u,3.).rgb*.22+textureLod(uGlobo,u,4.2).rgb*.22+textureLod(uGlobo,u,5.6).rgb*.22)*m;
    vec3 c=mix(uCor,uTom,clamp(f.b/max(f.r,.001)*1.1,0.,1.))*(1.-exp(-f.r*1.35));
    c=mix(c,uQuente,1.-exp(-f.g*1.15));
    // um sopro de luz dentro do globo, para a esfera ter corpo
    c+=uCor*(.020+.05*uS*uL+.02*uP)*smoothstep(1.06,.2,r);
    c=max(c+(graos(gl_FragCoord.xy)-.5)/220.*m,0.)*uSurgir;
    // so a luz cobre o que esta atras: o preto do globo e transparente
    saida=vec4(c,max(c.r,max(c.g,c.b)));
}`;

    // Volume de mentira com cara de fala, para quando ninguem mede o de verdade.
    function falaSimulada(t) {
        const frase = Math.min(1, Math.max(0, 1.7 * Math.sin(t * 0.9) + 1.25));
        const silaba = Math.pow(Math.abs(Math.sin(t * 7.1 + 1.3 * Math.sin(t * 2.3))), 1.4);
        const forca = 0.55 + 0.45 * Math.sin(t * 3.1 + 2 * Math.sin(t * 1.1));
        return Math.min(1, frase * (0.12 + 0.95 * silaba * forca));
    }

    // Tudo o que fala com a placa de video. Se o navegador nao tiver WebGL, o construtor falha e entram as fotos.
    class Pintura {
        static SEGMENTOS = 14;
        static FAISCAS = 64;
        static RASTRO = 30;
        static PASSO = 0.0068;

        constructor(tela) {
            const gl = tela.getContext("webgl2", { antialias: false, premultipliedAlpha: true, powerPreference: "high-performance" });
            if (!gl) throw new Error("sem WebGL2");
            this.gl = gl;
            this.tela = tela;
            this.meia = Boolean(gl.getExtension("EXT_color_buffer_float"));
            const daMalha = ["uT", "uV", "uL", "uO", "uP", "uS", "uX", "uQ", "uPx", "uB", "uH", "uAp"];
            this.pFio = this._programa(VFIO, FFIO, daMalha);
            this.pPonto = this._programa(VPONTO, FPONTO, daMalha);
            this.pFaisca = this._programa(VFAISCA, FFAISCA, daMalha);
            this.pTela = this._programa(VTELA, FTELA, ["uGlobo", "uCor", "uTom", "uQuente", "uLado", "uL", "uP", "uS", "uSurgir"]);

            const fita = [];
            for (let i = 0; i <= Pintura.SEGMENTOS; i++) fita.push(i / Pintura.SEGMENTOS, -1, i / Pintura.SEGMENTOS, 1);
            this.fita = this._guardar(new Float32Array(fita));
            [this.vFio, this.vPonto, this.vFaisca, this.vTela] = [0, 1, 2, 3].map(() => gl.createVertexArray());
            this.dadosFaisca = new Float32Array(Pintura.FAISCAS * Pintura.RASTRO * 4);
            this.bFaisca = this._guardar(this.dadosFaisca, gl.DYNAMIC_DRAW);
            gl.bindVertexArray(this.vFaisca);
            this._ligar(this.pFaisca, "a0", 4, 4, 0);
            gl.bindVertexArray(this.vTela);
            this._guardar(new Float32Array([-1, -1, 3, -1, -1, 3]));
            this._ligar(this.pTela, "q", 2, 2, 0);
            gl.bindVertexArray(null);

            // O eco guarda os ultimos 2 s de volume: e ele que faz a onda andar pelo globo.
            this.texEco = this._textura(gl.LINEAR);
            gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, 128, 1, 0, gl.RED, gl.UNSIGNED_BYTE, null);
            this.texGlobo = this._textura(gl.LINEAR_MIPMAP_LINEAR);
            this.quadro = gl.createFramebuffer();
            this.lado = 0;
            this.faiscas = Array.from({ length: Pintura.FAISCAS }, () => (
                { fio: -1, x: 0, vai: true, luz: 0, sobra: 0, n: 0, ritmo: 0.75 + 0.5 * Math.random(), trilha: new Float32Array(Pintura.RASTRO * 3) }
            ));
            this.quantas = 0;
        }

        _programa(vertice, fragmento, nomes) {
            const gl = this.gl, p = gl.createProgram();
            for (const [tipo, fonte] of [[gl.VERTEX_SHADER, vertice], [gl.FRAGMENT_SHADER, fragmento]]) {
                const s = gl.createShader(tipo);
                gl.shaderSource(s, fonte);
                gl.compileShader(s);
                gl.attachShader(p, s);
            }
            gl.linkProgram(p);
            if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(`globo: ${gl.getProgramInfoLog(p)}`);
            return { p, u: Object.fromEntries(nomes.map((nome) => [nome, gl.getUniformLocation(p, nome)])) };
        }

        _guardar(dados, uso = this.gl.STATIC_DRAW) {
            const b = this.gl.createBuffer();
            this.gl.bindBuffer(this.gl.ARRAY_BUFFER, b);
            this.gl.bufferData(this.gl.ARRAY_BUFFER, dados, uso);
            return b;
        }

        _ligar({ p }, nome, n, passo, em, porPeca = 0) {
            const gl = this.gl, l = gl.getAttribLocation(p, nome);
            if (l < 0) return;
            gl.enableVertexAttribArray(l);
            gl.vertexAttribPointer(l, n, gl.FLOAT, false, passo * 4, em * 4);
            gl.vertexAttribDivisor(l, porPeca);
        }

        _textura(menor) {
            const gl = this.gl, t = gl.createTexture();
            gl.bindTexture(gl.TEXTURE_2D, t);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, menor);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
            return t;
        }

        trocarMalha(malha) {
            const gl = this.gl;
            this.malha = malha;
            this.velhos?.forEach((b) => gl.deleteBuffer(b));
            gl.bindVertexArray(this.vFio);
            gl.bindBuffer(gl.ARRAY_BUFFER, this.fita);
            this._ligar(this.pFio, "q", 2, 2, 0);
            const fios = this._guardar(malha.fios);
            for (let i = 0; i < 4; i++) this._ligar(this.pFio, `a${i}`, 4, 16, i * 4, 1);
            gl.bindVertexArray(this.vPonto);
            const pontos = this._guardar(malha.pontos);
            this._ligar(this.pPonto, "a0", 4, 8, 0);
            this._ligar(this.pPonto, "a1", 4, 8, 4);
            gl.bindVertexArray(null);
            this.velhos = [fios, pontos];
            this.faiscas.forEach((f) => (f.fio = -1));
        }

        // Cada faisca anda por um fio ate o ponto do fim e segue por outro fio que sai dali: um caminho de verdade na malha.
        _correr(dt, { ouvindo, pensando, falando }) {
            const { linhas, nos } = this.malha, { RASTRO, PASSO } = Pintura, calma = 1 - ouvindo - falando - pensando, dados = this.dadosFaisca;
            const sortear = (lista) => lista[Math.floor(Math.random() * lista.length)];
            this.quantas = 0;
            this.faiscas.forEach((f, i) => {
                const alvo = Math.max(pensando, i < 7 ? 0.55 * calma : 0);
                f.luz += (alvo - f.luz) * Math.min(1, dt * 4);
                if (f.luz < 0.03) {
                    f.fio = -1;
                    return;
                }
                if (f.fio < 0) Object.assign(f, { fio: Math.floor(Math.random() * linhas.length), vai: Math.random() < 0.5, x: 0, n: 0, sobra: 0 });
                // Em passos iguais, para o rastro ficar liso em qualquer velocidade.
                f.sobra += dt * f.ritmo * (0.22 + 0.62 * pensando);
                for (let voltas = 0; f.sobra >= PASSO && voltas < 14; voltas++) {
                    f.sobra -= PASSO;
                    let linha = linhas[f.fio];
                    f.x += PASSO / linha.L;
                    if (f.x >= 1) {
                        const no = nos[f.vai ? linha.b : linha.a], saidas = no.fios.filter((fio) => fio !== f.fio);
                        if (saidas.length) f.fio = sortear(saidas);
                        linha = linhas[f.fio];
                        f.vai = linha.a === no.i;
                        f.x = 0;
                    }
                    const t = f.vai ? f.x : 1 - f.x, u = 1 - t, [a, b, c, d] = linha.P;
                    const pesos = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t];
                    f.trilha.copyWithin(3, 0);
                    for (let e = 0; e < 3; e++) f.trilha[e] = a[e] * pesos[0] + b[e] * pesos[1] + c[e] * pesos[2] + d[e] * pesos[3];
                    f.n = Math.min(RASTRO, f.n + 1);
                }
                for (let j = 0; j < f.n; j++) {
                    const o = this.quantas++ * 4;
                    for (let e = 0; e < 3; e++) dados[o + e] = f.trilha[j * 3 + e];
                    dados[o + 3] = Math.floor(f.luz * 100) + 0.99 * (1 - j / RASTRO);
                }
            });
        }

        _redimensionar(lado) {
            const gl = this.gl;
            this.lado = lado;
            gl.bindTexture(gl.TEXTURE_2D, this.texGlobo);
            if (this.meia) gl.texImage2D(gl.TEXTURE_2D, 0, gl.R11F_G11F_B10F, lado, lado, 0, gl.RGB, gl.HALF_FLOAT, null);
            else gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, lado, lado, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
            gl.bindFramebuffer(gl.FRAMEBUFFER, this.quadro);
            gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.texGlobo, 0);
        }

        // g: a situacao do globo (ver GloboKora._animar).
        desenhar(g, dt) {
            const gl = this.gl, w = g.pesos, lado = this.tela.width;
            if (lado !== this.lado) this._redimensionar(lado);
            this._correr(dt, w);
            gl.bindBuffer(gl.ARRAY_BUFFER, this.bFaisca);
            if (this.quantas) gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.dadosFaisca, 0, this.quantas * 4);
            gl.activeTexture(gl.TEXTURE0);
            gl.bindTexture(gl.TEXTURE_2D, this.texEco);
            gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 128, 1, gl.RED, gl.UNSIGNED_BYTE, g.eco);

            gl.bindFramebuffer(gl.FRAMEBUFFER, this.quadro);
            gl.viewport(0, 0, lado, lado);
            gl.clearColor(0, 0, 0, 1);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.enable(gl.BLEND);
            gl.blendFunc(gl.ONE, gl.ONE);
            const vestir = ({ p, u }) => {
                gl.useProgram(p);
                const valores = { uT: g.relogio, uV: g.nivel, uL: g.lento, uO: w.ouvindo, uP: w.pensando, uS: w.falando, uX: g.extra, uQ: g.parado.matches ? 0.15 : 1, uPx: lado / (2 * CAMPO) };
                for (const nome in valores) gl.uniform1f(u[nome], valores[nome]);
                gl.uniform1i(u.uH, 0);
                gl.uniformMatrix3fv(u.uB, false, g.giro);
                gl.uniform2f(u.uAp, g.ultimoComodo, g.aceso);
            };
            vestir(this.pFio);
            gl.bindVertexArray(this.vFio);
            gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, (Pintura.SEGMENTOS + 1) * 2, this.malha.fios.length / 16);
            vestir(this.pPonto);
            gl.bindVertexArray(this.vPonto);
            gl.drawArrays(gl.POINTS, 0, this.malha.pontos.length / 8);
            if (this.quantas) {
                vestir(this.pFaisca);
                gl.bindVertexArray(this.vFaisca);
                // MAX: o rastro que se junta em um ponto nao vira clarao.
                gl.blendEquation(gl.MAX);
                gl.drawArrays(gl.POINTS, 0, this.quantas);
                gl.blendEquation(gl.FUNC_ADD);
            }
            gl.disable(gl.BLEND);

            gl.bindFramebuffer(gl.FRAMEBUFFER, null);
            gl.bindTexture(gl.TEXTURE_2D, this.texGlobo);
            gl.generateMipmap(gl.TEXTURE_2D);
            const { p, u } = this.pTela;
            gl.useProgram(p);
            gl.uniform1i(u.uGlobo, 0);
            [u.uCor, u.uTom, u.uQuente].forEach((lugar, i) => gl.uniform3fv(lugar, COR[i]));
            gl.uniform1f(u.uLado, lado);
            gl.uniform1f(u.uL, g.lento);
            gl.uniform1f(u.uP, w.pensando);
            gl.uniform1f(u.uS, w.falando);
            gl.uniform1f(u.uSurgir, g.surgir);
            gl.bindVertexArray(this.vTela);
            gl.drawArrays(gl.TRIANGLES, 0, 3);
        }
    }

    class Globo {
        static ESTADOS = ["ocioso", "ouvindo", "pensando", "falando"];

        // toque: o #orbe, que continua sendo o botao do centro. O globo e desenhado em outra tela, atras dele.
        constructor(toque) {
            this.toque = toque;
            this.palco = toque.parentElement;
            this.estado = "ocioso";
            this.pesos = { ouvindo: 0, pensando: 0, falando: 0 };
            this.nivel = this.lento = this.extra = this.relogio = this.ultimo = this.surgir = this.aceso = 0;
            this.eco = new Uint8Array(128);
            this.ecoResto = 0;
            this.volta = 0.4;
            this.giro = [1, 0, 0, 0, 1, 0, 0, 0, 1];
            this.comodo = this.ultimoComodo = -1;
            this.parado = matchMedia("(prefers-reduced-motion: reduce)");
            this.qualidade = 1;
            this.tempos = [];
            this.pastas = [];
            this.chave = null;

            this.nome = document.createElement("div");
            this.nome.className = "nome-comodo";
            this.nome.setAttribute("aria-hidden", "true");
            this.palco.append(this.nome);
            this._montar();
            this._ouvirToques();
            new ResizeObserver(() => this._ajustarTamanho()).observe(toque);
            this._ajustarTamanho();
            requestAnimationFrame((t) => this._animar(t));
        }

        setEstado(estado) {
            this.estado = Globo.ESTADOS.includes(estado) ? estado : "ocioso";
        }
        setAgenda() {} // O globo nao mostra a agenda: ela fica no painel "Hoje" e no alto da tela.
        setNivel(nivel) { this.nivelReal = nivel; }
        pulso() { this.extra = 1; }
        // As pastas do cofre, como vem do /painel: [{ nome, total }].
        setPastas(pastas) {
            this.pastas = MalhaDoGlobo.semPessoal(pastas);
            this.chave = JSON.stringify(this.pastas);
        }

        _montar() {
            const tela = document.createElement("canvas");
            tela.className = "globo";
            tela.setAttribute("aria-hidden", "true");
            try {
                this.pintura = new Pintura(tela);
            } catch (erro) {
                console.warn("Globo sem WebGL, com fotos no lugar:", erro);
                this._montarFotos();
                return;
            }
            this.tela = tela;
            this.palco.prepend(tela);
            // A placa pode reiniciar (o notebook acordou, por exemplo): o globo se monta de novo.
            tela.addEventListener("webglcontextlost", (evento) => {
                evento.preventDefault();
                this.pintura = null;
            });
            tela.addEventListener("webglcontextrestored", () => {
                this.pintura = new Pintura(tela);
                this.malha = null;
            });
        }

        // Sem WebGL: uma foto do globo por estado, que trocam devagar e clareiam com a voz.
        _montarFotos() {
            this.pintura = null;
            this.tela = document.createElement("div");
            this.tela.className = "globo globo-fotos";
            this.tela.setAttribute("aria-hidden", "true");
            this.fotos = Globo.ESTADOS.map((estado) => {
                const foto = new Image();
                foto.src = `globo/${estado}.webp`;
                foto.alt = "";
                this.tela.append(foto);
                return foto;
            });
            this.palco.prepend(this.tela);
        }

        _ajustarTamanho() {
            // Escondido por outra parte da tela, o tamanho e zero e nada e desenhado.
            const lado = Math.min(this.toque.clientWidth, this.toque.clientHeight);
            this.raio = lado * (innerWidth < 960 ? 0.475 : 0.458);
            this.lado = this.raio * 2 * CAMPO;
            this.tela.style.width = this.tela.style.height = `${this.lado}px`;
            this.tela.hidden = this.nome.hidden = !lado;
            this.mudouEm = performance.now();
        }

        // Mudar os pontos da tela a apaga: so logo antes de desenhar, e depois que o tamanho sossega.
        _ajustarPontos(agora) {
            const nitidez = Math.min(devicePixelRatio || 1, 2) * this.qualidade;
            const pontos = Math.max(16, Math.min(1600, Math.round(this.lado * nitidez)));
            if (pontos === this.tela.width || (this.malha && agora - this.mudouEm < 120)) return;
            this.tela.width = this.tela.height = pontos;
        }

        _animar(agora) {
            requestAnimationFrame((t) => this._animar(t));
            const real = Math.min((agora - this.ultimo) / 1000, 1), passo = Math.min(real, 0.05);
            this.ultimo = agora;
            if (document.hidden || !this.lado || (!this.pintura && !this.fotos)) return;
            this._ajustarQualidade(real);
            const w = this.pesos, quieto = this.parado.matches, ritmo = quieto ? 0.12 : 1;
            this.relogio += passo * ritmo;
            for (const nome in w) w[nome] += ((this.estado === nome ? 1 : 0) - w[nome]) * (1 - Math.exp(-real * 3.4));
            this.extra *= Math.exp(-passo * 4);
            this._ouvirVolume(agora / 1000, passo, quieto);
            this.aceso += ((this.comodo >= 0 ? 1 : 0) - this.aceso) * 0.2;
            if (this.comodo >= 0) this.ultimoComodo = this.comodo;
            this.volta += passo * ritmo * (0.085 + 0.08 * w.pensando + 0.05 * w.falando - 0.03 * w.ouvindo) * (1 - 0.95 * this.aceso);
            const tomba = 0.30 + 0.05 * Math.sin(this.relogio * 0.23) * (quieto ? 0.2 : 1);
            const [cx, sx, cy, sy] = [Math.cos(tomba), Math.sin(tomba), Math.cos(this.volta), Math.sin(this.volta)];
            this.giro = [cy, sx * sy, -cx * sy, 0, cx, sx, sy, -sx * cy, cx * cy];

            if (this.fotos) {
                this.fotos.forEach((foto, i) => (foto.style.opacity = Globo.ESTADOS[i] === this.estado ? 1 : 0));
                this.tela.style.filter = `brightness(${(1 + 0.45 * this.nivel).toFixed(3)})`;
                return;
            }
            // Espera um pouco pela contagem do /painel, para nao tecer duas vezes ao abrir.
            this.inicio ??= agora;
            if (this.chave === null && agora - this.inicio > 1500) this.chave = "[]";
            if (this.chave === null) return;
            // Outra contagem, outra malha: a troca acontece com o globo apagado, sem pulo.
            const troca = !this.malha || this.malha.chave !== this.chave;
            this.surgir = Math.max(0, Math.min(1, this.surgir + (troca ? -passo * 5 : passo * 2.2)));
            if (troca && !this.surgir) {
                this.malha = { ...MalhaDoGlobo.tecer(this.pastas), chave: this.chave };
                this.pintura.trocarMalha(this.malha);
                this.escolher(-1);
            }
            if (!this.malha) return;
            this._ajustarPontos(agora);
            this.pintura.desenhar(this, passo * ritmo);
            this._mostrarNome();
        }

        // `medir`, se houver, devolve o volume de verdade (0 a 1) ou null (ver volume.js). Sem ele, uma fala de mentira.
        _ouvirVolume(t, passo, quieto) {
            const comVoz = this.estado === "falando" || this.estado === "ouvindo";
            const medido = comVoz ? this.medir?.(this.estado) ?? this.nivelReal : 0;
            const alvo = medido ?? (this.estado === "falando" ? falaSimulada(t) : 0.7 * falaSimulada(t + 40));
            // Com "reduzir movimento", a luz acompanha a voz devagar, sem piscar.
            if (quieto) this.nivel += (alvo * 0.5 - this.nivel) * Math.min(1, passo * 1.6);
            else this.nivel += (alvo - this.nivel) * Math.min(1, passo * (alvo > this.nivel ? 22 : 10));
            this.lento += (this.nivel - this.lento) * Math.min(1, passo * 3);
            this.ecoResto += passo * 64;
            while (this.ecoResto >= 1) {
                this.ecoResto--;
                this.eco.copyWithin(1, 0);
                this.eco[0] = this.nivel * 255;
            }
        }

        // Se o aparelho nao da conta, a imagem perde nitidez antes de perder movimento.
        _ajustarQualidade(real) {
            if (real > 0.2) return;
            this.tempos.push(real);
            if (this.tempos.length < 45) return;
            const meio = this.tempos.sort((a, b) => a - b)[22];
            this.tempos = [];
            if (meio <= 0.0215 || this.qualidade <= 0.45) return;
            this.qualidade = Math.max(0.45, this.qualidade * 0.86);
        }

        // Onde o comodo aparece, em pixels a partir do canto do palco. z > 0: na frente do globo.
        _onde([px, py, pz]) {
            const g = this.giro, x = g[0] * px + g[3] * py + g[6] * pz, y = g[1] * px + g[4] * py + g[7] * pz, z = g[2] * px + g[5] * py + g[8] * pz;
            const s = (LONGE / (LONGE - z)) * (1 - 0.12 * this.pesos.ouvindo) * this.raio;
            return { x: this.palco.clientWidth / 2 + x * s, y: this.palco.clientHeight / 2 - y * s, z };
        }

        // O comodo perto do mouse ou do dedo; os da frente ganham dos de tras.
        _perto({ clientX, clientY }, alcance) {
            const canto = this.palco.getBoundingClientRect();
            let achado = -1, menor = 1;
            this.malha?.salas.forEach(({ p }, i) => {
                const { x, y, z } = this._onde(p), d = Math.hypot(canto.left + x - clientX, canto.top + y - clientY) / alcance + (z < 0 ? 0.35 : 0);
                if (d < menor) [menor, achado] = [d, i];
            });
            return achado;
        }

        escolher(comodo) {
            this.comodo = comodo;
            if (comodo < 0) this.nome.classList.remove("visivel");
        }

        _mostrarNome() {
            if (this.comodo < 0) return;
            const { nome, p } = this.malha.salas[this.comodo], { x, y } = this._onde(p);
            if (this.nome.textContent !== nome) this.nome.textContent = nome;
            this.nome.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, 18px)`;
            this.nome.classList.add("visivel");
        }

        // Com o mouse, o nome aparece ao passar e o clique continua sendo o do centro. Com o dedo, tocar bem em
        // cima de um comodo, com ela parada, mostra o nome; em qualquer outro lugar, o toque fala com a KORA.
        _ouvirToques() {
            const { toque } = this;
            let some = null, tocouNoComodo = false;
            toque.addEventListener("pointermove", (e) => e.pointerType === "mouse" && this.escolher(this._perto(e, 34)));
            toque.addEventListener("pointerleave", (e) => e.pointerType === "mouse" && this.escolher(-1));
            toque.addEventListener("pointerdown", () => (tocouNoComodo = false));
            toque.addEventListener("pointerup", (e) => {
                if (e.pointerType === "mouse" || this.estado !== "ocioso" || !this._foraDoMeio(e)) return;
                const comodo = this._perto(e, 26);
                if (comodo < 0) return;
                tocouNoComodo = true;
                this.escolher(comodo);
                clearTimeout(some);
                some = setTimeout(() => this.escolher(-1), 3000);
            });
            // Registrado antes do clique de app.js, que e quem abre o microfone.
            toque.addEventListener("click", (e) => {
                if (tocouNoComodo) e.stopImmediatePropagation();
                tocouNoComodo = false;
            });
        }

        // O miolo do globo e sempre para falar, mesmo com um comodo passando na frente.
        _foraDoMeio({ clientX, clientY }) {
            const { left, top, width, height } = this.palco.getBoundingClientRect();
            return Math.hypot(clientX - left - width / 2, clientY - top - height / 2) > this.raio * 0.4;
        }
    }

    return Globo;
})();
