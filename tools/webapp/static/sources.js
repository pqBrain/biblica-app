/* ---------- Library sources, "Nguồn sách" (P5.11, P8.20, P8.26) ----------
   The one page for the books: ONE folder tree, the owner's OneDrive library (BIBLICA), where every
   folder and every file shows its status in one legend, and the books of the OCR queue also show their
   OCR state, progress, last change, ETA and a priority picker (High goes first, Skip is not OCR'd), for
   one book or for a whole folder. Drill into a folder; filter by status; find a book.
   - The tree is build/sources/onedrive_map.json of the data release (tools/corpus/onedrive_map.py),
     read through /api/sources (one folder) and /api/sources?index=1 (where each queued book sits).
   - The OCR state is the always-on admin's (ocrtree.js: GET /admin/api/books, POST /admin/api/priority),
     only on the site, where the Worker answers /admin/api; elsewhere the tree shows the map alone.
   - The live OCR pipeline (pipeline.js) follows: summary card, detail folded at the end (#/pipeline opens it).
   Every value from an API goes through esc(). */
import { api } from './api.js';
import { esc, view } from './dom.js';
import { tr } from './i18n.js';
import { PRIO, PRIO_KEYS, bookName, hours, loadBooks, num, say, setPathPriority, setPriority, stText, treeStatus, when, workerApi } from './ocrtree.js';
import { mountDetail, mountSummary } from './pipeline.js';
import { STATE } from './state.js';

import { setHTML } from './html.js';
/** the map's own statuses (onedrive_map.py) */
export const STATUSES = ['done', 'in_progress', 'skipped', 'triage', 'candidate', 'not_started'];
/** the one legend of the tree (P8.26): the map's statuses and the OCR queue's states folded together */
export const KINDS = ['done', 'ocr', 'assembling', 'waiting', 'held', 'skipped', 'triage', 'candidate', 'not_started'];
/** @type {Record<string, string>} */
const LABEL = { done: 'In the library', ocr: 'OCR running', assembling: 'Being assembled', waiting: 'Waiting for OCR', held: 'Held',
  skipped: 'Skipped', triage: 'Triaged', candidate: 'Candidate', not_started: 'Not started' };
/** @type {Record<string, string>} */
const FROM_MAP = { done: 'done', in_progress: 'assembling', skipped: 'skipped', triage: 'triage', candidate: 'candidate', not_started: 'not_started' };
/** the legend kind of a book of the OCR queue @param {any} b */
const kindOf = b => { const t = treeStatus(b); return safeKind(t === 'published' ? 'done' : t); };
/** a status from an API is used in class names: only a known legend kind @param {any} k */
const safeKind = k => (KINDS.includes(k) ? k : 'not_started');
const klab = (/** @type {string} */ k) => tr(LABEL[k] || k);

/** @param {number} n */
export function size(n) {
  if (n >= 1e9) return (n / 1e9).toFixed(1) + ' GB';
  if (n >= 1e6) return (n / 1e6).toFixed(1) + ' MB';
  return Math.max(1, Math.round(n / 1e3)) + ' KB';
}

/** @param {string} path @param {string} status */
function href(path, status) {
  const q = new URLSearchParams();
  if (path) q.set('path', path);
  if (status) q.set('status', status);
  const s = q.toString();
  return (location.hash.startsWith('#/admin/') ? '#/admin/sources' : '#/sources') + (s ? '?' + s : '');
}

/** a stacked bar of legend counts @param {Record<string, number>} st */
export function bar(st) {
  const ks = KINDS.filter(k => st[k] > 0);
  const segs = ks.map(k => `<span class="sb-seg sk-${k}" style="flex-grow:${st[k]}" title="${esc(klab(k))}: ${st[k]}"></span>`).join('');
  return `<span class="sb" role="img" aria-label="${esc(ks.map(k => `${klab(k)} ${st[k]}`).join(', '))}">${segs}</span>`;
}

/** what the page keeps between redraws @type {{ index: any, text: string }} */
const P = { index: null, text: '' };

