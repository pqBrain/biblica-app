/* The middle pane's frame: title line, toolbar buttons, the page-tools drawer (cite, text, report,
   book), its keys, the text readers (books without a PDF here, DOCX/TXT by line), citation box. */
import { api } from './api.js';
import { noteBook } from './chat/journey.js';
import { citeBox, loadCitations } from './citations.js';
import { $, $$, esc } from './dom.js';
import { tr } from './i18n.js';
import { UI, applyLayout, toggleFocus } from './layout.js';
import { renderPage } from './pagetext.js';
import { READER } from './pdfview.js';
import { reportCard, setupReport } from './report.js';
import { citeStyle, setCiteStyle } from './state.js';
import { LANG, copyRich, mdInline } from './text.js';
import { READ_KEYS, WS, hashParams, wsHref } from './workspace.js';

import { setHTML } from './html.js';
export const ICON = {
  list: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 5h13M3.5 10h13M3.5 15h13" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
  chat: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 5.5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H9l-3.5 3v-3h0a2 2 0 0 1-2-2z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>',
  focus: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 7.5v-4h4M16.5 7.5v-4h-4M3.5 12.5v4h4M16.5 12.5v4h-4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  one: '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="6" y="3" width="8" height="14" rx="1" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>',
  two: '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="2.5" y="4" width="7" height="12" rx="1" fill="none" stroke="currentColor" stroke-width="1.6"/><rect x="10.5" y="4" width="7" height="12" rx="1" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>',
  tools: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 6h8M15.5 6h1M3.5 14h1M8.5 14h8" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><circle cx="13.5" cy="6" r="2" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="6.5" cy="14" r="2" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>',
  target: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="6" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="10" cy="10" r="2" fill="currentColor"/><path d="M10 1.5v3M10 15.5v3M1.5 10h3M15.5 10h3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
  info: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M10 9v5M10 6.2v.1" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>',
  close: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5.5 5.5 9 9M14.5 5.5l-9 9" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
  hide: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M12 5l-5 5 5 5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
};


/* the top line of the middle pane: results toggle, title, and the panel buttons (P8.3q: hide the
   Reader, the book stays open; close the book) */
export function rdHead(m, badge) {
  return `<div class="rd-head">
    <div class="rd-title">${m ? `<span class="serif"><b>${esc(m.author || '')}</b>${m.author ? ', ' : ''}<i>${esc(m.title || '')}</i></span> <span class="mute small">${esc([m.volume && 'vol. ' + m.volume, m.year].filter(Boolean).join(' · ') || tr('n.d.'))}</span>` : `<span class="mute">${tr('Read')}</span>`}</div>
    ${badge !== undefined ? `<span id="qbadge" class="rd-badge">${badge}</span>` : ''}
    ${m ? `<button type="button" class="btn icon" data-tg="focus" aria-label="${tr('Focus mode')}">${ICON.focus}</button>` : ''}
    <button type="button" class="btn icon rd-hide pane-hide" data-tg="rd" data-hide="rd" title="${tr('Hide the Read pane')}" aria-label="${tr('Hide the Read pane')}">${ICON.hide}</button>
    ${m ? `<button type="button" class="btn icon" id="b-close" title="${tr('Close the book')}" aria-label="${tr('Close the book')}">${ICON.close}</button>` : ''}
  </div>`;
}
/* the drawer: citation, book details, error report; one shown at a time (P8.3s: opened from the
   ⋯ menu of the toolbar, the report from the top bar's menu; the page text is the Text view) */
