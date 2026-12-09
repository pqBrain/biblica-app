/* ---------- Nguồn sách: the OCR status of every book as a folder tree (P8.20) ----------
   Folders, then their books, each with its state (the legend: on the site, OCR running x/y, being
   assembled, in the queue, held, skipped), counts and the ETA per folder, and the priority (High,
   Normal, Skip) chosen right on the tree for a book or a whole folder.
   The data is the always-on admin's (the Cloudflare Worker, tools/admin-worker, decision 0114):
   GET /admin/api/books, POST /admin/api/priority. That Worker stands in front of this page only when
   it is opened as /admin/server on the site; anywhere else (http://127.0.0.1:8770/admin, the reader
   app) there is no such API, so the page says the OCR status is not available here and never calls it
   (a 404 would also be a console error). `localStorage['biblica.workerApi'] = '1'` turns the calls on
   for a test. The Worker's own copy of this tree (shown while the server is off) uses the same words
   (tools/admin-worker/src/ui/format.ts; test_admin_nav.py keeps them equal). Every value from the API
   goes through esc(). */
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';

export const TREE_STATUSES = ['published', 'ocr', 'assembling', 'waiting', 'held', 'skipped'];
/** @type {Record<string, string>} */
export const TREE_LABEL = { published: 'On the site', ocr: 'OCR running', assembling: 'Being assembled', waiting: 'In the queue', held: 'Held', skipped: 'Skipped' };
/** @type {Record<string, string>} */
const PRIO = { high: 'High', normal: 'Normal', skip: 'Skip' };
const FRESH_MS = 60_000;

/** what the tree keeps across redraws and page changes @type {{ data: any, at: number, open: Set<string>, filter: string, text: string }} */
const T = { data: null, at: 0, open: new Set(), filter: '', text: '' };

