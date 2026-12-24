/* ---------- Reader (the middle pane of the workspace) ---------- */
import { api, apiCached } from './api.js';
import { noteBook, notePage } from './chat/journey.js';
import { $, $$, esc, toQuery, toast } from './dom.js';
import { tr } from './i18n.js';
import { UI, applyLayout, saveUi } from './layout.js';
import { renderPage } from './pagetext.js';
import { DRW_BTNS, ICON, ReaderPageless, ReaderText, SRC_LABEL, bindDrawer, loadCite, metaRows, qualityBadge, rdDrawer, rdHead, readerKeys } from './reader.js';
import { REPORT, selectBlock, setupReport } from './report.js';
import { LAST, LS, setLast } from './state.js';
import { mb, osisLabel } from './text.js';
import { READ_KEYS, WS, pick, wsSync } from './workspace.js';

import { appendHTML, setHTML } from './html.js';
/* P8.3e: the Reader shows the original PDF (owner, 2026-11-27: readers read the pages around
   the passage in the book itself). The whole book is one strip of page images, laid out from
   the page sizes in the book JSON and loaded as they come near the screen; the passage found
   by the search is outlined on its page. P8.3g: the strip scrolls inside the middle pane, can show
   two pages side by side (spread: the first page alone, then 2-3, 4-5 as in a printed book), and
   the citation, page text, error report and book details open in a drawer only when asked.
   URL: …&book=…&pdf=<passage page>&hl=…&at=<page on screen>, so Back, reload and bookmarks come
   back to the same page. */
export const READER = { cleanup: null };
export const ZOOMS = [50, 67, 80, 90, 100, 110, 125, 150, 175, 200];

export function sc() { return $('#strip'); }

