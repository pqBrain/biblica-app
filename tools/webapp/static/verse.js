/* ---------- Verse workspace ---------- */
import { apiCached } from './api.js';
import { noteVerse } from './chat/journey.js';
import { cmpLabel, drawCompare, pinParam } from './compare.js';
import { $, $$, closest, esc, toast, view } from './dom.js';
import { UILANG, tr } from './i18n.js';
import { SCROLL, restoreScroll, setLast } from './state.js';
import { cleanSnippet, cleanWord, genreClass, highlight, lemmaNote, osisLabel, pageLabel, readHref } from './text.js';
import { bindVisuals, visualCard } from './visual.js';
import { VERSE_KEYS, narrow, pick, restoreResScroll } from './workspace.js';

import { setHTML } from './html.js';
export const VERSION_ORDER = ['sblgnt', 'na1904', 'rp2018', 'lxx_brenton', 'wlc', 'vulgate_clementine', 'kjv', 'asv', 'web_c', 'douay_rheims', 'kpa'];
/** P8.3s: the versions by their names, never by their codes */
export const VERSION_NAME = /** @type {Record<string, string>} */ ({
  sblgnt: 'SBL Greek New Testament', lxx_brenton: 'Septuagint (Brenton)', wlc: 'Westminster Leningrad Codex',
  vulgate_clementine: 'Clementine Vulgate', kjv: 'King James Version', asv: 'American Standard Version', douay_rheims: 'Douay-Rheims',
  na1904: 'Nestle 1904', rp2018: 'Robinson-Pierpont 2018 (Byzantine)', web_c: 'World English Bible (Catholic)', kpa: 'Kinh Thánh CGKPV (KPA)',
});
const vname = (/** @type {string} */ v) => VERSION_NAME[v] ? tr(VERSION_NAME[v]) : v;
export const CMP = { ref: '', ids: [], pins: {} };  // books chosen for Compare (and passages pinned from Positions)
/** `shown`: the Verse params on screen */
export const VERSE = /** @type {any} */ ({ shown: '' });
/* keep tab and chosen books in the URL without re-rendering the workspace */
export function verseState(o) {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  for (const [k, v] of Object.entries(o)) { if (v) q.set(k, v); else q.delete(k); }
  history.replaceState(null, '', '#/verse?' + q);
  setLast('verse', '#/verse?' + q);             // the top bar's link comes back to this
  VERSE.shown = JSON.stringify(pick(Object.fromEntries(q), VERSE_KEYS));
}
let turn = 0, wordTurn = 0;              // the last request: an older answer is dropped
export async function Verse(p) {
  const ref = p.ref || '', mine = ++turn;
  wordTurn++;
  // only an OSIS code is turned into a label: typed words ("Mk 4.26") stay as typed
  const shown = /^[1-4]?[A-Z][A-Za-z]+\.\d/.test(ref) && !/\s/.test(ref) ? osisLabel(ref) : ref;
  VERSE.shown = JSON.stringify(pick(p, VERSE_KEYS));
  noteVerse(ref);                               // P8.8: the reading journey
  if (p.cmp !== undefined || CMP.ref !== ref) {
    CMP.ids = (p.cmp || '').split(',').filter(Boolean).slice(0, 4);
    CMP.pins = Object.fromEntries((p.pin || '').split(',').filter(x => x.includes(':')).map(x => x.split(':')));
  }
  CMP.ref = ref;
  const box = $('#res-sc') || view;              // P8.3s: the left pane of the workspace
  setHTML(box, `
  <form class="vhead" id="vf"><label for="vref" class="label" style="position:absolute;left:-9999px">${tr('Passage')}</label>
    <input id="vref" type="text" value="${esc(shown)}" placeholder="Mc 4,26-29">
    <button class="btn primary">${tr('Open')}</button>
    <h1 id="vtitle">${ref ? esc(shown) : tr('Verse workspace')}</h1><span class="mute" id="vsub"></span>
    <button type="button" class="btn icon sm2 pane-hide" data-tg="res" data-hide="res" title="${tr('Hide the Results pane')}" aria-label="${tr('Hide the Results pane')}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M12 5l-5 5 5 5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
  </form>
  <div id="vbody">${ref ? `<div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div>` : `<div class="card empty">${tr('Type a verse or a pericope (any style: {ex}) to see the Greek, Latin and English texts side by side and every book that discusses it.', { ex: '<code>Mc 4,26-29</code>, <code>Mt 5:3-12</code>' })}</div>`}</div>`);
  $('#vf').onsubmit = e => {
    e.preventDefault(); const v = $('#vref').value.trim(); if (!v) return;
    if (v === shown && $('#vbody .err')) Verse(p);      // Open again after a failure: ask again
    else location.hash = '#/verse?ref=' + encodeURIComponent(v);
  };
  if (!ref) { restoreScroll(); if (!narrow()) $('#vref').focus(); return; }
  const versions = p.versions || '';
  let bt, pm;
  try {
    [bt, pm] = await Promise.all([apiCached('/api/bible_text', { ref, versions }).catch(e => ({ error: e.message })), apiCached('/api/passage_map', { ref })]);
  } catch (e) {
    if (mine !== turn || !$('#vbody')) return;
    SCROLL.locked = false;
    setHTML($('#vbody'), `<div class="card empty err">${e.status === 400 ? tr('Not a Bible reference: {ref}. Write it like {ex}.', { ref: esc(ref), ex: '<code>Mc 4,26-29</code>' }) : esc(e.message)}</div>`);
    return;
  }
  if (mine !== turn || !$('#vbody')) return;
  $('#vtitle').textContent = osisLabel(pm.osis) || ref;
  if (!$('#vref').value || $('#vref').value === shown) $('#vref').value = osisLabel(pm.osis);
  const withRefs = (pm.books || []).filter(b => b.ref_hits > 0);
  const lab = osisLabel(pm.osis);
  setHTML($('#vbody'), `${bibleGrid(bt, pm, p)}${visualCard()}
    <div class="vview"><h2 class="vview-h">${tr('{n} books cite or comment it', { n: withRefs.length })}${pm.truncated ? ' ' + tr('(first 200)') : ''}</h2>
      <div class="vseg" role="tablist" aria-label="${tr('View by')}"><span class="vseg-l">${tr('View by')}</span><button type="button" role="tab" data-t="genre" aria-selected="${!['year', 'compare'].includes(p.tab)}">${tr('Genre')}</button><button type="button" role="tab" data-t="year" aria-selected="${p.tab === 'year'}">${tr('Year')}</button><button type="button" role="tab" data-t="compare" aria-selected="${p.tab === 'compare'}" id="cmp-tab">${cmpLabel()}</button></div>
      <span class="grow"></span>
      <a class="small vlink" data-pos-link href="#/search?${new URLSearchParams({ q: lab, group: 'author' })}">${tr('Authors’ positions →')}</a>
      <a class="small vlink" href="#/search?q=${encodeURIComponent(lab)}">${tr('Search all passages →')}</a></div>
    <div id="vlist"></div>`);
  const draw = tab => {
    VERSE.draw = (VERSE.draw || 0) + 1;
    if (tab === 'compare') return drawCompare(ref, withRefs, pm);
    setHTML($('#vlist'), tab === 'year' ? byYear(withRefs, pm) : byGenre(withRefs, pm));
    restoreScroll();
  };
  const setTab = tab => {
    $$('[data-t]', $('#vbody')).forEach(x => x.setAttribute('aria-selected', String(x.dataset.t === tab)));
    verseState({ tab: tab === 'genre' ? '' : tab }); draw(tab);
  };
  VERSE.setTab = setTab;
  const first = draw(p.tab);
  restoreResScroll();
  if (first) first.then(() => { if (mine === turn) restoreResScroll(); });
  bindVisuals(ref, p.viz || '', k => verseState({ viz: k }));
  $$('[data-t]', $('#vbody')).forEach(b => b.onclick = () => setTab(b.dataset.t));
  $('#vlist').addEventListener('change', e => {
    const c = /** @type {HTMLInputElement} */ (closest(e, '[data-cmp]')); if (!c) return;
    const id = c.dataset.cmp;
    if (c.checked && !CMP.ids.includes(id)) {
      if (CMP.ids.length >= 4) { c.checked = false; toast(tr('Compare takes at most 4 books')); return; }
      CMP.ids.push(id);
    } else if (!c.checked) { CMP.ids = CMP.ids.filter(x => x !== id); delete CMP.pins[id]; }
    $('#cmp-tab').textContent = cmpLabel();
    verseState({ cmp: CMP.ids.join(','), pin: pinParam() });
  });
  $$('.w', $('#vbody')).forEach(w => w.onclick = () => showWord(cleanWord(w.textContent)));
  if (p.w) showWord(p.w);
  const dflt = $('[data-defaults]', $('#vbody'));
  if (dflt) dflt.onclick = () => {
    const q = new URLSearchParams(location.hash.split('?')[1] || '');
    q.delete('versions');
    location.hash = '#/verse?' + q;
  };
  // P8.3s: the Versions button opens a list of the texts by name; Apply shows the ticked ones
  const vb = $('#vers-b'), vp = $('#vers-pop');
  if (vb && vp) {
    vb.onclick = () => { vp.hidden = !vp.hidden; vb.setAttribute('aria-expanded', String(!vp.hidden)); };
    $('#vers-ok').onclick = () => {
      const vs = [...$$('[data-ver]:checked', vp)].map(x => /** @type {HTMLInputElement} */ (x).value);
      if (!vs.length) { toast(tr('Choose at least one version')); return; }
      const q = new URLSearchParams(location.hash.split('?')[1] || '');   // the tab, books and open page stay
      q.set('versions', vs.join(','));
      location.hash = '#/verse?' + q;
    };
    document.addEventListener('pointerdown', function out(e) {
      if (!vp.isConnected) { document.removeEventListener('pointerdown', out); return; }
      if (!vp.hidden && !vp.contains(/** @type {Node} */ (e.target)) && !vb.contains(/** @type {Node} */ (e.target))) { vp.hidden = true; vb.setAttribute('aria-expanded', 'false'); }
    });
  }
}