/** is the Worker's API in front of this page? */
export function workerApi() {
  if (location.pathname.startsWith('/admin/server')) return true;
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
const lab = k => tr(TREE_LABEL[k] || k);
/** @param {any} b */
const stText = b => (b.state === 'ocr' ? tr('OCR running {a}/{b}', { a: num(b.pages_done), b: num(b.pages) }) : lab(treeStatus(b)));
/** @param {string} label @param {any} e */
const eta = (label, e) => (e ? `<span class="ot-eta">${esc(label)} ${esc(hours(e.site_hours))} <span class="mute">(${esc(when(e.site_at))})</span></span>` : '');

/** a stacked bar of a folder's legend counts @param {Record<string, number>} c */
function bar(c) {
  const total = TREE_STATUSES.reduce((s, k) => s + (c[k] || 0), 0) || 1;
  const segs = TREE_STATUSES.filter(k => c[k]).map(k => `<span class="sb-seg ot-${k}" style="flex-grow:${(c[k] / total).toFixed(4)}" title="${esc(lab(k))}: ${num(c[k])}"></span>`).join('');
  return `<span class="sb ot-sb" role="img" aria-label="${esc(TREE_STATUSES.filter(k => c[k]).map(k => `${lab(k)} ${c[k]}`).join(', '))}">${segs}</span>`;
}
/** "12 books · 3 on the site · 1 OCR running" @param {any} f */
const folderLine = f => [tr('{n} books', { n: num(f.books) }), ...TREE_STATUSES.filter(k => f.counts && f.counts[k]).map(k => `${num(f.counts[k])} ${lab(k).charAt(0).toLowerCase()}${lab(k).slice(1)}`)].join(' · ');

/** @param {string} attr @param {string} id @param {string} aria @param {string | null} cur @param {string} inheritLabel */
function prioSelect(attr, id, aria, cur, inheritLabel) {
  return `<select ${attr}="${esc(id)}" aria-label="${esc(aria)}"><option value="inherit"${cur === null ? ' selected' : ''}>${esc(inheritLabel)}</option>${
    ['high', 'normal', 'skip'].map(p => `<option value="${p}"${cur === p ? ' selected' : ''}>${esc(tr(PRIO[p]))}</option>`).join('')}</select>`;
}

/* ---------- drawing ---------- */
/** the summary cards @param {any} d */
function summaryHTML(d) {
  const s = d.summary, c = s.counts, st = d.settings;
  const kv = (/** @type {string} */ k, /** @type {string} */ v) => `<div class="pl-kv"><div class="pl-k">${esc(k)}</div><div class="pl-v tab">${esc(v)}</div></div>`;
  return `<section class="card pl-card ot-sum">
    <div class="pl-card-h"><h2 class="pl-h2">${esc(tr('OCR queue'))}</h2><span class="small mute">${esc(tr('from the always-on admin, {t}', { t: when(d.now) }))}</span></div>
    <div class="pl-grid">${kv(tr('On the site'), num(c.published))}${kv(tr('OCR running'), num(c.ocr))}${kv(tr('In the queue'), num(c.waiting))}${kv(tr('Pages left'), num(s.pages_left))}
      ${kv(tr('Pages per hour'), `${st.pages_per_hour} × ${st.accounts} = ${st.throughput}`)}${kv(tr('All OCR done'), hours(s.all_ocr_hours))}${kv(tr('All on the site'), hours(s.all_site_hours))}</div>
    <p class="small mute">${esc(tr('Estimate: the pages of the books ahead ÷ ({p} pages an hour × {a} accounts) + the wait for the cron (on average {w} h); on the site adds {s} h of assembly. An estimate, not a promise.', { p: st.pages_per_hour, a: st.accounts, w: st.cron_interval_h / 2, s: st.assembly_h }))}</p>
  </section>`;
}

/** @param {HTMLElement} el */
function drawTree(el) {
  const d = T.data;
  const leg = /** @type {HTMLElement} */ (el.querySelector('#ot-leg'));
  const list = /** @type {HTMLElement} */ (el.querySelector('#ot-list'));
  if (!d || !leg || !list) return;
  setHTML(leg, TREE_STATUSES.map(k => `<button type="button" class="ot-f${T.filter === k ? ' on' : ''}" data-st="${k}" aria-pressed="${T.filter === k}"><span class="ot-dot ot-${k}"></span>${esc(lab(k))} <span class="tab mute">${num(d.summary.counts[k])}</span></button>`).join(''));
  const needle = T.text.trim().toLowerCase();
  /** @param {any} b */
  const match = b => (!T.filter || treeStatus(b) === T.filter) && (!needle || bookName(b).toLowerCase().includes(needle) || String(b.folder).toLowerCase().includes(needle));
  /** @type {Map<string, any[]>} */
  const by = new Map();
  for (const b of d.books) { if (!by.has(b.folder)) by.set(b.folder, []); by.get(b.folder).push(b); }
  const out = [];
  for (const f of d.folders) {
    const books = (by.get(f.folder) || []).filter(match);
    if ((T.filter || needle) && !books.length) continue;
    const open = T.open.has(f.folder) || (needle !== '' && books.length > 0);
    const name = f.folder || tr('(no folder)');
    const fsel = f.folder ? prioSelect('data-fprio', f.folder, tr('Priority of the folder {f}', { f: name }), f.priority, tr('Normal (default)')) : '';
    const rows = open ? books.map(b => {
      const st = treeStatus(b);
      const act = b.state === 'ocr' ? `<span class="chip">${esc(tr('running'))}</span>`
        : b.state === 'waiting' ? prioSelect('data-bprio', b.id, tr('Priority of {b}', { b: bookName(b) }), b.own_priority, tr('As the folder ({p})', { p: tr(PRIO[f.priority || 'normal']) })) : '';
      return `<div class="ot-row ot-brow" data-book="${esc(b.id)}" data-st="${st}"><span class="ot-dot ot-${st}"></span>
        <div class="ot-main"><div class="ot-bn">${esc(bookName(b))}</div>
          <div class="small"><span class="chip ot-t-${st}">${esc(stText(b))}</span> <span class="mute">${esc(tr('{n} pages', { n: num(b.pages) }))}${b.batch ? ' · ' + esc(b.batch) + (b.lane ? ` (lane ${esc(b.lane)})` : '') : ''}</span>
          ${b.state !== 'published' ? eta('· ' + tr('on the site'), b.eta) : ''}</div></div>
        <div class="ot-act">${act}</div></div>`;
    }).join('') : '';
    out.push(`<div class="ot-node" data-folder="${esc(f.folder)}">
      <div class="ot-row ot-frow"><button type="button" class="ot-tg" data-tg="${esc(f.folder)}" aria-expanded="${open}" aria-label="${esc(tr(open ? 'Close the folder {f}' : 'Open the folder {f}', { f: name }))}">${open ? '▾' : '▸'}</button>
        <div class="ot-main"><div><b>${esc(name)}</b> <span class="small mute">${esc(folderLine(f))}</span></div>${bar(f.counts || {})}
          <div class="small mute">${esc(tr('{n} pages · {m} left', { n: num(f.pages), m: num(f.pages_left) }))} ${eta('· ' + tr('all on the site'), f.eta)}</div></div>
        <div class="ot-act">${fsel}</div></div>
      ${open ? `<div class="ot-books">${rows}</div>` : ''}</div>`);
  }
  setHTML(list, out.join('') || `<p class="mute">${esc(tr('No book.'))}</p>`);
}

/** @param {string} msg @param {boolean} [bad] */
function say(msg, bad = false) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg; el.classList.add('on'); el.classList.toggle('bad', bad);
  clearTimeout(/** @type {any} */ (say).t); /** @type {any} */ (say).t = setTimeout(() => el.classList.remove('on'), 5000);
}

