/* The results pane of the Search workspace: the search form, running a search (with the tab
   cache), result cards, grouping and sorting, more results as the list scrolls (P8.3h). */
import { showNamesakes } from './namesakes.js';
import { api, apiCached, cachePut, cachedNow } from './api.js';
import { loadStatus } from './chrome.js';
import { noteSearch } from './chat/journey.js';
import { $, $$, closest, esc, toast } from './dom.js';
import { EXAMPLES, FLABEL, WHERE, activeFilters, bookName, familyNames, filterFields, rememberBooks, splitList } from './filters.js';
import { UILANG, tr } from './i18n.js';
import { MQ } from './layout.js';
import { route } from './router.js';
import { STATE, citeStyle } from './state.js';
import { BOOK_VI, KIND, LANG, MODE, cleanSnippet, copyRich, genreChips, highlight, lemmaNote, osisLabel, osisOverlap, pageLabel, refLabel } from './text.js';
import { READ_KEYS, SEARCH_KEYS, WS, hashParams, markOpenHit, openHit, openHref, pick, restoreResScroll, wsHref, wsSync } from './workspace.js';

import { appendHTML, setHTML } from './html.js';
export function SearchPane(p) {
  searchSeq++; posSeq++;                       // an answer still on its way belongs to the page before
  const sc = $('#res-sc');
  const act = activeFilters(p);
  setHTML(sc, `
  <form id="sf" autocomplete="off" class="sf">
    <div class="res-head"><label for="q" class="label">${tr('Search the library')}</label><span class="grow"></span>
      <button type="button" class="btn icon sm2 pane-hide" data-tg="res" data-hide="res" title="${tr('Hide the Search pane')}" aria-label="${tr('Hide the Search pane')}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M12 5l-5 5 5 5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg></button></div>
    <div class="qbar2">
      <input id="q" name="q" type="search" value="${esc(p.q || '')}" placeholder="${tr('Mc 4,26-34 · αὐτομάτη · regno di Dio · a question in any language')}" aria-label="${tr('Search')}">
      <button type="button" class="btn fbtn" id="fbtn" aria-haspopup="dialog" aria-expanded="false" aria-controls="fpop" title="${tr('Search mode, where to search, Gospel, language, genre, author, year, authors and books left out')}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 5h14M6 10h8M8.5 15h3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span class="fl">${tr('Filters')}</span>${act.length ? `<span class="badge" aria-label="${tr('{n} active', { n: act.length })}">${act.length}</span>` : ''}</button>
      <button class="btn primary" id="qgo" aria-label="${tr('Search')}"><svg class="qi" viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5" fill="none" stroke="currentColor" stroke-width="1.9"/><path d="m12.4 12.4 4.3 4.3" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg><span class="ql">${tr('Search')}</span></button>
    </div>
    ${act.length ? `<div class="fchips">${act.map(([k, v, x]) => `<span class="chip pill fchip${x ? ' fchip-x' : ''}">${esc(tr(FLABEL[k]))}: ${esc(v)}<button type="button" data-unf="${k}"${x ? ` data-unv="${esc(x)}"` : ''} aria-label="${tr('Remove')}" title="${tr('Remove')}">×</button></span>`).join('')}<button type="button" class="reset" id="reset">${tr('Clear filters')}</button></div>` : ''}
    <div class="fpop" id="fpop" role="dialog" aria-modal="false" aria-label="${tr('Filters')}" hidden>
      <div class="fpop-h"><strong>${tr('Filters')}</strong><span class="grow"></span><button type="button" class="btn icon sm2" id="fx" aria-label="${tr('Close')}">×</button></div>
      <div class="fpop-b filters" id="fpop-b">${filterFields(p)}</div>
      <div class="fpop-f"><button type="button" class="reset" id="freset">${tr('Clear filters')}</button><span class="grow"></span><button type="button" class="btn" id="fcancel">${tr('Cancel')}</button><button type="submit" class="btn primary" id="fapply">${tr('Apply')}</button></div>
    </div>
    ${p.q ? '' : `<div class="examples">${tr('Try:')} ${EXAMPLES.map(([e, c]) => `<button type="button" class="${c}" data-ex="${esc(e)}">${esc(e)}</button>`).join('')}</div>`}
    <div class="detect" id="detect"></div>
  </form>
  <div id="who"></div>
  <section aria-label="${tr('Results')}">
    <div class="rbar" id="rbar" hidden>
      <p style="margin:0" id="rcount"></p>
      <div class="rsel">
        <select id="grp" aria-label="${tr('Group')}"><option value="">${tr('List')}</option><option value="book">${tr('By book')}</option><option value="verse">${tr('By verse')}</option><option value="author" title="${tr('One passage per author: their positions')}">${tr('By author')}</option></select>
        <select id="srt" aria-label="${tr('Sort')}"><option value="">${tr('Relevance')}</option><option value="old">${tr('Oldest')}</option><option value="new">${tr('Newest')}</option></select>
      </div>
    </div>
    <div class="results" id="results">${p.q ? '' : intro()}</div>
  </section>`);
  const f = $('#sf');
  const view_ = { g: p.group || '', s: p.sort || '' };
  $('#grp').value = view_.g; $('#srt').value = view_.s;
  const params = () => {
    const fd = new FormData(/** @type {HTMLFormElement} */ (/** @type {unknown} */ (f))), o = {};
    for (const [k, v] of fd) if (k !== 'where' && k !== 'xbook' && v) o[k] = v;
    if (o.q) o.q = String(o.q).trim();
    if (!o.q) delete o.q;                       // spaces only: no query
    if (o.xauthor) o.xauthor = splitList(String(o.xauthor)).join(',');
    if (!o.xauthor) delete o.xauthor;
    const xb = fd.getAll('xbook').map(String); if (xb.length) o.xbook = xb.join(',');
    const w = fd.getAll('where'); const def = WHERE.filter(x => x[2]).map(x => x[0]);
    if (w.length && w.join(',') !== def.join(',')) o.where = w.join(',');   // nothing ticked: the default places
    if (o.mode === 'auto') delete o.mode;
    if (o.k === '20') delete o.k;
    if (p.lemma && o.q === p.q) o.lemma = p.lemma;
    if (view_.g) o.group = view_.g;
    if (view_.s) o.sort = view_.s;
    return o;
  };
  const rpNow = () => pick(hashParams(location.hash), READ_KEYS);
  const nav = o => { const h = '#/search?' + new URLSearchParams({ ...o, ...rpNow() }); if (location.hash === h) { WS.sKey = null; route(); } else location.hash = h; };
  const go = () => { closePop(false); const o = params(); nav(o); };
  const pop = $('#fpop'), fbtn = $('#fbtn');
  const placePop = () => {
    if (MQ.narrow.matches) { pop.style.left = pop.style.top = ''; return; }        // a bottom sheet (CSS)
    const r = fbtn.getBoundingClientRect(), left0 = $('#ws-res').getBoundingClientRect().left + 8;
    pop.style.top = Math.round(r.bottom + 6) + 'px';
    // P8.3s: the top bar pushed the button down; the popup keeps clear of the screen's bottom (and its safe area)
    const sab = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--sa-b')) || 0;
    pop.style.maxHeight = Math.round(window.innerHeight - r.bottom - 6 - 12 - sab) + 'px';
    pop.style.left = Math.round(Math.max(8, Math.min(left0, window.innerWidth - pop.offsetWidth - 8))) + 'px';
  };
  const openPop = () => { pop.hidden = false; placePop(); fbtn.setAttribute('aria-expanded', 'true'); const x = $('select, input', pop); if (x) x.focus(); };
  const closePop = reset => {
    if (pop.hidden) return;
    pop.hidden = true; fbtn.setAttribute('aria-expanded', 'false');
    if (reset) setHTML($('#fpop-b'), filterFields(p));        // Cancel: back to the filters in the URL
  };
  fbtn.onclick = () => (pop.hidden ? openPop() : closePop(true));
  $('#fx').onclick = () => { closePop(true); fbtn.focus(); };
  $('#fcancel').onclick = () => { closePop(true); fbtn.focus(); };
  $('#freset').onclick = () => { setHTML($('#fpop-b'), filterFields({})); };
  pop.addEventListener('keydown', e => { if (e.key === 'Escape') { e.stopPropagation(); closePop(true); fbtn.focus(); } });
  document.addEventListener('pointerdown', function out(e) {
    if (!pop.isConnected) { document.removeEventListener('pointerdown', out); return; }
    if (!pop.hidden && !pop.contains(/** @type {Node} */ (e.target)) && !fbtn.contains(/** @type {Node} */ (e.target))) closePop(true);
  });
  f.addEventListener('submit', e => { e.preventDefault(); go(); });
  $$('[data-ex]', f).forEach(b => b.addEventListener('click', () => { $('#q').value = b.dataset.ex; go(); }));
  $$('[data-unf]', f).forEach(b => b.addEventListener('click', () => {
    const o = { ...p }; const k = b.dataset.unf || '', v = b.dataset.unv;
    if (k === 'year') { delete o.year_from; delete o.year_to; }
    else if (v !== undefined) { const rest = splitList(o[k]).filter(x => x !== v); if (rest.length) o[k] = rest.join(','); else delete o[k]; }
    else delete o[k];
    nav(o);
  }));
  if ($('#reset')) $('#reset').addEventListener('click', () => nav(pick({ q: p.q, group: p.group, sort: p.sort }, SEARCH_KEYS)));
  const setView = () => {
    const o = { ...p }; if (view_.g) o.group = view_.g; else delete o.group; if (view_.s) o.sort = view_.s; else delete o.sort;
    WS.sp = pick(o, SEARCH_KEYS); WS.sKey = JSON.stringify(WS.sp); p = o;
    if (STATE.search) STATE.search.p = o;        // the pages a "load more" adds are drawn with it
    history.replaceState(null, '', wsHref(rpNow()));   // the route stays (Read and Ask take the search from LAST)
    wsSync(); renderResults(view_); markOpenHit();
  };
  $('#grp').onchange = () => { view_.g = $('#grp').value; setView(); };
  $('#srt').onchange = () => { view_.s = $('#srt').value; setView(); };
  showNamesakes($('#who'), p.q || '');
  if (p.q) runSearch(p, view_); else { searchSeq++; posSeq++; restoreResScroll(); if (!MQ.narrow.matches && !WS.rp.book) $('#q').focus(); }
}

