/* ---------- OCR pipeline status (P4.40) ----------
   The live state of the OCR pipeline, read from /api/pipeline (the server proxies the progress
   feed the Kaggle workers, the GitHub runner and the Mac post to; tools/webapp/pipeline_feed.py).
   A summary card on the Library sources page and its detail, folded under it (P8.20: the old #/pipeline page opens it). The data refreshes
   every hour and with the Refresh button. Every value from the feed is untrusted: numbers go
   through num()/Number, text through esc().
   P8.32 (owner 2026-12-14, decision 0146): a Kaggle batch is shown by its books ("Trexler, The
   Journey of the Magi (1997) and 11 more · 2,464 pages"), from the answer's `batches`; the batch
   code (b025) stays only as a small grey tag. */
import { api } from './api.js';
import { esc } from './dom.js';
import { UILANG, tr } from './i18n.js';

import { setHTML } from './html.js';
const HOUR = 3600;
const RATE_WINDOW = 2 * HOUR;          // pages/hour over the last 2 h of beats
const KAGGLE_LIMIT = 12 * HOUR;        // Kaggle stops a kernel after 12 h
const RUNNER_SILENT = 3 * HOUR;        // the runner posts every 2 h
const WORKER_SILENT = 20 * 60;         // the worker posts every 5 min
const MAC_SILENT = 2 * HOUR;           // the Mac posts hourly while awake
const REFRESH_MS = HOUR * 1000;
const PROGRESS = ['start', 'beat', 'book', 'book_done', 'book_error', 'end'];
const ENDED = /finish|complete|error|fail|cancel|crash|stop|end/i;

/** @typedef {Record<string, any>} Ev */
/** @type {{ data: any, at: number, timer: number }} */
const S = { data: null, at: 0, timer: 0 };