/** the queue's books under a folder path ('' = everything) @param {any[]} books @param {string} path */
const under = (books, path) => books.filter(b => !path || b._dir === path || b._dir.startsWith(path + '/'));

/** a folder's legend counts: the map's, with each queued book moved from its map status to its OCR state
 * @param {Record<string, number>} st @param {any[]} books */
function counts(st, books) {
  /** @type {Record<string, number>} */
  const c = {};
  for (const [k0, v] of Object.entries(st || {})) { const k = safeKind(FROM_MAP[k0] || k0); c[k] = (c[k] || 0) + (Number(v) || 0); }
  for (const b of books) {
    if (b._map) { const m = safeKind(FROM_MAP[b._map] || b._map); c[m] = Math.max(0, (c[m] || 0) - 1); }
    const k = kindOf(b); c[k] = (c[k] || 0) + 1;
  }
  return c;
}

/** the OCR line of a folder: books queued, pages left, when its first and its last book are on the site
 * (the queue is shared: a folder's last book waits for every page ahead of it, other folders' included) @param {any[]} books */
function ocrLine(books) {
  const q = books.filter(b => b.state === 'ocr' || (b.state === 'waiting' && b.priority !== 'skip'));
  if (!q.length) return '';
  const left = q.reduce((s, b) => s + Math.max(0, b.pages - (b.pages_done || 0)), 0);
  let first = null, last = null;
  for (const b of q) {
    if (!b.eta) continue;
    if (!first || (b.eta.site_at || 0) < (first.site_at || 0)) first = b.eta;
    if (!last || (b.eta.site_at || 0) > (last.site_at || 0)) last = b.eta;
  }
  const one = (/** @type {any} */ e) => `<b>${esc(hours(e.site_hours))}</b> <span class="mute">(${esc(when(e.site_at))})</span>`;
  const etaTxt = !last ? '' : q.length === 1 || first.site_at === last.site_at ? ` · ${esc(tr('on the site'))} ${one(last)}`
    : `<br>${esc(tr('first book on the site'))} ${one(first)} · ${esc(tr('all on the site'))} ${one(last)}`;
  return `<div class="small sr-ocr">${esc(tr('{n} books waiting for OCR · {m} pages left', { n: num(q.length), m: num(left) }))}${etaTxt}</div>`;
}

/** how fast the queue goes and what High means, under the root's OCR line @param {any} ocr */
function speedLine(ocr) {
  const st = ocr.settings || {};
  const live = ocr.books.filter((/** @type {any} */ b) => b.state === 'ocr' || (b.state === 'waiting' && b.priority !== 'skip'));
  const hi = live.filter((/** @type {any} */ b) => b.state === 'waiting' && b.priority === 'high');
  const hiPages = hi.reduce((/** @type {number} */ s, /** @type {any} */ b) => s + Math.max(0, b.pages - (b.pages_done || 0)), 0);
  const rate = st.throughput || 0;
  return `<div class="small">${esc(tr('Speed: {p} pages an hour × {a} accounts = {t} pages an hour (about {d} pages a day).', { p: num(st.pages_per_hour), a: num(st.accounts), t: num(rate), d: num(rate * 24) }))}${
    hi.length ? ' ' + esc(tr('Books set to High: {n} books, {m} pages, about {h} of OCR between them.', { n: num(hi.length), m: num(hiPages), h: hours(rate ? hiPages / rate : null) })) : ''}</div>
    <div class="small mute">${esc(tr('High puts a book at the front of the queue, but every High book shares the same speed: the fewer books are High, the sooner they are done.'))}</div>`;
}

/** the owner's asks on OneDrive paths (P8.26), path -> priority @type {Map<string, string>} */
let REQ = new Map();
/** the ask that covers a path: its own, else the nearest folder's above it @param {string} path @returns {{p: string, own: boolean} | null} */
function reqOf(path) {
  const segs = path.split('/');
  for (let i = segs.length; i > 0; i--) {
    const p = REQ.get(segs.slice(0, i).join('/'));
    if (p) return { p, own: i === segs.length };
  }
  return null;
}
const BOOK_EXT = /\.(pdf|docx|txt)$/i;

