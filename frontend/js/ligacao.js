// A tela da conversa por voz (ver conversa.js): botao "Conversar", o que ela ouviu e a opcao "Ei, Cora".
const CHAVE_CHAMADO = "kora_ei_cora";
const AVISO_ENCERRADA_MS = 6000;

// No celular o reconhecimento toma o som do aparelho: aberto durante a fala, cortaria a
// voz dela. La so o toque interrompe.
const APARELHO_MOVEL =
    /Android|iPhone|iPad|iPod/i.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

// `app` tem estado(), enviar(), pararFala(), prepararSom(), permissaoNegada(), mudou() e encerrou().
function montarLigacao(app, Reconhecimento) {
    const barra = document.getElementById("ligacao");
    const botao = document.getElementById("ligacao-botao");
    const rotulo = document.getElementById("ligacao-rotulo");
    const situacao = document.getElementById("ligacao-situacao");
    const detalhe = document.getElementById("ligacao-detalhe");
    const botaoChamado = document.getElementById("ligacao-chamado");
    const textoChamado = document.getElementById("ligacao-chamado-texto");
    const opcoes = document.getElementById("ligacao-opcoes");
    const chaveChamado = document.getElementById("chamado-ligado");

    let avisoFinal = "";
    let temporizadorAviso = null;
    let travaDaTela = null;

    const mostrar = (elemento, texto) => {
        // Reescrever o mesmo texto faria o leitor de tela repetir.
        if (elemento.textContent !== texto) elemento.textContent = texto;
    };

    const conversa = new Conversa(
        {
            ...app,
            estado: () => ({ ...app.estado(), oculta: document.hidden }),
            ligou() {
                avisoFinal = "";
                fecharOpcoes();
                document.documentElement.dataset.conversa = "ativa";
                manterTelaAcesa();
            },
            encerrou(motivo) {
                delete document.documentElement.dataset.conversa;
                if (travaDaTela) travaDaTela.release().catch(() => {});
                travaDaTela = null;
                avisar(motivo);
                app.encerrou();
            },
            desistiuDoChamado(motivo) {
                // Continua ligado nas opcoes guardadas: vale de novo quando a pagina for aberta.
                chaveChamado.checked = false;
                avisar(`${motivo} Parei de esperar o “Ei, Cora”.`);
            },
        },
        Reconhecimento,
        { continua: !APARELHO_MOVEL, interrompePorVoz: !APARELHO_MOVEL }
    );

    function avisar(texto) {
        avisoFinal = texto;
        clearTimeout(temporizadorAviso);
        temporizadorAviso = setTimeout(() => {
            avisoFinal = "";
            desenhar();
        }, AVISO_ENCERRADA_MS);
    }

    async function manterTelaAcesa() {
        if (!navigator.wakeLock || document.hidden || travaDaTela) return;
        try {
            const trava = await navigator.wakeLock.request("screen");
            // A conversa pode ter acabado enquanto o navegador respondia.
            if (!conversa.ativa) {
                trava.release().catch(() => {});
                return;
            }
            travaDaTela = trava;
            // O navegador solta sozinho quando a pagina sai da frente.
            trava.addEventListener("release", () => {
                if (travaDaTela === trava) travaDaTela = null;
            });
        } catch (erro) {
            console.warn("A tela pode apagar durante a conversa:", erro);
        }
    }

    function textosDaLigacao() {
        const { falando, falaACaminho, pendente } = app.estado();
        if (falando) {
            return ["Falando", APARELHO_MOVEL ? "Toque na tela para interromper" : "Diga “Cora” ou toque na tela para interromper"];
        }
        if (pendente) return [textoDaEspera.textContent, esperaDaResposta()];
        if (falaACaminho) return [TEXTO_PENSANDO, "Só um instante"];
        if (conversa.escuta === "ouvindo") return ["Ouvindo", conversa.parcial || "Pode falar"];
        if (conversa.escuta === "voltando") return ["Reabrindo o microfone", "Espere um instante para falar"];
        return ["Abrindo o microfone", ""];
    }

    function desenhar() {
        const [titulo, texto] = conversa.ativa ? textosDaLigacao() : [avisoFinal, ""];
        mostrar(situacao, titulo);
        mostrar(detalhe, texto);
        mostrar(rotulo, conversa.ativa ? "Encerrar" : "Conversar");
        botaoChamado.hidden = conversa.ativa;
        botaoChamado.classList.toggle("escutando", conversa.esperandoChamado);
        mostrar(
            textoChamado,
            conversa.esperandoChamado ? "Ouvindo “Ei, Cora”" : conversa.esperaChamado ? "“Ei, Cora” em pausa" : "“Ei, Cora”"
        );
    }

    function fecharOpcoes() {
        opcoes.hidden = true;
        botaoChamado.setAttribute("aria-expanded", "false");
    }

    if (!Reconhecimento) {
        barra.hidden = true;
        document.getElementById("sem-conversa").hidden = false;
        return Object.assign(conversa, { desenhar() {} });
    }

    botao.addEventListener("click", (evento) => {
        // Senao este mesmo clique contaria como "tocar na tela".
        evento.stopPropagation();
        if (conversa.ativa) {
            conversa.encerrar();
            return;
        }
        if (app.estado().bloqueado) {
            avisar("Sem acesso ao microfone. Libere no cadeado, ao lado do endereço.");
            desenhar();
            return;
        }
        app.pararFala();
        conversa.ligar();
    });

    // Clique, e nao o dedo encostando: rolar a conversa para ler nao pode calar a KORA.
    document.addEventListener("click", (evento) => {
        if (!opcoes.hidden && !opcoes.contains(evento.target) && !botaoChamado.contains(evento.target)) fecharOpcoes();
        if (conversa.ativa && app.estado().falando) app.pararFala();
    });

    botaoChamado.addEventListener("click", () => {
        opcoes.hidden = !opcoes.hidden;
        botaoChamado.setAttribute("aria-expanded", String(!opcoes.hidden));
    });
    opcoes.addEventListener("keydown", (evento) => {
        if (evento.key !== "Escape") return;
        fecharOpcoes();
        botaoChamado.focus();
    });

    chaveChamado.addEventListener("change", () => {
        guardar("localStorage", CHAVE_CHAMADO, chaveChamado.checked ? "sim" : null);
        avisoFinal = "";
        conversa.mudarEsperaDoChamado(chaveChamado.checked);
    });
    chaveChamado.checked = conversa.esperaChamado = lerGuardado("localStorage", CHAVE_CHAMADO) === "sim";

    document.addEventListener("visibilitychange", () => {
        if (conversa.ativa) manterTelaAcesa();
        conversa.tentarDeNovo();
    });
    // Sair da pagina sem fecha-la (voltar/avancar) nao dispara visibilitychange em todo navegador.
    window.addEventListener("pagehide", () => conversa.encerrar());

    return Object.assign(conversa, { desenhar });
}