/* a result's page in the workspace of the route on screen (Search, Read or Ask, P8.3q): the card's
   href is drawn once, the route can change since */
function hitHref(/** @type {string} */ h) { return wsHref(pick(hashParams(h), READ_KEYS)); }
/* a click anywhere on a result card (not on its other links or buttons) opens its page */
document.addEventListener('click', e => {
  const c = closest(e, '#results .hit'); if (!c) return;
  const a = /** @type {HTMLAnchorElement | null} */ (closest(e, 'a.hit-t'));
  if (a) {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button) return;   // a new tab: the plain link
    e.preventDefault(); openHit(hitHref(a.getAttribute('href') || '')); return;
  }
  if (closest(e, 'a, button, input, label, select, summary')) return;
  if (String(window.getSelection() || '').trim()) return;          // selecting text, not opening
  const h = c.getAttribute('data-href'); if (h) openHit(hitHref(h));   // P8.3s: the card is the Open button
});
/* a ⋯ menu opens below its button, or above it when there is more room there, and never past
   the edges of the window or of the pane that scrolls it (owner, 2026-12-07) */
function placeMenu(/** @type {HTMLDetailsElement} */ d) {
  const pop = /** @type {HTMLElement | null} */ ($('.xm-pop', d)), sum = $('summary', d); if (!pop || !sum) return;
  pop.classList.remove('up'); pop.style.maxHeight = ''; pop.style.right = ''; pop.style.maxWidth = '';
  let top = 0, bottom = innerHeight, left = 0, right = innerWidth;
  for (let el = d.parentElement; el; el = el.parentElement) {
    const cs = getComputedStyle(el);
    if (/(auto|scroll|hidden)/.test(cs.overflowY + cs.overflowX)) {
      const r = el.getBoundingClientRect();
      top = Math.max(top, r.top); bottom = Math.min(bottom, r.bottom); left = Math.max(left, r.left); right = Math.min(right, r.right);
    }
  }
  const s = sum.getBoundingClientRect(), h = pop.scrollHeight, below = bottom - s.bottom - 8, above = s.top - top - 8;
  if (h > below && above > below) { pop.classList.add('up'); if (h > above) pop.style.maxHeight = above + 'px'; }
  else if (h > below) pop.style.maxHeight = Math.max(below, 120) + 'px';
  pop.style.maxWidth = Math.max(160, right - left - 16) + 'px';
  const r = pop.getBoundingClientRect();
  if (r.left < left + 8) pop.style.right = (r.left - left - 8) + 'px';
  else if (r.right > right - 8) pop.style.right = (r.right - right + 8) + 'px';
}
document.addEventListener('toggle', e => {
  const d = e.target;
  if (d instanceof HTMLDetailsElement && d.classList.contains('xmenu') && d.open) placeMenu(d);
}, true);
/* an open ⊘ menu closes when the user clicks elsewhere */
document.addEventListener('pointerdown', e => {
  for (const d of $$('.xmenu[open]')) if (!d.contains(/** @type {Node} */ (e.target))) d.removeAttribute('open');
});
/* P8.3q: ⊘ on a result leaves its book or one of its authors out of this search */
document.addEventListener('click', e => {
  const b = closest(e, '#results [data-xbook], #results [data-xauthor]'); if (!b) return;
  e.preventDefault();
  const [k, v] = b.dataset.xbook ? ['xbook', b.dataset.xbook] : ['xauthor', b.dataset.xauthor || ''];
  const sp = { ...WS.sp }; sp[k] = [...splitList(sp[k]), v].join(',');
  toast(tr('Left out: {x}', { x: k === 'xbook' ? bookName(v) : v }));
  const rp = pick(hashParams(location.hash), READ_KEYS);
  location.hash = '#/search?' + new URLSearchParams({ ...sp, ...rp });
});