/** P8.36: the whole chapter in parallel texts, at this verse. @param {any} pm */
function readChapter(pm) {
  const m = /^([1-4]?[A-Za-z]+)\.(\d+)(?:\.(\d+))?/.exec(pm?.osis || ''); if (!m) return '';
  return `<a class="small" href="#/bible?${new URLSearchParams({ book: m[1], ch: m[2], ...(m[3] ? { at: m[3] } : {}) })}">${tr('Read the whole chapter →')}</a>`;
}
export function bibleGrid(bt, pm, p) {
  if (!bt || bt.error || bt.status === 'not_available' || !bt.texts) return `<div class="card empty small">${esc(bt?.note || bt?.error || tr('Bible text not found for this reference.'))}${p.versions && bt?.status === 'not_found' ? `<br><button type="button" class="btn sm" data-defaults>${tr('Show the default texts')}</button>` : ''}</div>`;
  const texts = bt.texts;
  const rows = new Map(), own = new Map();  // own: the number a text gives a verse, when not the row's
  for (const t of texts) for (const v of t.verses) {
    const key = v.osis; if (!rows.has(key)) rows.set(key, {});
    rows.get(key)[t.version] = (rows.get(key)[t.version] || '') + (rows.get(key)[t.version] ? ' ' : '') + v.text;
    if (v.own) own.set(`${key}|${t.version}`, v.own);
  }
  // a verse only a later text has (Mt 17,21 beside the SBL Greek) goes to its place, not the end
  const at = o => { const m = /\.(\d+)\.(\d+)(?:!(\w+))?$/.exec(o) || []; return { c: +m[1] || 0, v: +m[2] || 0, part: m[3] || '' }; };
  const order = [...rows.keys()].sort((a, b) => { const x = at(a), y = at(b); return x.c - y.c || x.v - y.v || x.part.localeCompare(y.part); });
  const cols = texts.length;
  const vers = [...(bt.available_versions || [])].sort((a, b) => VERSION_ORDER.indexOf(a) - VERSION_ORDER.indexOf(b));
  const shown = new Set(texts.map(t => t.version));
  const isGk = t => t.lang === 'grc' || t.lang === 'hbo';
  const tip = texts.some(isGk) ? `<span class="small mute">${tr('Click a Greek or Hebrew word for its lemma and passages.')}</span>` : '';
  return `<section class="card bt" aria-label="${tr('Bible texts')}">
  <div class="bt-bar"><div class="vers"><button type="button" class="btn sm vers-b" id="vers-b" aria-haspopup="true" aria-expanded="false" aria-controls="vers-pop"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 4.5c2.5-1 4.8-.8 7 .8 2.2-1.6 4.5-1.8 7-.8v11c-2.5-1-4.8-.8-7 .8-2.2-1.6-4.5-1.8-7-.8z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>${tr('Versions')} · ${shown.size}<svg class="car" viewBox="0 0 20 20" aria-hidden="true"><path d="m6 8 4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
    <div class="vers-pop" id="vers-pop" hidden>${vers.map(v => `<label class="ck"><input type="checkbox" data-ver value="${esc(v)}" ${shown.has(v) ? 'checked' : ''}><span>${esc(vname(v))}</span></label>`).join('')}
      <div class="vers-f"><button type="button" class="btn primary sm" id="vers-ok">${tr('Apply')}</button></div></div></div>${readChapter(pm)}${tip}</div>
  <div class="bt-grid" style="grid-template-columns:44px repeat(${cols}, minmax(140px, 1fr))">
    <div class="h vn"></div>${texts.map(t => `<div class="h">${esc(vname(t.version))}</div>`).join('')}
    ${order.map(o => [o, rows.get(o)]).map(([o, vs]) => `<div class="vn">${esc(o.split('.').slice(-1)[0])}</div>${texts.map(t => `<div class="${isGk(t) ? 'gk' : ''}" lang="${esc(t.lang)}">${own.has(`${o}|${t.version}`) ? `<sup class="bb-own">${esc(own.get(`${o}|${t.version}`))}</sup> ` : ''}${isGk(t) ? (vs[t.version] || '').split(/\s+|(?<=־)/).map(w => `<span class="w">${esc(w)}</span>`).join(' ') : esc(vs[t.version] || '')}</div>`).join('')}`).join('')}
  </div>
  <div id="wstudy"></div>
  <div class="bt-foot"><span>${texts.map(t => `${esc(vname(t.version))}: ${esc(t.licence || '')}`).join(' · ')}</span></div></section>`;
}


