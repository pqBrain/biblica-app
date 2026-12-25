/* Biblica web UI (P8.3a, split into ES modules in P8.3j). The entry point: index.html loads this
   module (no bundler, no build step); every other module is imported from here, directly or not.
   Routes (hash): #/search?q=…  #/read?book=…&pdf=…&hl=…  #/verse?ref=…  #/bible?book=…&ch=…  #/visual?ref=…&view=…  #/ask  #/settings

   Module map (each file says what it holds):
     dom.js        $, $$, esc (the one HTML escape), toast
     state.js      STATE, session/local storage, scroll keeping, last places (Back keeps your place)
     api.js        api(), apiPost(), the per-tab answer cache
     i18n.js       VI labels and tr()
     text.js       folding, highlighting, Bible reference labels, citation copy
     layout.js     the shell: menu, panes, chat panel, focus mode, pane widths
     chrome.js     the sidebar: language, theme button, server status
     router.js     hash routes to views
     workspace.js  the Search workspace (results | book | Ask)
     search.js     the results pane;  filters.js  the Filters popup
     pdfview.js    the PDF strip of the middle pane;  reader.js  its toolbar, drawer, text readers
     pagetext.js   a page's markdown as HTML;  report.js  "report a text error"
     verse.js      the Verse workspace and word study;  compare.js  its Compare view
     bible.js      the Bible page: a chapter in parallel texts (P8.36)
     visuals.js    the Visuals page: map, cross references, parallels, genealogy, timeline
     settings.js   the PDF source settings
     chat/*.js     Biblica AI: strings, store, markdown, panel, stream */
import { mountDock } from './chat/panel.js';
import { resume } from './chat/stream.js';
import { applyChrome, loadStatus } from './chrome.js';
import { $ } from './dom.js';
import { swScriptUrl } from './html.js';
import { tr } from './i18n.js';
import { DOCK, MQ, applyLayout, dragWidth, followViewport, phoneNav, toggleChat } from './layout.js';
import { route } from './router.js';
import { initPlaces } from './state.js';
import { watchRelease } from './update.js';

/* P8.3o: a stylesheet that failed to load (a connection reset while the server was busy: the
   tab bar of touch.css then showed on a desktop) is fetched again, up to three times. Module
   scripts run after the page's stylesheets have loaded or failed, so an empty sheet here failed. */
/** @param {HTMLLinkElement} l @param {number} n */
function refetchStyle(l, n) {
  const href = (l.getAttribute('href') || '').replace(/[?&]retry=\d+$/, '');
  const fresh = /** @type {HTMLLinkElement} */ (l.cloneNode());
  fresh.href = href + (href.includes('?') ? '&' : '?') + 'retry=' + n;
  fresh.addEventListener('load', () => l.remove(), { once: true });
  fresh.addEventListener('error', () => { fresh.remove(); if (n < 3) setTimeout(() => refetchStyle(l, n + 1), 400 * n); }, { once: true });
  l.after(fresh);
}
for (const l of /** @type {NodeListOf<HTMLLinkElement>} */ (document.querySelectorAll('link[rel="stylesheet"]'))) {
  if (/^https?:/.test(l.getAttribute('href') || '')) continue;     // the web fonts: not ours
  let failed = false;
  try { failed = !l.sheet || l.sheet.cssRules.length === 0; } catch { failed = true; }   // Chromium: a same-origin sheet that failed throws
  if (failed) refetchStyle(l, 1);
}
applyChrome();
$('#side-status').textContent = tr('Connecting…');
initPlaces();
for (const m of Object.values(MQ)) m.addEventListener('change', () => { if (MQ.wide.matches) DOCK.over = false; applyLayout(); });
$('#dock-fab').addEventListener('click', () => toggleChat(true));
dragWidth($('#dock-gutter'), 'chatW', x => $('#shell').getBoundingClientRect().right - x, 300, 760);
applyLayout();
followViewport();
phoneNav();
loadStatus().then(route);
// the chat panel (built once, kept across pages), and an answer that was coming when the page closed
mountDock();
resume();
// a page left open reloads itself once a newer release is live (update.js)
watchRelease();

/* P8.24: the service worker makes the site installable (home screen, desktop app) and shows an
   offline page. Its URL carries the front-end version this module was loaded with (?v=, added by
   the server), so a release is a new worker. Only on https or localhost, where browsers allow it. */
if ('serviceWorker' in navigator && window.isSecureContext) {
  const v = new URL(import.meta.url).searchParams.get('v');
  window.addEventListener('load', () => {
    navigator.serviceWorker.register(swScriptUrl('/sw.js' + (v && /^\d+$/.test(v) ? '?v=' + v : '')), { scope: '/' })
      .catch(e => console.warn('service worker not registered:', e));
  });
}