export function intro() {
  return `<div class="card empty" style="text-align:left;padding:22px 24px">
    <p style="margin:0 0 8px;color:var(--ink)"><strong>${tr('One box for every kind of query.')}</strong></p>
    <ul style="margin:0;padding-left:18px;color:var(--ink2);line-height:1.8">
      <li>${tr('A Bible reference in any style: {ex}. Add words to search inside the passages that cite it.', { ex: '<code>Mc 4,26-34</code>, <code>Mk 4:26</code>, <code>Marc 4, 26</code>, <code>Mt 2,13</code>' })}</li>
      <li>${tr('Greek or Hebrew, with or without accents: {ex}.', { ex: '<span class="serif">αὐτομάτη</span> = <span class="serif">αυτοματη</span>' })}</li>
      <li>${tr("An exact phrase in quotes, a topic, an author's idea, or a question in Vietnamese, Italian, English…")}</li>
    </ul></div>`;
}
export let searchSeq = 0;
export async function runSearch(p, v) {
  const my = ++searchSeq; posSeq++;             // an answer still coming for the search before is dropped
  noteSearch(p.q);                              // P8.8: the reading journey
  const res = $('#results'), det = $('#detect');
  const q0 = { ...p }; delete q0.group; delete q0.sort; if (q0.where === 'none') q0.where = '';
  const hit = cachedNow('/api/search', q0);
  if (hit) {                                   // Back, Forward, reload: the answer is in this tab
    STATE.search = { r: hit, p, ms: (hit.api_s || 0) * 1000 };
    rememberBooks(hit.hits);
    setHTML(det, detectChips(hit));
    renderResults(v || { g: p.group || '', s: p.sort || '' });
    markOpenHit(); restoreResScroll();
    return;
  }
  setHTML(res, `<div class="card empty"><span class="spinner"></span>${tr('Searching…')}${STATE.status && !STATE.status.models_ready ? ' ' + tr('(the model is still loading, about 20 s)') : ''}</div>`);
  $('#rbar').hidden = true;
  const t0 = performance.now();
  try {
    const r = await apiCached('/api/search', q0);
    if (my !== searchSeq || !$('#results')) return;
    rememberBooks(r.hits);
    STATE.search = { r, p, ms: performance.now() - t0 };
    setHTML(det, detectChips(r));
    renderResults(v || { g: p.group || '', s: p.sort || '' });
    markOpenHit(); restoreResScroll();
  } catch (e) {
    if (my !== searchSeq || !$('#results')) return;
    if (e.status === 503 && e.data && e.data.status === 'loading') {
      // the server is still loading the models: say so and try again
      setHTML(res, `<div class="card empty"><span class="spinner"></span>${tr('Loading the search models (about 20 s after start)… the search runs as soon as they are ready.')}</div>`);
      loadStatus();
      setTimeout(() => { if (my === searchSeq && $('#results')) runSearch(p, v); }, (e.data.retry_after_s || 2) * 1000);
      return;
    }
    setHTML(res, `<div class="card empty err"><p style="margin:0 0 10px">${esc(e.message)}</p><button type="button" class="btn">${tr('Try again')}</button></div>`);
    $('.err button', res).onclick = () => runSearch(p, v);
  }
}

