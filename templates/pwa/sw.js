/* PizzaShop service worker (apps/core/pwa.py). Versiya: {{ version }} — CSS/JS o'zgarsa eski kesh o'chiriladi. */
const VERSION = "pz-{{ version }}";
const STATIC_CACHE = VERSION + "-static";
const PAGE_CACHE = VERSION + "-pages";
const OFFLINE_URL = "/offline/";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(PAGE_CACHE).then((c) => c.addAll([OFFLINE_URL])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  // API, admin va xodimlar paneli — har doim tarmoqdan (keshlanmaydi)
  if (/\/(api|admin|dashboard|staff|courier|kitchen|manager|webapp|auth|healthz)\//.test(url.pathname)) return;

  // Sahifalar: avval tarmoq, internet yo'q bo'lsa — oxirgi nusxa yoki oflayn sahifa
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          // Shaxsiy sahifalar (server "no-store" yuborgan — kirgan foydalanuvchi) oflayn keshga yozilmaydi
          const noStore = /no-store|private/i.test(res.headers.get("Cache-Control") || "");
          if (res.ok && !noStore && !/\/(profile|orders|track)\//.test(url.pathname)) {
            const copy = res.clone();
            caches.open(PAGE_CACHE).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req).then((hit) => hit || caches.match(OFFLINE_URL)))
    );
    return;
  }

  // Statik fayllar va rasmlar: keshdan darhol, fonda yangilanadi
  if (url.pathname.startsWith("/static/") || url.pathname.startsWith("/media/")) {
    event.respondWith(
      caches.open(STATIC_CACHE).then(async (cache) => {
        const hit = await cache.match(req);
        const network = fetch(req).then((res) => {
          if (res.ok) cache.put(req, res.clone());
          return res;
        }).catch(() => hit);
        return hit || network;
      })
    );
  }
});

/* Chiqish (logout): sahifa keshi butunlay tozalanadi — umumiy qurilmada oldingi foydalanuvchi ma'lumoti qolmaydi */
self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "logout") {
    event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.endsWith("-pages")).map((k) => caches.delete(k))))
      .then(() => caches.open(PAGE_CACHE)).then((c) => c.addAll([OFFLINE_URL])).catch(() => {}));
  }
});

/* ---------- Push-bildirishnomalar (apps/notifications/push.py) ---------- */
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { body: event.data && event.data.text() };
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "PizzaShop", {
      body: data.body || "",
      icon: data.icon || "{{ icon }}",
      badge: "{{ icon }}",
      tag: data.tag || undefined,
      renotify: !!data.tag,
      data: { url: data.url || "/" },
      vibrate: [80, 40, 80],
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "/", location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
      const same = wins.find((w) => w.url === target);
      if (same) return same.focus();
      return self.clients.openWindow(target);
    })
  );
});
