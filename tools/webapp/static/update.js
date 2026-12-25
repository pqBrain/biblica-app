/* Refresh on release (owner, 2026-12-20: "Khi ship force refresh site"). A page left open keeps
   the release it was loaded with: its .js and .css carry ?v= and never change under it. So the
   page asks the server for its app version (/api/version) when it comes back to the screen,
   when the window gets focus and every 5 minutes, and reloads itself when a newer release is
   live. The URL (#/…) is kept by the reload; an answer still coming is resumed by the chat.

   Not while someone is typing, a written question is not sent or an answer is coming: the reload
   waits for the next minute.
   Once per release: while the PC and the Mac both answer the public site and only one has the
   new release, a reload can land on the older one again; the page then stays as it is instead
   of reloading again and again (sessionStorage remembers the release it reloaded for).
   A build without a release version ("dev", the local preview) never reloads. */
import { S } from './chat/store.js';

const CHECK_MS = 5 * 60 * 1000, TICK_MS = 60 * 1000, KEY = 'biblica.reloadedFor';
const meta = /** @type {HTMLMetaElement|null} */ (document.querySelector('meta[name="biblica-app"]'));

/** "0.1.47" or "v0.1.47" as [0, 1, 47]; anything else null */
export function parseVersion(/** @type {string|null|undefined} */ v) {
  const m = /^v?(\d+)\.(\d+)\.(\d+)$/.exec((v || '').trim());
  return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null;
}
/** a is newer than b */
export function newer(/** @type {number[]} */ a, /** @type {number[]} */ b) {
  for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] > b[i];
  return false;
}

const LOADED = parseVersion(meta && meta.content);
let target = '', lastCheck = 0;

/* typing in a field (with something in it), words written and not sent yet (a question, a
   comment, a report: a reload would lose them) or an answer coming: not now */
function busy() {
  if (S.busy) return true;
  const drafts = /** @type {NodeListOf<HTMLTextAreaElement>} */ (document.querySelectorAll('#chat-input, .fb-text, #rp-note'));
  if ([...drafts].some(t => t.value.trim())) return true;
  const e = document.activeElement;
  if (!(e instanceof HTMLElement)) return false;
  if (e.isContentEditable) return true;
  return (e instanceof HTMLInputElement || e instanceof HTMLTextAreaElement) && !!e.value &&
    !/^(checkbox|radio|button|submit|reset|range|color|file)$/.test(e.type);
}

function apply() {
  if (!target || busy()) return;
  try { sessionStorage.setItem(KEY, target); } catch { /* private mode: reload anyway */ }
  location.reload();
}

async function check(force = false) {
  if (!LOADED) return;
  if (target) return apply();
  const now = Date.now();
  if (!force && now - lastCheck < CHECK_MS) return;
  lastCheck = now;
  let live;
  try {
    const r = await fetch('/api/version', { cache: 'no-store', credentials: 'same-origin' });
    if (!r.ok) return;
    live = parseVersion((await r.json()).app_version);
  } catch { return; }            // offline, server restarting: the next check tries again
  if (!live || !newer(live, LOADED)) return;
  const v = live.join('.');
  let done = null;
  try { done = sessionStorage.getItem(KEY); } catch { /* no storage */ }
  if (done === v) return;        // reloaded for this release once already and still got the older page
  target = v;
  apply();
}

export function watchRelease() {
  if (!LOADED) return;
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') check(true); });
  window.addEventListener('focus', () => check());
  window.addEventListener('pageshow', e => { if (/** @type {PageTransitionEvent} */ (e).persisted) check(true); });
  setInterval(() => check(), TICK_MS);
  check(true);
}
