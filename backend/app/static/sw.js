/* Colure Service Worker — App Shell & Static Asset Caching */
const CACHE_VERSION = "colure-shell-v1";

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key !== CACHE_VERSION)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

function shouldBypass(url) {
  const path = url.pathname;
  if (
    path.startsWith("/api/v1/auth/") ||
    path.startsWith("/api/v1/watchlists") ||
    path.startsWith("/api/v1/") ||
    path === "/health" ||
    path.startsWith("/health/")
  ) {
    return true;
  }
  return false;
}

function isCacheFirstAsset(url) {
  if (url.pathname === "/static/bundle.css" && url.searchParams.has("v")) {
    return true;
  }
  if (url.pathname.startsWith("/static/icons/") || url.pathname.startsWith("/static/fonts/")) {
    return true;
  }
  return false;
}

function isNetworkFirstRequest(request, url) {
  if (request.mode === "navigate") {
    return true;
  }
  if (url.pathname.startsWith("/static/js/") || url.pathname === "/static/app.js") {
    return true;
  }
  return false;
}

async function cacheFirst(request) {
  const cache = await caches.open(CACHE_VERSION);
  const cached = await cache.match(request);
  if (cached) {
    return cached;
  }
  const response = await fetch(request);
  if (response && response.ok && response.type === "basic") {
    cache.put(request, response.clone()).catch(() => {});
  }
  return response;
}

async function networkFirst(request) {
  const cache = await caches.open(CACHE_VERSION);
  try {
    const response = await fetch(request);
    if (response && response.ok && response.type === "basic") {
      cache.put(request, response.clone()).catch(() => {});
    }
    return response;
  } catch (err) {
    const cached = await cache.match(request);
    if (cached) {
      return cached;
    }
    throw err;
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  let url;
  try {
    url = new URL(request.url);
  } catch {
    return;
  }

  if (url.origin !== self.location.origin) {
    return;
  }

  if (shouldBypass(url)) {
    return;
  }

  if (isCacheFirstAsset(url)) {
    event.respondWith(cacheFirst(request));
    return;
  }

  if (isNetworkFirstRequest(request, url)) {
    event.respondWith(networkFirst(request));
  }
});
