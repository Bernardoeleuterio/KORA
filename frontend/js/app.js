if ("serviceWorker" in navigator) {
    navigator.serviceWorker
        .register("sw.js")
        .catch((erro) => console.error("Falha ao registrar service worker:", erro));
}

const chat = document.getElementById("chat");
const formulario = document.getElementById("formulario-chat");
const campoMensagem = document.getElementById("campo-mensagem");
const botaoEnviar = formulario.querySelector("button[type=submit]");
const botaoMicrofone = document.getElementById("botao-microfone");
const botaoVoz = document.getElementById("botao-voz");
const statusConexao = document.getElementById("status-conexao");
const canvasOrbe = document.getElementById("orbe");
const orbe = new OrbeVisualizer(canvasOrbe);

// Token de acesso: pedido uma vez e guardado no navegador. Se o servidor nao
// exigir token (KORA_ACCESS_TOKEN nao configurado), o valor vazio e ignorado.
function obterTokenDeAcesso() {
    let token = window.localStorage.getItem("kora_token");
    if (token === null) {
        token = window.prompt("Token de acesso do KORA (deixe em branco se nao houver):") || "";
        window.localStorage.setItem("kora_token", token);
    }
    return token;
}

const tokenDeAcesso = obterTokenDeAcesso();

const CHAVE_RASCUNHO = "kora_rascunho";
const ESPERA_MAXIMA_MS = 15000;
const PRAZO_PONG_MS = 5000;
const INTERVALO_PING_MS = 20000;

let socket = null;
let conectado = false;
let tokenRecusado = false;
let tentativas = 0;
let idDoServidor = null;
let temporizadorReconexao = null;
let temporizadorPong = null;

// Mensagem ainda sem resposta: {id, mensagem, voz, falada, servidor}. `servidor` e o
// processo que a recebeu (null enquanto nao foi enviada).
let pendente = null;

// Conversa por voz: a ultima mensagem foi falada, entao o microfone reabre
// quando a KORA termina de falar.
let conversaPorVoz = false;
let mensagemFalada = false;

// Modo Silencioso: comeca desativado (sem audio) ate o usuario ligar a voz,
// evitando reproducao inesperada de audio (e possiveis bloqueios de autoplay
// do navegador) antes de uma interacao explicita.
let vozAtiva = false;

function atualizarBotaoVoz() {
    botaoVoz.textContent = vozAtiva ? "🔊" : "🔇";
    botaoVoz.classList.toggle("hud-botao-voz-ativa", vozAtiva);
    botaoVoz.title = vozAtiva
        ? "Voz ativada (clique para silenciar)"
        : "Modo silencioso (clique para ativar a voz)";
}

botaoVoz.addEventListener("click", () => {
    vozAtiva = !vozAtiva;
    if (vozAtiva) liberarAudio();
    else pararFala();
    atualizarBotaoVoz();
});

atualizarBotaoVoz();

// Fala da KORA, que chega frase por frase: {id, fila, tocando, comecou, completa}.
// `fila` guarda os audios (base64) ainda nao tocados. Fica null quando nao ha
// fala; pedaco que chega depois disso, ou de outra mensagem, e descartado.
let fala = null;

// Sempre o mesmo elemento: o Safari bloqueia play() fora de um toque, menos em
// um elemento que ja tenha tocado durante um toque (ver liberarAudio).
const audio = new Audio();
const SILENCIO =
    "data:audio/wav;base64,UklGRnQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YVAAAACA" +
    "gICA".repeat(26) + "gA==";

function liberarAudio() {
    audio.src = SILENCIO;
    audio.play().catch(() => {});
}

function atualizarOrbe() {
    const falando = fala !== null && fala.comecou;
    orbe.setEstado(falando ? "falando" : escutando ? "ouvindo" : pendente ? "pensando" : "ocioso");
    canvasOrbe.classList.toggle("hud-orbe-falando", falando);
    canvasOrbe.title = falando ? "Toque para interromper a fala" : "";
    canvasOrbe.setAttribute("aria-label", falando ? "Interromper a fala" : "KORA");
    canvasOrbe.tabIndex = falando ? 0 : -1;
}

function calar(id) {
    if (conectado) socket.send(JSON.stringify({ tipo: "calar", id }));
}

function pararFala() {
    if (fala) {
        // Se falta chegar alguma frase, o servidor ainda esta gerando.
        if (!fala.completa) calar(fala.id);
        fala = null;
        audio.pause();
        URL.revokeObjectURL(audio.src);
    }
    atualizarOrbe();
}

function receberFala({ id, audio: pedaco, fim }) {
    if (!fala || id !== fala.id) return;
    if (pedaco) fala.fila.push(pedaco);
    fala.completa = fim;
    if (!fala.tocando) tocarProximaFrase();
}

