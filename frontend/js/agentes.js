// Cartao da tarefa que um agente local (Claude ou Antigravity) faz em segundo plano: so existe com a KORA
// rodando no computador e os agentes ligados. O pedido, a resposta, os nomes e as mudancas vem do agente ou
// do projeto, entao so textContent.

const ESPERA_AGENTE_MS = 2000;
const CHAVE_AGENTE_VISTO = "kora_agente_visto";
const ANDAMENTO_DO_AGENTE = { preparando: "Preparando a cópia do projeto", rodando: "Trabalhando em segundo plano" };

function criarElemento(tipo, classe, texto) {
    const elemento = document.createElement(tipo);
    if (classe) elemento.className = classe;
    if (texto !== undefined) elemento.textContent = texto;
    return elemento;
}

function tempoDoAgente(segundos) {
    return `${Math.floor(segundos / 60)}:${String(Math.floor(segundos % 60)).padStart(2, "0")}`;
}

function classeDaLinha(linha) {
    if (/^(diff --git|index |--- |\+\+\+ |new file|deleted file)/.test(linha)) return "diff-arquivo";
    if (linha.startsWith("@@")) return "diff-lugar";
    if (linha.startsWith("+")) return "diff-mais";
    return linha.startsWith("-") ? "diff-menos" : "";
}

function montarSanfona(titulo, conteudo, aberta) {
    const quadro = criarElemento("details");
    quadro.open = aberta;
    quadro.append(criarElemento("summary", "", titulo), conteudo);
    return quadro;
}

function montarResultadoDoAgente(tarefa) {
    const partes = [];
    if (tarefa.resposta) {
        const resposta = criarElemento("p", "agente-resposta", tarefa.resposta);
        resposta.dir = "auto";
        partes.push(montarSanfona(`O que o ${tarefa.agente} respondeu`, resposta, true));
    }
    if (tarefa.arquivos.length) {
        const lista = criarElemento("ul", "agente-arquivos");
        tarefa.arquivos.forEach(({ nome, tipo }) => {
            const item = criarElemento("li");
            item.append(criarElemento("span", "", nome), criarElemento("small", "", tipo));
            lista.appendChild(item);
        });
        if (tarefa.mais_arquivos) lista.appendChild(criarElemento("li", "", `e mais ${tarefa.mais_arquivos}`));
        const total = tarefa.arquivos.length + tarefa.mais_arquivos;
        partes.push(montarSanfona(`Arquivos mudados (${total})`, lista, total <= 6));
    }
    if (tarefa.diff) {
        const diff = criarElemento("pre", "agente-diff");
        diff.tabIndex = 0;
        tarefa.diff.split("\n").forEach((linha) => diff.appendChild(criarElemento("span", classeDaLinha(linha), `${linha}\n`)));
        partes.push(montarSanfona("O que foi alterado", diff, false));
    }
    if (tarefa.arquivos.length && tarefa.copia) {
        const copia = criarElemento("p", "agente-copia", "A cópia está em ");
        copia.appendChild(criarElemento("code", "", tarefa.copia));
        partes.push(copia);
    }
    return partes;
}

function montarCartaoDoAgente(tarefa, cancelar) {
    const andando = tarefa.estado in ANDAMENTO_DO_AGENTE;
    const quadro = criarElemento("section", `agente agente-${andando ? "andando" : tarefa.estado}`);
    quadro.setAttribute("aria-label", `Tarefa do ${tarefa.agente}`);
    const topo = criarElemento("header");
    topo.append(
        criarElemento("h3", "", tarefa.agente),
        criarElemento("span", "agente-projeto", tarefa.projeto),
        criarElemento("span", "agente-tempo", tempoDoAgente(tarefa.segundos))
    );
    const pedido = criarElemento("p", "agente-pedido", tarefa.pedido);
    pedido.dir = "auto";
    pedido.title = tarefa.pedido;
    const situacao = criarElemento("p", "agente-situacao", andando ? ANDAMENTO_DO_AGENTE[tarefa.estado] : tarefa.mensagem);
    situacao.setAttribute("role", "status");
    quadro.append(topo, pedido, situacao);
    if (andando) {
        const botao = criarElemento("button", "hud-botao", "Cancelar");
        botao.type = "button";
        botao.addEventListener("click", () => {
            botao.disabled = true;
            cancelar();
        });
        quadro.append(criarElemento("small", "agente-modo", tarefa.modo), botao);
    } else {
        quadro.append(...montarResultadoDoAgente(tarefa));
    }
    return quadro;
}