/** A priority picker. On a folder or a file it also stores an ask for the path, so books not in the queue yet
 * come in (the intake reads the asks); the waiting books under it get the priority at once.
 * @param {any[]} books @param {string} path @param {string} aria @param {boolean} [askable] */
function prioPicker(books, path, aria, askable = true) {
  const w = books.filter(b => b.state === 'waiting');
  if (!w.length && !askable) return '';
  const r = path ? reqOf(path) : null;
  const ps = new Set(w.map(b => b.priority || 'normal'));
  const cur = r && r.own ? r.p : w.length ? (ps.size === 1 ? [...ps][0] : '') : '';
  const none = !w.length && askable && path ? `<option value="inherit"${cur ? '' : ' selected'}>${esc(r ? tr('As the folder above ({p})', { p: tr(PRIO[r.p]) }) : tr('Not asked yet'))}</option>` : '';
  const mixed = !cur && w.length ? `<option value="" selected disabled>${esc(tr('Mixed'))}</option>` : '';
  return `<label class="sr-prio"><span class="small mute">${esc(tr('Priority'))}</span><select data-prio="1" data-path="${esc(path)}" data-ids="${esc(w.map(b => b.id).join(','))}" aria-label="${esc(aria)}">${
    none}${mixed}${PRIO_KEYS.map(p => `<option value="${p}"${cur === p ? ' selected' : ''}>${esc(tr(PRIO[p]))}</option>`).join('')}</select></label>`;
}
/** the line under a folder or file the owner asked for that has nothing in the queue yet @param {string} path @param {any[]} books */
function askLine(path, books) {
  const r = reqOf(path);
  if (!r || books.some(b => b.state === 'waiting' || b.state === 'ocr') || r.p === 'skip') return '';
  return `<div class="small sr-ask">${esc(tr('OCR asked ({p}): the books come into the queue at the next intake.', { p: tr(PRIO[r.p]) }))}</div>`;
}

/** one queued book's row (also a search hit) @param {any} b @param {any} [f] its map file @param {string} [where] */
function bookRow(b, f, where) {
  const k = kindOf(b);
  const pct = b.pages ? Math.round(100 * (k === 'done' || k === 'assembling' ? b.pages : Math.min(b.pages_done || 0, b.pages)) / b.pages) : 0;
  const meta = [tr('{n} pages', { n: num(b.pages) }), f ? size(f.size) : ''].filter(Boolean).join(' · ');
  return `<div class="sr-row sr-file" data-book="${esc(b.id)}" data-st="${k}"><span class="sb-dot sk-${k}"></span>
    <div class="sr-main"><div class="sr-name">${esc(f ? f.name : bookName(b))}</div>
      ${where ? `<div class="small"><a href="${esc(href(where, ''))}">📁 ${esc(where || 'BIBLICA')}</a></div>` : ''}
      <div class="small"><span class="chip sk-t-${k}">${esc(k === 'ocr' ? stText(b) : klab(k))}</span> <span class="mute">${esc(meta)}</span></div>
      ${k === 'ocr' ? `<div class="sr-prog"><span style="width:${pct}%"></span></div>` : ''}
      <div class="small mute">${[b.eta && k !== 'done' ? `${esc(tr('on the site'))} <b>${esc(hours(b.eta.site_hours))}</b> (${esc(when(b.eta.site_at))})` : '',
        b.updated_at ? esc(tr('updated {t}', { t: when(b.updated_at) })) : '', b.batch ? esc(b.batch) : ''].filter(Boolean).join(' · ')}</div></div>
    <div class="sr-act">${prioPicker([b], '', tr('Priority of {b}', { b: bookName(b) }), false)}</div></div>`;
}

