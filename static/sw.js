// Minimal service worker: makes the app installable and keeps the page shell available offline.
const CACHE = "reelnotes-v5";
const SHELL = ["/", "/app.js", "/app.css", "/vendor/marked.min.js", "/vendor/purify.min.js", "/icon-192.png"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)));
  self.skipWaiting();
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return; // never cache API calls
  e.respondWith(
    fetch(e.request)
      .then((r) => { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(url.pathname === "/" ? "/" : e.request, copy)); return r; })
      .catch(() => caches.match(url.pathname === "/" ? "/" : e.request))
  );
});