/**
 * Draw the OCR summary into `sumEl` and the tree into `treeEl` (or a short note when the Worker is not here).
 * @param {HTMLElement} sumEl @param {HTMLElement} treeEl
 */
export async function mountOcr(sumEl, treeEl) {
  if (!workerApi()) {
    setHTML(sumEl, `<div class="card ot-note small mute">${esc(tr('The OCR status of each book is not available here: it comes from the always-on admin (Cloudflare), which this page reaches when it is opened as /admin on the site.'))}</div>`);
    setHTML(treeEl, '');
    return;
  }
  if (!T.data || Date.now() - T.at > FRESH_MS) {
    setHTML(sumEl, `<div class="card ot-note small"><span class="spinner"></span>${esc(tr('Loading the OCR status…'))}</div>`);
    try { T.data = await call('/admin/api/books'); T.at = Date.now(); } catch (e) {
      setHTML(sumEl, `<div class="card ot-note small err">${esc(tr('The OCR status could not be read: {e}', { e: e.message }))}</div>`);
      setHTML(treeEl, '');
      return;
    }
  }
  if (!sumEl.isConnected) return;
  setHTML(sumEl, summaryHTML(T.data));
  setHTML(treeEl, `<section class="card ot-card">
    <div class="pl-card-h"><h2 class="pl-h2">${esc(tr('Books by folder'))}</h2></div>
    <p class="small mute">${esc(tr('Open a folder with ▸. Choose the priority of a whole folder or of one book: High goes first, Skip is not OCR’d.'))}</p>
    <div class="ot-legend" id="ot-leg" role="group" aria-label="${esc(tr('Filter by status'))}"></div>
    <div class="row ot-search"><input type="search" id="ot-q" value="${esc(T.text)}" placeholder="${esc(tr('Find a book or a folder'))}" aria-label="${esc(tr('Find a book or a folder'))}"></div>
    <div class="ot" id="ot-list"></div></section>`);
  drawTree(treeEl);
  treeEl.addEventListener('click', e => {
    const t = /** @type {HTMLElement} */ (e.target);
    const tg = /** @type {HTMLElement | null} */ (t.closest('[data-tg]'));
    if (tg) { const f = tg.dataset.tg || ''; if (T.open.has(f)) T.open.delete(f); else T.open.add(f); drawTree(treeEl); return; }
    const st = /** @type {HTMLElement | null} */ (t.closest('#ot-leg [data-st]'));
    if (st) { T.filter = T.filter === st.dataset.st ? '' : st.dataset.st || ''; drawTree(treeEl); }
  });
  treeEl.addEventListener('input', e => {
    const q = /** @type {HTMLInputElement} */ (e.target);
    if (q.id === 'ot-q') { T.text = q.value; drawTree(treeEl); }
  });
  treeEl.addEventListener('change', async e => {
    const s = /** @type {HTMLSelectElement} */ (e.target);
    const scope = s.dataset.fprio !== undefined ? 'folder' : s.dataset.bprio !== undefined ? 'book' : '';
    if (!scope) return;
    const id = scope === 'folder' ? s.dataset.fprio : s.dataset.bprio;
    s.disabled = true;
    try {
      T.data = await call('/admin/api/priority', { scope, id, priority: s.value }); T.at = Date.now();
      const b = scope === 'book' ? T.data.books.find((/** @type {any} */ x) => x.id === id) : null;
      say(tr('Saved.') + (b && b.eta ? ' ' + tr('OCR done {o}, on the site {s}.', { o: hours(b.eta.ocr_hours), s: hours(b.eta.site_hours) }) : ''));
      setHTML(sumEl, summaryHTML(T.data));
    } catch (er) { say(tr('Not saved: {e}', { e: er.message }), true); }
    drawTree(treeEl);
  });
}
