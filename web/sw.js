// Service worker: precache de toda la app y respuesta desde caché (funciona sin conexión).
// IMPORTANTE: cualquier cambio en web/ exige subir VERSION y ejecutar `npm run sellar-sw`
// (lo vigila tests-js/pwa.test.js). Si no, los usuarios seguirían con la versión cacheada.
const VERSION = "v2";

// Prefijo propio: en GitHub Pages todos los proyectos de un usuario comparten origen
const PREFIJO = "conversor-temperaturas-";
const CACHE = PREFIJO + VERSION;

// Rutas relativas a sw.js: funciona en la raíz de un dominio o en un subdirectorio
const PRECACHE = [
  "./",
  "./app.js",
  "./entrada.js",
  "./estilos.css",
  "./formato.js",
  "./iconos/apple-touch-icon.png",
  "./iconos/favicon.svg",
  "./iconos/icono-192.png",
  "./iconos/icono-512.png",
  "./iconos/icono-maskable-512.png",
  "./iconos/icono.svg",
  "./index.html",
  "./manifest.webmanifest",
  "./temperatura.js",
];

self.addEventListener("install", (evento) => {
  evento.waitUntil(
    caches.open(CACHE)
      // cache: "reload" evita guardar copias viejas de la caché HTTP
      .then((cache) => cache.addAll(PRECACHE.map((url) => new Request(url, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches.keys()
      .then((nombres) => Promise.all(
        nombres
          .filter((n) => n.startsWith(PREFIJO) && n !== CACHE)
          .map((n) => caches.delete(n)),
      ))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (evento) => {
  const peticion = evento.request;
  if (peticion.method !== "GET" || new URL(peticion.url).origin !== self.location.origin) return;

  const esNavegacion = peticion.mode === "navigate";
  evento.respondWith(
    caches.match(peticion, { cacheName: CACHE, ignoreSearch: esNavegacion })
      .then((enCache) => enCache || fetch(peticion))
      .catch(() => (esNavegacion ? caches.match("./index.html", { cacheName: CACHE }) : Response.error())),
  );
});