function tocarProximaFrase() {
    fala.tocando = fala.fila.length > 0;
    if (!fala.tocando) {
        // Sem `completa`, a proxima frase ainda esta a caminho e a fala continua.
        if (!fala.completa) return;
        const { comecou } = fala;
        pararFala();
        if (comecou && conversaPorVoz && vozAtiva && !document.hidden) abrirMicrofone();
        return;
    }
    const atual = fala;
    const bytes = Uint8Array.from(atob(fala.fila.shift()), (letra) => letra.charCodeAt(0));
    URL.revokeObjectURL(audio.src);
    audio.src = URL.createObjectURL(new Blob([bytes], { type: "audio/mpeg" }));
    fala.comecou = true;
    audio.play().catch((erro) => {
        // pause() durante o inicio tambem rejeita; so interessa se ainda e a fala atual.
        if (fala !== atual) return;
        console.error("Falha ao reproduzir audio:", erro);
        pararFala();
    });
    atualizarOrbe();
}

// A conexao caiu: toca o que ja chegou e encerra, porque o resto nao vem mais.
function encerrarRecebimentoDaFala() {
    if (fala) receberFala({ id: fala.id, audio: "", fim: true });
}

audio.addEventListener("ended", () => {
    if (fala && fala.tocando) tocarProximaFrase();
});
audio.addEventListener("error", () => {
    if (!fala || !fala.tocando) return;
    console.error("Falha no audio:", audio.error);
    pararFala();
});

canvasOrbe.addEventListener("click", pararFala);
canvasOrbe.addEventListener("keydown", (evento) => {
    if (evento.key === "Enter" || evento.key === " ") {
        evento.preventDefault();
        pararFala();
    }
});

// Entrada de voz (Web Speech API): suportada no Chrome/Edge (desktop e Android)
// via webkitSpeechRecognition. Sem suporte no Firefox e inconsistente no
// Safari/iOS — nesses casos o botao de microfone fica oculto e o chat
// continua funcionando normalmente por texto.
const ClasseReconhecimentoDeVoz = window.SpeechRecognition || window.webkitSpeechRecognition;
let reconhecimentoDeVoz = null;
let escutando = false;
let microfoneBloqueadoPermanentemente = false;

if (ClasseReconhecimentoDeVoz) {
    reconhecimentoDeVoz = new ClasseReconhecimentoDeVoz();
    reconhecimentoDeVoz.lang = "pt-BR";
    reconhecimentoDeVoz.interimResults = false;
    reconhecimentoDeVoz.maxAlternatives = 1;

    reconhecimentoDeVoz.addEventListener("start", () => {
        escutando = true;
        botaoMicrofone.classList.add("hud-botao-microfone-ativo");
        atualizarOrbe();
    });

    reconhecimentoDeVoz.addEventListener("result", (evento) => {
        const transcricao = evento.results[0][0].transcript;
        campoMensagem.value = transcricao;
        mensagemFalada = true;
        formulario.requestSubmit();
        mensagemFalada = false;
    });

    reconhecimentoDeVoz.addEventListener("end", () => {
        escutando = false;
        botaoMicrofone.classList.remove("hud-botao-microfone-ativo");
        atualizarOrbe();
    });

    reconhecimentoDeVoz.addEventListener("error", (evento) => {
        escutando = false;
        botaoMicrofone.classList.remove("hud-botao-microfone-ativo");

        if (evento.error === "not-allowed" || evento.error === "service-not-allowed") {
            // A permissao nao muda sozinha sem uma nova tentativa — desabilita
            // o botao em vez de deixar o usuario repetir o mesmo erro a cada
            // clique. reativarMicrofoneSePermitido() (abaixo) volta a habilitar
            // automaticamente assim que o usuario liberar o microfone nas
            // configuracoes do site, sem precisar recarregar a pagina.
            microfoneBloqueadoPermanentemente = true;
            botaoMicrofone.disabled = true;
            botaoMicrofone.title = "Permissao de microfone negada";
            adicionarMensagem(
                "Permissao de microfone negada. Libere o acesso ao microfone nas configuracoes do site " +
                    "(icone de cadeado, ao lado do endereco) — o botao volta a funcionar automaticamente.",
                "sistema"
            );
            return;
        }

        if (evento.error === "no-speech" || evento.error === "aborted") {
            // Casos benignos (silencio, cancelamento) — nao precisa poluir o chat.
            return;
        }

        adicionarMensagem(`Erro no reconhecimento de voz: ${evento.error}`, "sistema");
    });

    botaoMicrofone.addEventListener("click", () => {
        if (escutando) {
            reconhecimentoDeVoz.stop();
        } else {
            abrirMicrofone();
        }
    });

    // Reativa o microfone sozinho se o usuario liberar a permissao depois de
    // um erro "not-allowed", sem precisar recarregar a pagina. Nem todo
    // navegador suporta consultar a permissao de "microphone" (ex: Safari) —
    // falha em silencio nesse caso, o usuario ainda pode recarregar a pagina.
    if (navigator.permissions && navigator.permissions.query) {
        navigator.permissions
            .query({ name: "microphone" })
            .then((status) => {
                status.addEventListener("change", () => {
                    if (status.state === "granted" && microfoneBloqueadoPermanentemente) {
                        microfoneBloqueadoPermanentemente = false;
                        botaoMicrofone.title = "Falar";
                        atualizarEntrada();
                    }
                });
            })
            .catch(() => {});
    }
} else {
    botaoMicrofone.style.display = "none";
}