class AgenteNaTela {
    // `colocar(quadro)` poe o cartao no fim da conversa e devolve o elemento a remover depois.
    // `aoTerminar` so e chamado se a tarefa acabou com a tela aberta.
    constructor(token, colocar, aoTerminar = () => {}) {
        this.token = token;
        this.colocar = colocar;
        this.aoTerminar = aoTerminar;
        this.ligado = false;
        this.tarefa = null;
        this.bolha = null;
        this.espera = null;
        this.relogio = null;
    }

    ligar(ligado) {
        this.ligado = ligado;
        this.conferir();
    }

    async conferir(caminho = "/agentes/tarefa", method = "GET") {
        clearTimeout(this.espera);
        if (!this.ligado) return;
        try {
            const resposta = await fetch(caminho, { method, cache: "no-store", headers: { Authorization: `Bearer ${this.token}` } });
            if (!resposta.ok) throw new Error(`HTTP ${resposta.status}`);
            this.mostrar((await resposta.json()).tarefa);
        } catch (erro) {
            console.warn("Nao deu para ver a tarefa do agente:", erro);
        }
        clearTimeout(this.espera);
        if (this.tarefa && this.tarefa.estado in ANDAMENTO_DO_AGENTE) {
            this.espera = setTimeout(() => this.conferir(), ESPERA_AGENTE_MS);
        }
    }

    mostrar(tarefa) {
        if (!tarefa) return;
        const anterior = this.tarefa;
        const marca = `${tarefa.id} ${tarefa.estado}`;
        const andando = tarefa.estado in ANDAMENTO_DO_AGENTE;
        const mesma = anterior && anterior.id === tarefa.id;
        if (mesma && anterior.estado === tarefa.estado) {
            this.tarefa = tarefa;
            this.acertarRelogio();
            return;
        }
        // Ao abrir a pagina, um resultado que ja apareceu neste navegador nao volta.
        if (!mesma && !andando && lerGuardado("localStorage", CHAVE_AGENTE_VISTO) === marca) return;
        this.tarefa = tarefa;
        const quadro = montarCartaoDoAgente(tarefa, () => this.conferir("/agentes/cancelar", "POST"));
        if (mesma && andando) {
            this.quadro.replaceWith(quadro);
        } else {
            // O fim vai para o fim da conversa, que pode ter andado enquanto isso.
            if (mesma) this.bolha.remove();
            this.bolha = this.colocar(quadro);
        }
        this.quadro = quadro;
        if (!andando) guardar("localStorage", CHAVE_AGENTE_VISTO, marca);
        if (!andando && mesma) this.aoTerminar();
        this.acertarRelogio();
    }

    acertarRelogio() {
        clearInterval(this.relogio);
        const { segundos, estado } = this.tarefa;
        const visor = this.quadro.querySelector(".agente-tempo");
        const inicio = Date.now() - segundos * 1000;
        visor.textContent = tempoDoAgente(segundos);
        if (!(estado in ANDAMENTO_DO_AGENTE)) return;
        this.relogio = setInterval(() => (visor.textContent = tempoDoAgente((Date.now() - inicio) / 1000)), 1000);
    }
}

if (typeof module !== "undefined") module.exports = { AgenteNaTela, montarCartaoDoAgente, tempoDoAgente, classeDaLinha };
