const test = require("node:test");
const assert = require("node:assert/strict");

const { deBase64url, paraBase64url, lerOpcoes, escreverCredencial, nomeDoAparelho } = require("../../frontend/js/entrada.js");

test("base64url vai e volta com qualquer byte", () => {
    for (let tamanho = 0; tamanho < 260; tamanho++) {
        const bytes = Uint8Array.from({ length: tamanho }, (_, i) => (i * 7 + 251) % 256);
        const texto = paraBase64url(bytes.buffer);
        assert.equal(texto, Buffer.from(bytes).toString("base64url"));
        assert.deepEqual(new Uint8Array(deBase64url(texto)), bytes);
    }
});

test("as opcoes chegam ao navegador em bytes, e o resto fica como veio", () => {
    const lidas = lerOpcoes({
        challenge: "AQID",
        rpId: "localhost",
        userVerification: "required",
        user: { id: "BAU", name: "KORA" },
        excludeCredentials: [{ id: "Bg", type: "public-key" }],
    });
    assert.deepEqual(new Uint8Array(lidas.challenge), Uint8Array.of(1, 2, 3));
    assert.deepEqual(new Uint8Array(lidas.user.id), Uint8Array.of(4, 5));
    assert.deepEqual(new Uint8Array(lidas.excludeCredentials[0].id), Uint8Array.of(6));
    assert.equal(lidas.userVerification, "required");
    assert.equal("allowCredentials" in lidas, false);
});

test("a credencial vai so com os campos que existem", () => {
    const bytes = (...valores) => Uint8Array.from(valores).buffer;
    const escrita = escreverCredencial({
        id: "AQ",
        rawId: bytes(1),
        type: "public-key",
        response: { clientDataJSON: bytes(2), authenticatorData: bytes(3), signature: bytes(4), userHandle: null },
    });
    assert.deepEqual(escrita, {
        id: "AQ",
        rawId: "AQ",
        type: "public-key",
        response: { clientDataJSON: "Ag", authenticatorData: "Aw", signature: "BA" },
    });
});

test("nome do aparelho", () => {
    const nome = (userAgent, maxTouchPoints = 0) => nomeDoAparelho({ userAgent, maxTouchPoints });
    assert.equal(nome("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", 5), "iPhone");
    assert.equal(nome("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 5), "iPad");
    assert.equal(nome("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"), "Mac");
    assert.equal(nome("Mozilla/5.0 (Linux; Android 14)", 5), "Celular Android");
    assert.equal(nome("Mozilla/5.0 (Windows NT 10.0)"), "Computador Windows");
    assert.equal(nome(""), "Aparelho");
});