const SEC_NAME = /** @type {Record<string, string>} */ ({ cite: 'Cite', info: 'Book details', report: 'Report an error' });
export function rdDrawer(m, pg, withText, withTools) {
  return `<aside class="raside" id="raside" aria-label="${tr('Page tools')}" data-show="">
    <div class="rs-head"><strong class="rs-title" id="rs-title"></strong><span class="grow"></span>
      <button type="button" class="btn icon" id="rclose" aria-label="${tr('Close')}" title="${tr('Close (Esc)')}">${ICON.close}</button></div>
    <div class="card cite" id="cite" data-sec="cite"><div class="label">${tr('Citation')}</div><div class="mute small"><span class="spinner"></span>${tr('Loading…')}</div></div>
    <div data-sec="report">${reportCard()}</div>
    <div data-sec="info" class="rs-info">
      ${withTools ? `<a class="btn sm openpdf" id="openpdf" target="_blank" rel="noopener" title="${tr('The whole PDF in a new tab')}">${tr('Open the whole PDF')} ↗</a>` : ''}
      ${withTools ? `<div class="card pdftools2"><label class="ck small"><input type="checkbox" id="showblocks"> ${tr('Show the blocks the pipeline found (click one to report it)')}</label><div class="small mute" id="bbnote"></div><div class="small mute" id="pdfsrc"></div></div>` : ''}
      <dl class="card meta-list" id="metal">${metaRows(m, pg)}</dl>${citeBox(m && m.book_id)}</div>
  </aside>`;
}
/* open one section of the drawer; the same button again closes it */
export function showDrawer(sec, force) {
  const a = $('#raside'); if (!a) return;
  if (!force && a.classList.contains('open') && a.dataset.show === sec) return closeDrawer();
  a.dataset.show = sec; a.classList.add('open');
  READER.drawer = sec;
  const t = $('#rs-title'); if (t) t.textContent = tr(SEC_NAME[sec] || '');
  READER.lastSec = sec;
  if (sec === 'info') loadCitations();
  a.scrollTop = 0;
}
export function closeDrawer() {
  const a = $('#raside'); if (!a) return;
  a.classList.remove('open'); READER.drawer = null;
  if ($('#rp-float')) $('#rp-float').hidden = true;
}
export function bindDrawer() {
  // P8.3s: the ⋯ menu of the toolbar: Cite, Book details
  $$('[data-sec-open]').forEach(b => b.onclick = () => {
    const d = b.closest('details'); if (d) d.removeAttribute('open');
    showDrawer(b.dataset.secOpen || 'cite', true);
  });
  $('#rclose').onclick = closeDrawer;
  if ($('#b-close')) $('#b-close').onclick = () => { const q = hashParams(location.hash); for (const k of READ_KEYS) delete q[k]; location.hash = WS.name === 'verse' ? wsHref({}) : WS.name === 'ask' ? '#/ask' : WS.name === 'read' ? '#/search?' + new URLSearchParams(WS.sp) : '#/search?' + new URLSearchParams(q); };
}
/* P8.3s: the right end of the toolbar: PDF / Text (when the book has a PDF here), then ⋯ */
export const DRW_BTNS = (/** @type {boolean} */ withPdf) => `${withPdf ? `<div class="rmode" role="tablist" aria-label="${tr('View')}"><button type="button" role="tab" data-mode="pdf" aria-selected="true">PDF</button><button type="button" role="tab" data-mode="text" aria-selected="false">${tr('Text')}</button></div>` : ''}
  <details class="xmenu rd-more"><summary class="btn icon" title="${tr('More')}" aria-label="${tr('More')}"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="4.5" cy="10" r="1.6" fill="currentColor"/><circle cx="10" cy="10" r="1.6" fill="currentColor"/><circle cx="15.5" cy="10" r="1.6" fill="currentColor"/></svg></summary><div class="xm-pop" role="menu">
    <button type="button" role="menuitem" data-sec-open="cite">${tr('Cite this page')}</button>
    <button type="button" role="menuitem" data-sec-open="info">${tr('Book details')}</button>
    ${withPdf ? `<hr class="xm-n xm-n1">
    <button type="button" role="menuitem" class="xm-n xm-n3 xm-pdf" data-act="mode-text">${tr('Show the text')}</button>
    <button type="button" role="menuitem" class="xm-n xm-n3 xm-txt" data-act="mode-pdf">${tr('Show the PDF')}</button>
    <button type="button" role="menuitem" class="xm-n xm-n1 xm-pdf" data-act="zin">${tr('Zoom in')}</button>
    <button type="button" role="menuitem" class="xm-n xm-n1 xm-pdf" data-act="zout">${tr('Zoom out')}</button>
    <button type="button" role="menuitem" class="xm-n xm-n1 xm-pdf" data-act="zfit">${tr('Fit width')}</button>
    <button type="button" role="menuitem" class="xm-n xm-n1 xm-pdf xm-sp" data-act="spread">${tr('One page / two pages')}</button>
    <button type="button" role="menuitem" class="xm-n xm-n1 xm-pdf" data-act="hl">${tr('Back to the passage found by the search')}</button>
    <button type="button" role="menuitem" class="xm-n xm-n2" data-act="jpdf">${tr('Go to a PDF page…')}</button>` : ''}</div></details>`;