export function detectChips(r) {
  const d = r.detected || {}, out = [];
  if (r.ref) {
    out.push(`<span class="chip pill acc">${tr('Bible reference')} · ${esc(osisLabel(r.ref))}</span>`);
    out.push(`<a class="chip pill" href="#/verse?ref=${encodeURIComponent(r.ref)}">${tr('Open verse workspace →')}</a>`);
    if (r.text_query) out.push(`<span class="chip pill">${tr('searching “{q}” in the passages that cite it', { q: esc(r.text_query) })}</span>`);
    else out.push(`<span class="chip pill">${tr('passages that cite or comment it, best first')}</span>`);
  }
  const k = d.also || d.kind;
  if (k === 'greek') out.push(`<span class="chip pill">${tr('Greek · accents and breathings ignored')}</span>`);
  if (k === 'hebrew') out.push(`<span class="chip pill">${tr('Hebrew')}</span>`);
  if (k === 'phrase') out.push(`<span class="chip pill">${tr('Exact phrase')}</span>`);
  for (const [w, e] of Object.entries(r.lemma || {})) {
    const off = new URLSearchParams({ ...(STATE.search?.p || {}), q: r.query || w, lemma: '0' });
    out.push(`<span class="chip pill acc">${tr('all forms of {w} · {n} in the library', { w: `<span class="serif">${esc(e.lemmas.join(', '))}</span>`, n: e.forms })}</span><a class="chip pill" href="#/search?${off}">${tr('only {w}', { w: `<span class="serif">${esc(w)}</span>` })}</a>`);
  }
  return out.join('');
}