function abrirMicrofone() {
    if (!reconhecimentoDeVoz || escutando || pendente || microfoneBloqueadoPermanentemente) return;
    // Senao o microfone ouviria a propria KORA.
    pararFala();
    try {
        reconhecimentoDeVoz.start();
    } catch (erro) {
        // O navegador ainda esta encerrando a escuta anterior.
        console.warn("Microfone ocupado:", erro);
    }
}

function adicionarMensagem(texto, autor) {
    document.getElementById("boas-vindas")?.remove();
    const bolha = document.createElement("div");
    bolha.className = `mensagem mensagem-${autor}`;
    bolha.textContent = texto;
    chat.appendChild(bolha);
    chat.scrollTop = chat.scrollHeight;
    return bolha;
}

function adicionarResposta(dados) {
    const bolha = adicionarMensagem("", "kora");

    const texto = document.createElement("div");
    texto.className = "mensagem-texto";
    renderizarMarkdown(texto, dados.texto);
    bolha.appendChild(texto);

    if (dados.aviso) {
        const aviso = document.createElement("p");
        aviso.className = "aviso";
        aviso.textContent = dados.aviso;
        bolha.appendChild(aviso);
    }

    if (dados.acoes && dados.acoes.length) {
        const lista = document.createElement("ul");
        lista.className = "acoes";
        lista.setAttribute("aria-label", "O que a KORA usou");
        dados.acoes.forEach((acao) => {
            const temLink = acao.link && acao.link.startsWith("obsidian://");
            const item = document.createElement(temLink ? "a" : "span");
            item.className = "acao";
            item.textContent = `${acao.icone} ${acao.texto}`;
            if (temLink) {
                item.href = acao.link;
                item.title = "Abrir no Obsidian";
            }
            const linha = document.createElement("li");
            linha.appendChild(item);
            lista.appendChild(linha);
        });
        bolha.appendChild(lista);
    }

    // Mostra o comeco da resposta; ir direto ao fim esconderia as longas.
    chat.scrollTop = bolha.offsetTop - chat.offsetTop - 12;
}

// Da para escrever a qualquer momento, inclusive sem conexao; so o envio
// espera a resposta anterior.
function atualizarEntrada() {
    campoMensagem.disabled = tokenRecusado;
    botaoEnviar.disabled = tokenRecusado || pendente !== null;
    if (ClasseReconhecimentoDeVoz) {
        botaoMicrofone.disabled = tokenRecusado || pendente !== null || microfoneBloqueadoPermanentemente;
    }
}

function mostrarStatus(texto) {
    statusConexao.textContent = texto;
    statusConexao.hidden = !texto;
}

function concluirPendente() {
    pendente = null;
    atualizarEntrada();
    atualizarOrbe();
}

function enviarPendente() {
    if (!pendente || !conectado) return;
    if (pendente.servidor && pendente.servidor !== idDoServidor) {
        // O servidor reiniciou e esqueceu o que ja fez: reenviar poderia
        // repetir a acao (ex: criar o evento duas vezes).
        const { mensagem } = pendente;
        concluirPendente();
        if (!campoMensagem.value) campoMensagem.value = mensagem;
        adicionarMensagem(
            "A KORA reiniciou antes de responder. Confira se ela já fez o que você pediu antes de enviar de novo.",
            "sistema"
        );
        return;
    }
    pendente.servidor = idDoServidor;
    socket.send(JSON.stringify({ id: pendente.id, mensagem: pendente.mensagem, voz: pendente.voz, falada: pendente.falada }));
}