/* keys of the middle pane: ← → pages, + − zoom, F focus, Esc closes the drawer then focus mode */
export function readerKeys(step) {
  document.onkeydown = e => {
    if (!$('#rd') || /INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName) || /** @type {HTMLElement} */ (document.activeElement)?.isContentEditable || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === 'Escape') { if (READER.drawer) closeDrawer(); else if (UI.focus) toggleFocus(false); return; }
    if (!step) return;
    if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
    else if ((e.key === '+' || e.key === '=') && $('#zin')) $('#zin').click();
    else if (e.key === '-' && $('#zout')) $('#zout').click();
    else if (e.key === 'f' || e.key === 'F') toggleFocus();
  };
}

/* the clean-text Reader: books with no PDF here, and the fallback when the PDF cannot be shown */
export function ReaderText(r, p, why, pages) {
  const m = r.meta || r.book, pg = r.pages[0];
  const flags = pg.flags || [];
  noteBook(m, p.book, pg.pdf_page, pg.printed_page);
  const go = pdf => { location.hash = wsHref({ book: p.book, pdf }); };
  setHTML($('#rd'), `
  ${rdHead(m, qualityBadge(r.quality, flags.includes('review')))}
  <div class="rbar2"><button class="btn icon" id="prev" ${r.prev ? '' : 'disabled'} title="${tr('Previous page (←)')}" aria-label="${tr('Previous page')}">‹</button>
    <span class="tab">${pg.printed_page ? tr('p.') + ' ' + esc(pg.printed_page) + ' · ' : ''}pdf</span>
    <input type="number" id="jump" value="${esc(pg.pdf_page)}" min="${r.first_pdf}" max="${r.last_pdf}" aria-label="${tr('PDF page')}" style="width:70px">
    <span class="mute tab">/ ${esc(r.last_pdf)}</span>
    <button class="btn icon" id="next" ${r.next ? '' : 'disabled'} title="${tr('Next page (→)')}" aria-label="${tr('Next page')}">›</button>
    <span class="grow"></span>${DRW_BTNS(false)}
    <span class="small mute rd-why">${esc(why || '')}</span></div>
  <div class="rd-body">
    <section class="rd-text" aria-label="${tr('Text')}"><div class="card text" id="text">${renderPage(pg.markdown, p.hl, r)}</div></section>
    ${rdDrawer(m, pg, false, false)}
  </div>`);
  $('#prev').onclick = () => r.prev && go(r.prev);
  $('#next').onclick = () => r.next && go(r.next);
  // a number outside the book (or of a page it does not have) goes to the nearest page
  $('#jump').onchange = () => {
    const v = parseInt($('#jump').value, 10); if (!(v > 0)) { $('#jump').value = pg.pdf_page; return; }
    const all = (pages || []).length ? pages.map(x => x[0]) : [Math.min(Math.max(v, r.first_pdf), r.last_pdf)];
    const x = all.reduce((a, b) => Math.abs(b - v) < Math.abs(a - v) ? b : a);
    if (x === pg.pdf_page) $('#jump').value = x; else go(x);
  };
  bindDrawer();
  readerKeys(d => { if (d < 0 && r.prev) go(r.prev); if (d > 0 && r.next) go(r.next); });
  const hl = $('#text .blk.hl'); if (hl) hl.scrollIntoView({ block: 'center' });
  setupReport(r, { book: m.book_id || p.book, pdf_page: pg.pdf_page, printed_page: pg.printed_page, route: r.geometry && r.geometry.route });
  loadCite(p.book, pg);
  applyLayout();
}

