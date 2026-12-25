/* ---------- the workspace (P8.3g, P8.3q): results | Reader | Biblica AI ----------
   #/search?<search params>&<reader params> shows the results of the search on the left and the
   book in the middle; #/read?<reader params> (links from citations, Compare, Positions, old
   bookmarks) opens the same view with the last search on the left. #/ask?<reader params> is the
   same workspace again, with the results hidden by default and Biblica AI as its main pane: a
   citation opens its page in the same Reader (one reader for Search and Ask, P8.3q). Clicking a
   result opens its page in the middle without leaving the page; Back goes to the result opened
   before. The three panes are independent: each one is shown or hidden on its own (layout.js). */
import { $, $$, closest, view } from './dom.js';
import { activeFilters } from './filters.js';
import { tr } from './i18n.js';
import { DOCK, MQ, UI, applyLayout, bump, dragWidth, panes, saveUi } from './layout.js';
import { DocReader } from './docview.js';
import { READER, Reader, goPage } from './pdfview.js';
import { SearchPane } from './search.js';
import { LAST, SS, saveScroll, setLast } from './state.js';
import { VERSE, Verse } from './verse.js';

import { readOuterHTML, replaceHTML, setHTML } from './html.js';
export const SEARCH_KEYS = ['q', 'mode', 'where', 'gospel', 'lang', 'genre', 'author', 'xauthor', 'xbook', 'year_from', 'year_to', 'k', 'group', 'sort', 'lemma'];
export const READ_KEYS = ['book', 'pdf', 'hl', 'line', 'printed', 'at', 'file'];
/** P8.3s: the Verse workspace's own params (its left pane), beside the Reader's */
export const VERSE_KEYS = ['ref', 'versions', 'tab', 'cmp', 'pin', 'w', 'viz'];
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
/** `?a=b` or '' */
function qs(o) { const s = String(new URLSearchParams(o)); return s ? '?' + s : ''; }
/* the URL of the workspace with these reader params (the route and the search on the left stay) */
export function wsHref(rp) {
  if (WS.name === 'verse') return '#/verse' + qs({ ...pick(hashParams(location.hash), VERSE_KEYS), ...rp });
  if (WS.name === 'read') return '#/read' + qs(rp);
  if (WS.name === 'ask') return '#/ask' + qs(rp);
  return '#/search' + qs({ ...WS.sp, ...rp });
}
/* a result's link: open the page in the middle, keep the search (and the route) */
export function openHref(book, pdf, hl, line) {
  const rp = { book };
  if (pdf) rp.pdf = pdf; else if (line) rp.line = line;
  if (hl) rp.hl = String(hl).slice(0, 300);
  return wsHref(rp);
}
/** show the Reader pane (or its tab) as it is */
function showReader() {
  WS.tab = 'book';
  if (!panes().rd) { if (!MQ.wide.matches && panes().res) bump('res'); bump('rd'); saveUi(); }
  applyLayout();
}
/** a click on a result: go to its page; the one already open has the same URL (no hashchange), so show it again */
export function openHit(/** @type {string} */ h) {
  const same = (/** @type {Record<string, string>} */ o) => JSON.stringify({ ...pick(o, READ_KEYS), at: undefined });
  if (same(hashParams(h)) !== same(WS.rp)) { location.hash = h; return; }
  showReader();
  if (READER.ready && READER.tgt) goPage(READER.tgt, false, !!READER.hl);
}
/** the book open in the Reader, as params for another route (Ask keeps the page you read) */
export function openBookParams() { return pick({ ...WS.rp, at: WS.rp.at || (READER.ready ? READER.cur : '') }, READ_KEYS); }
/* the sidebar's Search link comes back to this search with this book and page; Ask keeps the book */
export function wsSync() {
  if (WS.name === 'verse') return;
  const rp = pick(hashParams(location.hash), READ_KEYS);
  setLast('search', '#/search' + qs({ ...WS.sp, ...rp }));
  const a = $('[data-nav="ask"]'); if (a) a.setAttribute('href', '#/ask' + qs(rp));
}

export function leaveWorkspace() {
  if (READER.cleanup) { READER.cleanup(); READER.cleanup = null; }
  WS.sKey = WS.rKey = null;
}