/* ---------- formatting ---------- */
const loc = () => (UILANG === 'vi' ? 'vi-VN' : 'en-GB');
/** a finite number or null @param {unknown} x */
const n0 = x => { const v = Number(x); return x !== null && x !== '' && Number.isFinite(v) ? v : null; };
/** @param {unknown} x */
const num = x => { const v = n0(x); return v === null ? '–' : Math.round(v).toLocaleString(loc()); };
/** @param {number} s */
function dur(s) {
  s = Math.max(0, Math.round(s));
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.round(s % 3600 / 60);
  const mi = UILANG === 'vi' ? 'ph' : 'min', da = UILANG === 'vi' ? 'ngày' : 'd';
  if (d) return `${d} ${da} ${h} h`;
  return h ? `${h} h ${m} ${mi}` : `${m} ${mi}`;
}
/** @param {number} t unix seconds */
const hm = t => new Date(t * 1000).toLocaleTimeString(loc(), { hour: '2-digit', minute: '2-digit' });
/** @param {number} t */
const dhm = t => new Date(t * 1000).toLocaleString(loc(), { weekday: 'short', day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' });
/** short, for table cells @param {number} t */
const dm = t => new Date(t * 1000).toLocaleString(loc(), { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' });
/** @param {number} t @param {number} now */
const ago = (t, now) => tr('{d} ago', { d: dur(now - t) });
/** unix seconds from a unix number or an ISO string, else null @param {unknown} v */
function ts(v) {
  const x = n0(v);
  if (x !== null) return x > 1e12 ? x / 1000 : x;
  if (typeof v === 'string' && v) { const p = Date.parse(v); return Number.isFinite(p) ? p / 1000 : null; }
  return null;
}
/** @param {number} p 0..100 */
const pctTxt = p => (p >= 99.95 || p === 0 ? p.toFixed(0) : p < 10 ? p.toFixed(1) : p.toFixed(0)) + '%';
/** @param {number} a @param {number} b */
const clamp = (a, b) => (b > 0 ? Math.max(0, Math.min(100, a / b * 100)) : 0);

/* ---------- a batch by its books (decision 0146) ---------- */
/** the named books of a batch from the answer's `batches` @param {any} names @param {string} b
 * @returns {{ names: string[], count: number, pages: number | null } | null} */
function booksOf(names, b) {
  const v = names && typeof names === 'object' && b ? names[b] : null;
  if (!v || typeof v !== 'object' || !Array.isArray(v.books)) return null;
  const rows = v.books.filter(/** @param {any} r */ r => r && typeof r === 'object');
  return {
    names: rows.map(/** @param {any} r */ r => (typeof r.name === 'string' ? r.name : '')).filter(Boolean),
    count: rows.length, pages: n0(v.pages),
  };
}
/** plain text: "Trexler, The Journey of the Magi (1997) and 11 more", else "12 books", else '' (unknown)
 * @param {any} names @param {string} b @param {unknown} [count] the batch's book count from the runner */
export function booksText(names, b, count) {
  const x = booksOf(names, b);
  if (x && x.names.length) {
    const more = x.count - 1;
    return more > 0 ? tr('{first} and {n} more', { first: x.names[0], n: num(more) }) : x.names[0];
  }
  const n = x ? x.count : n0(count);
  return n ? tr('{n} books', { n: num(n) }) : '';
}
/** HTML: the books, then the batch code small and grey; the code alone only when nothing else is known
 * @param {any} names @param {string} b @param {unknown} [count] */
function booksHtml(names, b, count) {
  const t = booksText(names, b, count);
  const code = `<span class="small mute pl-code">${esc(tr('batch {b}', { b }))}</span>`;
  return t ? `${esc(t)} ${code}` : esc(tr('batch {b}', { b }));
}
/** every named book of a batch, folded: "12 books · 2,464 pages" @param {any} names @param {string} b */
function booksList(names, b) {
  const x = booksOf(names, b);
  if (!x || !x.names.length) return '';
  const unnamed = x.count - x.names.length;
  return `<details class="pl-books small"><summary>${tr('{n} books', { n: num(x.count) })}${x.pages !== null ? ' · ' + tr('{n} pages', { n: num(x.pages) }) : ''}</summary>
    <ol>${x.names.map(n => `<li>${esc(n)}</li>`).join('')}${unnamed > 0 ? `<li class="mute">${tr('{n} more without a name in the data', { n: num(unnamed) })}</li>` : ''}</ol></details>`;
}

/* ---------- the model: events -> what the page shows ---------- */
/** @param {Ev[]} events @param {number} now @param {any} [names] the answer's `batches`: batch -> its books by name */
export function model(events, now, names = null) {
  /** @type {Ev[]} */
  const ev = (events || []).filter(e => e && typeof e === 'object').map(e => ({ ...e, at: ts(e.at) || 0 }));
  ev.sort((a, b) => a.at - b.at);
  const last = /** @param {(e: Ev) => boolean} f */ f => { for (let i = ev.length - 1; i >= 0; i--) if (f(ev[i])) return ev[i]; return null; };
  const mac = last(e => e.event === 'mac');
  // P4.40 lanes (owner 2026-12-08): one per Kaggle account; lane 1 is the owner's, older runner
  // messages carry no lane
  /** @param {number} n */
  const runnerOf = n => last(e => e.event === 'runner' && (Number(e.lane) || 1) === n);
  const runner = runnerOf(1);
  const work = ev.filter(e => e.worker || ['kernel', 'kaggle_status'].includes(e.event));
  const lastWork = work[work.length - 1] || null;
  const isProg = /** @param {Ev} e */ e => PROGRESS.includes(e.event) && n0(e.pages_done) !== null;
  /** @param {string} b */
  const ofBatch = b => work.filter(e => String(e.batch || '') === b);

  /** @param {any} rn @param {string} batch */
  const laneOf = (rn, batch) => {
  const done = rn && rn.done && typeof rn.done === 'object' ? rn.done : {};
  const queue = rn && Array.isArray(rn.queue) ? rn.queue.filter(q => q && typeof q === 'object') : [];
  const qOf = /** @param {string} b */ b => queue.find(q => String(q.batch) === b) || null;
  const runner = rn;
  /** @type {any} */
  let cur = null;
  if (batch) {
    const es = ofBatch(batch), prog = es.filter(isProg), p = prog[prog.length - 1] || null;
    const ks = [...es].reverse().find(e => e.event === 'kaggle_status') || null;
    const q = qOf(batch);
    const lastE = es[es.length - 1] || null;
    const total = n0(p && p.pages_total) || n0(ks && ks.pages_total) || n0(q && q.pages) || 0;
    const pd = n0(p && p.pages_done) || 0;
    // pages per hour over the last 2 h of beats, else the whole run
    const win = p ? prog.filter(e => e.at >= p.at - RATE_WINDOW) : [];
    let rate = 0;
    if (win.length > 1 && win[win.length - 1].at > win[0].at)
      rate = (n0(win[win.length - 1].pages_done) - n0(win[0].pages_done)) / ((win[win.length - 1].at - win[0].at) / HOUR);
    if (rate <= 0 && p && n0(p.elapsed_s) > 600) rate = pd / (n0(p.elapsed_s) / HOUR);
    const series = prog.map(e => [e.at, n0(e.pages_done) || 0]);
    const kern = es.find(e => e.event === 'kernel');
    const startEv = es.find(e => e.event === 'start');
    const started = ts(ks && ks.started) || (runner && runner.current === batch ? ts(runner.started) : null)
      || (kern ? kern.at : null) || (startEv ? startEv.at - (n0(startEv.elapsed_s) || 0) : null)
      || (p ? p.at - (n0(p.elapsed_s) || 0) : null);
    const ended = !!done[batch] || (lastE && (lastE.event === 'end' || (lastE.state && ENDED.test(String(lastE.state)) && lastE.event !== 'kernel')))
      || (q && q.state && ENDED.test(String(q.state)) && !/running/i.test(String(q.state)));
    const left = Math.max(0, total - pd);
    const eta = !ended && rate > 0 && left > 0 ? now + left / rate * HOUR : null;
    const cutoff = started ? started + KAGGLE_LIMIT : null;
    cur = {
      batch, p, total, done: pd, pct: clamp(pd, total), rate: rate > 0 ? rate : 0, eta, started, cutoff, ended,
      running: !ended, left, series, lastAt: lastE ? lastE.at : null,
      state: String((lastE && lastE.state) || (q && q.state) || ''), note: String((lastE && lastE.note) || ''),
      book: p && p.book ? String(p.book) : '', bookDone: n0(p && p.book_done) || 0, bookPages: n0(p && p.book_pages) || 0,
      booksDone: n0(p && p.books_done), booksTotal: n0(p && p.books_total) || n0(ks && ks.books_total) || n0(q && q.books),
      booksFailed: n0(p && p.books_failed) || 0, live: prog.length > 0,
      overCut: !!(eta && cutoff && eta > cutoff),
    };
  }

  return { runner: rn, batch, done, queue, cur };
  };
  const L1 = laneOf(runner, String((runner && runner.current) || (lastWork && lastWork.batch) || ''));
  const r2 = runnerOf(2);
  const L2 = r2 ? laneOf(r2, String(r2.current || '')) : null;
  const lanes = [{ lane: 1, ...L1 }].concat(L2 ? [{ lane: 2, ...L2 }] : []);
  const { batch, done, queue, cur } = L1;

  // the backlog: the Mac's ledger, plus the pages Kaggle did in batches the Mac has not imported yet
  /** @type {any} */
  let backlog = null;
  if (mac && mac.ledger && mac.ledger.pages && typeof mac.ledger.pages === 'object') {
    const pg = /** @type {Record<string, any>} */ (mac.ledger.pages);
    const g = /** @param {string} k */ k => n0(pg[k]) || 0;
    const total = Object.values(pg).reduce((s, v) => s + (n0(v) || 0), 0);
    const imported = new Set(Array.isArray(mac.imported) ? mac.imported.map(String) : []);
    let extra = 0;
    for (const b of new Set(work.map(e => String(e.batch || '')).filter(Boolean))) {
      if (imported.has(b)) continue;
      const pr = ofBatch(b).filter(isProg);
      if (pr.length) extra += n0(pr[pr.length - 1].pages_done) || 0;
    }
    const open = g('pending') + g('running');
    extra = Math.min(extra, open);
    const fin = g('done') + g('needs_review') + g('skipped');
    const remaining = Math.max(0, open - extra);
    const rate = lanes.reduce((t, l) => t + (l.cur && l.cur.running ? l.cur.rate : 0), 0);
    backlog = {
      total, fin, extra, remaining, failed: g('failed'), pct: clamp(fin + extra, total), rate,
      eta: rate > 0 && remaining > 0 ? now + remaining / rate * HOUR : null,
      segs: [['done', g('done')], ['needs_review', g('needs_review')], ['skipped', g('skipped')], ['kaggle', extra],
        ['failed', g('failed')], ['running', Math.max(0, g('running') - extra)], ['pending', g('pending') - Math.max(0, extra - g('running'))]],
      books: { total: n0(mac.ledger.books_total), done: n0(mac.ledger.books_done), pending: n0(mac.ledger.books_pending) },
    };
  }

  const ages = {
    worker: lastWork ? lastWork.at : null, runner: runner ? runner.at : null, mac: mac ? mac.at : null,
  };
  const warn = [];
  if (runner && now - runner.at > RUNNER_SILENT) warn.push(tr('The GitHub runner has been silent for {d} (it posts every 2 h).', { d: dur(now - runner.at) }));
  if (cur && cur.running && cur.lastAt && now - cur.lastAt > WORKER_SILENT && (cur.live || (runner && runner.current === batch)))
    warn.push(tr('Kaggle is running {books} but the worker has been silent for {d} (it posts every 5 min).', { books: booksText(names, batch, cur.booksTotal) || tr('batch {b}', { b: batch }), d: dur(now - cur.lastAt) }));
  if (cur && cur.overCut) warn.push(tr('At this rate these books will not finish before Kaggle’s 12-hour cut-off; the rest runs in a later Kaggle session.'));
  // what Kaggle runs now on any account (lane 1 first), for the one-line status
  const live = (lanes.find(l => l.cur && l.cur.running) || { cur: null }).cur;
  return { ev, mac, runner, cur, live, backlog, ages, warn, queue, done, batch, now, lanes, names };
}

/* ---------- pieces ---------- */
/** a progress bar @param {number} pct @param {string} [cls] @param {string} [label] */
const pbar = (pct, cls = '', label = '') =>
  `<div class="pl-bar ${cls}" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(pct)}"${label ? ` aria-label="${esc(label)}"` : ''}><i style="width:${pct.toFixed(2)}%"></i></div>`;
/** @param {string} k @param {string} v @param {string} [sub] */
const kv = (k, v, sub = '') => `<div class="pl-kv"><div class="pl-k">${k}</div><div class="pl-v tab">${v}</div>${sub ? `<div class="pl-s">${sub}</div>` : ''}</div>`;
/** a chip class for a batch or step state @param {unknown} s */
function stCls(s) {
  const v = String(s || '').toLowerCase();
  if (/error|fail|crash/.test(v)) return 'pl-st-err';
  if (/cancel|stop|warn/.test(v)) return 'pl-st-warn';
  if (/complete|done|finish|import|ok/.test(v)) return 'pl-st-ok';
  if (/run|setup|start/.test(v)) return 'pl-st-run';
  return '';
}
/** @param {unknown} s */
const chip = s => `<span class="chip pl-st ${stCls(s)}">${esc(String(s || '–'))}</span>`;

/** the sparkline of pages done in the batch @param {number[][]} pts */
function spark(pts) {
  if (pts.length < 2) return '';
  const W = 320, H = 64, t0 = pts[0][0], t1 = pts[pts.length - 1][0], ymax = Math.max(1, ...pts.map(p => p[1]));
  if (t1 <= t0) return '';
  const xy = pts.map(([t, y]) => `${((t - t0) / (t1 - t0) * W).toFixed(1)},${(H - 2 - y / ymax * (H - 6)).toFixed(1)}`);
  return `<svg class="pl-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(tr('Pages done over time'))}">
    <polygon points="0,${H} ${xy.join(' ')} ${W},${H}" class="pl-spark-a"/><polyline points="${xy.join(' ')}" class="pl-spark-l" vector-effect="non-scaling-stroke"/></svg>
    <div class="pl-spark-x small mute tab"><span>${hm(t0)}</span><span>${hm(t1)}</span></div>`;
}

/** the freshness of one source @param {string} name @param {number | null} at @param {number} limit @param {number} now @param {boolean} [soft] */
function fresh(name, at, limit, now, soft = false) {
  if (!at) return `<span class="pl-src mute"><span class="pl-dot"></span>${name}: ${tr('no message in 12 h')}</span>`;
  const late = now - at > limit;
  return `<span class="pl-src${late ? (soft ? ' late-soft' : ' late') : ''}" title="${esc(dhm(at))}"><span class="pl-dot"></span>${name}: ${esc(ago(at, now))}</span>`;
}

/** the one-line status @param {any} m */
function statusLine(m) {
  const c = m.live || m.cur;
  if (c && c.running) {
    const book = c.book ? ' · ' + tr('book {b}', { b: esc(c.book) }) : '';
    const pages = c.total ? ' · ' + tr('{n} pages', { n: num(c.total) }) : '';
    return `<span><span class="pl-live"></span>${tr('Kaggle is running {books}', { books: booksHtml(m.names, c.batch, c.booksTotal) })}${pages}${book}</span>`;
  }
  const wait = m.queue.filter(q => /queued|wait|staged/i.test(String(q.state || '')));
  if (wait.length) {
    const nb = wait.reduce((s, q) => s + (n0(q.books) || 0), 0), np = wait.reduce((s, q) => s + (n0(q.pages) || 0), 0);
    return nb ? tr('Waiting for the next Kaggle run: {n} books, {p} pages queued', { n: num(nb), p: num(np) })
      : tr('Waiting for the next Kaggle run ({n} queued)', { n: num(wait.length) });
  }
  if (c) return tr('Kaggle finished {books} ({s}); nothing running now', { books: booksHtml(m.names, c.batch, c.booksTotal), s: esc(c.state || '–') });
  return tr('No books running on Kaggle');
}

/* ---------- loading ---------- */
async function fetchFeed() {
  const d = await api('/api/pipeline');
  S.data = d; S.at = Date.now();
  return d;
}
/** start the hourly refresh once; it redraws whichever pipeline view is on screen */
function schedule() {
  if (S.timer) return;
  const tick = async () => {
    const h = location.hash;
    if (!/^#\/(sources|pipeline)/.test(h)) return;
    try { await fetchFeed(); } catch { return; }
    const sum = document.getElementById('pl-sum');
    if (h.startsWith('#/sources') && sum) drawSummary(sum);
    if (document.getElementById('pl-body')) drawPage();
  };
  S.timer = window.setInterval(tick, REFRESH_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - S.at > REFRESH_MS) tick(); });
}

/* ---------- the summary card on the Library sources page ---------- */
/** @param {HTMLElement} el */
export async function mountSummary(el) {
  schedule();
  if (S.data && Date.now() - S.at < REFRESH_MS) { drawSummary(el); return; }
  setHTML(el, `<section class="card pl-card pl-sum"><span class="spinner"></span>${tr('Loading the pipeline status…')}</section>`);
  try { await fetchFeed(); } catch (e) { setHTML(el, `<section class="card pl-card pl-sum small err">${tr('The pipeline status could not be read: {e}', { e: esc(e.message) })}</section>`); return; }
  if (el.isConnected) drawSummary(el);
}

/** @param {HTMLElement} el */
function drawSummary(el) {
  const d = S.data;
  if (!d || (!d.ok && d.reason === 'no feed')) { setHTML(el, ''); return; }
  if (!d.ok) { setHTML(el, `<section class="card pl-card pl-sum small mute">${tr('The pipeline status could not be read: {e}', { e: esc(d.reason) })}</section>`); return; }
  const now = Date.now() / 1000;
  const m = model(d.events, now, d.batches);
  const c = m.live || m.cur, b = m.backlog;
  const main = b ? { pct: b.pct, txt: tr('{a} of {b} pages', { a: num(b.fin + b.extra), b: num(b.total) }), lab: tr('Whole backlog') }
    : c ? { pct: c.pct, txt: tr('{a} of {b} pages', { a: num(c.done), b: num(c.total) }), lab: esc(booksText(m.names, c.batch, c.booksTotal) || tr('batch {b}', { b: c.batch })) } : null;
  const rate = c && c.running && c.rate ? tr('{n} pages/h', { n: num(c.rate) }) : '–';
  const eta = b && b.eta ? dhm(b.eta) : c && c.eta ? dhm(c.eta) : '–';
  const etaLab = b && b.eta ? tr('Backlog ETA (estimate)') : tr('ETA of these books (estimate)');
  setHTML(el, `<section class="card pl-card pl-sum">
    <div class="pl-sum-top"><h2 class="pl-h2">${tr('OCR pipeline')}</h2><a class="pl-more" href="#/sources?pipeline=1" data-pl-open>${tr('Details')} →</a></div>
    <div class="pl-status">${statusLine(m)}</div>
    ${main ? `<div class="pl-sum-bar"><div class="pl-sum-lab small"><span>${main.lab}</span><span class="tab">${main.txt} · <b>${pctTxt(main.pct)}</b></span></div>${pbar(main.pct, '', main.lab)}</div>` : ''}
    <div class="pl-grid pl-grid-sum">${kv(tr('Speed'), rate)}${kv(etaLab, esc(eta))}${c && c.running ? kv(tr('Pages of the books on Kaggle'), `${num(c.done)} / ${num(c.total)}`) : ''}</div>
    ${m.warn.length ? `<div class="pl-warn small">⚠ ${esc(m.warn[0])}</div>` : ''}
    ${d.stale ? `<div class="small mute">${tr('Feed unreachable: showing the data read at {t}.', { t: hm(d.fetched_at) })}</div>` : ''}
  </section>`);
}

/* ---------- the detail page #/pipeline ---------- */
/* ---------- the detail, folded under Nguồn sách (P8.20: the old page #/pipeline opens it) ---------- */
/** @param {HTMLElement} el */
export async function mountDetail(el) {
  schedule();
  setHTML(el, `<div class="pl-head pl-head-in"><span class="small mute" id="pl-upd"></span><button class="btn" id="pl-refresh" type="button">↻ ${tr('Refresh')}</button></div>
    <div id="pl-body"><div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div></div>`);
  document.getElementById('pl-refresh').addEventListener('click', async e => {
    const btn = /** @type {HTMLButtonElement} */ (e.currentTarget);
    btn.disabled = true;
    try { await fetchFeed(); } catch (err) { S.data = { ok: false, reason: err.message }; }
    btn.disabled = false;
    drawPage();
  });
  if (!S.data || Date.now() - S.at > 60_000) {
    try { await fetchFeed(); } catch (err) { S.data = { ok: false, reason: err.message }; }
  }
  drawPage();
}

function drawPage() {
  const body = document.getElementById('pl-body');
  if (!body) return;
  const d = S.data;
  const upd = document.getElementById('pl-upd');
  if (upd) upd.textContent = d && d.fetched_at ? tr('Updated {t} · refreshes every hour', { t: hm(d.fetched_at) }) : '';
  if (!d || !d.ok) {
    setHTML(body, `<div class="card empty">${d && d.reason === 'no feed' ? tr('This installation has no pipeline feed.') : tr('The pipeline status could not be read: {e}', { e: esc(d ? d.reason : '?') })}</div>`);
    return;
  }
  const now = Date.now() / 1000;
  const m = model(d.events, now, d.batches);
  const parts = [];
  parts.push(`<div class="pl-fresh">${fresh(tr('Kaggle worker'), m.ages.worker, m.cur && m.cur.running ? WORKER_SILENT : 1e12, now)}${fresh(tr('GitHub runner'), m.ages.runner, RUNNER_SILENT, now)}${fresh(tr('Mac'), m.ages.mac, MAC_SILENT, now, true)}</div>`);
  if (d.stale) parts.push(`<div class="pl-warn">${tr('Feed unreachable: showing the data read at {t}.', { t: hm(d.fetched_at) })}</div>`);
  for (const w of m.warn) parts.push(`<div class="pl-warn">⚠ ${esc(w)}</div>`);
  parts.push(`<div class="pl-status pl-status-big">${statusLine(m)}</div>`);
  parts.push(backlogCard(m));
  for (const l of m.lanes) parts.push(batchCard({ ...m, ...l, lane: l.lane, multi: m.lanes.length > 1 }), queueCard({ ...m, ...l, lane: l.lane, multi: m.lanes.length > 1 }));
  parts.push(`<div class="pl-cols">${macCard(m)}${enginesCard(m)}</div>`);
  parts.push(eventsCard(m));
  setHTML(body, parts.join(''));
}

/** @param {any} m */
function backlogCard(m) {
  const b = m.backlog;
  if (!b) return `<section class="card pl-card"><h2 class="pl-h2">${tr('Whole backlog')}</h2><p class="mute small">${tr('No message from the Mac in the last 12 hours: the ledger counts are unknown.')}</p></section>`;
  const LAB = { done: tr('Done'), needs_review: tr('Needs review'), skipped: tr('Skipped'), kaggle: tr('Done on Kaggle, not imported yet'),
    failed: tr('Failed'), running: tr('Processing'), pending: tr('Pending') };
  const segs = b.segs.filter(([, v]) => v > 0).map(([k, v]) =>
    `<span class="pl-seg pl-seg-${k}" style="flex-grow:${v}" title="${esc(LAB[k])}: ${num(v)}"></span>`).join('');
  const legend = b.segs.filter(([, v]) => v > 0).map(([k, v]) =>
    `<span class="pl-leg"><span class="pl-sw pl-seg-${k}"></span>${esc(LAB[k])} <b class="tab">${num(v)}</b></span>`).join('');
  const route = m.mac.ledger.pending_by_route && typeof m.mac.ledger.pending_by_route === 'object'
    ? Object.entries(m.mac.ledger.pending_by_route).map(([k, v]) => `${esc(k)} <b class="tab">${num(v)}</b>`).join(' · ') : '';
  return `<section class="card pl-card">
    <div class="pl-card-h"><h2 class="pl-h2">${tr('Whole backlog')}</h2><span class="pl-big tab">${pctTxt(b.pct)}</span></div>
    <div class="pl-stack" role="img" aria-label="${esc(tr('{a} of {b} pages', { a: num(b.fin + b.extra), b: num(b.total) }))}">${segs}</div>
    <div class="pl-legend small">${legend}</div>
    <div class="pl-grid">
      ${kv(tr('Pages processed'), `${num(b.fin + b.extra)} / ${num(b.total)}`)}
      ${kv(tr('Pages left'), num(b.remaining))}
      ${b.books.total !== null ? kv(tr('Books done'), `${num(b.books.done)} / ${num(b.books.total)}`, tr('{n} pending', { n: num(b.books.pending) })) : ''}
      ${kv(tr('Backlog ETA (estimate)'), b.eta ? esc(dhm(b.eta)) : '–', b.eta ? tr('in {d}, at the current Kaggle rate', { d: dur(b.eta - m.now) }) : m.live ? tr('no Kaggle speed measured yet') : tr('nothing running on Kaggle'))}
    </div>
    ${route ? `<div class="small mute pl-route">${tr('Pending by route')}: ${route}</div>` : ''}
    <div class="small mute">${tr('From the Mac’s ledger at {t}, plus the pages Kaggle has done that are not imported yet.', { t: esc(hm(m.mac.at)) })}</div>
  </section>`;
}

/** @param {any} m */
function batchCard(m) {
  const c = m.cur;
  if (!c) return `<section class="card pl-card"><h2 class="pl-h2">${tr('Books on Kaggle')}${m.multi ? ' · ' + tr('account {n}', { n: m.lane }) : ''}</h2><p class="mute small">${tr('No books ran on Kaggle in the last 12 hours.')}</p></section>`;
  const bookPct = clamp(c.bookDone, c.bookPages);
  const cutLeft = c.cutoff ? c.cutoff - m.now : null;
  return `<section class="card pl-card">
    <div class="pl-card-h"><h2 class="pl-h2">${tr('On Kaggle: {books}', { books: booksHtml(m.names, c.batch, c.booksTotal) })}${m.multi ? ' · ' + tr('account {n}', { n: m.lane }) : ''} ${chip(c.running ? (c.state || 'running') : c.state || 'ended')}</h2><span class="pl-big tab">${pctTxt(c.pct)}</span></div>
    ${booksList(m.names, c.batch)}
    ${c.total ? pbar(c.pct, c.running ? 'live' : '', booksText(m.names, c.batch, c.booksTotal) || tr('batch {b}', { b: c.batch })) : ''}
    ${!c.live ? `<p class="small mute">${tr('No page progress from these books yet (setup, or a run without progress messages).')}${c.note ? ' · ' + esc(c.note) : ''}</p>` : ''}
    ${c.book ? `<div class="pl-book"><div class="pl-sum-lab small"><span>${tr('Current book')}: <b class="pl-bk">${esc(c.book)}</b></span><span class="tab">${num(c.bookDone)} / ${num(c.bookPages)}</span></div>${pbar(bookPct, 'thin')}</div>` : ''}
    <div class="pl-grid">
      ${kv(tr('Pages'), `${num(c.done)} / ${num(c.total)}`)}
      ${kv(tr('Books'), `${c.booksDone === null ? '–' : num(c.booksDone)} / ${num(c.booksTotal)}`, c.booksFailed ? `<span class="err">${tr('{n} failed', { n: num(c.booksFailed) })}</span>` : '')}
      ${kv(tr('Speed (last 2 h)'), c.rate ? tr('{n} pages/h', { n: num(c.rate) }) : '–')}
      ${kv(tr('ETA of these books (estimate)'), c.eta ? esc(dhm(c.eta)) : c.ended ? tr('ended') : '–', c.eta ? tr('in {d}', { d: dur(c.eta - m.now) }) : '')}
      ${c.started ? kv(tr('Started'), esc(dhm(c.started)), esc(ago(c.started, m.now))) : ''}
      ${c.cutoff && c.running ? kv(tr('Kaggle cut-off (12 h)'), esc(dhm(c.cutoff)), cutLeft > 0 ? tr('in {d}', { d: dur(cutLeft) }) : tr('passed')) : ''}
    </div>
    ${c.series.length > 1 ? `<div class="pl-spark-w"><div class="small mute">${tr('Pages done in these books')}</div>${spark(c.series)}</div>` : ''}
  </section>`;
}

/** @param {any} m */
function queueCard(m) {
  const rows = m.queue.map(q => ({ batch: String(q.batch || ''), books: q.books, pages: q.pages, state: q.state }));
  for (const [b, v] of Object.entries(m.done)) if (!rows.some(r => r.batch === b)) rows.push({ batch: b, books: null, pages: null, state: v && v.state });
  if (!rows.length) return '';
  /** @param {string} b */
  const first = b => { const e = m.ev.find(x => x.worker && String(x.batch) === b); return e ? e.at - (n0(e.elapsed_s) || 0) : null; };
  const body = rows.map(r => {
    const dn = m.done[r.batch];
    const st = dn && dn.state ? dn.state : r.state;
    const start = m.runner && m.runner.current === r.batch ? ts(m.runner.started) || first(r.batch) : first(r.batch);
    const end = dn ? ts(dn.ended_seen) : null;
    return `<tr${r.batch === m.batch && m.cur && m.cur.running ? ' class="on"' : ''}><td>${booksHtml(m.names, r.batch, r.books)}</td><td class="num tab">${num(r.books)}</td><td class="num tab">${num(r.pages)}</td>
      <td>${chip(st)}</td><td class="tab" title="${start ? esc(dhm(start)) : ''}">${start ? esc(dm(start)) : '–'}</td><td class="tab" title="${end ? esc(dhm(end)) : ''}">${end ? esc(dm(end)) : '–'}</td></tr>`;
  }).join('');
  const qw = rows.filter(r => /queued|wait|staged/i.test(String(r.state || '')));
  const qp = qw.reduce((s, r) => s + (n0(r.pages) || 0), 0), qb = qw.reduce((s, r) => s + (n0(r.books) || 0), 0);
  return `<section class="card pl-card">
    <div class="pl-card-h"><h2 class="pl-h2">${tr('Kaggle queue')}${m.multi ? ' · ' + tr('account {n}', { n: m.lane }) : ''}</h2>${qp ? `<span class="small mute">${qb ? tr('{b} books, {n} pages waiting', { b: num(qb), n: num(qp) }) : tr('{n} pages waiting', { n: num(qp) })}</span>` : ''}</div>
    <div class="pl-tw"><table class="src-t pl-t"><thead><tr><th>${tr('Books')}</th><th class="num">${tr('Number of books')}</th><th class="num">${tr('Pages')}</th><th>${tr('Status')}</th><th>${tr('Start')}</th><th>${tr('End')}</th></tr></thead>
    <tbody>${body}</tbody></table></div>
    ${m.runner ? `<div class="small mute">${tr('From the GitHub runner at {t}.', { t: esc(hm(m.runner.at)) })}</div>` : ''}
  </section>`;
}

/** @param {any} m */
function macCard(m) {
  const x = m.mac;
  if (!x) return `<section class="card pl-card"><h2 class="pl-h2">${tr('Mac')}</h2><p class="small mute">${tr('No message from the Mac in the last 12 hours (asleep or off).')}</p></section>`;
  const run = x.add_run && typeof x.add_run === 'object' ? x.add_run : null;
  const steps = run && Array.isArray(run.steps) ? run.steps.filter(s => Array.isArray(s)).map(s =>
    `<li class="${String(s[0]) === String(run.current_step) ? 'cur' : ''}">${chip(s[1])}<span>${esc(s[0])}</span>${s[2] ? `<span class="small mute tab">${esc(String(s[2]).replace('T', ' ').slice(0, 16))}</span>` : ''}</li>`).join('') : '';
  // decision 0146: the plan in books (plan_books, kaggle_run.py feed since P8.32), else the older batch counts
  const pb = x.plan_books && typeof x.plan_books === 'object' ? x.plan_books : null;
  const pl = pb || (x.plan && typeof x.plan === 'object' ? x.plan : null);
  const plan = pl ? Object.entries(pl).filter(([, v]) => n0(v)).map(([k, v]) => `${esc(k)} <b class="tab">${num(v)}</b>`).join(' · ') : '';
  const late = m.now - x.at > MAC_SILENT;
  return `<section class="card pl-card">
    <div class="pl-card-h"><h2 class="pl-h2">${tr('Mac')}</h2><span class="small ${late ? 'pl-latec' : 'mute'}">${tr('last seen {d}', { d: esc(ago(x.at, m.now)) })}</span></div>
    <div class="pl-grid">
      ${kv(tr('Disk free'), n0(x.disk_free_gb) !== null ? `${num(x.disk_free_gb)} GB` : '–')}
      ${kv(tr('Load (1 min)'), n0(x.load_1m) !== null ? esc(Number(x.load_1m).toFixed(1)) : '–')}
      ${n0(x.library_books) !== null ? kv(tr('Books in the library'), num(x.library_books)) : ''}
    </div>
    ${plan ? `<div class="small pl-route"><span class="mute">${pb ? tr('Kaggle plan, in books') : tr('Batch plan')}:</span> ${plan}</div>` : ''}
    ${run ? `<div class="pl-run"><div class="small"><span class="mute">${tr('Add-books run')}</span> <b class="tab">${esc(run.run_id || '')}</b>${run.current_step ? ` · ${tr('step {s}', { s: esc(run.current_step) })}` : ` · ${tr('finished')}`}</div><ol class="pl-steps">${steps}</ol></div>` : ''}
  </section>`;
}

/** @param {any} m */
function enginesCard(m) {
  const e = m.mac && m.mac.engines && typeof m.mac.engines === 'object' ? Object.entries(m.mac.engines).map(([k, v]) => /** @type {[string, number]} */ ([k, n0(v) || 0])).filter(([, v]) => v > 0) : [];
  if (!e.length) return '';
  e.sort((a, b) => Number(b[1]) - Number(a[1]));
  const tot = e.reduce((s, [, v]) => s + Number(v), 0), max = Number(e[0][1]);
  const rows = e.map(([k, v]) => `<li><span class="pl-en-n">${esc(k)}</span><span class="pl-en-b"><i style="width:${clamp(Number(v), max).toFixed(1)}%"></i></span><span class="tab num">${num(v)}</span><span class="tab small mute">${pctTxt(clamp(Number(v), tot))}</span></li>`).join('');
  return `<section class="card pl-card"><div class="pl-card-h"><h2 class="pl-h2">${tr('Engines')}</h2><span class="small mute">${tr('pages per engine')}</span></div><ul class="pl-en">${rows}</ul></section>`;
}

/** @param {any} m */
function eventsCard(m) {
  /** @param {Ev} e */
  const what = e => {
    if (e.event === 'runner') return e.current ? tr('runner: running {books}', { books: booksHtml(m.names, String(e.current)) }) : tr('runner: nothing running');
    if (e.event === 'mac') return tr('Mac: {n} pages pending', { n: num(e.ledger && e.ledger.pages ? e.ledger.pages.pending : null) });
    const bits = [esc(e.event), e.worker && e.worker !== 'kaggle' ? esc(e.worker) : '', e.batch ? booksHtml(m.names, String(e.batch)) : '', e.state ? esc(e.state) : '', e.book ? esc(e.book) : '', e.note ? `<span class="mute">${esc(e.note)}</span>` : ''];
    return bits.filter(Boolean).join(' · ');
  };
  const list = m.ev.filter(e => e.event !== 'beat').slice(-30).reverse();
  if (!list.length) return '';
  const rows = list.map(e => `<li class="${/error|fail/i.test(String(e.event) + String(e.state || '')) ? 'err' : ''}"><time class="tab mute" title="${esc(dhm(e.at))}">${esc(hm(e.at))}</time><span>${what(e)}</span></li>`).join('');
  return `<section class="card pl-card"><div class="pl-card-h"><h2 class="pl-h2">${tr('Recent events')}</h2><span class="small mute">${tr('last 12 hours, progress beats left out')}</span></div><ol class="pl-ev">${rows}</ol></section>`;
}