/* DOCX and TXT sources have no page markers: read by line, no PDF pane, no printed page */
export function ReaderPageless(r, p) {
  const m = r.meta || r.book;
  const [a, z] = r.lines || [1, 1];
  noteBook(m, p.book, null, null, a);
  const go = line => { location.hash = wsHref({ book: p.book, line }); };
  setHTML($('#rd'), `
  ${rdHead(m, `<span class="chip pill warn" title="${tr('This source is a {k} file without page numbers', { k: esc(m.kind || 'DOCX / TXT') })}">${tr('No page numbers')} · ${esc(tr(LANG[m.lang] || m.lang || ''))}</span>`)}
  <div class="rbar2">
    <button class="btn" id="prev" ${r.prev_line ? '' : 'disabled'} title="${tr('Previous lines (←)')}">${tr('‹ Prev')}</button>
    <span class="mute tab">${tr('lines {a}–{z} of {n}', { a: esc(a), z: esc(z), n: esc(r.n_lines) })}</span>
    <button class="btn" id="next" ${r.next_line ? '' : 'disabled'} title="${tr('Next lines (→)')}">${tr('Next ›')}</button>
    <span class="grow"></span>${DRW_BTNS(false)}
  </div>
  <div class="rd-body">
    <section class="rd-text" aria-label="${tr('Text')}"><div class="card text" id="text">${renderPage(r.markdown, p.hl, r)}</div>
      <p class="small mute" style="margin:8px 4px">${tr('No PDF page to show: this source is a {k} file.', { k: esc(m.kind || 'DOCX / TXT') })}</p></section>
    ${rdDrawer(m, { flags: [] }, false, false)}
  </div>`);
  $('#prev').onclick = () => r.prev_line && go(r.prev_line);
  $('#next').onclick = () => r.next_line && go(r.next_line);
  bindDrawer();
  readerKeys(d => { if (d < 0 && r.prev_line) go(r.prev_line); if (d > 0 && r.next_line) go(r.next_line); });
  const hl = $('#text .blk.hl'); if (hl) hl.scrollIntoView({ block: 'center' });
  setupReport(r, { book: m.book_id || p.book, pdf_page: null, printed_page: null, line: r.line });
  loadCite(p.book, { printed_page: null, pdf_page: null });
  applyLayout();
}

/* quality badge (feature 12): where the page text comes from; weak pages say so */
export const QSRC = { text_layer: 'Original text layer', ocr: 'OCR', ocr_claude: 'OCR + Claude', digital: 'Digital text (DOCX)', unknown: 'Text source unknown' };
export function qualityBadge(q, review) {
  q = q || { source: 'unknown', weak: true, review };
  const label = tr(QSRC[q.source] || q.source);
  if (q.review || review) return `<span class="chip pill warn" title="${tr('This page was flagged for review ({why}): check the PDF before quoting', { why: esc((q.reasons || []).join(', ') || 'review') })}">${esc(label)} · ${tr('check against the PDF')}</span>`;
  if (q.weak) return `<span class="chip pill weak" title="${tr('Text read by {src}: OCR can misread words, accents and verse numbers. Check the PDF before quoting.', { src: esc(label) + (q.route ? ' (' + esc(q.route) + ')' : '') })}">${esc(label)}</span>`;
  return `<span class="chip pill ok" title="${esc(q.route || '')}">${esc(label)}</span>`;
}

export function routeLabel(route) {
  if (!route) return 'Text';
  if (route.startsWith('text_layer')) return 'Original text layer';
  if (route.includes('claude')) return 'OCR checked by Claude';
  return 'OCR';
}