export async function showWord(w) {
  const el = $('#wstudy'); if (!el || !w) return;
  const mine = ++wordTurn;
  verseState({ w });
  setHTML(el, `<div class="ws"><span class="spinner"></span>${tr('Word study of {w}…', { w: `<span class="serif">${esc(w)}</span>` })}</div>`);
  let r;
  try { r = await apiCached('/api/word', { w, k: 8 }); } catch (e) { r = { error: e.message }; }
  if (mine !== wordTurn || !el.isConnected) return;
  if (r.error) { setHTML(el, `<div class="ws err">${esc(r.error)}</div>`); return; }
  const lem = r.lemmas || [];
  const head = lem.length ? lem.map(l => `<span class="ws-lemma serif" lang="${esc(l.lang)}">${esc(l.lemma)}</span>${l.strong ? ` <span class="chip">${esc(l.strong)}</span>` : ''}${l.gloss ? ` <span class="ws-gloss">${esc(l.gloss)}</span>` : ''} <span class="mute small">${tr('{c} occurrences in {p} passages · {f} forms', { c: (l.count || 0).toLocaleString(), p: (l.chunks || 0).toLocaleString(), f: l.forms_in_corpus })}</span>`).join('<br>') : `<span class="mute">${tr('No lemma known for {w}: passages match this form, accents ignored.', { w: `<span class="serif">${esc(w)}</span>` })}</span>`;
  const forms = (r.forms || []).map(f => `<a class="chip ws-form serif" href="#/search?${new URLSearchParams({ q: f.form, lemma: '0' })}" title="${tr('{c} occurrences in {p} passages: search this form only', { c: f.count, p: f.chunks })}">${esc(f.form)} <span class="mute">${esc(f.count)}</span></a>`).join('');
  const hits = (r.passages || []).map(h => {
    const href = readHref(h.book_id, h.pdf_page, h.snippet, h.line);
    return `<div class="ws-hit"><a href="${href}">${esc(h.author || '')}${h.author ? ', ' : ''}<i>${esc(h.title || '')}</i></a> <span class="mute small">${esc(h.year || tr('n.d.'))} · ${h.pdf_page ? pageLabel(h.printed_page, h.pdf_page) : tr('no page')}</span>
      <p class="hit-s">${highlight(cleanSnippet(h.snippet || ''), [w, ...(h.lemma_match || []).map(x => x.form)].join(' '))}</p>${lemmaNote(h)}</div>`;
  }).join('');
  const lq = lem[0] ? lem[0].lemma : w;
  setHTML(el, `<div class="ws" aria-label="${tr('Word study')}"><div class="ws-h"><span class="serif ws-word">${esc(w)}</span> → ${head}<span class="grow"></span><button type="button" class="btn" id="ws-close" style="height:26px;font-size:12px;padding:0 9px">${tr('Close')}</button></div>
    ${forms ? `<div class="ws-forms"><span class="label">${tr('Forms in the library')}${r.forms_total > (r.forms || []).length ? ' ' + tr('(top {n} of {t})', { n: (r.forms || []).length, t: r.forms_total }) : ''}</span> ${forms}</div>` : ''}
    ${r.note && UILANG === 'en' ? `<div class="mute small">${esc(r.note)}</div>` : ''}
    <div class="ws-hits">${hits || `<div class="mute">${tr('No passages.')}</div>`}</div>
    <div class="small"><a href="#/search?${new URLSearchParams({ q: lq })}">${tr('Search all passages for {w} →', { w: esc(lq) })}</a> <span class="mute">${esc(r.elapsed_s)} s</span></div></div>`);
  $('#ws-close').onclick = () => { wordTurn++; setHTML(el, ''); verseState({ w: '' }); };
}