export async function Reader(p) {
  const pane = $('#rd'); if (!pane) return;
  if (READER.cleanup) { READER.cleanup(); READER.cleanup = null; }
  READER.ready = false; READER.drawer = null;
  pane.classList.remove('mtext');
  if (!p.book) {
    const last = LAST.read && LAST.read !== '#/read' && /book=/.test(LAST.read) ? LAST.read : null;
    setHTML(pane, `${rdHead(null)}<div class="rd-empty">
      <svg viewBox="0 0 64 48" aria-hidden="true"><path d="M4 8c9-4 18-3 28 3 10-6 19-7 28-3v34c-9-4-18-3-28 3-10-6-19-7-28-3z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M32 11v34" stroke="currentColor" stroke-width="2"/></svg>
      <p>${tr('Click a result to read its page here, in the original PDF.')}</p>
      ${last ? `<p><a href="${esc(last)}">${tr('Last page you read →')}</a></p>` : ''}</div>`);
    readerKeys(null);
    return;
  }
  setHTML(pane, `${rdHead(null)}<div class="card empty" style="margin:16px"><span class="spinner"></span>${tr('Opening the book…')}</div>`);
  let r, pl;
  try {
    [r, pl] = await Promise.all([
      api('/api/read', { book: p.book, pdf: p.pdf, printed: p.printed, line: p.line, hl: p.hl }),
      p.line && !p.pdf ? Promise.resolve(null) : apiCached('/api/pages', { book: p.book }).catch(() => null)]);
  } catch (e) { if ($('#rd') === pane && WS.rp.book === p.book) setHTML(pane, `${rdHead(null)}<div class="card empty err" style="margin:16px">${tr('This book cannot be opened right now. Please choose another result.')}</div>`); console.error(e); return; }
  if ($('#rd') !== pane || JSON.stringify({ ...WS.rp, at: undefined }) !== JSON.stringify({ ...p, at: undefined })) return;   // another book was opened meanwhile
  if (r.pageless) return ReaderPageless(r, p);
  const m = r.meta || r.book;
  if (!m.has_pdf || !pl || !(pl.pages || []).length) return ReaderText(r, p, tr('This book has no PDF here: its text is shown instead.'));
  const pg0 = r.pages[0];
  const pages = pl.pages.map(([pdf, printed, w, h]) => ({ pdf, printed, w, h }));
  const byPdf = new Map(pages.map((x, i) => [x.pdf, i]));
  const tgt = pg0.pdf_page;
  const at = byPdf.has(parseInt(p.at, 10)) ? parseInt(p.at, 10) : tgt;
  // pages without a known size take the median size of the book
  const known = pages.filter(x => x.w && x.h).map(x => x.h / x.w).sort((a, b) => a - b);
  const R = READER;
  Object.assign(R, { book: p.book, r, pages, byPdf, tgt, cur: null, meta: m, hl: p.hl || '', ready: false, info: new Map([[tgt, r]]), ratio0: known.length ? known[Math.floor(known.length / 2)] : 1.5 });
  noteBook(m, p.book, at, (pages[byPdf.get(at)] || {}).printed);   // P8.8: the reading journey
  R.zoom = ZOOMS.includes(LS.get('reader.zoom')) ? LS.get('reader.zoom') : 100;
  setHTML(pane, `
  ${rdHead(m, qualityBadge(r.quality, (pg0.flags || []).includes('review')))}
  <div class="rbar2" id="rbar2" role="toolbar" aria-label="${tr('Pages')}">
    <button class="btn icon" id="prev" title="${tr('Previous page (←)')}" aria-label="${tr('Previous page')}">‹</button>
    <label class="pgbox" title="${tr('Printed page')}"><span class="mute">${tr('p.')}</span><input id="jp" type="text" inputmode="numeric" size="4" aria-label="${tr('Printed page')}"></label>
    <label class="pgbox" title="${tr('PDF page')}"><span class="mute">pdf</span><input id="jpdf" type="number" min="${pages[0].pdf}" max="${pages[pages.length - 1].pdf}" aria-label="${tr('PDF page')}"><span class="mute tab">/ ${esc(pages[pages.length - 1].pdf)}</span></label>
    <button class="btn icon" id="next" title="${tr('Next page (→)')}" aria-label="${tr('Next page')}">›</button>
    <span class="sep"></span>
    <button class="btn icon" id="zout" title="${tr('Zoom out (−)')}" aria-label="${tr('Zoom out')}">−</button>
    <button class="btn zlab tab" id="zfit" title="${tr('Fit width')}">${R.zoom}%</button>
    <button class="btn icon" id="zin" title="${tr('Zoom in (+)')}" aria-label="${tr('Zoom in')}">+</button>
    <button class="btn icon" id="b-spread" aria-pressed="${!!UI.spread}"></button>
    <button class="btn icon" id="b-hl" title="${tr('Back to the passage found by the search')}" aria-label="${tr('Passage')}"${p.hl ? '' : ' hidden'}>${ICON.target}</button>
    <span class="grow"></span>
    ${DRW_BTNS(true)}
  </div>
  <div class="rd-body">
    <section class="strip" id="strip" aria-label="${tr('PDF pages')}" style="--pgw:${R.zoom / 100}" tabindex="-1">
      <div class="pdfnote" id="pdfnote" hidden></div><div id="rows"></div>
    </section>
    <section class="rd-text rd-tv" aria-label="${tr('Text')}"><p class="small mute rd-tv-h">${tr('The text of this page as Biblica reads it; the reading can have errors. Select words to ask Biblica AI about them.')}</p><div class="card text" id="text"></div></section>
    ${rdDrawer(m, pg0, true, true)}
  </div>`);
  const strip = sc();
  $('#openpdf').setAttribute('href', `/api/pdf?${new URLSearchParams({ book: p.book })}#page=${at}`);
  // where the PDF comes from (local, cache, shared folder): wait for a download once, then pages
  R.pdfReady = pdfReady(p.book);
  drawRows();
  let raf = 0;
  const onScroll = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; trackPage(); }); };
  strip.addEventListener('scroll', onScroll, { passive: true });
  // the pane changes width (menu, results, chat, window): keep the page on screen, sharpen images
  let lastW = strip.clientWidth, rzT = 0;
  const ro = new ResizeObserver(() => {
    if (!strip.clientWidth) return;               // the Book tab is hidden: keep the page as it is
    if (Math.abs(strip.clientWidth - lastW) < 2) return onScroll();
    lastW = strip.clientWidth;
    const keep = R.cur;
    if (keep && R.ready) goPage(keep, false);
    clearTimeout(rzT); rzT = setTimeout(sharpen, 300);
  });
  ro.observe(strip);
  R.cleanup = () => { if (R.io) R.io.disconnect(); ro.disconnect(); strip.removeEventListener('scroll', onScroll); clearTimeout(R.infoT); clearTimeout(rzT); R.ready = false; };
  // toolbar
  const step = d => {
    if (R.mode === 'text') {                                   // P8.3s: the Text view turns one page at a time
      const x = R.pages[R.byPdf.get(R.cur) + d]; if (x) goPage(x.pdf); return;
    }
    const ri = R.rowOf[R.byPdf.get(R.cur)] + d;
    if (ri >= 0 && ri < R.rows.length) goPage(R.pages[R.rows[ri][0]].pdf, true);
  };
  R.step = step;
  $('#prev').onclick = () => step(-1);
  $('#next').onclick = () => step(1);
  $('#jpdf').onchange = e => { const v = parseInt(/** @type {HTMLInputElement} */ (e.target).value, 10); const x = nearestPdf(v); if (x) goPage(x); };
  const jumpPrinted = () => {
    const v = $('#jp').value.trim().toLowerCase(); if (!v) return;
    const x = pages.find(q => String(q.printed || '').toLowerCase() === v);
    if (x) goPage(x.pdf); else { toast(tr('No printed page {v} in this book', { v })); setIndicator(); }
  };
  $('#jp').onchange = jumpPrinted;
  $('#jp').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); jumpPrinted(); } };
  $('#zin').onclick = () => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, ZOOMS.indexOf(R.zoom) + 1)]);
  $('#zout').onclick = () => setZoom(ZOOMS[Math.max(0, ZOOMS.indexOf(R.zoom) - 1)]);
  $('#zfit').onclick = () => setZoom(100);
  $('#b-spread').onclick = () => setSpread(!UI.spread);
  spreadLabel();
  $('#b-hl').onclick = () => goPage(tgt, false, true);
  bindDrawer();
  $$('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode || 'pdf'));
  // P8.3s: in a narrow Book pane the toolbar stays on one line: its other buttons are in the ⋯ menu
  const ACT = /** @type {Record<string, () => void>} */ ({
    'mode-text': () => setMode('text'), 'mode-pdf': () => setMode('pdf'),
    zin: () => $('#zin').click(), zout: () => $('#zout').click(), zfit: () => $('#zfit').click(),
    spread: () => $('#b-spread').click(), hl: () => $('#b-hl').click(),
    jpdf: () => { const v = parseInt(prompt(tr('PDF page (1 to {n})', { n: pages[pages.length - 1].pdf }), String(R.cur || '')) || '', 10); const x = v ? nearestPdf(v) : null; if (x) goPage(x); },
  });
  $$('[data-act]').forEach(b => b.onclick = () => { const d = b.closest('details'); if (d) d.removeAttribute('open'); (ACT[b.dataset.act || ''] || (() => {}))(); });
  if (!p.hl) $$('[data-act="hl"]').forEach(b => b.remove());
  if (LS.get('reader.mode') === 'text') setMode('text');
  $('#showblocks').onchange = e => { strip.classList.toggle('allblocks', /** @type {HTMLInputElement} */ (e.target).checked); drawBlocks(R.cur); };
  readerKeys(step);
  setupReport(r, { book: m.book_id || p.book, pdf_page: tgt, printed_page: pg0.printed_page, route: r.geometry && r.geometry.route });
  // first position: the page in the URL; the passage's block a quarter down the pane
  goPage(at, false, at === tgt && !!p.hl);
  R.ready = true;
  trackPage();
  applyLayout();
}