let hooked = false;
/** @param {{path?: string, status?: string, pipeline?: string}} params */
export async function Sources(params = {}) {
  const path = params.path || '';
  const status = params.status || '';
  setHTML(view, `
  <h1 class="page-h">${tr('Library sources')}</h1>
  <p class="mute small">${STATE.status && STATE.status.books ? `<b>${tr('{n} books in the library', { n: STATE.status.books })}</b> · ` : ''}${tr('Every folder and book of the OneDrive library: its status, OCR progress and priority, in one tree.')}</p>
  <div id="src-map"><div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div></div>
  <div id="pl-sum" class="pl-sum-w"></div>
  <details class="card pl-det" id="pl-det"${params.pipeline ? ' open' : ''}><summary><b>${tr('OCR pipeline details')}</b> <span class="small mute">${tr('Books on Kaggle, the GitHub runner, the Mac, engines, recent events')}</span></summary><div id="pl-detail"></div></details>`);
  const q = (/** @type {string} */ s) => /** @type {HTMLElement} */ (view.querySelector(s));
  const det = /** @type {HTMLDetailsElement} */ (q('#pl-det'));
  let detOn = false;
  const openDetail = () => { if (!detOn) { detOn = true; mountDetail(q('#pl-detail')); } };
  det.addEventListener('toggle', () => { if (det.open) openDetail(); });
  if (!hooked) {
    hooked = true;
    // the summary card's "Details" opens the folded detail on this page instead of changing the page
    view.addEventListener('click', e => {
      const a = /** @type {HTMLElement} */ (e.target).closest('[data-pl-open]');
      const d = /** @type {HTMLDetailsElement | null} */ (view.querySelector('#pl-det'));
      if (!a || !d) return;
      e.preventDefault(); d.open = true; d.scrollIntoView({ block: 'start' });
    });
  }
  if (params.pipeline) { openDetail(); requestAnimationFrame(() => det.scrollIntoView({ block: 'start' })); }
  mountSummary(q('#pl-sum'));                     // P4.40 live pipeline status, drawn when it arrives
  await drawTree(q('#src-map'), path, status);
}