export function metaRows(m, pg) {
  const rows = [['Language', tr(LANG[m.lang] || m.lang || '')], ['Gospel', (m.gospel || []).join(', ')], ['Publisher', [m.place, m.publisher].filter(Boolean).join(': ')],
    ['Edition', m.edition], ['Pages', m.pages && tr('{n} pdf pages, {p} with a printed number', { n: m.pages, p: m.printed_pages || 0 })], ['Text', m.pipeline],
    ['Page flags', (pg.flags || []).join(', ')], ['Source', m.source]];
  return rows.filter(r => r[1]).map(([k, v]) => `<dt>${esc(tr(k))}</dt><dd>${esc(v)}</dd>`).join('');
}

let citeSeq = 0;                                     // the last citation asked for: an older answer is dropped
/* the citation box while the citation of a new page is on its way (or `html`: why it is not) */
export function citeWait(html = '') {
  citeSeq++;
  setHTML($('#cite'), `<div class="label">${tr('Citation')}</div>${html || `<div class="mute small"><span class="spinner"></span>${tr('Loading…')}</div>`}`);
}
export async function loadCite(book, pg) {
  const el = $('#cite'), my = ++citeSeq;
  try {
    const style = citeStyle();
    const c = await api('/api/cite', { book, printed: pg.printed_page, pdf: pg.pdf_page, style });
    if (!el.isConnected || my !== citeSeq) return;
    const ct = c.citation;
    const full = ct ? ct.full_note : c.short, short = ct ? ct.short_note : c.short;
    setHTML(el, `<div class="label row" style="justify-content:space-between;align-items:center">${tr('Citation')}
        <select id="c-style" aria-label="${tr('Citation style')}" title="${tr('Citation style')}" style="width:auto">
          <option value="chicago" ${style === 'chicago' ? 'selected' : ''}>Chicago</option>
          <option value="biblicum" ${style === 'biblicum' ? 'selected' : ''}>${tr('Biblicum (PBI)')}</option></select></div>
      <div class="small mute">${tr('Full note')}</div><p id="c-full">${mdInline(full)}</p>
      <div class="small mute">${tr('Short note')}</div><p id="c-short">${mdInline(short)}</p>
      <div class="row"><button class="btn primary" id="cp-full">${tr('Copy full')}</button><button class="btn" id="cp-short">${tr('Copy short')}</button></div>
      ${ct && ct.bibliography ? `<details><summary class="small mute">${tr('Bibliography entry')}</summary><p style="margin-top:6px">${mdInline(ct.bibliography)}</p><button class="btn" id="cp-bib" style="width:100%;margin-top:6px">${tr('Copy bibliography')}</button></details>` : ''}
      ${c.warning ? `<p class="small" style="color:var(--warn);font-family:var(--sans)">${esc(tr(c.warning))}</p>` : ''}
      ${c.note ? `<p class="small mute" style="font-family:var(--sans)">${esc(tr(c.note))}</p>` : ''}
      ${ct && (ct.missing || []).length ? `<p class="small mute" style="font-family:var(--sans)">${tr('Missing in the catalog:')} ${esc(ct.missing.join(', '))}</p>` : ''}`);
    $('#cp-full').onclick = () => copyRich(full);
    $('#cp-short').onclick = () => copyRich(short);
    if ($('#cp-bib') && ct) $('#cp-bib').onclick = () => copyRich(ct.bibliography);
    $('#c-style').onchange = e => { setCiteStyle(/** @type {HTMLSelectElement} */ (e.target).value); loadCite(book, pg); };
  } catch (e) { if (my === citeSeq) setHTML(el, `<div class="label">${tr('Citation')}</div><p class="err small">${esc(e.message)}</p>`); }
}

export const SRC_LABEL = { local: 'PDF: local book folder', cached: 'PDF: cached from the shared folder', downloading: 'PDF: shared folder', remote: 'PDF: shared folder', range: 'PDF: shared folder, read in parts (large book)' };
