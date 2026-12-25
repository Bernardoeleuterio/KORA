// "Mostrar a tela": um print da tela ou janela que a pessoa escolher, anexado como a foto (ver foto.js).
// A captura para logo depois do primeiro quadro, e nada vai sem a pessoa enviar.

// O servidor recusa mais de 3 MB (ver backend/brain/imagem.py), que em base64 viram 4 MB.
const MAXIMO_TELA_BASE64 = 4 * 1024 * 1024;
// Maior que a foto: em 1600 px, a letra pequena de um monitor borra. As outras so valem se nao couber.
const TAMANHOS_TELA = [[2560, 0.92], [2560, 0.8], [1920, 0.8], [LADO_MAXIMO_FOTO, 0.7]];
// O navegador ainda pode estar fechando a janela de escolha, que apareceria no print.
const ESPERA_DA_ESCOLHA_MS = 400;
const PRAZO_DO_QUADRO_MS = 8000;
const AVISO_TELA =
    "O print vai com a sua próxima mensagem, escrita ou falada. Confira antes: no plano grátis, o Google pode usar o conteúdo.";

const botaoTela = document.getElementById("botao-tela");

function pedirTela() {
    const opcoes = { video: true, audio: false, selfBrowserSurface: "exclude", surfaceSwitching: "exclude" };
    if (window.CaptureController?.prototype.setFocusBehavior) {
        // Sem isso, ao escolher uma aba, o navegador sairia da KORA e iria para ela.
        opcoes.controller = new CaptureController();
        opcoes.controller.setFocusBehavior("no-focus-change");
    }
    return navigator.mediaDevices.getDisplayMedia(opcoes);
}

async function tirarPrint(captura) {
    const video = document.createElement("video");
    video.muted = true;
    try {
        await new Promise((resolver, rejeitar) => {
            setTimeout(() => rejeitar(new Error("A tela nao mandou imagem")), PRAZO_DO_QUADRO_MS);
            video.onloadeddata = resolver;
            video.srcObject = captura;
            video.play().catch(rejeitar);
        });
        await new Promise((resolver) => setTimeout(resolver, ESPERA_DA_ESCOLHA_MS));
        for (const [lado, qualidade] of TAMANHOS_TELA) {
            const print = gerarJpeg(video, video.videoWidth, video.videoHeight, lado, qualidade);
            if (fotoEmBase64(print).length <= MAXIMO_TELA_BASE64) return print;
        }
        throw new Error("O print ficou grande demais");
    } finally {
        video.srcObject = null;
    }
}

async function mostrarTela() {
    let captura = null;
    let print = null;
    botaoTela.disabled = true;
    try {
        captura = await pedirTela();
        fotoEmPreparo = true;
        atualizarPrevia("Preparando o print…");
        atualizarEntrada();
        print = await tirarPrint(captura);
    } catch (erro) {
        // Desistir na janela de escolha do navegador tambem chega como NotAllowedError.
        if (erro.name !== "NotAllowedError") {
            console.error("Falha ao mostrar a tela:", erro);
            adicionarMensagem("Não consegui tirar o print. Tente de novo ou escolha outra janela.", "sistema");
        }
    }
    captura?.getTracks().forEach((faixa) => faixa.stop());
    botaoTela.disabled = false;
    // Desistiu antes de comecar: nada mudou, nem a foto que ja estivesse anexada.
    if (!captura) return;
    fotoEmPreparo = false;
    if (print) anexarFoto(print, AVISO_TELA);
    else atualizarPrevia();
    atualizarEntrada();
    campoMensagem.focus();
}

// No celular nao existe, ou o navegador oferece e sempre recusa.
if (navigator.mediaDevices?.getDisplayMedia && !APARELHO_MOVEL) {
    botaoTela.hidden = false;
    botaoTela.addEventListener("click", mostrarTela);
}