export function vbook(b, pm) {
  const pages = (b.pages || []).slice(0, 4).map(pg => `<a class="chip tab" href="${readHref(b.book_id, pg.pdf_page, pg.ref ? osisLabel(pm.osis) + ' ' + pg.ref : '', pg.line)}" title="${esc(pg.ref || '')}">${pg.printed_page ? tr('p.') + ' ' + esc(pg.printed_page) : pg.pdf_page ? 'pdf ' + esc(pg.pdf_page) : tr('line') + ' ' + esc(pg.line)}</a>`).join('');
  const first = (b.pages || [])[0];
  const href = first ? readHref(b.book_id, first.pdf_page, '', first.line) : '#';
  return `<div class="card vbook"><label class="cmpck" title="${tr('Choose for Compare (2 to 4 books)')}"><input type="checkbox" data-cmp="${esc(b.book_id)}" ${CMP.ids.includes(b.book_id) ? 'checked' : ''} aria-label="${tr('Compare')} ${esc(b.author || '')}"></label><span class="t"><a class="n" href="${href}">${esc(b.author || '[anon.]')}, <i>${esc(b.title || '')}</i></a> <span class="mute small">${esc(b.year || tr('n.d.'))} · ${esc(b.lang || '')}${b.volume ? ' · vol. ' + esc(b.volume) : ''} · ${tr('{n} refs', { n: b.ref_hits })}</span></span><span class="pp">${pages}</span></div>`;
}

