/* Biblica service worker (P8.24): makes the site an installable app (PWA) and shows a page of its
 * own when the network is gone. It caches nothing: search, reading and Biblica AI need the server,
 * and the browser's HTTP cache already keeps the versioned .js/.css (index.html adds ?v=).
 *
 * It only answers page loads (navigations) of the reader app. It never touches /admin, /api/,
 * /login, /logout, other methods or other origins: those go straight to the network as if no
 * worker were there, so Cloudflare Access sign-in redirects and admin pages behave as before.
 * A navigation is passed to the network untouched (a redirect to the Access login included);
 * only when fetch itself fails (offline, server unreachable) does the offline page answer.
 *
 * main.js registers it as /sw.js?v=<front-end version>, so a new release is a new worker URL. */
'use strict';

const SKIP = /^\/(admin|api|login|logout)(\/|$)/;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) await caches.delete(k);   // nothing of ours is cached
  await self.clients.claim();
})()));

const OFFLINE = `<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#FAFAF8"><title>Biblica</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#FAFAF8;color:#1B1E24;font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
padding:24px;box-sizing:border-box;text-align:center}main{max-width:420px}
h1{font-size:20px;margin:16px 0 8px}p{margin:6px 0;color:#3A404B}
button{margin-top:18px;font:inherit;padding:10px 22px;border-radius:10px;border:0;
background:#2C4A8C;color:#fff;cursor:pointer}</style></head><body><main>
<svg width="96" height="96" aria-hidden="true" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#34559C"/><stop offset="1" stop-color="#1D3366"/></linearGradient></defs><rect width="512" height="512" rx="112" fill="url(#g)"/><clipPath id="up"><rect width="512" height="347.8"/></clipPath><clipPath id="dn"><rect y="347.8" width="512" height="164.2"/></clipPath><g clip-path="url(#up)"><path d="M1010 379Q998 323 961.5 251.0Q925 179 864.5 112.5Q804 46 718.0 2.5Q632 -41 521 -41Q480 -41 429.0 -13.5Q378 14 331.5 58.5Q285 103 254.5 154.0Q224 205 224 252Q224 260 224.5 268.0Q225 276 228 283L281 429Q283 392 304.5 337.5Q326 283 361.5 229.5Q397 176 440.5 140.0Q484 104 529 104Q620 104 679.5 172.0Q739 240 759 334Q773 397 771.5 463.5Q770 530 749.0 586.5Q728 643 684.0 678.0Q640 713 569 713Q544 713 507.0 707.0Q470 701 444 695L448 803Q531 821 591.5 877.0Q652 933 688.0 1006.5Q724 1080 735 1149Q742 1196 740.0 1244.0Q738 1292 714.0 1324.0Q690 1356 631 1356Q578 1356 535.0 1279.5Q492 1203 459.0 1069.0Q426 935 401 762Q356 441 328.5 230.5Q301 20 289.0 -107.5Q277 -235 277 -307Q277 -387 290 -427Q274 -432 236.5 -441.5Q199 -451 154.5 -462.5Q110 -474 74.0 -484.0Q38 -494 25 -500L-18 -461Q-9 -387 12.5 -231.0Q34 -75 64.5 148.5Q95 372 132 647Q148 765 176.0 888.5Q204 1012 249.5 1125.0Q295 1238 361.5 1327.0Q428 1416 520.5 1468.0Q613 1520 736 1520Q858 1520 934.0 1444.0Q1010 1368 999 1240Q984 1120 922.5 1012.0Q861 904 742 819Q863 817 929.5 749.5Q996 682 1014.5 582.0Q1033 482 1010 379Z" transform="translate(171.4 341.8) scale(0.16832 -0.16832)" fill="#FAFAF8"/></g><g clip-path="url(#dn)"><path d="M1010 379Q998 323 961.5 251.0Q925 179 864.5 112.5Q804 46 718.0 2.5Q632 -41 521 -41Q480 -41 429.0 -13.5Q378 14 331.5 58.5Q285 103 254.5 154.0Q224 205 224 252Q224 260 224.5 268.0Q225 276 228 283L281 429Q283 392 304.5 337.5Q326 283 361.5 229.5Q397 176 440.5 140.0Q484 104 529 104Q620 104 679.5 172.0Q739 240 759 334Q773 397 771.5 463.5Q770 530 749.0 586.5Q728 643 684.0 678.0Q640 713 569 713Q544 713 507.0 707.0Q470 701 444 695L448 803Q531 821 591.5 877.0Q652 933 688.0 1006.5Q724 1080 735 1149Q742 1196 740.0 1244.0Q738 1292 714.0 1324.0Q690 1356 631 1356Q578 1356 535.0 1279.5Q492 1203 459.0 1069.0Q426 935 401 762Q356 441 328.5 230.5Q301 20 289.0 -107.5Q277 -235 277 -307Q277 -387 290 -427Q274 -432 236.5 -441.5Q199 -451 154.5 -462.5Q110 -474 74.0 -484.0Q38 -494 25 -500L-18 -461Q-9 -387 12.5 -231.0Q34 -75 64.5 148.5Q95 372 132 647Q148 765 176.0 888.5Q204 1012 249.5 1125.0Q295 1238 361.5 1327.0Q428 1416 520.5 1468.0Q613 1520 736 1520Q858 1520 934.0 1444.0Q1010 1368 999 1240Q984 1120 922.5 1012.0Q861 904 742 819Q863 817 929.5 749.5Q996 682 1014.5 582.0Q1033 482 1010 379Z" transform="translate(171.4 341.8) scale(0.16832 -0.16832)" fill="#D4A64A"/></g></svg>
<h1>Không có kết nối mạng</h1>
<p>Biblica cần Internet để tìm và đọc sách. Kiểm tra Wi-Fi hoặc dữ liệu di động rồi thử lại.</p>
<p lang="en">No connection. Biblica needs the Internet to search and read. Check your network and try again.</p>
<button onclick="location.reload()">Thử lại / Retry</button>
</main></body></html>`;

self.addEventListener('fetch', e => {
  const r = e.request;
  if (r.mode !== 'navigate' || r.method !== 'GET') return;
  const u = new URL(r.url);
  if (u.origin !== self.location.origin || SKIP.test(u.pathname)) return;
  e.respondWith(fetch(r).catch(() => new Response(OFFLINE, {
    status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' },
  })));
});
