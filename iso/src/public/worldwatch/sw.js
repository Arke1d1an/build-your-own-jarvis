// Emergency card: keeps the card, its last data and the map around home working with no connection.
const V = "ww-emergency-v1", PAGE = "/hud/world/emergency";
self.addEventListener("install", e => { e.waitUntil(caches.open(V).then(c => c.add(PAGE))); self.skipWaiting(); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k))))); self.clients.claim(); });
const timeout = (p, ms) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error("slow")), ms))]);
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (u.hostname === "tile.openstreetmap.org") {          // map tiles: from the phone first, then the internet
    e.respondWith(caches.open(V).then(async c => (await c.match(e.request)) || fetch(e.request).then(r => { c.put(e.request, r.clone()); return r; })));
    return;
  }
  if (u.origin !== location.origin || !(u.pathname === PAGE || /^\/hud\/world\/(weather|emergency\/places|radar)/.test(u.pathname))) return;
  e.respondWith(caches.open(V).then(async c => {           // card + data: fresh when online, last copy when not
    try { const r = await timeout(fetch(e.request), 8000); if (r.ok) c.put(u.pathname === PAGE ? PAGE : e.request, r.clone()); return r; }
    catch (err) { return (await c.match(u.pathname === PAGE ? PAGE : e.request, { ignoreSearch: u.pathname === PAGE })) || Response.error(); }
  }));
});
