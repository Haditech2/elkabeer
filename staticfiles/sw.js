const CACHE_NAME = 'elkabir-pwa-v9';
const APP_SHELL_URLS = [
  '/app/',
  '/static/css/mobile-app.css?v=20261211b',
  '/static/js/glass-motion.js?v=20261211a',
  '/static/js/mobile-app.js?v=20261211c',
  '/static/icons/icon-180.png',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL_URLS).catch(() => null))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never cache live API, auth, payment, or security endpoints.
  if (
    url.pathname.startsWith('/api/') ||
    url.pathname.startsWith('/accounts/') ||
    url.pathname.startsWith('/payments/') ||
    url.pathname.startsWith('/security/') ||
    url.pathname.startsWith('/django-admin/')
  ) {
    return;
  }

  // Network-first for /app/ navigation so login state and CSRF are always fresh.
  if (request.mode === 'navigate' && url.pathname.startsWith('/app')) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          const copy = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put('/app/', copy));
          return response;
        })
        .catch(() => caches.match('/app/'))
    );
    return;
  }

  // Cache-first for static app assets (CSS, JS, icons).
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) return cached;
        return fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        });
      })
    );
  }
});