/* the strip: one page per row, or two-page spreads (the first page alone on the right, then 2-3, 4-5…) */
export function drawRows() {
  const R = READER, spread = !!UI.spread;
  const rows = [];
  if (!spread) R.pages.forEach((_, i) => rows.push([i]));
  else { rows.push([0]); for (let i = 1; i < R.pages.length; i += 2) rows.push(i + 1 < R.pages.length ? [i, i + 1] : [i]); }
  R.rows = rows; R.rowOf = [];
  rows.forEach((rw, ri) => rw.forEach(i => { R.rowOf[i] = ri; }));
  const ar = x => x.w && x.h ? `${x.w} / ${x.h}` : `1 / ${R.ratio0}`;
  const pgHtml = x => `<div class="pg" id="pg-${x.pdf}" data-pdf="${x.pdf}" style="aspect-ratio:${ar(x)}"><span class="pg-n tab">${x.printed ? tr('p.') + ' ' + esc(x.printed) + ' · ' : ''}pdf ${x.pdf}</span></div>`;
  const ghost = x => `<div class="pg-ghost" aria-hidden="true" style="aspect-ratio:${ar(x)}"></div>`;
  setHTML($('#rows'), rows.map((rw, ri) => {
    const xs = rw.map(i => R.pages[i]);
    let inner = xs.map(pgHtml).join('');
    if (spread && xs.length === 1) inner = ri === 0 ? ghost(xs[0]) + inner : inner + ghost(xs[0]);
    return `<div class="prow${spread ? ' sp' : ''}" data-row="${ri}">${inner}</div>`;
  }).join(''));
  $('#strip').classList.toggle('spread', spread);
  if (R.io) R.io.disconnect();
  // images: load near the screen, drop far away (memory on long books)
  R.io = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) loadPg(e.target); }, { root: $('#strip'), rootMargin: '120% 0px' });
  $$('.pg', $('#rows')).forEach(el => R.io.observe(el));
}
export function spreadLabel() {
  const b = $('#b-spread'); if (!b) return;
  setHTML(b, UI.spread ? ICON.two : ICON.one);
  b.setAttribute('aria-pressed', String(!!UI.spread));
  const l = UI.spread ? tr('Two pages side by side (click: one page)') : tr('One page (click: two pages side by side)');
  b.title = l; b.setAttribute('aria-label', l);
}
export function setSpread(on) {
  const R = READER; UI.spread = !!on; saveUi();
  const keep = R.cur || R.tgt;
  R.ready = false;
  drawRows(); spreadLabel();
  R.cur = null; goPage(keep, false);
  R.ready = true; trackPage(); setCurrentNeighbours();
}

