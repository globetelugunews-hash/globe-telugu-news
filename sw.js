// Offline support: pages and news load from the network first, cached copy when offline.
const C = 'gtn-v2';
const CORE = ['/', '/index.html', '/app.html', '/news.json', '/manifest.webmanifest', '/icons/icon-192.png', '/icons/logo-g.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(C).then(c => c.addAll(CORE)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== C).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const cp = r.clone(); caches.open(C).then(c => c.put(u.pathname === '/news.json' ? '/news.json' : e.request, cp)); }
    return r;
  }).catch(() => caches.match(u.pathname === '/news.json' ? '/news.json' : e.request, { ignoreSearch: true })));
});
