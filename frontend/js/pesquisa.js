// Pesquisa profunda na web: o botao que marca a proxima mensagem, o andamento durante a espera
// e, embaixo da resposta, as sugestoes de busca do Google e as fontes. A pesquisa em si e do servidor.

const FONTES_ABERTAS = 3;
const TEXTO_PENSANDO = "Pensando";
const MAXIMO_SUGESTOES = 5;
// Vem antes do HTML do Google, que nao pode ser alterado. A politica (CSP) nao deixa carregar nem enviar
// nada. `base`: os links dele nao dizem onde abrir. `color-scheme`: sem ele, o fundo do quadro ficaria branco.
const CABECALHO_SUGESTOES = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><meta name="color-scheme" content="dark"><base target="_blank">
<style>body { margin: 1px; }</style></head><body>`;

const botaoPesquisa = document.getElementById("botao-pesquisa");
const campoDaPesquisa = document.getElementById("campo-mensagem");
const textoDaEspera = document.querySelector('.estado [data-para="pensando"]');
const convitePadrao = campoDaPesquisa.placeholder;

// Vale so para a proxima mensagem: app.js desliga ao enviar.
let pesquisaLigada = false;

function ligarPesquisa(ligada) {
    pesquisaLigada = ligada;
    botaoPesquisa.setAttribute("aria-pressed", String(ligada));
    // A cor sozinha nao bastaria para mostrar que esta ligado.
    campoDaPesquisa.placeholder = ligada ? "Pesquisar na web" : convitePadrao;
}

botaoPesquisa.addEventListener("click", () => {
    ligarPesquisa(!pesquisaLigada);
    // No celular, abriria o teclado para quem vai falar.
    if (pesquisaLigada && !window.matchMedia("(pointer: coarse)").matches) campoDaPesquisa.focus();
});

// Sem texto, volta para "Pensando". A conversa por voz repete o que estiver escrito (ver ligacao.js).
function mostrarAndamento(texto) {
    const novo = (typeof texto === "string" && texto.trim()) || TEXTO_PENSANDO;
    // Reescrever o mesmo texto faria o leitor de tela repetir.
    if (textoDaEspera.textContent !== novo) textoDaEspera.textContent = novo;
}

function esperaDaResposta() {
    return pendente && pendente.pesquisar ? "A pesquisa pode levar um minuto" : "Só um instante";
}

// O site mostrado e sempre o do endereco: o texto que veio junto poderia fingir ser outro.
function lerFonte(fonte) {
    try {
        const endereco = new URL(fonte.endereco);
        if (!["http:", "https:"].includes(endereco.protocol)) return null;
        const site = endereco.hostname.replace(/^www\./, "");
        const titulo = typeof fonte.titulo === "string" ? fonte.titulo.trim() : "";
        return { titulo: titulo || site, endereco: endereco.href, site };
    } catch {
        return null;
    }
}

// Titulo e endereco vem de paginas de outras pessoas, entao so textContent. Sem fontes, null.
function montarFontes(fontes) {
    const validas = (Array.isArray(fontes) ? fontes : []).map(lerFonte).filter(Boolean);
    if (!validas.length) return null;

    const quadro = document.createElement("details");
    quadro.className = "fontes";
    quadro.open = validas.length <= FONTES_ABERTAS;
    const resumo = document.createElement("summary");
    resumo.textContent = `Fontes (${validas.length})`;
    const lista = document.createElement("ol");
    validas.forEach(({ titulo, endereco, site }) => {
        const link = document.createElement("a");
        link.href = endereco;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.referrerPolicy = "no-referrer";
        [["strong", titulo], ["span", site]].forEach(([tipo, texto]) => {
            const linha = document.createElement(tipo);
            linha.dir = "auto";
            linha.textContent = texto;
            link.appendChild(linha);
        });
        const item = document.createElement("li");
        item.appendChild(link);
        lista.appendChild(item);
    });
    quadro.append(resumo, lista);
    return quadro;
}

// As regras do Google (https://ai.google.dev/gemini-api/terms) exigem as sugestoes junto da resposta, como
// vieram e sempre a vista. E HTML de fora: so em iframe isolado, sem script, formulario nem acesso a pagina.
function montarSugestoes(sugestoes) {
    const validas = (Array.isArray(sugestoes) ? sugestoes : [])
        .filter((html) => typeof html === "string" && html.trim())
        .slice(0, MAXIMO_SUGESTOES);
    if (!validas.length) return null;

    const grupo = document.createElement("div");
    grupo.className = "sugestoes-google";
    validas.forEach((html, indice) => {
        const quadro = document.createElement("iframe");
        // O segundo libera a aba que o toque abre: sem ele, a pagina do Google abriria sem funcionar.
        quadro.setAttribute("sandbox", "allow-popups allow-popups-to-escape-sandbox");
        quadro.referrerPolicy = "no-referrer";
        quadro.title = `Sugestões de busca do Google${validas.length > 1 ? ` (${indice + 1} de ${validas.length})` : ""}`;
        quadro.srcdoc = CABECALHO_SUGESTOES + html;
        grupo.appendChild(quadro);
    });
    return grupo;
}

if (typeof module !== "undefined") module.exports = { lerFonte, montarFontes, montarSugestoes, mostrarAndamento, ligarPesquisa };