export function sortHits(hits, s) {
  const y = h => parseInt(String(String(h.year || '').match(/\d{4}/)?.[0] || (s === 'old' ? 9999 : 0)), 10);
  if (s === 'old') return [...hits].sort((a, b) => y(a) - y(b));
  if (s === 'new') return [...hits].sort((a, b) => y(b) - y(a));
  return hits;
}

export function renderResults(v) {
  const st = STATE.search, res = $('#results'); if (!st || !res) return;
  const { r, ms } = st;
  posSeq++;                                     // a "By author" answer still coming is for another view
  const hits = sortHits(r.hits || [], v.s);
  const nb = new Set(hits.map(h => h.book_id || h.path)).size;
  $('#rbar').hidden = false;
  setHTML($('#rcount'), `<strong>${tr('{n} passages', { n: hits.length + (r.end ? '' : '+') })}</strong> ${tr('in {n} books', { n: nb })} · <span class="rtime">${(ms / 1000).toFixed(2)} s</span> <span class="mute small">· ${tr('mode')} ${esc(tr(MODE[r.mode] || r.mode))}${r.note && UILANG === 'en' && !/^ref filter/.test(r.note) ? ' · ' + esc(r.note) : ''}</span>`);
  if (!hits.length) { setHTML(res, `<div class="card empty">${tr('Not found in the library. Try other words, another language, or the mode “Meaning only”.')}</div>`); return; }
  const hq = [r.text_query || '', (r.detected || {}).ref_text ? '' : ''].join(' ');
  if (v.g === 'author') { drawAuthors(st); return; }
  if (v.g === 'book') {
    const groups = new Map();
    for (const h of hits) { const k = h.book_id || h.path; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(h); }
    setHTML(res, [...groups.values()].map(hs => `<div class="group"><h3 class="group-h">${esc(hs[0].author || '')}${hs[0].author ? ', ' : ''}<i>${esc(hs[0].title || hs[0].path)}</i> <span class="mute">${esc(hs[0].year || tr('n.d.'))} · ${tr(hs.length > 1 ? '{n} passages' : '{n} passage', { n: hs.length })}</span></h3>${hs.map(h => card(h, hq, true)).join('')}</div>`).join(''));
  } else if (v.g === 'verse') {
    const groups = new Map();
    for (const h of hits) {
      // with a reference search every hit cites it: group by the first ref inside it, else by it
      const inside = r.ref ? (h.refs || []).find(o => osisOverlap(o, r.ref)) : null;
      const ks = r.ref ? [inside || r.ref] : (h.refs || []).length ? [h.refs[0]] : ['—'];
      for (const k of ks) { if (!groups.has(k)) groups.set(k, []); groups.get(k).push(h); }
    }
    // the order of the Bible; passages without a reference last
    const books = Object.keys(BOOK_VI);
    const key = k => { const [b, c, vv] = k.split('-')[0].split('.'), i = books.indexOf(b); return [k === '—' ? 999 : i < 0 ? 998 : i, +c || 0, +vv || 0]; };
    const sorted = [...groups.entries()].sort((a, b) => { const A = key(a[0]), B = key(b[0]); return (A[0] - B[0]) || (A[1] - B[1]) || (A[2] - B[2]); });
    setHTML(res, sorted.map(([k, hs]) => `<div class="group"><h3 class="group-h">${k === '—' ? tr('No reference found in the passage') : `<a href="#/verse?ref=${encodeURIComponent(k)}">${esc(osisLabel(k))}</a>`} <span class="mute">${tr(hs.length > 1 ? '{n} passages' : '{n} passage', { n: hs.length })}</span></h3>${hs.map(h => card(h, hq, false)).join('')}</div>`).join(''));
  } else {
    setHTML(res, hits.map(h => card(h, hq, false)).join(''));
  }
  moreFooter();
}