function conectar() {
    clearTimeout(temporizadorReconexao);
    clearTimeout(temporizadorPong);
    temporizadorPong = null;
    if (tokenRecusado) return;

    conectado = false;
    encerrarRecebimentoDaFala();
    // O plano gratuito do Render hiberna: a primeira conexao pode levar perto de um minuto.
    mostrarStatus(idDoServidor ? "Reconectando…" : "Acordando a KORA…");

    const protocolo = window.location.protocol === "https:" ? "wss" : "ws";
    const novo = new WebSocket(
        `${protocolo}://${window.location.host}/ws?token=${encodeURIComponent(tokenDeAcesso)}`
    );
    const anterior = socket;
    socket = novo;
    if (anterior) anterior.close();

    novo.addEventListener("message", (evento) => {
        if (novo === socket) receber(evento.data);
    });
    novo.addEventListener("close", (evento) => {
        if (novo !== socket) return;
        conectado = false;
        encerrarRecebimentoDaFala();
        if (evento.code === 1008) {
            tokenRecusado = true;
            window.localStorage.removeItem("kora_token");
            mostrarStatus("");
            adicionarMensagem("Token de acesso inválido. Recarregue a página para tentar de novo.", "sistema");
            concluirPendente();
            return;
        }
        mostrarStatus(idDoServidor ? "Reconectando…" : "Acordando a KORA…");
        const espera = Math.min(1000 * 2 ** tentativas, ESPERA_MAXIMA_MS);
        tentativas += 1;
        clearTimeout(temporizadorReconexao);
        temporizadorReconexao = setTimeout(conectar, espera);
    });
}

function receber(conteudo) {
    clearTimeout(temporizadorPong);
    temporizadorPong = null;

    const dados = JSON.parse(conteudo);
    if (dados.tipo === "ola") {
        conectado = true;
        tentativas = 0;
        idDoServidor = dados.servidor;
        mostrarStatus("");
        enviarPendente();
    } else if (dados.tipo === "resposta") {
        if (!pendente || dados.id !== pendente.id) return;
        if (pendente.voz && vozAtiva) {
            fala = { id: dados.id, fila: [], tocando: false, comecou: false, completa: false };
        } else if (pendente.voz) {
            calar(dados.id);
        }
        concluirPendente();
        adicionarResposta(dados);
        orbe.pulso();
    } else if (dados.tipo === "erro") {
        if (pendente && dados.id === pendente.id) concluirPendente();
        adicionarMensagem(`Erro: ${dados.mensagem}`, "sistema");
    } else if (dados.tipo === "fala") {
        receberFala(dados);
    } else if (dados.tipo === "aviso") {
        adicionarMensagem(dados.mensagem, "sistema");
    }
}

// Depois de o celular bloquear, o navegador pode mostrar como aberta uma
// conexao que ja morreu. So a resposta ao ping prova que ela funciona.
function verificarConexao() {
    if (tokenRecusado) return;
    if (!conectado) {
        if (socket.readyState !== WebSocket.CONNECTING) {
            tentativas = 0;
            conectar();
        }
        return;
    }
    if (temporizadorPong) return;
    socket.send(JSON.stringify({ tipo: "ping" }));
    temporizadorPong = setTimeout(conectar, PRAZO_PONG_MS);
}

document.addEventListener("visibilitychange", () => {
    if (!document.hidden) verificarConexao();
});
window.addEventListener("online", verificarConexao);
window.addEventListener("pageshow", (evento) => {
    if (evento.persisted) verificarConexao();
});
// So enquanto ha resposta ou fala a caminho: um ping constante impediria o Render de hibernar.
setInterval(() => {
    if ((pendente || (fala && !fala.completa)) && conectado && !document.hidden) verificarConexao();
}, INTERVALO_PING_MS);

function novoId() {
    // randomUUID so existe em https e localhost.
    return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function enviarMensagem(mensagem) {
    if (!mensagem || pendente || tokenRecusado) return false;
    pararFala();
    conversaPorVoz = mensagemFalada;
    adicionarMensagem(mensagem, "usuario");
    pendente = { id: novoId(), mensagem, voz: vozAtiva, falada: mensagemFalada, servidor: null };
    atualizarEntrada();
    atualizarOrbe();
    enviarPendente();
    return true;
}

function guardarRascunho() {
    window.sessionStorage.setItem(CHAVE_RASCUNHO, campoMensagem.value);
}

campoMensagem.addEventListener("input", guardarRascunho);

formulario.addEventListener("submit", (evento) => {
    evento.preventDefault();
    if (enviarMensagem(campoMensagem.value.trim())) {
        campoMensagem.value = "";
        guardarRascunho();
    }
});

chat.addEventListener("click", (evento) => {
    const sugestao = evento.target.closest("[data-mensagem]");
    if (sugestao) enviarMensagem(sugestao.dataset.mensagem);
});

campoMensagem.value = window.sessionStorage.getItem(CHAVE_RASCUNHO) || "";
atualizarEntrada();
atualizarOrbe();
conectar();