/** the one tree: a OneDrive folder with the OCR state folded in @param {HTMLElement} el @param {string} path @param {string} status */
async function drawTree(el, path, status) {
  /** @type {any} */ let d;
  /** @type {any} */ let ocr = null;
  let ocrErr = '';
  const ocrP = loadBooks().catch(e => { ocrErr = e.message; return null; });
  const ixP = P.index ? Promise.resolve(P.index) : (workerApi() ? api('/api/sources', { index: 1 }).then(x => (P.index = x)).catch(() => null) : Promise.resolve(null));
  try { d = await api('/api/sources', { path }); } catch (e) { setHTML(el, `<div class="card empty err">${esc(e.message)}</div>`); return; }
  [ocr] = await Promise.all([ocrP, ixP]);
  if (!el.isConnected) return;
  if (!d.available) { setHTML(el, `<div class="card empty">${tr('This data release has no library map yet.')}</div>`); return; }

  // where each queued book sits: its map file's folder, else the folder its repo book folder is linked to
  const ix = (P.index && P.index.books) || {};
  const linked = (P.index && P.index.linked) || {};
  const books = ocr ? ocr.books.map((/** @type {any} */ b) => {
    const at = ix[b.id];
    return { ...b, _dir: at ? at[0] : (linked[b.folder] || ''), _map: at ? at[1] : '', _file: !!at };
  }) : [];
  REQ = new Map(((ocr && ocr.requests) || []).map((/** @type {any} */ r) => [String(r.path), String(r.priority)]));
  const byId = new Map(books.map((/** @type {any} */ b) => [b.id, b]));
  const here = under(books, path);
  const n = d.node;
  const total = counts(n.status, here);
  const parts = path ? path.split('/') : [];
  const crumbs = d.crumbs.map((/** @type {string} */ c, /** @type {number} */ i) => i === d.crumbs.length - 1 ? `<span>${esc(c)}</span>`
    : `<a href="${esc(href(parts.slice(0, i).join('/'), status))}">${esc(c)}</a>`).join(' <span class="mute">/</span> ');
  const legend = KINDS.filter(k => total[k] || status === k).map(k => {
    const on = status === k;
    return `<a class="src-f${on ? ' on' : ''}" href="${esc(href(path, on ? '' : k))}" aria-pressed="${on}" data-st="${k}"><span class="sb-dot sk-${k}"></span>${esc(klab(k))} <span class="tab mute">${num(total[k] || 0)}</span></a>`;
  }).join('');

  const needle = P.text.trim().toLowerCase();
  const dirs = d.dirs.map((/** @type {any} */ c) => {
    const dp = parts.concat(c.name).join('/');
    const bs = under(books, dp);
    const cs = counts(c.status, bs);
    if (status && !cs[status]) return '';
    if (needle && !c.name.toLowerCase().includes(needle)) return '';
    return `<div class="sr-row sr-dir" data-folder="${esc(dp)}"><span class="sr-ic">📁</span>
      <div class="sr-main"><a class="sr-name" href="${esc(href(dp, status))}">${esc(c.name)}</a>
        <div class="small mute">${size(c.size)} · ${esc(tr('{n} files', { n: num(c.count) }))}</div>${bar(cs)}${ocrLine(bs)}${ocr ? askLine(dp, bs) : ''}</div>
      <div class="sr-act">${ocr ? prioPicker(bs, dp, tr('Priority of the folder {f}', { f: c.name })) : ''}</div></div>`;
  }).join('');
  const seen = new Set();
  const files = d.files.map((/** @type {any} */ f) => {
    const b = f.id ? byId.get(f.id) : null;
    if (b && b._dir === path) seen.add(b.id);
    const k = b ? kindOf(b) : safeKind(FROM_MAP[f.status] || f.status);
    if (status && k !== status) return '';
    if (needle && !f.name.toLowerCase().includes(needle)) return '';
    if (b) return bookRow(b, f);
    const fp = parts.concat(f.name).join('/');
    const ask = BOOK_EXT.test(f.name) && !['done', 'skipped', 'assembling'].includes(k);   // a book file not in Biblica yet
    return `<div class="sr-row sr-file" data-st="${k}"><span class="sb-dot sk-${k}"></span>
      <div class="sr-main"><div class="sr-name">${esc(f.name)}${f.cloud ? ` <span class="chip" title="${esc(tr('Not downloaded on the Mac (cloud only)'))}">☁</span>` : ''}</div>
        <div class="small"><span class="chip sk-t-${k}">${esc(klab(k))}</span> <span class="mute">${size(f.size)} · ${esc(f.mtime)}</span></div>${ocr && ask ? askLine(fp, []) : ''}</div>
      ${ocr && ask ? `<div class="sr-act">${prioPicker([], fp, tr('Priority of {b}', { b: f.name }))}</div>` : ''}</div>`;
  }).join('');
  // queued books of this folder that the map does not list (a map older than the queue)
  const extra = here.filter((/** @type {any} */ b) => b._dir === path && !b._file && !seen.has(b.id))
    .filter((/** @type {any} */ b) => (!status || kindOf(b) === status) && (!needle || bookName(b).toLowerCase().includes(needle)))
    .map((/** @type {any} */ b) => bookRow(b)).join('');
  // a search also finds queued books anywhere below this folder
  const hits = needle ? here.filter((/** @type {any} */ b) => b._dir !== path && bookName(b).toLowerCase().includes(needle)).slice(0, 50)
    .map((/** @type {any} */ b) => bookRow(b, null, b._dir)).join('') : '';

  const ocrNote = !workerApi() ? `<p class="small mute ot-note">${esc(tr('The OCR status of each book is not available here: it comes from the always-on admin (Cloudflare), which this page reaches when it is opened as /admin on the site.'))}</p>`
    : ocrErr ? `<p class="small err ot-note">${esc(tr('The OCR status could not be read: {e}', { e: ocrErr }))}</p>`
    : ocr ? `<div class="sr-sum small">${ocrLine(here) || `<span class="mute">${esc(tr('Nothing waiting for OCR here.'))}</span>`}${speedLine(ocr)}<div class="mute">${esc(tr('OCR status from the always-on admin, {t} · library surveyed {d}', { t: when(ocr.now), d: d.survey_date || '' }))}</div></div>` : '';

  setHTML(el, `
  <section class="card src">
    <div class="src-crumbs">${crumbs}</div>
    <div class="src-head"><b>${esc(size(n.size))}</b> · ${esc(tr('{n} files', { n: num(n.count) }))} · ${esc(tr('{n} folders', { n: num(n.dirs) }))}</div>
    ${!path && d.site && d.site.books ? `<div class="small src-site">${esc(tr('On the site: {b} books from this library and {o} open Bible texts.', { b: num(d.site.books), o: num(d.site.open || 0) }))} <span class="mute">${esc(tr('"In the library" counts OneDrive files whose book is on the site: a book kept in several copies counts once per file, and the open Bible texts are not in OneDrive.'))}</span></div>` : ''}
    <div class="src-bar">${bar(total)}</div>
    ${ocrNote}
    <div class="src-legend" role="group" aria-label="${esc(tr('Filter by status'))}">${legend}</div>
    <div class="row ot-search"><input type="search" id="src-q" value="${esc(P.text)}" placeholder="${esc(tr('Find a book or a folder'))}" aria-label="${esc(tr('Find a book or a folder'))}"></div>
    <p class="small mute">${esc(tr('Open a folder to see its books. Priority: High goes first, Skip is not OCR’d; on a folder it sets every waiting book in it.'))}</p>
    ${hits ? `<div class="sr-hits"><div class="small mute">${esc(tr('Books found in the folders below'))}</div>${hits}</div>` : ''}
    <div class="sr-list">${dirs}${files}${extra}</div>
    ${!dirs && !files && !extra && !hits ? `<div class="empty mute">${tr('Nothing here with this status.')}</div>` : ''}
    ${d.files_truncated ? `<div class="small mute">${tr('Showing {a} of {b} files.', { a: d.files.length, b: d.files_total })}</div>` : ''}
  </section>`);

  const qi = /** @type {HTMLInputElement} */ (el.querySelector('#src-q'));
  qi.addEventListener('input', () => {
    P.text = qi.value;
    clearTimeout(/** @type {any} */ (qi).t);
    /** @type {any} */ (qi).t = setTimeout(async () => {
      const pos = qi.selectionStart;
      const cur = el.isConnected ? el : /** @type {HTMLElement | null} */ (view.querySelector('#src-map'));
      if (!cur) return;
      await drawTree(cur, path, status);
      const n2 = /** @type {HTMLInputElement | null} */ (cur.querySelector('#src-q'));
      if (n2) { n2.focus(); n2.setSelectionRange(pos, pos); }
    }, 250);
  });
  el.querySelectorAll('select[data-prio]').forEach(node => node.addEventListener('change', async () => {
    const s = /** @type {HTMLSelectElement} */ (node);
    const ids = (s.dataset.ids || '').split(',').filter(Boolean);
    const pth = s.dataset.path || '';
    if (!s.value || (!ids.length && !pth)) return;
    s.disabled = true;
    try {
      /** @type {any} */ let v = null;
      if (ids.length && s.value !== 'inherit') v = await setPriority(ids, s.value);
      if (pth) v = await setPathPriority(pth, s.value);     // P8.26: books not in the queue yet come in too
      const b = ids.length === 1 && v ? v.books.find((/** @type {any} */ x) => x.id === ids[0]) : null;
      say(tr('Saved.') + (ids.length > 1 ? ' ' + tr('{n} books', { n: ids.length }) + '.' : '')
        + (b && b.eta ? ' ' + tr('OCR done {o}, on the site {s}.', { o: hours(b.eta.ocr_hours), s: hours(b.eta.site_hours) }) : '')
        + (pth && !ids.length && s.value !== 'inherit' && s.value !== 'skip' ? ' ' + tr('The books come into the queue at the next intake.') : ''));
    } catch (er) { say(tr('Not saved: {e}', { e: /** @type {Error} */ (er).message }), true); }
    const y = window.scrollY;
    await drawTree(el, path, status);
    window.scrollTo(0, y);
  }));
}
