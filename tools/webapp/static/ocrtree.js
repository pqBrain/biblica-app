/* ---------- Nguồn sách: the OCR state of the books, from the always-on admin (P8.20, P8.26) ----------
   The data and the words of the OCR queue: each book's state (on the site, OCR running x/y, being
   assembled, in the queue, held, skipped), its ETA, and its priority (High, Normal, Skip). Since P8.26
   sources.js draws them inside the one OneDrive folder tree; this module only reads and writes them.
   The data is the always-on admin's (the Cloudflare Worker, tools/admin-worker, decision 0114):
   GET /admin/api/books, POST /admin/api/priority. That Worker stands in front of the site only,
   and answers an administrator only; anywhere else (http://127.0.0.1:8770) there is no such API, so the page says the OCR status is not available here and never calls it
   (a 404 would also be a console error). `localStorage['biblica.workerApi'] = '1'` turns the calls on
   for a test. The Worker's own copy of this tree (shown while the server is off) uses the same words
   (tools/admin-worker/src/ui/format.ts; test_admin_nav.py keeps them equal). Every value from the API
   goes through esc(). */
import { UILANG, tr } from './i18n.js';
import { ME, STATE } from './state.js';

export const TREE_STATUSES = ['published', 'ocr', 'assembling', 'waiting', 'held', 'skipped'];
/** @type {Record<string, string>} */
export const TREE_LABEL = { published: 'On the site', ocr: 'OCR running', assembling: 'Being assembled', waiting: 'In the queue', held: 'Held', skipped: 'Skipped' };
export const PRIO_KEYS = ['high', 'normal', 'skip'];
/** @type {Record<string, string>} */
const PRIO = { high: 'High', normal: 'Normal', skip: 'Skip' };
const FRESH_MS = 60_000;

/** the Worker's last answer @type {{ data: any, at: number }} */
const T = { data: null, at: 0 };

/** is the Worker's API in front of this page? */
export function workerApi() {
  if (ME.enforce && ME.role === 'admin' && STATE.status && STATE.status.public) return true;
  try { return localStorage.getItem('biblica.workerApi') === '1'; } catch { return false; }
}

/** @param {string} path @param {any} [body] */
async function call(path, body) {
  const init = body === undefined
    ? { cache: /** @type {RequestCache} */ ('no-store'), headers: { Accept: 'application/json' } }
    : { method: 'POST', cache: /** @type {RequestCache} */ ('no-store'), headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body) };
  const r = await fetch(path, { credentials: 'same-origin', redirect: 'manual', ...init });
  if (r.type === 'opaqueredirect' || (r.status >= 300 && r.status < 400)) throw new Error(tr('The Cloudflare sign-in has expired: reload the page.'));
  if (!(r.headers.get('Content-Type') || '').includes('application/json')) throw new Error(`HTTP ${r.status} (${path})`);
  const j = await r.json();
  if (!r.ok) throw new Error(`${j.error || 'HTTP ' + r.status} (${path})`);
  return j;
}

/* ---------- formatting ---------- */
const loc = () => (UILANG === 'vi' ? 'vi-VN' : 'en-GB');
/** @param {unknown} n */
const num = n => Number(n || 0).toLocaleString(loc());
/** 0.4 -> under 1 hour, 5.2 -> about 5 hours, 30 -> about 1 day 6 hours (as the Worker's fmtHours) @param {number | null | undefined} h */
export function hours(h) {
  if (h === null || h === undefined || !Number.isFinite(h)) return tr('not known yet');
  if (h < 1) return tr('under 1 hour');
  if (h < 24) return tr('about {n} hours', { n: Math.round(h) });
  let d = Math.floor(h / 24), r = Math.round(h - d * 24);
  if (r === 24) { d++; r = 0; }
  return r === 0 ? tr('about {d} days', { d }) : tr('about {d} days {n} hours', { d, n: r });
}
/** epoch seconds -> 10/12 15:00 @param {number | null | undefined} s */
const when = s => {
  if (!s) return '—';
  const d = new Date(s * 1000), p = (/** @type {number} */ n) => String(n).padStart(2, '0');
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
};
/** @param {any} b */
export const bookName = b => `${b.author ? b.author + ', ' : ''}${b.title}${b.year ? ` (${b.year})` : ''}`;
/** a waiting book whose priority (its own or its folder's) is Skip is skipped @param {any} b */
export const treeStatus = b => (b.state === 'waiting' && b.priority === 'skip' ? 'skipped' : String(b.state));
/** @param {string} k */
export const lab = k => tr(TREE_LABEL[k] || k);
/** @param {any} b */
const stText = b => (b.state === 'ocr' ? tr('OCR running {a}/{b}', { a: num(b.pages_done), b: num(b.pages) }) : lab(treeStatus(b)));

/** @param {string} msg @param {boolean} [bad] */
function say(msg, bad = false) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg; el.classList.add('on'); el.classList.toggle('bad', bad);
  clearTimeout(/** @type {any} */ (say).t); /** @type {any} */ (say).t = setTimeout(() => el.classList.remove('on'), 5000);
}

/** the always-on admin's books (GET /admin/api/books), kept a minute; null when the Worker is not in front of this page
 * @param {boolean} [force] @returns {Promise<any>} */
export async function loadBooks(force = false) {
  if (!workerApi()) return null;
  if (force || !T.data || Date.now() - T.at > FRESH_MS) { T.data = await call('/admin/api/books'); T.at = Date.now(); }
  return T.data;
}

/** Set the priority of some waiting books (P8.26: one OneDrive folder at once, `scope: books`). An older Worker
 * without that scope answers 400: then each book is set alone. Returns the new books view.
 * @param {string[]} ids @param {string} priority */
export async function setPriority(ids, priority) {
  if (ids.length === 1) T.data = await call('/admin/api/priority', { scope: 'book', id: ids[0], priority });
  else {
    try { T.data = await call('/admin/api/priority', { scope: 'books', ids, priority }); } catch (e) {
      if (!/scope/.test(String(e.message))) throw e;
      for (const id of ids) T.data = await call('/admin/api/priority', { scope: 'book', id, priority });
    }
  }
  T.at = Date.now();
  return T.data;
}
/** P8.26: ask for a OneDrive folder or file not in the queue yet (path under BIBLICA; 'inherit' clears the ask)
 * @param {string} path @param {string} priority */
export async function setPathPriority(path, priority) {
  T.data = await call('/admin/api/priority', { scope: 'path', path, priority }); T.at = Date.now();
  return T.data;
}
export { say, when, num, stText, PRIO };