/* P8.3h: more results. The first page is the "Results" number of the filters (20 by default);
   the next pages come as the user scrolls to the end of the list (or clicks Load more): the same
   search without the passages already shown (`after`), up to MAX_AFTER on the server. */
export const MORE_MAX = 450;
export function moreFooter() {
  const st = STATE.search, res = $('#results'); if (!st || !res) return;
  const n = (st.r.hits || []).length;
  if (!n) return;
  const done = st.r.end || n >= MORE_MAX;
  appendHTML(res, `<div class="more" id="more">${done
    ? `<span class="mute small">${tr('End of the results ({n} passages).', { n })}${n >= MORE_MAX ? ' ' + tr('Refine the query or the filters to see others.') : ''}</span>`
    : `${st.moreErr ? `<p class="err small">${esc(st.moreErr)}</p>` : ''}<button type="button" class="btn" id="more-b">${tr(st.moreErr ? 'Try again' : 'Load more passages')}</button>`}</div>`);
  if (WS.moreIo) WS.moreIo.disconnect();
  if (done) return;
  $('#more-b').onclick = loadMore;
  if (st.moreErr) return;                       // the last try failed: the next one is the user's
  WS.moreIo = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) loadMore(); }, { root: $('#res-sc'), rootMargin: '0px 0px 400px 0px' });
  WS.moreIo.observe($('#more'));
}
export async function loadMore() {
  const st = STATE.search; if (!st || st.loading || st.r.end) return;
  const my = searchSeq, b = $('#more-b');
  st.loading = true; st.moreErr = '';
  if (b) { b.disabled = true; setHTML(b, `<span class="spinner"></span>${tr('Loading…')}`); }
  const q0 = { ...st.p }; delete q0.group; delete q0.sort; if (q0.where === 'none') q0.where = '';
  const seen = new Set((st.r.hits || []).map(h => h.chunk_id).filter(x => x != null));
  try {
    const j = await api('/api/search', { ...q0, after: [...seen].join(',') });
    if (my !== searchSeq || STATE.search !== st) return;
    const add = (j.hits || []).filter(h => h.chunk_id == null || !seen.has(h.chunk_id));
    st.r = { ...st.r, hits: [...st.r.hits, ...add], end: !!j.end || !add.length || j.error != null };
    cachePut('/api/search', q0, st.r);              // Back and reload keep the pages loaded
  } catch (e) {
    if (my !== searchSeq) return;
    if (e.data && e.data.end) st.r = { ...st.r, end: true };      // the server's limit of passages
    else st.moreErr = e.message;
  } finally { st.loading = false; }
  const sc = $('#res-sc'), y = sc ? sc.scrollTop : 0;
  renderResults({ g: st.p.group || '', s: st.p.sort || '' });
  markOpenHit();
  if (sc) sc.scrollTop = y;
}


