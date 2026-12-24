// Foto para mandar junto da mensagem. Ela e reduzida e convertida aqui no
// aparelho: gasta menos dados e perde os metadados, inclusive a localizacao.

const LADO_MAXIMO_FOTO = 1600;
const QUALIDADE_FOTO = 0.8;
const CHAVE_AVISO_FOTO = "kora_aviso_foto";
const AVISO_FOTO =
    "A foto vai para o Gemini. No plano grátis, o Google pode usar o conteúdo: evite documentos pessoais.";

const botaoFoto = document.getElementById("botao-foto");
const menuFoto = document.getElementById("menu-foto");
const arquivoCamera = document.getElementById("arquivo-camera");
const arquivoGaleria = document.getElementById("arquivo-galeria");
const previaFoto = document.getElementById("previa-foto");
const previaFotoImagem = document.getElementById("previa-foto-imagem");
const previaFotoTexto = document.getElementById("previa-foto-texto");
const botaoRemoverFoto = document.getElementById("remover-foto");

// "data:image/jpeg;base64,..." pronta para enviar, ou null.
let fotoEscolhida = null;
let fotoEmPreparo = false;

function fotoEmBase64(foto) {
    return foto.slice(foto.indexOf(",") + 1);
}

async function converterFoto(arquivo) {
    const endereco = URL.createObjectURL(arquivo);
    try {
        const imagem = new Image();
        // Sem imagem.decode(): com a pagina escondida (ao voltar da camera) ele fica esperando.
        await new Promise((resolver, rejeitar) => {
            imagem.onload = resolver;
            imagem.onerror = () => rejeitar(new Error("Formato nao suportado"));
            imagem.src = endereco;
        });
        // Largura, altura e drawImage ja seguem a orientacao gravada na foto.
        const escala = Math.min(1, LADO_MAXIMO_FOTO / Math.max(imagem.naturalWidth, imagem.naturalHeight));
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(imagem.naturalWidth * escala));
        canvas.height = Math.max(1, Math.round(imagem.naturalHeight * escala));
        const contexto = canvas.getContext("2d");
        // JPEG nao tem transparencia: sem o fundo, ela viraria preto.
        contexto.fillStyle = "#fff";
        contexto.fillRect(0, 0, canvas.width, canvas.height);
        contexto.imageSmoothingQuality = "high";
        contexto.drawImage(imagem, 0, 0, canvas.width, canvas.height);
        const foto = canvas.toDataURL("image/jpeg", QUALIDADE_FOTO);
        if (!foto.startsWith("data:image/jpeg")) throw new Error("O navegador nao gerou o JPEG");
        return foto;
    } finally {
        URL.revokeObjectURL(endereco);
    }
}

function atualizarPrevia(texto = "") {
    previaFoto.hidden = !fotoEscolhida && !fotoEmPreparo;
    previaFotoImagem.hidden = !fotoEscolhida;
    botaoRemoverFoto.hidden = fotoEmPreparo;
    botaoFoto.disabled = fotoEmPreparo;
    previaFotoTexto.textContent = texto;
    if (fotoEscolhida) previaFotoImagem.src = fotoEscolhida;
    else previaFotoImagem.removeAttribute("src");
}

function anexarFoto(foto) {
    fotoEscolhida = foto;
    const primeiraVez = !window.localStorage.getItem(CHAVE_AVISO_FOTO);
    window.localStorage.setItem(CHAVE_AVISO_FOTO, "1");
    atualizarPrevia(primeiraVez ? AVISO_FOTO : "");
}

function removerFoto() {
    fotoEscolhida = null;
    atualizarPrevia();
}

async function prepararFoto(arquivo) {
    let foto = null;
    fotoEmPreparo = true;
    atualizarPrevia("Preparando a foto…");
    atualizarEntrada();
    try {
        foto = await converterFoto(arquivo);
    } catch (erro) {
        console.error("Falha ao abrir a foto:", erro);
    }
    fotoEmPreparo = false;
    atualizarEntrada();
    if (foto) {
        anexarFoto(foto);
        return;
    }
    atualizarPrevia();
    adicionarMensagem(
        "Este navegador não conseguiu abrir esse arquivo. Se for HEIC (comum no iPhone), " +
            "escolha uma foto em JPEG ou PNG, ou tire a foto por aqui.",
        "sistema"
    );
}

function mostrarFotoNaBolha(bolha, foto) {
    const imagem = document.createElement("img");
    imagem.className = "mensagem-foto";
    imagem.alt = "Foto enviada";
    imagem.addEventListener("load", () => {
        chat.scrollTop = chat.scrollHeight;
    });
    imagem.src = foto;
    bolha.prepend(imagem);
}

[arquivoCamera, arquivoGaleria].forEach((entrada) => {
    entrada.addEventListener("change", () => {
        const [arquivo] = entrada.files;
        // Limpa para o "change" disparar de novo se for a mesma foto.
        entrada.value = "";
        if (arquivo) prepararFoto(arquivo);
    });
});

botaoFoto.addEventListener("click", () => {
    if (window.matchMedia("(pointer: coarse)").matches) menuFoto.hidden = !menuFoto.hidden;
    else arquivoGaleria.click();
});
document.getElementById("foto-camera").addEventListener("click", () => arquivoCamera.click());
document.getElementById("foto-galeria").addEventListener("click", () => arquivoGaleria.click());
botaoRemoverFoto.addEventListener("click", removerFoto);

document.addEventListener("click", (evento) => {
    if (!botaoFoto.contains(evento.target)) menuFoto.hidden = true;
});
document.addEventListener("keydown", (evento) => {
    if (evento.key === "Escape") menuFoto.hidden = true;
});
