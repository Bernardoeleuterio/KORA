// Transforma o Markdown das respostas em HTML seguro. As respostas podem citar
// texto de notas, entao nada vai para a tela sem passar pelo DOMPurify.

const URL_MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11.12.0/dist/mermaid.min.js";
const HASH_MERMAID = "sha384-o+g/BxPwhi0C3RK7oQBxQuNimeafQ3GE/ST4iT2BxVI4Wzt60SH4pq9iXVYujjaS";

const REGRAS_HTML = {
    USE_PROFILES: { html: true },
    // Imagens de fora ficam bloqueadas: o endereco poderia levar dados das notas.
    FORBID_TAGS: [
        "img", "picture", "source", "video", "audio", "style",
        "form", "input", "button", "textarea", "select",
    ],
    FORBID_ATTR: ["style", "class", "id", "background", "poster"],
};

let carregamentoMermaid = null;
let totalDiagramas = 0;

// So e baixado (2,7 MB) quando aparece o primeiro diagrama.
function carregarMermaid() {
    if (!carregamentoMermaid) {
        carregamentoMermaid = new Promise((resolver, rejeitar) => {
            const script = document.createElement("script");
            script.src = URL_MERMAID;
            script.integrity = HASH_MERMAID;
            script.crossOrigin = "anonymous";
            script.onload = () => {
                window.mermaid.initialize({ startOnLoad: false, theme: "dark", securityLevel: "strict" });
                resolver(window.mermaid);
            };
            script.onerror = () => {
                carregamentoMermaid = null;
                script.remove();
                rejeitar(new Error("Nao consegui baixar o Mermaid"));
            };
            document.head.appendChild(script);
        });
    }
    return carregamentoMermaid;
}

async function desenharDiagrama(bloco, codigo) {
    totalDiagramas += 1;
    const id = `diagrama-${totalDiagramas}`;
    try {
        const mermaid = await carregarMermaid();
        const { svg } = await mermaid.render(id, codigo);
        const diagrama = document.createElement("div");
        diagrama.className = "diagrama";
        diagrama.innerHTML = svg;
        bloco.replaceWith(diagrama);
    } catch (erro) {
        // Diagrama invalido ou sem internet: o codigo continua na tela.
        console.error("Falha ao desenhar o diagrama:", erro);
        document.getElementById(`d${id}`)?.remove();
    }
}

async function copiarTexto(botao, texto) {
    try {
        await navigator.clipboard.writeText(texto);
        botao.textContent = "Copiado";
    } catch {
        botao.textContent = "Não copiou";
    }
    setTimeout(() => {
        botao.textContent = "Copiar";
    }, 2000);
}

function montarBlocoDeCodigo(pre, ehDiagrama) {
    const codigo = pre.textContent.replace(/\n$/, "");
    const bloco = document.createElement("div");
    bloco.className = "bloco-codigo";
    const botao = document.createElement("button");
    botao.type = "button";
    botao.className = "botao-copiar";
    botao.textContent = "Copiar";
    botao.addEventListener("click", () => copiarTexto(botao, codigo));
    pre.replaceWith(bloco);
    bloco.append(botao, pre);
    if (ehDiagrama) {
        desenharDiagrama(bloco, codigo);
    }
}

function renderizarMarkdown(elemento, texto) {
    // A linguagem do bloco vem antes da limpeza, que remove as classes.
    const linguagens = [];
    marked.walkTokens(marked.lexer(texto), (token) => {
        if (token.type === "code") linguagens.push((token.lang || "").trim().toLowerCase());
    });

    elemento.innerHTML = DOMPurify.sanitize(marked.parse(texto, { gfm: true, breaks: true }), REGRAS_HTML);

    const blocos = [...elemento.querySelectorAll("pre")];
    blocos.forEach((pre, indice) => {
        // Um <pre> escrito em HTML na resposta desalinharia a lista: ai nenhum vira diagrama.
        const ehDiagrama = blocos.length === linguagens.length && linguagens[indice] === "mermaid";
        montarBlocoDeCodigo(pre, ehDiagrama);
    });
    elemento.querySelectorAll("table").forEach((tabela) => {
        const rolavel = document.createElement("div");
        rolavel.className = "tabela-rolavel";
        tabela.replaceWith(rolavel);
        rolavel.appendChild(tabela);
    });
    elemento.querySelectorAll("a").forEach((link) => {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
    });
}