/* P8.3q, P8.3s: the ⋯ menu of a result: copy its footnote, leave its book or one of its authors
   out of the search (in words, not icons) */
export function xMenu(h) {
  const id = h.book_id || h.path; if (!id) return '';
  return `<details class="xmenu"><summary class="btn" title="${tr('More actions')}" aria-label="${tr('More actions')}"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="4.5" cy="10" r="1.6" fill="currentColor"/><circle cx="10" cy="10" r="1.6" fill="currentColor"/><circle cx="15.5" cy="10" r="1.6" fill="currentColor"/></svg></summary><div class="xm-pop" role="menu">
    <button type="button" role="menuitem" data-cite="${esc(id)}|${esc(h.printed_page || '')}|${esc(h.pdf_page || '')}">${tr('Cite: copy the footnote')}</button>
    <hr>
    <button type="button" role="menuitem" data-xbook="${esc(id)}">${tr('Leave out this book')}</button>
    ${familyNames(h.author).map(a => `<button type="button" role="menuitem" data-xauthor="${esc(a)}">${tr('Leave out every book by {a}', { a: esc(a) })}</button>`).join('')}</div></details>`;
}
/* P8.3s: Positions in the Library (formerly a tab of the Verse workspace): the best passage per
   author for the query (the claim) and its Bible reference, ranked by relevance, not by stance */
