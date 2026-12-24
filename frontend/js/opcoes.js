// Botoes de resposta embaixo de uma pergunta da KORA (ver backend/brain/opcoes.py).
// O texto vem do modelo, entao so textContent. enviarMensagem desativa os botoes.
function montarOpcoes({ itens, de_terceiros }) {
    const grupo = document.createElement("div");
    grupo.className = "opcoes";
    grupo.setAttribute("role", "group");
    grupo.setAttribute("aria-label", "Opções de resposta");
    itens.forEach((item) => {
        const botao = document.createElement("button");
        botao.type = "button";
        botao.className = "hud-botao";
        botao.dir = "auto";
        botao.textContent = item;
        botao.addEventListener("click", () => enviarMensagem(item, { opcao: { de_terceiros } }));
        grupo.appendChild(botao);
    });
    return grupo;
}
