// Service worker: deixa a tela abrir sem internet. Guarda so os arquivos da
// propria tela, na instalacao, e usa a copia apenas quando a rede falha. Todo o
// resto (/ws, /painel, /chat) passa direto: respostas e token nunca entram aqui.
// O servidor preenche a versao e a lista (ver backend/tela_offline.py).
const CACHE = "kora-tela-__VERSAO__";
const ARQUIVOS = ["__ARQUIVOS__"];

self.addEventListener("install", (evento) => {
    self.skipWaiting();
    // "reload": sem isso, o cache do navegador poderia entregar um arquivo da versao anterior.
    const pedidos = ARQUIVOS.map((arquivo) => new Request(arquivo, { cache: "reload" }));
    evento.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(pedidos)));
});

self.addEventListener("activate", (evento) => {
    evento.waitUntil(
        caches
            .keys()
            .then((nomes) => Promise.all(nomes.filter((nome) => nome !== CACHE).map((nome) => caches.delete(nome))))
            .then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (evento) => {
    const endereco = new URL(evento.request.url);
    if (evento.request.method !== "GET" || endereco.origin !== self.location.origin) return;
    const caminho = endereco.pathname === "/index.html" ? "/" : endereco.pathname;
    if (!ARQUIVOS.includes(caminho)) return;
    evento.respondWith(redePrimeiro(evento.request, caminho));
});

// Tocar no aviso de um compromisso (ver js/avisos.js) volta para a KORA.
self.addEventListener("notificationclick", (evento) => {
    evento.notification.close();
    evento.waitUntil(
        self.clients
            .matchAll({ type: "window" })
            .then(([aberta]) => (aberta ? aberta.focus() : self.clients.openWindow("/")))
    );
});

async function redePrimeiro(pedido, caminho) {
    const copia = () => caches.match(caminho, { cacheName: CACHE });
    try {
        // "no-cache": confere com o servidor se o arquivo mudou, em vez de confiar no cache do navegador.
        const resposta = await fetch(pedido, { cache: "no-cache" });
        // 5xx: o servidor caiu ou ainda esta acordando.
        return resposta.status < 500 ? resposta : (await copia()) || resposta;
    } catch (erro) {
        const guardada = await copia();
        if (guardada) return guardada;
        throw erro;
    }
}
