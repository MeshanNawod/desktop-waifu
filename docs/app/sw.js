// Doni phone app: works offline after the first visit.
// The app files are cached on install; the 3D libraries and models are cached the first time they load.
const VERSION = "doni-app-v2";
const SHELL = ["./", "./index.html", "./doni.js", "./manifest.webmanifest", "./icon-192.png", "./icon-512.png",
               "./apple-touch-icon.png"];
const RUNTIME = [/^https:\/\/cdn\.jsdelivr\.net\//, /^https:\/\/raw\.githubusercontent\.com\/MeshanNawod\/desktop-waifu\//,
                 /^https:\/\/fonts\.(googleapis|gstatic)\.com\//, /\/_local\//];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;                           // chat requests go straight to the network
  const url = req.url;
  const own = new URL(url).origin === location.origin;
  if (!own && !RUNTIME.some((r) => r.test(url))) return;
  if (own) {                                                   // the app's own files: fresh when online, cached offline
    e.respondWith(fetch(req).then((r) => { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(req, copy)); return r; })
      .catch(() => caches.match(req).then((r) => r || (req.mode === "navigate" ? caches.match("./index.html") : r))));
    return;
  }
  // libraries and models: cache first (they never change for a given version)
  e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((r) => {
    if (r.ok || r.type === "opaque") { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(req, copy)); }
    return r;
  })));
});