export function byGenre(books, pm) {
  if (!books.length) return `<div class="card empty">${tr('No book in the library cites this passage.')}</div>`;
  const order = ['exegetical', "translator's handbook", 'patristic', 'background', 'homiletic', 'devotional', 'study', 'thesis', 'other'];
  const g = new Map();
  for (const b of books) { const k = (b.genre || []).find(x => x !== 'bible text') || 'other'; if (!g.has(k)) g.set(k, []); g.get(k).push(b); }
  const groups = [...g.entries()].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
  const col = gs => gs.map(([k, bs]) => `<div class="vgroup"><h2>${esc(tr(k))} · ${bs.length}</h2>${bs.map(b => vbook(b, pm)).join('')}</div>`).join('');
  return `<div class="vbooks"><div style="display:flex;flex-direction:column;gap:16px">${col(groups.slice(0, 1))}</div><div style="display:flex;flex-direction:column;gap:16px">${col(groups.slice(1))}</div></div>`;
}
export function byYear(books, pm) {
  const yr = b => parseInt(String(b.year || '').match(/\d{4}/)?.[0] || '0', 10);
  const dated = books.filter(b => yr(b)).sort((a, b) => yr(a) - yr(b));
  if (!dated.length) return `<div class="card empty">${tr('No dated books.')}</div>`;
  const lo = Math.min(...dated.map(yr)), hi = Math.max(...dated.map(yr)), span = Math.max(1, hi - lo);
  const ticks = [lo, Math.round(lo + span / 2), hi];
  const tl = `<div class="card" style="padding:14px 16px 4px"><strong class="small">${tr('Timeline · {n} dated books', { n: dated.length })}</strong><div class="timeline" role="img" aria-label="${tr('Books from {a} to {b}', { a: lo, b: hi })}"><div class="axis"></div>
    ${dated.map(b => `<a class="pt ${genreClass(((b.genre || [])[0]) || '')}" style="left:${((yr(b) - lo) / span * 100).toFixed(2)}%" href="${b.pages && b.pages[0] ? readHref(b.book_id, b.pages[0].pdf_page, '', b.pages[0].line) : '#'}" title="${esc(b.author || '')}, ${esc(b.title || '')} (${yr(b)})" aria-label="${esc(b.author || '')} ${yr(b)}"></a>`).join('')}
    ${ticks.map(t => `<span class="tick" style="left:${((t - lo) / span * 100)}%">${t}</span>`).join('')}</div></div>`;
  return tl + `<div style="display:flex;flex-direction:column;gap:6px;margin-top:14px">${dated.map(b => vbook(b, pm)).join('')}</div>`;
}
