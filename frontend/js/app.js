if ("serviceWorker" in navigator) {
    navigator.serviceWorker
        .register("sw.js", { updateViaCache: "none" })
        // O navegador demora a procurar uma versao nova sozinho, e a copia sem internet ficaria para tras.
        .then((registro) => navigator.onLine && registro.update())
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
const legenda = document.getElementById("legenda");

// O navegador pode bloquear o armazenamento, ou ele pode estar cheio: a tela segue sem ele.
function lerGuardado(area, chave) {
    try {
        return window[area].getItem(chave);
    } catch (erro) {
        console.warn("Armazenamento indisponivel:", erro);
        return null;
    }
}

function guardar(area, chave, valor) {
    try {
        if (valor === null) window[area].removeItem(chave);
        else window[area].setItem(chave, valor);
    } catch (erro) {
        console.warn("Armazenamento indisponivel:", erro);
    }
}

// Quem aparece no centro: "globo", "holograma" ou "robo". Abrir a pagina com ?figura=holograma troca e fica
// guardado; ?figura=globo volta. Para voltar para todos, troque o "globo" do fim de figuraEscolhida.
function figuraEscolhida() {
    const pedida = new URLSearchParams(window.location.search).get("figura");
    if (["globo", "holograma", "robo"].includes(pedida)) guardar("localStorage", "kora_centro", pedida);
    return lerGuardado("localStorage", "kora_centro") || "globo";
}

function montarCentro(figura) {
    return figura === "globo" ? new GloboKora(canvasOrbe) : new OrbeVisualizer(canvasOrbe, { figura });
}

const orbe = montarCentro(figuraEscolhida());

// Token de acesso, guardado no navegador: a senha ou a sessao de um aparelho cadastrado (ver
// entrada.js). Sem nenhum, a tela tenta entrar assim mesmo, e o servidor diz se precisa.
let tokenDeAcesso = lerGuardado("localStorage", "kora_token") || "";
const painel = new Painel(orbe, tokenDeAcesso);

const CHAVE_RASCUNHO = "kora_rascunho";
const CHAVE_PENDENTE = "kora_pendente";
// Depois disso a mensagem nao vai sozinha: "marca dentista amanha" muda de sentido no dia seguinte.
const VALIDADE_PENDENTE_MS = 10 * 60 * 1000;
const ESPERA_MAXIMA_MS = 15000;
const PRAZO_PONG_MS = 5000;
const PRAZO_PONG_COM_FOTO_MS = 20000;
const INTERVALO_PING_MS = 20000;

let socket = null;
let conectado = false;
let tokenRecusado = false;
let tentativas = 0;
let idDoServidor = null;
let temporizadorReconexao = null;
let temporizadorPong = null;
let semRede = !navigator.onLine;

// Mensagem ainda sem resposta: {id, mensagem, foto, voz, falada, servidor, criadaEm, confirmacao, opcao, pesquisar}.
// `servidor` e o processo que a recebeu (null enquanto nao foi enviada);
// `confirmacao` e o botao tocado em um pedido, e `opcao` marca o toque em um botao
// de resposta. `guardar_resumo`: ver oferta.js. `pesquisar` pede a pesquisa na web (ver pesquisa.js). Fica tambem no localStorage, para sobreviver ao app fechado; a foto
// nao cabe la, e so fica anotado (`foto_perdida`) que havia uma.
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
    botaoVoz.classList.toggle("hud-botao-voz-ativa", vozAtiva);
    botaoVoz.setAttribute("aria-pressed", String(vozAtiva));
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
const bomDia = new BomDia(tokenDeAcesso);
const entrada = new Entrada(usarToken);
const avisos = new Avisos(painel);
const agente = new AgenteNaTela(tokenDeAcesso, (quadro) => {
    const bolha = adicionarMensagem("", "kora");
    bolha.appendChild(quadro);
    chat.scrollTop = chat.scrollHeight;
    return bolha;
}, () => avisos.porFora || avisos.avisarPronto("O agente terminou a tarefa."));
const oferta = new OfertaDeResumo({
    enviar(dados) {
        if (!conectado || socket.readyState !== WebSocket.OPEN) return false;
        socket.send(JSON.stringify(dados));
        return true;
    },
    guardar: () => enviarMensagem(PEDIDO_DE_RESUMO, { guardarResumo: true }),
    ocupada: () =>
        Boolean(pendente || fala || escutando || conversa.ativa || tokenRecusado) ||
        chat.querySelector(".pedido button:enabled") !== null ||
        Boolean(agente.tarefa && agente.tarefa.estado in ANDAMENTO_DO_AGENTE),
    colocar(quadro) {
        // Quem esta lendo mais acima continua onde estava.
        const altura = chat.scrollTop;
        const noFim = chat.scrollHeight - altura - chat.clientHeight < 40;
        const bolha = adicionarMensagem("", "kora");
        bolha.appendChild(quadro);
        chat.scrollTop = noFim ? chat.scrollHeight : altura;
        return () => {
            bolha.remove();
            // Era so o aviso: no celular, o relogio volta.
            if (!chat.querySelector(".mensagem")) document.documentElement.classList.remove("com-conversa");
        };
    },
});

// Fala da KORA, que chega frase por frase: {id, fila, frase, tocando, comecou, completa}.
// `fila` guarda as frases ainda nao tocadas ({audio em base64, texto}) e `frase` e o
// texto da que esta tocando. Fica null quando nao ha fala; pedaco que chega depois
// disso, ou de outra mensagem, e descartado.
let fala = null;

// Sempre o mesmo elemento: o Safari bloqueia play() fora de um toque, menos em
// um elemento que ja tenha tocado durante um toque (ver liberarAudio).
const audio = new Audio();
const SILENCIO =
    "data:audio/wav;base64,UklGRnQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YVAAAACA" +
    "gICA".repeat(26) + "gA==";

// O globo segue o volume da voz dela. O do microfone o reconhecimento de voz nao informa: ali ele e simulado.
const volumeDaVoz = new VolumeDaVoz(audio);
orbe.medir = (estado) => (estado === "falando" ? volumeDaVoz.nivel() : null);

function liberarAudio() {
    audio.src = SILENCIO;
    audio.play().catch(() => {});
}

// Durante a conversa por voz ela sempre fala, sem mexer no modo silencioso escolhido.
function vaiFalar() {
    return vozAtiva || conversa.ativa;
}

function atualizarOrbe() {
    conversa.sincronizar();
    const falando = fala !== null && fala.comecou;
    const ouvindo = escutando || conversa.escuta === "ouvindo";
    const estado = falando
        ? "falando"
        : ouvindo
          ? "ouvindo"
          : pendente || (conversa.ativa && fala)
            ? "pensando"
            : "ocioso";
    const podeFalar = reconhecimentoDeVoz !== null && !microfoneBloqueadoPermanentemente && !tokenRecusado;
    const acao = { falando: "Interromper a fala", ouvindo: conversa.ativa ? "KORA ouvindo" : "Parar de ouvir", pensando: "KORA pensando" }[estado];
    orbe.setEstado(estado);
    // As cores, os textos e os icones da pagina seguem este atributo.
    document.documentElement.dataset.estado = estado;
    canvasOrbe.setAttribute("aria-label", acao || (podeFalar ? "Falar com a KORA" : "KORA"));
    canvasOrbe.title = falando ? "Toque para interromper a fala" : "";
    legenda.textContent = {
        falando: fala && fala.frase,
        ouvindo: "Pode falar",
        pensando: conectado
            ? esperaDaResposta()
            : semRede
              ? "Guardei sua mensagem e envio quando a internet voltar"
              : "Assim que eu acordar, respondo",
        ocioso: semRede && !conectado
            ? "Pode escrever: eu guardo e envio quando a internet voltar"
            : conversa.ativa ? "" : podeFalar ? "Toque no centro ou no microfone para falar" : "Escreva aqui embaixo para conversar",
    }[estado];
    conversa.desenhar();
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

function receberFala({ id, audio: pedaco, texto, fim }) {
    if (!fala || id !== fala.id) return;
    if (pedaco) fala.fila.push({ audio: pedaco, texto });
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
        if (comecou && conversaPorVoz && vozAtiva && !conversa.ativa && !document.hidden) abrirMicrofone();
        return;
    }
    const atual = fala;
    const frase = fala.fila.shift();
    const bytes = Uint8Array.from(atob(frase.audio), (letra) => letra.charCodeAt(0));
    URL.revokeObjectURL(audio.src);
    audio.src = URL.createObjectURL(new Blob([bytes], { type: "audio/mpeg" }));
    volumeDaVoz.preparar(bytes);
    fala.comecou = true;
    fala.frase = frase.texto;
    audio.play().catch((erro) => {
        // pause() durante o inicio tambem rejeita; so interessa se ainda e a fala atual.
        if (fala !== atual) return;
        console.error("Falha ao reproduzir audio:", erro);
        if (erro.name === "NotAllowedError") {
            adicionarMensagem("O navegador bloqueou o som. Toque na tela uma vez para liberar a minha voz.", "sistema");
        }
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

// O nucleo faz o que da para fazer agora: interromper a fala, parar de ouvir ou abrir o microfone.
function tocarNoNucleo() {
    if (fala && fala.comecou) pararFala();
    else if (!conversa.ativa) alternarMicrofone();
}

canvasOrbe.addEventListener("click", tocarNoNucleo);
canvasOrbe.addEventListener("keydown", (evento) => {
    if (evento.key === "Enter" || evento.key === " ") {
        evento.preventDefault();
        tocarNoNucleo();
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

// Conversa por voz continua e "Ei, Cora" (ver conversa.js e ligacao.js).
const conversa = montarLigacao(
    {
        estado: () => ({
            falando: fala !== null && fala.comecou,
            falaACaminho: fala !== null && !fala.tocando,
            frase: fala ? fala.frase : "",
            pendente: pendente !== null,
            bloqueado: microfoneBloqueadoPermanentemente || tokenRecusado,
            pedidoAberto: chat.querySelector(".pedido button:enabled") !== null,
        }),
        enviar: enviarFalada,
        pararFala,
        prepararSom: liberarAudio,
        permissaoNegada: bloquearMicrofone,
        mudou: atualizarOrbe,
        encerrou: () => (conversaPorVoz = false),
    },
    ClasseReconhecimentoDeVoz
);

function enviarFalada(texto) {
    mensagemFalada = true;
    const enviada = enviarMensagem(texto, { foto: fotoEscolhida });
    mensagemFalada = false;
    if (enviada) removerFoto();
    // Ex: a foto ainda esta sendo preparada. O que ele falou nao se perde.
    else if (!campoMensagem.value) campoMensagem.value = texto;
}

function bloquearMicrofone() {
    // A permissao nao muda sozinha sem uma nova tentativa — desabilita
    // o botao em vez de deixar o usuario repetir o mesmo erro a cada
    // clique. O aviso de mudanca da permissao (abaixo) volta a habilitar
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
}

if (ClasseReconhecimentoDeVoz) {
    reconhecimentoDeVoz = new ClasseReconhecimentoDeVoz();
    reconhecimentoDeVoz.lang = "pt-BR";
    reconhecimentoDeVoz.interimResults = false;
    reconhecimentoDeVoz.maxAlternatives = 1;

    reconhecimentoDeVoz.addEventListener("start", () => {
        escutando = true;
        botaoMicrofone.setAttribute("aria-label", "Parar de ouvir");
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
        conversa.retomarMicrofone();
        botaoMicrofone.setAttribute("aria-label", "Falar");
        atualizarOrbe();
    });

    reconhecimentoDeVoz.addEventListener("error", (evento) => {
        escutando = false;

        if (evento.error === "not-allowed" || evento.error === "service-not-allowed") {
            bloquearMicrofone();
            return;
        }

        if (evento.error === "no-speech" || evento.error === "aborted") {
            // Casos benignos (silencio, cancelamento) — nao precisa poluir o chat.
            return;
        }

        adicionarMensagem(`Erro no reconhecimento de voz: ${evento.error}`, "sistema");
    });

    botaoMicrofone.addEventListener("click", alternarMicrofone);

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
                        atualizarOrbe();
                    }
                });
            })
            .catch(() => {});
    }
} else {
    botaoMicrofone.hidden = true;
}

function alternarMicrofone() {
    if (escutando) reconhecimentoDeVoz.stop();
    else abrirMicrofone();
}

function abrirMicrofone() {
    if (!reconhecimentoDeVoz || escutando || pendente || microfoneBloqueadoPermanentemente || conversa.ativa) return;
    // Senao o microfone ouviria a propria KORA.
    pararFala();
    conversa.cederMicrofone(() => {
        try {
            reconhecimentoDeVoz.start();
        } catch (erro) {
            // O navegador ainda esta encerrando a escuta anterior.
            console.warn("Microfone ocupado:", erro);
            conversa.retomarMicrofone();
        }
    });
}

function adicionarMensagem(texto, autor) {
    document.getElementById("boas-vindas")?.remove();
    // No celular, a conversa toma o lugar do relogio.
    document.documentElement.classList.add("com-conversa");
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

    const fontes = montarFontes(dados.fontes);
    if (fontes) bolha.appendChild(fontes);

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

    if (dados.confirmacao) bolha.appendChild(montarPedido(dados.confirmacao));
    if (dados.opcoes) bolha.appendChild(montarOpcoes(dados.opcoes));

    // Mostra o comeco da resposta; ir direto ao fim esconderia as longas.
    chat.scrollTop += bolha.getBoundingClientRect().top - chat.getBoundingClientRect().top - 16;
}

// Pedido de confirmacao: mostra os dados guardados no servidor, que sao os que
// ele vai executar. Podem ter texto de outras pessoas, entao so textContent.
function montarPedido(pedido) {
    const quadro = document.createElement("section");
    quadro.className = "pedido";
    quadro.setAttribute("aria-label", "Pedido de confirmação");

    pedido.acoes.forEach((acao) => {
        const titulo = document.createElement("h3");
        titulo.textContent = acao.titulo;
        const detalhes = document.createElement("dl");
        acao.detalhes.forEach(({ rotulo, valor }) => {
            const termo = document.createElement("dt");
            termo.textContent = rotulo;
            const descricao = document.createElement("dd");
            descricao.dir = "auto";
            descricao.textContent = valor;
            detalhes.append(termo, descricao);
        });
        quadro.append(titulo, detalhes);
    });

    const botoes = document.createElement("div");
    botoes.className = "pedido-botoes";
    [["Pode fazer", true], ["Não", false]].forEach(([texto, aceita]) => {
        const botao = document.createElement("button");
        botao.type = "button";
        botao.className = "hud-botao";
        botao.textContent = texto;
        botao.addEventListener("click", () => enviarMensagem(texto, { confirmacao: { id: pedido.id, aceita } }));
        botoes.appendChild(botao);
    });
    quadro.appendChild(botoes);
    return quadro;
}

// Da para escrever a qualquer momento, inclusive sem conexao; so o envio
// espera a resposta anterior.
function atualizarEntrada() {
    campoMensagem.disabled = tokenRecusado;
    botaoEnviar.disabled = tokenRecusado || pendente !== null || fotoEmPreparo;
    if (ClasseReconhecimentoDeVoz) {
        botaoMicrofone.disabled = tokenRecusado || pendente !== null || microfoneBloqueadoPermanentemente;
    }
}

function mostrarStatus(texto) {
    statusConexao.textContent = texto || "Conectada";
    statusConexao.classList.toggle("conectando", Boolean(texto));
}

function mostrarDesconexao() {
    const reconectando = idDoServidor ? "Reconectando…" : "Acordando a KORA…";
    // Com a conversa aberta no celular, este e o unico lugar que explica a espera.
    const semInternet = pendente ? "Sem internet. Já guardei" : "Sem internet";
    mostrarStatus(semRede ? semInternet : reconectando);
    // O andamento parou de chegar: o ultimo ja nao vale.
    mostrarAndamento("");
    atualizarOrbe();
}

// `navigator.onLine` diz que ha rede mesmo quando ela nao chega a lugar nenhum. Aqui, so uma
// falha de rede cai no catch: com o servidor acordando, o pedido espera ou volta com erro 5xx.
async function conferirRede() {
    const estava = semRede;
    try {
        if (!navigator.onLine) throw new TypeError("sem rede");
        await fetch("/health", { cache: "no-store" });
        semRede = false;
    } catch (erro) {
        semRede = true;
    }
    if (!conectado && !tokenRecusado && semRede !== estava) mostrarDesconexao();
}

function guardarPendente() {
    const guardada = pendente && {
        ...pendente,
        foto: undefined,
        foto_perdida: Boolean(pendente.foto || pendente.foto_perdida),
    };
    guardar("localStorage", CHAVE_PENDENTE, guardada && JSON.stringify(guardada));
}

function concluirPendente() {
    pendente = null;
    mostrarAndamento("");
    guardarPendente();
    atualizarEntrada();
    atualizarOrbe();
}

// Desiste de enviar e devolve o texto ao campo, para a pessoa decidir.
function devolverPendente(aviso) {
    const { mensagem, confirmacao, foto, pesquisar } = pendente;
    concluirPendente();
    if (foto && !fotoEscolhida) anexarFoto(foto);
    // Um "Pode fazer" solto no campo nao teria mais a que responder.
    if (!confirmacao && !campoMensagem.value) {
        campoMensagem.value = mensagem;
        if (pesquisar) ligarPesquisa(true);
        guardarRascunho();
    }
    adicionarMensagem(aviso, "sistema");
}

function devolverSeVenceu() {
    const idade = Date.now() - pendente.criadaEm;
    if (idade >= 0 && idade <= VALIDADE_PENDENTE_MS) return false;
    let aviso = "Esta mensagem não chegou a ser enviada e já faz um tempo. Se ainda valer, envie de novo.";
    if (pendente.servidor) {
        aviso =
            "Não recebi a resposta desta mensagem a tempo. Confira se a KORA já fez o que você pediu antes de enviar de novo.";
    } else if (pendente.confirmacao) {
        aviso = "Sua resposta a este pedido não chegou a ser enviada, e ele já venceu. Se ainda quiser, peça de novo.";
    }
    devolverPendente(aviso);
    return true;
}

function restaurarPendente() {
    let guardada = null;
    try {
        guardada = JSON.parse(lerGuardado("localStorage", CHAVE_PENDENTE));
    } catch (erro) {
        console.warn("Mensagem guardada ilegivel:", erro);
    }
    const valida =
        guardada &&
        typeof guardada.id === "string" &&
        typeof guardada.mensagem === "string" &&
        (guardada.mensagem !== "" || guardada.foto_perdida) &&
        Number.isFinite(guardada.criadaEm);
    if (!valida) {
        guardar("localStorage", CHAVE_PENDENTE, null);
        return;
    }
    // A pagina abre no modo silencioso.
    pendente = { ...guardada, voz: vozAtiva };
    adicionarMensagem(pendente.mensagem || "Foto", "usuario");
    if (devolverSeVenceu()) return;
    if (pendente.foto_perdida && !pendente.servidor) {
        devolverPendente("A foto se perdeu quando o app fechou. Mande de novo com a mensagem.");
    }
}

function enviarPendente() {
    if (!pendente || !conectado || devolverSeVenceu()) return;
    if (pendente.servidor && pendente.servidor !== idDoServidor) {
        // O servidor reiniciou e esqueceu o que ja fez: reenviar poderia
        // repetir a acao (ex: criar o evento duas vezes).
        devolverPendente(
            "A KORA reiniciou antes de responder. Confira se ela já fez o que você pediu antes de enviar de novo."
        );
        return;
    }
    pendente.servidor = idDoServidor;
    guardarPendente();
    const { id, mensagem, voz, falada, confirmacao, opcao, foto_perdida, pesquisar, guardar_resumo } = pendente;
    const foto = pendente.foto ? fotoEmBase64(pendente.foto) : undefined;
    socket.send(
        JSON.stringify({ id, mensagem, foto, foto_perdida, voz, falada, confirmacao, opcao, pesquisar, guardar_resumo })
    );
}

// Chamado pela tela de entrada. Se o servidor recusar, ela volta.
function usarToken(token) {
    tokenDeAcesso = painel.token = bomDia.token = token;
    guardar("localStorage", "kora_token", token);
    tokenRecusado = false;
    tentativas = 0;
    atualizarEntrada();
    conectar();
}

function recusarAcesso() {
    tokenRecusado = true;
    // Outra aba pode ja ter entrado de novo e guardado um que vale.
    if (lerGuardado("localStorage", "kora_token") === tokenDeAcesso) guardar("localStorage", "kora_token", null);
    mostrarStatus("Sem acesso");
    // A mensagem pendente espera: vai assim que a pessoa entrar.
    atualizarEntrada();
    atualizarOrbe();
    entrada.pedir(tokenDeAcesso !== "");
}

function conectar() {
    clearTimeout(temporizadorReconexao);
    clearTimeout(temporizadorPong);
    temporizadorPong = null;
    if (tokenRecusado) return;

    conectado = false;
    encerrarRecebimentoDaFala();
    // O plano gratuito do Render hiberna: a primeira conexao pode levar perto de um minuto.
    mostrarDesconexao();

    const protocolo = window.location.protocol === "https:" ? "wss" : "ws";
    const novo = new WebSocket(
        `${protocolo}://${window.location.host}/ws?token=${encodeURIComponent(tokenDeAcesso)}`
    );
    const anterior = socket;
    socket = novo;
    if (anterior) anterior.close();

    // Junto com a conexao, para nao atrasar quem ja tem acesso.
    const token = tokenDeAcesso;
    let acesso = "";
    perguntarAcesso(token).then((resposta) => {
        // Enquanto isso, a conexao pode ter aberto, ou a pessoa ter tentado outra senha.
        if (conectado || tokenRecusado || token !== tokenDeAcesso) return;
        acesso = resposta;
        if (acesso !== "recusado") return;
        recusarAcesso();
        socket.close();
    });

    novo.addEventListener("message", (evento) => {
        if (novo === socket) receber(evento.data);
    });
    novo.addEventListener("close", (evento) => {
        if (novo !== socket || tokenRecusado) return;
        conectado = false;
        encerrarRecebimentoDaFala();
        if (evento.code === 1008) {
            recusarAcesso();
            return;
        }
        mostrarDesconexao();
        if (evento.code === 1013 || acesso === "sem conferir") entrada.semConferir();
        conferirRede();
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
        semRede = false;
        tentativas = 0;
        idDoServidor = dados.servidor;
        oferecerPesquisa(dados.pesquisa === true);
        agente.ligar(dados.agentes === true);
        mostrarStatus("");
        painel.atualizar();
        enviarPendente();
        bomDia.aoAbrir();
        entrada.aoConectar(tokenDeAcesso);
        oferta.aoConectar(dados.oferta_apos);
        atualizarOrbe();
    } else if (dados.tipo === "resposta") {
        if (!pendente || dados.id !== pendente.id) return;
        if (pendente.voz && vaiFalar()) {
            fala = { id: dados.id, fila: [], tocando: false, comecou: false, completa: false };
        } else if (pendente.voz) {
            calar(dados.id);
        }
        concluirPendente();
        adicionarResposta(dados);
        avisos.avisarPronto("A resposta está pronta.");
        painel.mostrarUso(dados.acoes);
        // A KORA pode ter mexido na agenda ou nas notas.
        if (dados.acoes && dados.acoes.length) painel.atualizar();
        orbe.pulso();
        // A resposta pode ter comecado ou cancelado uma tarefa.
        agente.conferir();
    } else if (dados.tipo === "andamento") {
        if (!pendente || dados.id !== pendente.id) return;
        mostrarAndamento(dados.texto);
        atualizarOrbe();
    } else if (dados.tipo === "erro") {
        if (pendente && dados.id === pendente.id) concluirPendente();
        adicionarMensagem(`Erro: ${dados.mensagem}`, "sistema");
        avisos.avisarPronto("Não consegui responder.");
    } else if (dados.tipo === "oferta") {
        oferta.receber(dados);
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
    esperarPong();
}

function esperarPong() {
    // Em rede lenta, o ping espera na fila atras da foto: enquanto ela sobe, a conexao esta viva.
    const naFila = socket.bufferedAmount;
    const prazo = pendente && pendente.foto ? PRAZO_PONG_COM_FOTO_MS : PRAZO_PONG_MS;
    temporizadorPong = setTimeout(() => {
        if (socket.bufferedAmount < naFila) esperarPong();
        else conectar();
    }, prazo);
}

document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    verificarConexao();
    painel.atualizarSeVelho();
    oferta.aoVoltar();
});
window.addEventListener("online", () => {
    semRede = false;
    verificarConexao();
});
// Sem esperar o navegador notar que a conexao morreu.
window.addEventListener("offline", () => {
    semRede = true;
    conectar();
});
window.addEventListener("pageshow", (evento) => {
    if (evento.persisted) verificarConexao();
});
["pointerdown", "keydown", "wheel", "touchmove"].forEach((tipo) =>
    document.addEventListener(tipo, () => oferta.uso(), { passive: true })
);
// So enquanto ha resposta ou fala a caminho: um ping constante impediria o Render de hibernar.
setInterval(() => {
    if ((pendente || (fala && !fala.completa)) && conectado && !document.hidden) verificarConexao();
}, INTERVALO_PING_MS);

function novoId() {
    // randomUUID so existe em https e localhost.
    return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function enviarMensagem(mensagem, { confirmacao = null, opcao = null, foto = null, guardarResumo = false } = {}) {
    if ((!mensagem && !foto) || pendente || tokenRecusado || fotoEmPreparo) return false;
    const tocouEmBotao = Boolean(confirmacao || opcao || guardarResumo);
    oferta.falou();
    // Tocar em um botao no meio de uma conversa por voz nao encerra a conversa.
    const continuaPorVoz = mensagemFalada || (tocouEmBotao && conversaPorVoz);
    pararFala();
    conversaPorVoz = continuaPorVoz;
    // O microfone pode ter reaberto depois da pergunta: sem isso, ouviria algo que ja nao da para enviar.
    if (tocouEmBotao && reconhecimentoDeVoz) reconhecimentoDeVoz.abort();
    const bolha = adicionarMensagem(mensagem, "usuario");
    if (foto) mostrarFotoNaBolha(bolha, foto);
    // Qualquer mensagem responde ou descarta o pedido e as opcoes anteriores.
    chat.querySelectorAll(".pedido button, .opcoes button").forEach((botao) => (botao.disabled = true));
    pendente = {
        id: novoId(),
        mensagem,
        foto,
        voz: vaiFalar(),
        falada: conversaPorVoz || conversa.ativa,
        servidor: null,
        criadaEm: Date.now(),
        confirmacao,
        opcao,
        // O toque em um botao so responde a uma pergunta dela: a pesquisa fica para a mensagem seguinte.
        // Sem pesquisa, o campo nem vai.
        pesquisar: (pesquisaLigada && !tocouEmBotao) || undefined,
        // O toque em "Guardar" no aviso da conversa (ver oferta.js): so pede o texto, que ainda espera o sim.
        guardar_resumo: guardarResumo || undefined,
    };
    if (pendente.pesquisar) ligarPesquisa(false);
    guardarPendente();
    atualizarEntrada();
    atualizarOrbe();
    if (conectado) enviarPendente();
    else mostrarDesconexao();
    return true;
}

function guardarRascunho() {
    guardar("sessionStorage", CHAVE_RASCUNHO, campoMensagem.value);
}

campoMensagem.addEventListener("input", guardarRascunho);

formulario.addEventListener("submit", (evento) => {
    evento.preventDefault();
    if (enviarMensagem(campoMensagem.value.trim(), { foto: fotoEscolhida })) {
        removerFoto();
        campoMensagem.value = "";
        guardarRascunho();
    }
});

document.querySelector(".sugestoes").addEventListener("click", (evento) => {
    const sugestao = evento.target.closest("button");
    if (!sugestao) return;
    if (sugestao.dataset.mensagem) {
        enviarMensagem(sugestao.dataset.mensagem);
        return;
    }
    // So o comeco da pergunta: a pessoa completa.
    campoMensagem.value = sugestao.dataset.comeco;
    guardarRascunho();
    campoMensagem.focus();
});

campoMensagem.value = lerGuardado("sessionStorage", CHAVE_RASCUNHO) || "";
restaurarPendente();
atualizarEntrada();
atualizarOrbe();
conectar();
