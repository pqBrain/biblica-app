/* ---------- Search workspace (P8.3g): results | PDF strip | Ask ----------
   #/search?<search params>&<reader params> shows the results of the search on the left and the
   book in the middle; #/read?<reader params> (links from citations, Compare, Positions, the chat,
   old bookmarks) opens the same view with the last search on the left. Clicking a result opens
   its page in the middle without leaving the page; Back goes to the result opened before. */
import { $, $$, closest, view } from './dom.js';
import { activeFilters } from './filters.js';
import { tr } from './i18n.js';
import { DOCK, MQ, applyLayout, dragWidth, isAskFull } from './layout.js';
import { READER, Reader, goPage } from './pdfview.js';
import { SearchPane } from './search.js';
import { LAST, SS, saveScroll, setLast } from './state.js';

export const SEARCH_KEYS = ['q', 'mode', 'where', 'gospel', 'lang', 'genre', 'author', 'year_from', 'year_to', 'k', 'group', 'sort', 'lemma'];
export const READ_KEYS = ['book', 'pdf', 'hl', 'line', 'printed', 'at'];
/** the workspace: keys of the search and book on screen, the narrow-screen tab, the params */
export const WS = { sKey: /** @type {string | null} */ (null), rKey: /** @type {string | null} */ (null), tab: 'res', /** @type {string | null} */ want: null, last: '#/search', name: 'search',
  sp: /** @type {Record<string, string>} */ ({}), rp: /** @type {Record<string, string>} */ ({}), st: 0, /** @type {IntersectionObserver | null} */ moreIo: null };
/**
 * The non-empty values of these keys.
 * @param {Record<string, any>} o
 * @param {string[]} ks
 * @returns {Record<string, string>}
 */
export function pick(o, ks) { const r = /** @type {Record<string, string>} */ ({}); for (const k of ks) if (o[k] != null && o[k] !== '') r[k] = o[k]; return r; }
export function hashParams(h) { return Object.fromEntries(new URLSearchParams(String(h || '').split('?')[1] || '')); }
/* the URL of the workspace with these reader params (the search on the left stays) */
export function wsHref(rp) {
  if (WS.name === 'read') return '#/read?' + new URLSearchParams(rp);
  return '#/search?' + new URLSearchParams({ ...WS.sp, ...rp });
}
/* a result's link: open the page in the middle, keep the search */
export function openHref(book, pdf, hl, line) {
  const rp = { book };
  if (pdf) rp.pdf = pdf; else if (line) rp.line = line;
  if (hl) rp.hl = String(hl).slice(0, 300);
  return '#/search?' + new URLSearchParams({ ...WS.sp, ...rp });
}
/* the sidebar's Search link comes back to this search with this book and page */
export function wsSync() {
  const rp = pick(hashParams(location.hash), READ_KEYS);
  setLast('search', '#/search?' + new URLSearchParams({ ...WS.sp, ...rp }));
}

export function leaveWorkspace() {
  if (READER.cleanup) { READER.cleanup(); READER.cleanup = null; }
  WS.sKey = WS.rKey = null;
}

