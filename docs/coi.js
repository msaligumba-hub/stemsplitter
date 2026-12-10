// Turns on "cross-origin isolation" on GitHub Pages (which can't send the needed
// headers itself) so the AI can use several processor threads when there's no
// graphics card support. Works as a tiny service worker; harmless if unsupported.
if (typeof window === "undefined") {
  self.addEventListener("install", () => self.skipWaiting());
  self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
  self.addEventListener("fetch", (e) => {
    const r = e.request;
    if (r.cache === "only-if-cached" && r.mode !== "same-origin") return;
    if (new URL(r.url).origin !== self.location.origin) return;
    e.respondWith(fetch(r).then((res) => {
      if (!res || res.status === 0) return res;
      const h = new Headers(res.headers);
      h.set("Cross-Origin-Embedder-Policy", "credentialless");
      h.set("Cross-Origin-Opener-Policy", "same-origin");
      return new Response(res.body, { status: res.status, statusText: res.statusText, headers: h });
    }).catch(() => fetch(r)));
  });
} else if (!window.crossOriginIsolated && window.isSecureContext && "serviceWorker" in navigator
           && !new URLSearchParams(location.search).has("nocoi")) {
  navigator.serviceWorker.register(document.currentScript.src).then((reg) => {
    if (reg.active && !navigator.serviceWorker.controller && !sessionStorage.getItem("coiReloaded")) {
      sessionStorage.setItem("coiReloaded", "1");
      location.reload();
    } else if (!reg.active) {
      reg.addEventListener("updatefound", () => {
        reg.installing && reg.installing.addEventListener("statechange", (ev) => {
          if (ev.target.state === "activated" && !sessionStorage.getItem("coiReloaded")) {
            sessionStorage.setItem("coiReloaded", "1");
            location.reload();
          }
        });
      });
    }
  }).catch(() => {});
}
