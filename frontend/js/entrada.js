// Entrar com Face ID, digital ou PIN do aparelho, com a senha de reserva (ver backend/entrada.py).
// Quem confere o rosto ou o dedo e o proprio aparelho: aqui e no servidor so chega a prova de que deu certo.

const ENTRADA_NAO_DEU =
    "Não deu para entrar assim. Se este aparelho ainda não foi cadastrado, entre com a senha primeiro.";
const ENTRADA_FORA_DO_AR = "Não consegui conferir os aparelhos agora. Tente de novo daqui a pouco ou use a senha.";
const ENTRADA_SEM_REDE = "Não consegui falar com a KORA. Confira a internet e tente de novo.";

function deBase64url(texto) {
    const base64 = texto.replace(/-/g, "+").replace(/_/g, "/");
    return Uint8Array.from(atob(base64), (letra) => letra.charCodeAt(0)).buffer;
}

function paraBase64url(dados) {
    let texto = "";
    new Uint8Array(dados).forEach((byte) => (texto += String.fromCharCode(byte)));
    return btoa(texto).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// O JSON do servidor no formato que o navegador pede. O proprio navegador so sabe fazer isto nas versoes recentes.
function lerOpcoes(opcoes) {
    const lista = (itens = []) => itens.map((item) => ({ ...item, id: deBase64url(item.id) }));
    const lidas = { ...opcoes, challenge: deBase64url(opcoes.challenge) };
    if (opcoes.user) lidas.user = { ...opcoes.user, id: deBase64url(opcoes.user.id) };
    if (opcoes.excludeCredentials) lidas.excludeCredentials = lista(opcoes.excludeCredentials);
    if (opcoes.allowCredentials) lidas.allowCredentials = lista(opcoes.allowCredentials);
    return lidas;
}

function escreverCredencial(credencial) {
    const resposta = {};
    ["clientDataJSON", "attestationObject", "authenticatorData", "signature", "userHandle"].forEach((campo) => {
        if (credencial.response[campo]) resposta[campo] = paraBase64url(credencial.response[campo]);
    });
    return { id: credencial.id, rawId: paraBase64url(credencial.rawId), type: credencial.type, response: resposta };
}

// So para a lista: a pessoa reconhece "iPhone" melhor do que um codigo.
function nomeDoAparelho({ userAgent = "", maxTouchPoints = 0 }) {
    if (/iPhone/.test(userAgent)) return "iPhone";
    // O iPad se apresenta como Mac.
    if (/iPad/.test(userAgent) || (/Macintosh/.test(userAgent) && maxTouchPoints > 1)) return "iPad";
    if (/Android/.test(userAgent)) return "Celular Android";
    if (/Windows/.test(userAgent)) return "Computador Windows";
    return /Macintosh/.test(userAgent) ? "Mac" : "Aparelho";
}

// O servidor aceita este token? O /ws recusa com o codigo 1008, mas no Render ele se perde: a conexao so cai,
// com 1006, uns 20 s depois. So o 401 e um "nao" ("recusado"). Erro de rede ou 5xx e o servidor acordando, e
// 404 e a KORA sem senha: nos dois a resposta e "", e quem decide e a conexao.
async function perguntarAcesso(token) {
    // O cabecalho nao leva estes caracteres, ou perde o espaco das pontas: a resposta seria sobre outra senha.
    if (token !== token.trim() || /[^\x20-\xff]/.test(token)) return "sem conferir";
    try {
        const headers = token ? { Authorization: `Bearer ${token}` } : {};
        const resposta = await fetch("/entrada/aparelhos", { headers, cache: "no-store" });
        if (resposta.status === 401) return "recusado";
        // Em JSON, o 503 e da propria KORA, que nao conseguiu ler os aparelhos; o do Render e uma pagina.
        const daKora = (resposta.headers.get("content-type") || "").includes("json");
        return resposta.status === 503 && daKora ? "sem conferir" : "";
    } catch {
        return "";
    }
}

class Entrada {
    constructor(usarToken) {
        this.usarToken = usarToken;
        this.token = "";
        this.tela = null;
        this.janela = null;
        this.podeCadastrar = false;
        this.comSenha = false;
        this.botoes = [...document.querySelectorAll("[data-entrada]")];
        this.botoes.forEach((botao) =>
            botao.addEventListener("click", (evento) => {
                // As sugestoes tratam os proprios botoes; este nao envia mensagem.
                evento.stopPropagation();
                this.abrirLista();
            })
        );
    }

    // --- Entrar ---

    // O servidor recusou. `haviaToken`: a pessoa ja tinha uma senha ou uma sessao, que deixou de valer.
    pedir(haviaToken) {
        const senhaErrada = this.comSenha;
        this.comSenha = false;
        this._abrirTela(senhaErrada ? "Senha incorreta." : haviaToken ? "Sua entrada deixou de valer. Entre de novo." : "");
        if (senhaErrada || !this.botaoRosto) this._mostrarSenha();
        else this.botaoRosto.focus();
    }

    // O servidor nao conseguiu conferir a sessao. A conexao segue tentando, e a senha entra mesmo assim.
    semConferir() {
        this._abrirTela(ENTRADA_FORA_DO_AR);
    }

    _abrirTela(aviso) {
        this.janela?.close();
        if (!this.tela) this._montarTela();
        this._ocupar(false);
        this._avisar(aviso);
        document.querySelector(".hud").inert = true;
        this.tela.hidden = false;
    }

    _montarTela() {
        this.tela = this._criar("section", "", document.body);
        this.tela.className = "entrada";
        this.tela.setAttribute("role", "dialog");
        this.tela.setAttribute("aria-modal", "true");
        this.tela.setAttribute("aria-label", "Entrar na KORA");
        const caixa = this._criar("div", "", this.tela);
        this._criar("p", "KORA", caixa).className = "marca";
        // Aparece mesmo sem leitor neste computador: o navegador oferece usar o celular.
        if (window.PublicKeyCredential) {
            this.botaoRosto = this._botao("Entrar com Face ID ou digital", caixa, () => this._entrarComAparelho());
            this.botaoRosto.classList.add("principal");
        }
        this.aviso = this._criar("p", "", caixa);
        this.aviso.className = "entrada-aviso";
        this.aviso.setAttribute("role", "status");
        this.abrirSenha = this._botao("Usar a senha", caixa, () => this._mostrarSenha(), "bom-dia-link");

        this.formulario = this._criar("form", "", caixa);
        this.formulario.hidden = true;
        const rotulo = this._criar("label", "Senha da KORA", this.formulario);
        this.senha = this._criar("input", "", rotulo);
        this.senha.type = "password";
        this.senha.autocomplete = "current-password";
        this.senha.required = true;
        this._botao("Entrar", this.formulario, null).type = "submit";
        const ajuda = this._criar("details", "", this.formulario);
        this._criar("summary", "Não lembro da senha", ajuda);
        this._criar(
            "p",
            "Ela está no painel do Render, no serviço da KORA, em Environment, com o nome KORA_ACCESS_TOKEN. Lá dá para ver ou trocar.",
            ajuda
        );
        this.formulario.addEventListener("submit", (evento) => {
            evento.preventDefault();
            const senha = this.senha.value;
            this.senha.value = "";
            if (senha) this._entrar(senha, true);
        });
    }

    _mostrarSenha() {
        this.formulario.hidden = false;
        this.abrirSenha.hidden = true;
        this.senha.focus();
    }

    async _entrarComAparelho() {
        this._ocupar(true);
        this._avisar("");
        try {
            const opcoes = await this._pedido("/entrada/desafio", { method: "POST" });
            const credencial = await navigator.credentials.get({ publicKey: lerOpcoes(opcoes) });
            const { sessao } = await this._pedido("/entrada/entrar", {
                method: "POST",
                body: JSON.stringify({ desafio: opcoes.challenge, credencial: escreverCredencial(credencial) }),
            });
            this._entrar(sessao, false);
        } catch (erro) {
            this._ocupar(false);
            this._avisar(erro.semRede ? ENTRADA_SEM_REDE : erro.status >= 500 ? ENTRADA_FORA_DO_AR : ENTRADA_NAO_DEU);
        }
    }

    _entrar(token, comSenha) {
        this._ocupar(true);
        this._avisar("Entrando…");
        this.comSenha = comSenha;
        this.usarToken(token);
    }

    // A senha fica sempre a mao: ela entra ate quando o resto falha.
    _ocupar(ocupado) {
        if (this.botaoRosto) this.botaoRosto.disabled = ocupado;
    }

    _avisar(texto) {
        this.aviso.textContent = texto;
    }

    // --- Os aparelhos cadastrados ---

    // Chamado quando a conexao abre: o token foi aceito.
    async aoConectar(token) {
        this.comSenha = false;
        document.querySelector(".hud").inert = false;
        if (this.tela) this.tela.hidden = true;
        if (this.token === token) return;
        this.token = token;
        // Sem token, o servidor nao pede senha: nada disto existe.
        if (!token) return;
        const suporta =
            window.PublicKeyCredential &&
            (await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable().catch(() => false));
        try {
            const { origens, aparelhos } = await this._pedido("/entrada/aparelhos");
            this.podeCadastrar = Boolean(suporta) && origens.includes(window.location.origin);
            this._mostrarBotoes(aparelhos);
        } catch (erro) {
            console.warn("Aparelhos sem carregar:", erro.message);
        }
    }

    _mostrarBotoes(aparelhos) {
        const novo = this.podeCadastrar && !this._cadastradoAqui(aparelhos);
        this.botoes.forEach((botao) => {
            // Sem leitor neste aparelho, ainda da para ver e remover os outros.
            botao.hidden = !this.podeCadastrar && !aparelhos.length;
            botao.classList.toggle("entrada-novo", novo);
            botao.textContent = novo ? "Entrar com Face ID neste aparelho" : "Aparelhos com Face ID";
        });
    }

    // Quem entrou com a senha nao tem sessao de aparelho: vale o que ficou anotado aqui no cadastro.
    _cadastradoAqui(aparelhos) {
        const anotado = lerGuardado("localStorage", "kora_aparelho");
        return aparelhos.some(({ id, este }) => este || id === anotado);
    }

    async abrirLista() {
        if (!this.janela) {
            this.janela = this._criar("dialog", "", document.body);
            this.janela.className = "entrada-janela";
            this.janela.setAttribute("aria-label", "Entrar com Face ID");
        }
        this._desenharLista(null, "Carregando…");
        if (!this.janela.open) this.janela.showModal();
        await this._recarregarLista("");
    }

    async _recarregarLista(aviso) {
        try {
            const { aparelhos } = await this._pedido("/entrada/aparelhos");
            this._mostrarBotoes(aparelhos);
            this._desenharLista(aparelhos, aviso);
        } catch (erro) {
            this._desenharLista(null, aviso || "Não consegui ver os aparelhos agora. Tente de novo daqui a pouco.");
        }
    }

    _desenharLista(aparelhos, aviso) {
        this.janela.replaceChildren();
        this._criar("h2", "Entrar com Face ID", this.janela);
        this._criar(
            "p",
            "Neste aparelho, a KORA abre com o rosto, a digital ou o PIN dele. A senha continua funcionando.",
            this.janela
        );
        if (aparelhos && this.podeCadastrar && !this._cadastradoAqui(aparelhos)) {
            this._botao("Entrar com Face ID neste aparelho", this.janela, (evento) => this._cadastrar(evento.target)).classList.add("principal");
        }
        const linhaDoAviso = this._criar("p", aviso, this.janela);
        linhaDoAviso.className = "entrada-aviso";
        linhaDoAviso.setAttribute("role", "status");
        if (aparelhos?.length) {
            this._criar("h3", "Aparelhos cadastrados", this.janela);
            const lista = this._criar("ul", "", this.janela);
            aparelhos.forEach((aparelho) => this._desenharAparelho(aparelho, lista));
        }
        this._botao("Fechar", this.janela, () => this.janela.close(), "bom-dia-link");
    }

    _desenharAparelho(aparelho, lista) {
        const linha = this._criar("li", "", lista);
        const este = aparelho.este || aparelho.id === lerGuardado("localStorage", "kora_aparelho");
        this._criar("span", este ? `${aparelho.apelido} (este)` : aparelho.apelido, linha);
        this._botao("Remover", linha, () => {
            linha.replaceChildren();
            const pergunta = aparelho.este
                ? `Remover ${aparelho.apelido}? É este aqui: você vai precisar entrar de novo.`
                : `Remover ${aparelho.apelido}? Ele deixa de entrar com Face ID. Se a senha estiver salva nele, ela continua valendo.`;
            this._criar("p", pergunta, linha);
            const botoes = this._criar("div", "", linha);
            botoes.className = "pedido-botoes";
            this._botao("Remover", botoes, (evento) => this._remover(aparelho, evento.target));
            this._botao("Não", botoes, () => this._recarregarLista("")).focus();
        }, "bom-dia-link").setAttribute("aria-label", `Remover ${aparelho.apelido}`);
    }

    async _cadastrar(botao) {
        botao.disabled = true;
        let aviso = "Pronto. Da próxima vez, é só usar o Face ID, a digital ou o PIN.";
        try {
            const opcoes = await this._pedido("/entrada/aparelhos/desafio", { method: "POST" });
            const credencial = await navigator.credentials.create({ publicKey: lerOpcoes(opcoes) });
            const { id } = await this._pedido("/entrada/aparelhos", {
                method: "POST",
                body: JSON.stringify({
                    desafio: opcoes.challenge,
                    credencial: escreverCredencial(credencial),
                    apelido: nomeDoAparelho(navigator),
                }),
            });
            guardar("localStorage", "kora_aparelho", id);
        } catch (erro) {
            if (erro.name === "InvalidStateError") {
                aviso = "Este aparelho já está cadastrado, talvez pela sua conta do iCloud ou do Google. Já dá para entrar com ele.";
            } else if (erro.status === 503) {
                aviso = "Não consegui salvar este aparelho, então ele ainda não está cadastrado. Tente de novo daqui a pouco.";
            } else if (erro.semRede) {
                aviso = ENTRADA_SEM_REDE;
            } else {
                aviso = "O aparelho não foi cadastrado. Se quiser, tente de novo.";
            }
        }
        await this._recarregarLista(aviso);
    }

    async _remover(aparelho, botao) {
        botao.disabled = true;
        let aviso = `${aparelho.apelido} foi removido.`;
        try {
            await this._pedido(`/entrada/aparelhos/${aparelho.id}`, { method: "DELETE" });
        } catch (erro) {
            aviso =
                erro.status === 503
                    ? `Bloqueei ${aparelho.apelido}, mas não consegui salvar: ele pode voltar quando a KORA reiniciar. Tente remover de novo daqui a pouco.`
                    : `Não consegui remover ${aparelho.apelido}. Tente de novo.`;
        }
        if (aparelho.este) {
            // A sessao desta tela acabou de cair: o ping faz o servidor avisar, e a tela de entrada abre.
            this.janela.close();
            verificarConexao();
            return;
        }
        await this._recarregarLista(aviso);
    }

    // --- Pecas ---

    async _pedido(endereco, opcoes = {}) {
        const headers = { "Content-Type": "application/json" };
        if (this.token) headers.Authorization = `Bearer ${this.token}`;
        let resposta;
        try {
            resposta = await fetch(endereco, { ...opcoes, headers, cache: "no-store" });
        } catch {
            throw Object.assign(new Error("sem rede"), { semRede: true });
        }
        if (!resposta.ok) throw Object.assign(new Error(`status ${resposta.status}`), { status: resposta.status });
        return resposta.json();
    }

    _botao(texto, pai, aoTocar, classe = "hud-botao") {
        const botao = this._criar("button", texto, pai);
        botao.type = "button";
        botao.className = classe;
        if (aoTocar) botao.addEventListener("click", aoTocar);
        return botao;
    }

    _criar(tag, texto, pai) {
        const elemento = document.createElement(tag);
        elemento.textContent = texto;
        return pai.appendChild(elemento);
    }
}

// Nos testes (Node) ha `module`; no navegador, as funcoes ficam globais.
if (typeof module !== "undefined") {
    module.exports = { deBase64url, paraBase64url, lerOpcoes, escreverCredencial, nomeDoAparelho, perguntarAcesso, Entrada };
}
