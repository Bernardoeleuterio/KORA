// Pesquisa profunda na web: o botao que marca a proxima mensagem, o andamento durante a espera
// e as fontes embaixo da resposta. A pesquisa em si e do servidor.

const FONTES_ABERTAS = 3;
const TEXTO_PENSANDO = "Pensando";

const botaoPesquisa = document.getElementById("botao-pesquisa");
const campoDaPesquisa = document.getElementById("campo-mensagem");
const textoDaEspera = document.querySelector('.estado [data-para="pensando"]');
const convitePadrao = campoDaPesquisa.placeholder;

// Vale so para a proxima mensagem: app.js desliga ao enviar.
let pesquisaLigada = false;
// So o servidor sabe se tem a chave da pesquisa: ate ele dizer, o botao fica escondido.
let semPesquisa = false;

function ligarPesquisa(ligada) {
    pesquisaLigada = ligada && !semPesquisa;
    botaoPesquisa.setAttribute("aria-pressed", String(pesquisaLigada));
    // A cor sozinha nao bastaria para mostrar que esta ligado.
    campoDaPesquisa.placeholder = pesquisaLigada ? "Pesquisar na web" : convitePadrao;
}

function oferecerPesquisa(disponivel) {
    semPesquisa = !disponivel;
    botaoPesquisa.hidden = semPesquisa;
    if (semPesquisa) ligarPesquisa(false);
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
    // O texto cita as fontes pelo numero: cada uma guarda o seu, mesmo que outra nao apareca.
    const lidas = (Array.isArray(fontes) ? fontes : []).map((fonte, i) => ({ ...lerFonte(fonte), numero: i + 1 }));
    const validas = lidas.filter((fonte) => fonte.endereco);
    if (!validas.length) return null;

    const quadro = document.createElement("details");
    quadro.className = "fontes";
    quadro.open = validas.length <= FONTES_ABERTAS;
    const resumo = document.createElement("summary");
    resumo.textContent = `Fontes (${validas.length})`;
    const lista = document.createElement("ol");
    validas.forEach(({ titulo, endereco, site, numero }) => {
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
        item.value = numero;
        item.appendChild(link);
        lista.appendChild(item);
    });
    quadro.append(resumo, lista);
    return quadro;
}

if (typeof module !== "undefined") module.exports = { lerFonte, montarFontes, mostrarAndamento, ligarPesquisa, oferecerPesquisa };