export function nearestPdf(v) {
  const R = READER; if (!v) return null;
  if (R.byPdf.has(v)) return v;
  let best = null; for (const x of R.pages) if (best === null || Math.abs(x.pdf - v) < Math.abs(best - v)) best = x.pdf;
  return best;
}
/* the y of an element inside the strip's scroll area */
export function stripY(el) { const s = sc(); return el.getBoundingClientRect().top - s.getBoundingClientRect().top + s.scrollTop; }
/* P8.3s: the Reader shows the PDF pages, or the text of the page on screen (kept per browser) */
export function setMode(/** @type {string} */ mode) {
  const R = READER, body = $('#rd .rd-body'); if (!body) return;
  const was = R.mode; R.mode = mode === 'text' ? 'text' : 'pdf';
  body.classList.toggle('mtext', R.mode === 'text');
  $('#rd').classList.toggle('mtext', R.mode === 'text');
  $$('[data-mode]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.mode === R.mode)));
  LS.set('reader.mode', R.mode);
  if (R.mode === 'text' && R.cur) fillText(R.cur);
  if (R.mode === 'pdf' && was === 'text' && R.cur) requestAnimationFrame(() => goPage(R.cur, false));
}
export function goPage(pdf, smooth, toPassage) {
  if (READER.mode === 'text') { setCurrent(pdf); fillText(pdf); return; }
  const el = $('#pg-' + pdf), s = sc(); if (!el || !s) return;
  let y = stripY(el) - 8;
  const R = READER, g = R.r.geometry, hb = (R.r.blocks || []).find(b => (R.r.hl_blocks || []).includes(b.id));
  if (toPassage && pdf === R.tgt && hb && hb.bbox && g && g.height) {
    y += hb.bbox[1] / g.height * el.getBoundingClientRect().height - s.clientHeight * 0.25;
  }
  s.scrollTo({ top: Math.max(0, y), behavior: smooth ? 'smooth' : 'auto' });
  if (!smooth) setCurrent(pdf);
}
/* the page on screen: the row under a line a third down the pane (in a spread, its left page,
   or the passage's page when it is in that row) */
export function trackPage() {
  const R = READER, s = sc(); if (!R.ready || !s || !s.clientHeight) return;   // hidden (a tab, the drawer of a phone)
  const line = s.getBoundingClientRect().top + s.clientHeight / 3, els = $('#rows').children;
  if (!els.length) return;
  let lo = 0, hi = els.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (els[mid].getBoundingClientRect().top <= line) lo = mid; else hi = mid - 1; }
  const rw = R.rows[lo].map(i => R.pages[i].pdf);
  setCurrent(rw.includes(R.cur) ? R.cur : rw.includes(R.tgt) ? R.tgt : rw[0]);
}
export function setCurrent(pdf) {
  const R = READER; if (R.cur === pdf) return;
  R.cur = pdf; setIndicator();
  notePage(R.book, pdf, (R.pages[R.byPdf.get(pdf)] || {}).printed);
  const [path, qs] = location.hash.split('?');
  const q = new URLSearchParams(qs || '');
  if (pdf === R.tgt) q.delete('at'); else q.set('at', pdf);
  const h = path + '?' + q; if (h !== location.hash) { history.replaceState(null, '', h); if (path === '#/read') setLast('read', h); else setLast('read', '#/read?' + new URLSearchParams(pick(Object.fromEntries(q), READ_KEYS))); wsSync(); }
  $('#openpdf').setAttribute('href', `/api/pdf?${new URLSearchParams({ book: R.book })}#page=${pdf}`);
  setCurrentNeighbours();
  clearTimeout(R.infoT); R.infoT = setTimeout(() => pageInfo(pdf), 250);
}
export function setIndicator() {
  const R = READER, x = R.pages[R.byPdf.get(R.cur)]; if (!x || !$('#jp')) return;
  if (document.activeElement !== $('#jp')) $('#jp').value = x.printed || '';
  if (document.activeElement !== $('#jpdf')) $('#jpdf').value = x.pdf;
  const ri = R.rowOf[R.byPdf.get(R.cur)];
  $('#prev').disabled = ri <= 0; $('#next').disabled = ri >= R.rows.length - 1;
}
/* the read answer of the page on screen: citation, quality badge, blocks, text, report target */
export async function pageInfo(pdf) {
  const R = READER;
  let r = R.info.get(pdf);
  if (!r) {
    try { r = await api('/api/read', { book: R.book, pdf }); } catch (e) { return; }
    R.info.set(pdf, r); if (R.info.size > 30) R.info.delete(R.info.keys().next().value);
  }
  if (R.cur !== pdf || !$('#cite')) return;
  const pg = r.pages[0];
  setHTML($('#qbadge'), qualityBadge(r.quality, (pg.flags || []).includes('review')));
  setHTML($('#metal'), metaRows(R.meta, pg));
  loadCite(R.book, pg);
  REPORT.r = r;
  Object.assign(REPORT.ctx, { pdf_page: pg.pdf_page, printed_page: pg.printed_page, route: r.geometry && r.geometry.route });
  REPORT.target = { selected: '', block_id: null };
  if ($('#rp-open')) $('#rp-open').textContent = tr('Report an error on {pg}', { pg: pg.printed_page ? tr('p.') + ' ' + pg.printed_page : 'pdf ' + pg.pdf_page });
  if (R.mode === 'text') fillText(pdf);
  drawBlocks(pdf);
}
export function fillText(pdf) {
  const r = READER.info.get(pdf); if (!$('#text')) return;
  if (!r) { setHTML($('#text'), `<span class="spinner"></span>${tr('Loading…')}`); return; }   // pageInfo fills it
  setHTML($('#text'), renderPage(r.pages[0].markdown, pdf === READER.tgt ? READER.hl : '', r));
  // owner, 2026-12-07: the Text view goes to the passage highlighted in yellow
  const hl = $('#text .blk.hl'); if (hl) requestAnimationFrame(() => hl.scrollIntoView({ block: 'center' }));
}
export async function pdfReady(book) {
  const note = $('#pdfnote');
  for (let i = 0; i < 2000; i++) {
    let st;
    try { st = await api('/api/pdf_state', { book }); } catch (e) { st = { state: 'none', reason: e.message }; }
    if (!note.isConnected) return false;
    if ($('#pdfsrc')) $('#pdfsrc').textContent = SRC_LABEL[st.state] ? tr(SRC_LABEL[st.state]) : '';
    if (st.state === 'downloading') {
      const pc = st.total ? Math.round(100 * st.done / st.total) : 0;
      note.hidden = false;
      setHTML(note, `<div>${tr('Downloading the PDF from the shared folder: {a} of {b}', { a: mb(st.done), b: mb(st.total) })}</div><div class="bar"><i style="width:${pc}%"></i></div><div class="small mute">${tr('Once only: the book is kept in the PDF cache.')}</div>`);
      await new Promise(res => setTimeout(res, 400));
      continue;
    }
    if (st.state === 'none') {
      note.hidden = false;
      setHTML(note, `<div class="err">${tr('The PDF of this book cannot be shown here ({why}). Its text is shown instead.', { why: esc(st.error || st.reason || tr('not found')) })}</div>`);
      setMode('text');
      return false;
    }
    note.hidden = true;
    if (st.state === 'range') { note.hidden = false; setHTML(note, `<span class="small mute">${tr('Large book ({mb}): pages are read from the shared folder as you turn them.', { mb: mb(st.total) })}</span>`); }
    return true;
  }
  return false;
}
export function imgWidth(el) {
  const w = el.getBoundingClientRect().width * (window.devicePixelRatio || 1);
  return [800, 1100, 1500, 2000].find(x => x >= w) || 2000;
}
export async function loadPg(el) {
  if (!el || el.dataset.state) return;
  const R = READER;
  el.dataset.state = 'wait';
  if (!(await R.pdfReady)) { el.dataset.state = ''; return; }
  if (!el.isConnected) return;
  const pdf = parseInt(el.dataset.pdf, 10), w = imgWidth(el);
  const img = new Image();
  img.alt = `${tr('PDF page')} ${pdf}`; img.decoding = 'async';
  img.onload = () => {
    if (!el.isConnected) return;
    el.dataset.state = 'on'; el.dataset.w = w; el.appendChild(img);
    if (Math.abs(img.naturalWidth / img.naturalHeight - el.clientWidth / el.clientHeight) > 0.02) el.style.aspectRatio = `${img.naturalWidth} / ${img.naturalHeight}`;
    if (pdf === R.tgt || pdf === R.cur) drawBlocks(pdf);
    unloadFar();
  };
  img.onerror = () => {
    // the shared folder sometimes answers 503 for a moment: try twice more before asking
    const n = +(el.dataset.tries || 0);
    if (n < 2) { el.dataset.tries = n + 1; el.dataset.state = ''; setTimeout(() => loadPg(el), 1500 * (n + 1)); return; }
    el.dataset.state = 'err'; el.dataset.tries = 0; appendHTML(el, `<div class="pg-err">${tr('This page could not be shown.')} <button type="button" class="btn">${tr('Try again')}</button></div>`); $('.pg-err button', el).onclick = () => { $('.pg-err', el).remove(); el.dataset.state = ''; loadPg(el); }; };
  img.src = '/api/page.png?' + toQuery({ book: R.book, pdf, w });
}
export function unloadFar() {
  const R = READER, i0 = R.byPdf.get(R.cur) ?? 0;
  $$('#strip .pg[data-state="on"]').forEach(el => {
    if (Math.abs(R.byPdf.get(parseInt(el.dataset.pdf, 10)) - i0) > 12) { $('img', el)?.remove(); $$('.bb', el).forEach(b => b.remove()); el.dataset.state = ''; }
  });
}
/* sharper images once the pages are drawn wider (zoom, a wider pane, focus mode) */
export function sharpen() {
  // the page keeps its current image until the sharper one has arrived (no blank page meanwhile)
  $$('#strip .pg[data-state="on"]').forEach(x => {
    const w = imgWidth(x), im = $('img', x);
    if (!im || w <= +x.dataset.w) return;
    x.dataset.w = String(w);
    const n = new Image();
    n.onload = () => { if (im.isConnected) im.src = n.src; };
    n.src = '/api/page.png?' + toQuery({ book: READER.book, pdf: x.dataset.pdf, w });
  });
}
export function setZoom(z) {
  const R = READER; if (!z || z === R.zoom) return;
  const s = sc(), el = $('#pg-' + R.cur);
  const frac = el ? (s.getBoundingClientRect().top - el.getBoundingClientRect().top) / el.getBoundingClientRect().height : 0;
  R.zoom = z; LS.set('reader.zoom', z);
  s.style.setProperty('--pgw', String(z / 100));
  $('#zfit').textContent = z + '%';
  if (el) s.scrollTop = stripY(el) + frac * el.getBoundingClientRect().height;
  sharpen();
  trackPage();
}
export function setCurrentNeighbours() {
  const R = READER, ri = R.rowOf[R.byPdf.get(R.cur)];
  for (const d of [0, 1, -1, 2]) { const rw = R.rows[ri + d]; if (rw) for (const i of rw) loadPg($('#pg-' + R.pages[i].pdf)); }
}
/* block outlines: the passage on its page; every block of the page on screen when asked */
export function drawBlocks(pdf) {
  const R = READER;
  const all = $('#showblocks') && $('#showblocks').checked;
  for (const n of [R.tgt, pdf]) {
    const el = $('#pg-' + n); if (!el || el.dataset.state !== 'on') continue;
    $$('.bb', el).forEach(b => b.remove());
    const r = R.info.get(n); if (!r) continue;
    const g = r.geometry, blocks = (r.blocks || []).filter(b => b.bbox);
    const hl = new Set(n === R.tgt ? r.hl_blocks || [] : []);
    const show = blocks.filter(b => hl.has(b.id) || (all && n === pdf));
    if (n === pdf && $('#bbnote')) $('#bbnote').textContent = !g || !blocks.length ? tr('No block positions for this page.') : '';
    if (!g || !show.length) continue;
    if (g.rotation) { if (n === pdf && $('#bbnote')) $('#bbnote').textContent = tr('Block positions do not match this page (rotated).'); continue; }
    // owner, 2026-12-07: a little room around the text, so the outline does not touch the letters
    const px = g.width * 0.012, py = g.height * 0.006;
    for (const b of show) {
      const x0 = Math.max(0, b.bbox[0] - px), y0 = Math.max(0, b.bbox[1] - py), x1 = Math.min(g.width, b.bbox[2] + px), y1 = Math.min(g.height, b.bbox[3] + py);
      const d = document.createElement('div');
      d.className = 'bb' + (hl.has(b.id) ? ' hl' : '');
      Object.assign(d.style, { left: (x0 / g.width * 100) + '%', top: (y0 / g.height * 100) + '%', width: ((x1 - x0) / g.width * 100) + '%', height: ((y1 - y0) / g.height * 100) + '%' });
      d.title = hl.has(b.id) ? tr('The passage found by the search') : `${tr(b.type)}${b.refs && b.refs.length ? ' · ' + b.refs.map(osisLabel).join(', ') : ''} · ${tr('click to report an error in it')}`;
      if (n === pdf) d.onclick = () => selectBlock(b, d);
      el.appendChild(d);
    }
  }
}