export function Workspace(p, name) {
  WS.name = name === 'read' ? 'read' : 'search';
  const sp = pick(WS.name === 'search' ? p : hashParams(LAST.search), SEARCH_KEYS);
  const rp = pick(p, READ_KEYS);
  if (!$('#ws')) {
    if (READER.cleanup) { READER.cleanup(); READER.cleanup = null; }
    document.onkeydown = null;
    view.innerHTML = `<div class="wsp" id="ws">
      <div class="ws-tabs" role="tablist" aria-label="${tr('Panes')}">
        <button type="button" role="tab" data-wtab="res">${tr('Results')}</button><button type="button" role="tab" data-wtab="book">${tr('Book')}</button><button type="button" data-tg="chat" class="ws-tab-ask">${tr('Ask Biblica')}</button>
      </div>
      <section class="ws-res" id="ws-res" aria-label="${tr('Search')}"><div class="res-sc" id="res-sc"></div></section>
      <div class="gutter" id="res-gutter" role="separator" aria-orientation="vertical" aria-label="${tr('Drag to resize the results')}" title="${tr('Drag to resize (double-click: default width)')}"></div>
      <section class="ws-rd" id="rd" aria-label="${tr('Book')}"></section>
    </div>`;
    WS.sKey = WS.rKey = null;
    $('.ws-tabs', $('#ws')).addEventListener('click', e => { const b = closest(e, '[data-wtab]'); if (b) { WS.tab = b.dataset.wtab; wsTabs(); } });
    dragWidth($('#res-gutter'), 'resW', x => x - $('#ws-res').getBoundingClientRect().left, 260, 720);
    $('#res-sc').addEventListener('scroll', () => {
      clearTimeout(WS.st); const k = 'res:' + WS.sKey, y = $('#res-sc').scrollTop;
      WS.st = setTimeout(() => saveScroll(k, y), 150);
    }, { passive: true });
  }
  WS.sp = sp; WS.rp = rp;
  const sk = JSON.stringify(sp), rk = JSON.stringify({ ...rp, at: undefined });
  const sNew = sk !== WS.sKey, rNew = rk !== WS.rKey;
  if (rNew) WS.tab = rp.book ? 'book' : 'res';
  else if (sNew) WS.tab = 'res';
  if (WS.want) { WS.tab = WS.want; WS.want = null; }      // the phone tab bar asked for a pane
  if (sNew) { WS.sKey = sk; SearchPane(sp); }
  if (rNew) { WS.rKey = rk; Reader(rp); }
  else if (rp.at && READER.ready && +rp.at !== READER.cur && READER.byPdf && READER.byPdf.has(+rp.at)) goPage(+rp.at);
  markOpenHit();
  wsTabs();
  wsSync();
}
export function wsTabs() {
  const ws = $('#ws');
  if (ws) {
    ws.dataset.tab = WS.tab;
    $$('[data-wtab]', ws).forEach(b => b.setAttribute('aria-selected', String(b.dataset.wtab === WS.tab)));
  }
  markTabbar();
}
/* P8.3m: the phone tab bar (Search / Book / Ask, index.html #tabbar): labels and the tab on
   screen; the last search URL, so Search and Book come back to it from Ask or Settings */
export function markTabbar() {
  const bar = $('#tabbar'); if (!bar) return;
  const h = location.hash, ws = $('#ws');
  if (ws && /^#\/(search|read)/.test(h)) WS.last = h;
  const on = h.startsWith('#/ask') ? 'ask' : ws ? WS.tab : '';
  const L = /** @type {Record<string, string>} */ ({ res: 'Search', book: 'Book', ask: 'Ask' });
  $$('[data-bt]', bar).forEach(b => {
    const t = b.dataset.bt || '';
    if (t === on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    const l = $('.tl', b); if (l) l.textContent = tr(L[t]);
  });
  bar.setAttribute('aria-label', tr('Sections'));
  const m = $('#side-more'); if (m) { m.setAttribute('aria-label', tr('Menu')); m.title = tr('Menu'); }
}
/** a tab of the phone tab bar: Ask is its own page; Search and Book are the panes of the workspace */
export function tabbarGo(/** @type {string} */ t) {
  if (t === 'ask') { if (!location.hash.startsWith('#/ask')) location.hash = '#/ask'; return; }
  if ($('#ws')) { WS.tab = t; wsTabs(); return; }
  WS.want = t; location.hash = WS.last;
}
export function restoreResScroll() {
  const y = (SS.get('scroll') || {})['res:' + WS.sKey];
  const sc = $('#res-sc'); if (sc) sc.scrollTop = y || 0;
}
/* the result whose page is open in the middle */
export function markOpenHit() {
  const rp = WS.rp || {};
  $$('#results .hit').forEach(el => {
    const on = !!rp.book && el.dataset.book === rp.book && (el.dataset.pdf || '') === String(rp.pdf || '') && (!rp.line || el.dataset.line === String(rp.line));
    el.classList.toggle('on', on);
  });
}

export function narrow() { return MQ.narrow.matches; }
export function hasFilters(p) { return activeFilters(p).length > 0; }

/* the chat (chat/panel.js) opens a cited page in the middle pane when the workspace is on screen */
export const BiblicaApp = {
  canOpen() { return !!$('#rd') && $('#shell').classList.contains('ws-mode') && !isAskFull(); },
  openPage(p) {
    if (!this.canOpen()) return false;
    const rp = { book: p.book };
    if (p.pdf) rp.pdf = p.pdf; else if (p.line) rp.line = p.line;
    if (p.hl) rp.hl = String(p.hl).slice(0, 300);
    if (!MQ.wide.matches) { DOCK.over = false; }
    WS.tab = 'book';
    const h = wsHref(rp);
    if (h === location.hash || JSON.stringify(rp) === JSON.stringify({ ...WS.rp, at: undefined, printed: undefined })) {
      if (READER.ready && rp.pdf && READER.byPdf && READER.byPdf.has(+rp.pdf)) goPage(+rp.pdf, false, +rp.pdf === READER.tgt);
      applyLayout(); wsTabs();
    } else location.hash = h;
    return true;
  },
};