let posSeq = 0;
async function drawAuthors(/** @type {any} */ st) {
  const res = $('#results'), r = st.r, p = st.p, my = ++posSeq;
  const claim = r.ref ? (r.text_query || '') : (p.q || '');
  const q = { claim, ref: r.ref || '', k_authors: '12', ...pick(p, ['lang', 'gospel', 'genre', 'author', 'xauthor', 'xbook', 'year_from', 'year_to']) };
  setHTML(res, `<div class="card empty"><span class="spinner"></span>${tr('Finding one passage per author…')}</div>`);
  let j;
  try { j = await apiCached('/api/positions', q); }
  catch (e) {
    if (my !== posSeq || !$('#results')) return;
    if (e.status === 503) { setTimeout(() => my === posSeq && $('#results') && drawAuthors(st), 2000); return; }
    setHTML(res, `<div class="card empty err">${esc(e.message)}</div>`); return;
  }
  if (my !== posSeq || !$('#results') || STATE.search !== st) return;
  const ps = j.positions || [];
  setHTML($('#rcount'), `<strong>${tr('{n} authors', { n: ps.length })}</strong> · <span class="rtime">${esc(j.elapsed_s)} s</span>`);
  setHTML(res, ps.length ? `<p class="small mute pos-note">${tr('One passage per author, ranked by relevance to the query, not by agreement: read each to see who holds, qualifies or rejects it.')}</p>`
      + ps.map(x => card({ ...x, title: x.full_title || x.title, chunk_id: x.id, refs: [...new Set([x.passage, ...(x.range_refs || []), ...(x.refs || [])].filter(Boolean))] }, claim, false, `<span class="chip acc tab">#${esc(x.rank)}</span>`, rangeChip(x))).join('')
    : `<div class="card empty">${tr('Not found in the library. Try other words, another language, or the mode “Meaning only”.')}</div>`);
  markOpenHit();
}
export function rangeChip(/** @type {any} */ p) {
  if (p.in_range === undefined) return '';
  const t = /** @type {Record<string, string[]>} */ ({ 'comments': ['ok', 'comments this passage'], 'cites': ['', 'cites it'], 'cites in passing': ['weak', 'cites it in passing'], 'outside the range': ['warn', 'outside the range'] })[p.range_match] || ['', p.range_match];
  const tip = p.range_match === 'outside the range' ? tr('Added because too few authors cite or comment this range') : `${tr('Matched:')} ${(p.range_refs || []).map(refLabel).join(', ') || (p.passage ? refLabel(p.passage) : '')}`;
  return `<span class="chip ${t[0]}" title="${esc(tip)}">${esc(tr(t[1] || ''))}</span>`;
}
export function card(h, q, inGroup, pre = '', post = '') {
  const href = openHref(h.book_id || h.path, h.pdf_page, h.snippet, h.line);
  const title = `${esc(h.author || '')}${h.author ? ', ' : ''}<i>${esc(h.title || h.path)}</i>`;
  const refs = (h.refs || []).slice(0, 6).map(o => `<a class="ref" href="#/verse?ref=${encodeURIComponent(o)}" title="${tr('Open the verse workspace')}">${esc(refLabel(o))}</a>`).join('');
  const hq = q || STATE.search?.p?.q || '';
  const xm = xMenu(h), kind = h.kind && h.kind !== 'body' ? tr(KIND[h.kind] || h.kind) : '';
  return `<article class="card hit" data-href="${href}" data-book="${esc(h.book_id || h.path)}" data-pdf="${esc(h.pdf_page || '')}" data-line="${esc(h.pdf_page ? '' : h.line || '')}">
    ${xm ? `<div class="hit-x">${xm}</div>` : ''}${inGroup ? '' : `<div class="hit-h">${pre}<a class="hit-t" href="${href}">${title}</a><span class="chip">${esc(h.year || tr('n.d.'))}</span>${genreChips(h.genre)}${post}</div>`}
    <p class="hit-s">${highlight(cleanSnippet(h.snippet), hq)}</p>${lemmaNote(h)}
    <div class="hit-f"><span class="tab">${h.pdf_page ? pageLabel(h.printed_page, h.pdf_page) : `<span style="color:var(--warn);font-weight:600">${tr('no page numbers (DOCX)')}</span>`}</span>
      <span>${esc(tr(LANG[h.lang] || h.lang || ''))}</span>${kind ? `<span class="kind" title="${tr('Where the passage sits in the book')}">${esc(kind)}</span>` : ''}
      ${refs ? `<span class="refs">${refs}</span>` : ''}</div>
  </article>`;
}

document.addEventListener('click', async e => {
  const b = closest(e, '[data-cite]'); if (!b) return;
  e.preventDefault();
  for (const d of $$('.xmenu[open]')) d.removeAttribute('open');
  const [book, printed, pdf] = b.dataset.cite.split('|');
  try {
    const c = await api('/api/cite', { book, printed, pdf, style: citeStyle() });
    await copyRich(c.citation ? c.citation.full_note : c.short);
    if (c.pageless) setTimeout(() => toast(tr('Copied: this source has no page numbers')), 300);
  } catch (err) { toast(tr('Cite failed: ') + err.message); }
});