export function Workspace(p, name) {
  const prev = $('#ws') ? WS.name : null;
  WS.name = ['read', 'ask', 'verse'].includes(name) ? name : 'search';
  // a link to Ask turns the chat on; after WS.name is set, or it would turn on the Verse workspace's own pane
  if (WS.name === 'ask' && !MQ.narrow.matches) { bump('chat'); saveUi(); }
  const verse = WS.name === 'verse';
  const sp = verse ? pick(p, VERSE_KEYS) : pick(WS.name === 'search' ? p : hashParams(LAST.search), SEARCH_KEYS);
  const rp = pick(p, READ_KEYS);
  if (!$('#ws')) {
    if (READER.cleanup) { READER.cleanup(); READER.cleanup = null; }
    document.onkeydown = null;
    setHTML(view, `<div class="wsp" id="ws">
      <div class="ws-tabs" role="tablist" aria-label="${tr('Panes')}">
    <button type="button" role="tab" data-wtab="res">${tr('Results')}</button><button type="button" role="tab" data-wtab="book">${tr('Read')}</button><button type="button" role="tab" data-wtab="ask" class="ws-tab-ask">${tr('Biblica AI')}</button>
      </div>
      <section class="ws-res" id="ws-res" aria-label="${tr('Search')}"><div class="res-sc" id="res-sc"></div></section>
      <div class="gutter" id="res-gutter" role="separator" aria-orientation="vertical" aria-label="${tr('Drag to resize the results')}" title="${tr('Drag to resize (double-click: default width)')}"></div>
      <section class="ws-rd" id="rd" aria-label="${tr('Read')}"></section>
    </div>`);
    WS.sKey = WS.rKey = null;
    $('.ws-tabs', $('#ws')).addEventListener('click', e => { const b = closest(e, '[data-wtab]'); if (b) tabbarGo(b.dataset.wtab || 'res'); });
    dragWidth($('#res-gutter'), 'resW', x => x - $('#ws-res').getBoundingClientRect().left, 260, 720);
    // P8.3s: on the Verse workspace a book link opens its page in the Reader beside the verse
    $('#res-sc').addEventListener('click', e => {
      if (WS.name !== 'verse' || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
      const a = /** @type {HTMLAnchorElement | null} */ (closest(e, 'a[href^="#/read?"]')); if (!a) return;
      e.preventDefault(); openHit(wsHref(pick(hashParams(a.getAttribute('href')), READ_KEYS)));
    });
    $('#res-sc').addEventListener('scroll', () => {
      clearTimeout(WS.st); const k = 'res:' + WS.sKey, y = $('#res-sc').scrollTop;
      WS.st = setTimeout(() => saveScroll(k, y), 150);
    }, { passive: true });
  }
  WS.sp = sp; WS.rp = rp;
  // focus mode shows the book alone: without a book, or on the other workspace, it would hide the whole page
  if (UI.focus && (!rp.book || (prev && (prev === 'verse') !== verse))) { UI.focus = false; saveUi(); }
  // the Verse pane is drawn again only for another passage or other versions (its tab, the books
  // chosen for Compare and the word studied are kept in the URL by verse.js itself)
  const sk = verse ? 'verse:' + JSON.stringify(pick(p, ['ref', 'versions'])) : JSON.stringify(sp), rk = JSON.stringify({ ...rp, at: undefined });
  const sNew = sk !== WS.sKey, rNew = rk !== WS.rKey;
  const ask = WS.name === 'ask';
  if (rNew) WS.tab = rp.book || rp.file ? 'book' : ask ? 'ask' : 'res';
  else if (sNew && !ask) WS.tab = 'res';
  if (ask && prev !== 'ask') WS.tab = 'ask';             // coming to Ask: the chat first
  if (WS.want) { WS.tab = WS.want; WS.want = null; }      // the phone tab bar asked for a pane
  if (rNew && (rp.book || rp.file) && !panes().rd) { if (!MQ.wide.matches && panes().res) bump('res'); bump('rd'); saveUi(); }   // opening a page shows the Reader
  $('#ws').classList.toggle('ws-verse', verse);
  // Back or Forward to the same passage with another tab, word or books to compare: draw what the URL says
  const vNew = verse && JSON.stringify(sp) !== VERSE.shown;
  if (sNew || vNew) { WS.sKey = sk; if (verse) Verse(sp); else SearchPane(sp); }
  if (rNew) { WS.rKey = rk; if (rp.file && !rp.book) DocReader(/** @type {{ file: string }} */ (rp)); else Reader(rp); }
  else if (rp.book && READER.ready) {                    // the same passage: its page, or the page the link names
    const to = +(rp.at || READER.tgt);
    if (to !== READER.cur && READER.byPdf.has(to)) goPage(to, false, !rp.at);
  }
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
/** P8.3s: a pane's icon, the same everywhere: the top bar's switches hold them */
function paneIcon(/** @type {string} */ t) {
  const el = $(`#panes [data-pane="${t === 'book' ? 'rd' : t === 'ask' ? 'chat' : 'res'}"] svg`);
  return el ? readOuterHTML(el) : '';
}
/* P8.3m, P8.3s: the phone tab bar picks the pane on screen, with the names and icons of the top
   bar's switches (Results / Book / Biblica AI); the last search URL, so Results and Book
   come back to it from Settings */
export function markTabbar() {
  const bar = $('#tabbar'); if (!bar) return;
  const h = location.hash, ws = $('#ws');
  if (ws && /^#\/(search|read|verse)/.test(h)) WS.last = h;
  const on = ws && /^#\/(search|read|ask|verse)/.test(h || '#/search') ? WS.tab : '';
  const L = /** @type {Record<string, string>} */ ({ res: 'Results', book: 'Read', ask: 'Biblica AI' });
  $$('[data-bt]', bar).forEach(b => {
    const t = b.dataset.bt || '';
    if (t === on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    const l = $('.tl', b); if (l) l.textContent = tr(L[t]);
    const ic = paneIcon(t), old = $('svg', b);
    if (ic && old && readOuterHTML(old) !== ic) replaceHTML(old, ic);
  });
  bar.setAttribute('aria-label', tr('Panes'));
  const m = $('#side-more'); if (m) { m.setAttribute('aria-label', tr('Menu')); m.title = tr('Menu'); }
}
/** a pane of the workspace on a narrow screen (the phone tab bar, the tabs above the panes):
    Results and Book are panes of any workspace route; Ask is the #/ask route, with the open book */
export function tabbarGo(/** @type {string} */ t) {
  DOCK.over = false;
  if ($('#ws')) { WS.tab = t; applyLayout(); return; }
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

/* Biblica AI (chat/panel.js) opens a cited page in the Reader of the workspace: in place when the
   workspace is on screen (Search, Read, Ask), else by going to #/read (P8.3q: no second reader) */
export const BiblicaApp = {
  canOpen() { return !!$('#rd') && $('#shell').classList.contains('ws-mode'); },
  /** P8.9b: a file Biblica AI made, in the Reader (`tab`: switch the phone to the Book tab) */
  openFile(/** @type {string} */ id, tab = true) {
    if (!MQ.wide.matches) DOCK.over = false;
    if (!panes().rd) { if (panes().chat) bump('chat'); bump('rd'); saveUi(); }
    const rp = { file: id };
    if (!this.canOpen()) { WS.want = tab ? 'book' : 'ask'; location.hash = '#/ask' + qs(rp); return true; }
    const h = wsHref(rp);
    if (h === location.hash) { if (tab) showReader(); else applyLayout(); return true; }   // already open: no hashchange
    if (!tab) WS.want = WS.tab;
    location.hash = h;
    return true;
  },
  openPage(p) {
    const rp = { book: p.book };
    if (p.pdf) rp.pdf = p.pdf; else if (p.line) rp.line = p.line;
    if (p.hl) rp.hl = String(p.hl).slice(0, 300);
    if (!MQ.wide.matches) DOCK.over = false;
    if (!panes().rd) { if (panes().chat) bump('chat'); bump('rd'); saveUi(); }   // the chat that cited it stays
    if (!this.canOpen()) { WS.want = 'book'; location.hash = '#/read' + qs(rp); return true; }
    WS.tab = 'book';
    const h = wsHref(rp);
    if (h === location.hash || JSON.stringify(rp) === JSON.stringify({ ...WS.rp, at: undefined, printed: undefined })) {
      if (READER.ready && rp.pdf && READER.byPdf && READER.byPdf.has(+rp.pdf)) goPage(+rp.pdf, false, +rp.pdf === READER.tgt);
      applyLayout();
    } else location.hash = h;
    return true;
  },
};
