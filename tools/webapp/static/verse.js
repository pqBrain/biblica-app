/* ---------- Verse workspace ---------- */
import { apiCached } from './api.js';
import { cmpLabel, drawCompare, pinParam } from './compare.js';
import { $, $$, closest, esc, toast, view } from './dom.js';
import { UILANG, tr } from './i18n.js';
import { drawPositions } from './positions.js';
import { SCROLL, restoreScroll } from './state.js';
import { LANG, cleanSnippet, cleanWord, genreClass, highlight, lemmaNote, osisLabel, pageLabel, readHref } from './text.js';
import { narrow } from './workspace.js';

export const VERSION_ORDER = ['sblgnt', 'lxx_brenton', 'wlc', 'vulgate_clementine', 'kjv', 'asv', 'douay_rheims'];
export const CMP = { ref: '', ids: [], pins: {} };  // books chosen for Compare (and passages pinned from Positions)
export const VERSE = {};
/* keep tab and chosen books in the URL without re-rendering the workspace */
export function verseState(o) {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  for (const [k, v] of Object.entries(o)) { if (v) q.set(k, v); else q.delete(k); }
  history.replaceState(null, '', '#/verse?' + q);
}
export async function Verse(p) {
  const ref = p.ref || '';
  if (p.cmp !== undefined || CMP.ref !== ref) {
    CMP.ids = (p.cmp || '').split(',').filter(Boolean).slice(0, 4);
    CMP.pins = Object.fromEntries((p.pin || '').split(',').filter(x => x.includes(':')).map(x => x.split(':')));
  }
  CMP.ref = ref;
  view.innerHTML = `
  <form class="vhead" id="vf"><label for="vref" class="label" style="position:absolute;left:-9999px">${tr('Passage')}</label>
    <input id="vref" type="text" value="${esc(ref ? osisLabel(ref.includes('.') ? ref : '') || ref : '')}" placeholder="Mc 4,26-29">
    <button class="btn primary">${tr('Open')}</button>
    <h1 id="vtitle">${ref ? esc(osisLabel(ref) || ref) : tr('Verse workspace')}</h1><span class="mute" id="vsub"></span>
  </form>
  <div id="vbody">${ref ? `<div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div>` : `<div class="card empty">${tr('Type a verse or a pericope (any style: {ex}) to see the Greek, Latin and English texts side by side and every book that discusses it.', { ex: '<code>Mc 4,26-29</code>, <code>Mt 5:3-12</code>' })}</div>`}</div>`;
  $('#vf').onsubmit = e => { e.preventDefault(); const v = $('#vref').value.trim(); if (v) location.hash = '#/verse?ref=' + encodeURIComponent(v); };
  if (!ref) { restoreScroll(); if (!narrow()) $('#vref').focus(); return; }
  const versions = p.versions || '';
  let bt, pm;
  try {
    [bt, pm] = await Promise.all([apiCached('/api/bible_text', { ref, versions }).catch(e => ({ error: e.message })), apiCached('/api/passage_map', { ref })]);
  } catch (e) { SCROLL.locked = false; $('#vbody').innerHTML = `<div class="card empty err">${esc(e.message)}</div>`; return; }
  if (!$('#vbody')) return;
  $('#vtitle').textContent = osisLabel(pm.osis) || ref;
  if (!$('#vref').value || $('#vref').value === ref) $('#vref').value = osisLabel(pm.osis);
  const withRefs = (pm.books || []).filter(b => b.ref_hits > 0);
  $('#vsub').textContent = tr('{n} books cite or comment it', { n: withRefs.length }) + (pm.truncated ? ' ' + tr('(first 200)') : '');
  $('#vbody').innerHTML = `${bibleGrid(bt, pm, p)}
    <div class="vtabs" role="tablist"><button type="button" role="tab" data-t="genre" aria-selected="${!['year', 'compare', 'positions'].includes(p.tab)}">${tr('Books by genre')} · ${withRefs.length}</button><button type="button" role="tab" data-t="year" aria-selected="${p.tab === 'year'}">${tr('By year')}</button><button type="button" role="tab" data-t="compare" aria-selected="${p.tab === 'compare'}" id="cmp-tab">${cmpLabel()}</button><button type="button" role="tab" data-t="positions" aria-selected="${p.tab === 'positions'}">${tr('Positions')}</button>
      <span class="grow"></span><a class="small" href="#/search?q=${encodeURIComponent(osisLabel(pm.osis))}">${tr('Search all passages →')}</a></div>
    <div id="vlist"></div>`;
  const draw = tab => {
    if (tab === 'compare') return drawCompare(ref, withRefs, pm);
    if (tab === 'positions') return drawPositions(ref, pm);
    $('#vlist').innerHTML = tab === 'year' ? byYear(withRefs, pm) : byGenre(withRefs, pm);
    restoreScroll();
  };
  const setTab = tab => {
    $$('[data-t]', $('#vbody')).forEach(x => x.setAttribute('aria-selected', String(x.dataset.t === tab)));
    verseState({ tab: tab === 'genre' ? '' : tab }); draw(tab);
  };
  VERSE.setTab = setTab;
  draw(p.tab);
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
  $$('[data-ver]', $('#vbody')).forEach(c => c.onchange = () => {
    const vs = [...$$('[data-ver]:checked', $('#vbody'))].map(x => x.value);
    location.hash = '#/verse?' + new URLSearchParams({ ref, versions: vs.join(',') });
  });
}

export function bibleGrid(bt, pm, p) {
  if (!bt || bt.error || bt.status === 'not_available' || !bt.texts) return `<div class="card empty small">${esc(bt?.note || bt?.error || tr('Bible text not found for this reference.'))}</div>`;
  const texts = bt.texts;
  const rows = new Map();
  for (const t of texts) for (const v of t.verses) {
    const key = v.osis; if (!rows.has(key)) rows.set(key, {});
    rows.get(key)[t.version] = (rows.get(key)[t.version] || '') + (rows.get(key)[t.version] ? ' ' : '') + v.text;
  }
  const cols = texts.length;
  const vers = [...(bt.available_versions || [])].sort((a, b) => VERSION_ORDER.indexOf(a) - VERSION_ORDER.indexOf(b));
  const shown = new Set(texts.map(t => t.version));
  const isGk = t => t.lang === 'grc' || t.lang === 'hbo';
  return `<section class="card bt" aria-label="${tr('Bible texts')}"><div class="bt-grid" style="grid-template-columns:52px repeat(${cols}, minmax(200px, 1fr))">
    <div class="h vn"></div>${texts.map(t => `<div class="h">${esc(tr(LANG[t.lang] || t.lang))} · ${esc(t.name)}${isGk(t) ? ` <span style="font-weight:400">${tr('(click a word for its lemma and passages)')}</span>` : ''}</div>`).join('')}
    ${[...rows.entries()].map(([o, vs]) => `<div class="vn">${esc(o.split('.').slice(-1)[0])}</div>${texts.map(t => `<div class="${isGk(t) ? 'gk' : ''}" lang="${esc(t.lang)}">${isGk(t) ? (vs[t.version] || '').split(/\s+|(?<=־)/).map(w => `<span class="w">${esc(w)}</span>`).join(' ') : esc(vs[t.version] || '')}</div>`).join('')}`).join('')}
  </div>
  <div id="wstudy"></div>
  <div class="bt-foot">${tr('Versions:')} ${vers.map(v => `<label class="ck" style="display:inline-flex;gap:4px"><input type="checkbox" data-ver value="${esc(v)}" ${shown.has(v) ? 'checked' : ''}>${esc(v)}</label>`).join(' ')}
    <span class="grow"></span><span>${texts.map(t => `${esc(t.name)}: ${esc(t.licence || '')}`).join(' · ')}</span></div></section>`;
}


export async function showWord(w) {
  const el = $('#wstudy'); if (!el || !w) return;
  verseState({ w });
  el.innerHTML = `<div class="ws"><span class="spinner"></span>${tr('Word study of {w}…', { w: `<span class="serif">${esc(w)}</span>` })}</div>`;
  let r;
  try { r = await apiCached('/api/word', { w, k: 8 }); } catch (e) { el.innerHTML = `<div class="ws err">${esc(e.message)}</div>`; return; }
  if (r.error) { el.innerHTML = `<div class="ws err">${esc(r.error)}</div>`; return; }
  const lem = r.lemmas || [];
  const head = lem.length ? lem.map(l => `<span class="ws-lemma serif" lang="${esc(l.lang)}">${esc(l.lemma)}</span>${l.strong ? ` <span class="chip">${esc(l.strong)}</span>` : ''}${l.gloss ? ` <span class="ws-gloss">${esc(l.gloss)}</span>` : ''} <span class="mute small">${tr('{c} occurrences in {p} passages · {f} forms', { c: (l.count || 0).toLocaleString(), p: (l.chunks || 0).toLocaleString(), f: l.forms_in_corpus })}</span>`).join('<br>') : `<span class="mute">${tr('No lemma known for {w}: passages match this form, accents ignored.', { w: `<span class="serif">${esc(w)}</span>` })}</span>`;
  const forms = (r.forms || []).map(f => `<a class="chip ws-form serif" href="#/search?${new URLSearchParams({ q: f.form, lemma: '0' })}" title="${tr('{c} occurrences in {p} passages: search this form only', { c: f.count, p: f.chunks })}">${esc(f.form)} <span class="mute">${esc(f.count)}</span></a>`).join('');
  const hits = (r.passages || []).map(h => {
    const href = readHref(h.book_id, h.pdf_page, h.snippet, h.line);
    return `<div class="ws-hit"><a href="${href}">${esc(h.author || '')}${h.author ? ', ' : ''}<i>${esc(h.title || '')}</i></a> <span class="mute small">${esc(h.year || tr('n.d.'))} · ${h.pdf_page ? pageLabel(h.printed_page, h.pdf_page) : tr('no page')}</span>
      <p class="hit-s">${highlight(cleanSnippet(h.snippet || ''), [w, ...(h.lemma_match || []).map(x => x.form)].join(' '))}</p>${lemmaNote(h)}</div>`;
  }).join('');
  const lq = lem[0] ? lem[0].lemma : w;
  el.innerHTML = `<div class="ws" aria-label="${tr('Word study')}"><div class="ws-h"><span class="serif ws-word">${esc(w)}</span> → ${head}<span class="grow"></span><button type="button" class="btn" id="ws-close" style="height:26px;font-size:12px;padding:0 9px">${tr('Close')}</button></div>
    ${forms ? `<div class="ws-forms"><span class="label">${tr('Forms in the library')}${r.forms_total > (r.forms || []).length ? ' ' + tr('(top {n} of {t})', { n: (r.forms || []).length, t: r.forms_total }) : ''}</span> ${forms}</div>` : ''}
    ${r.note && UILANG === 'en' ? `<div class="mute small">${esc(r.note)}</div>` : ''}
    <div class="ws-hits">${hits || `<div class="mute">${tr('No passages.')}</div>`}</div>
    <div class="small"><a href="#/search?${new URLSearchParams({ q: lq })}">${tr('Search all passages for {w} →', { w: esc(lq) })}</a> <span class="mute">${esc(r.elapsed_s)} s</span></div></div>`;
  $('#ws-close').onclick = () => { el.innerHTML = ''; verseState({ w: '' }); };
}

export function vbook(b, pm) {
  const pages = (b.pages || []).slice(0, 4).map(pg => `<a class="chip tab" href="${readHref(b.book_id, pg.pdf_page, pg.ref ? osisLabel(pm.osis) + ' ' + pg.ref : '', pg.line)}" title="${esc(pg.ref || '')}">${pg.printed_page ? tr('p.') + ' ' + esc(pg.printed_page) : pg.pdf_page ? 'pdf ' + esc(pg.pdf_page) : tr('line') + ' ' + esc(pg.line)}</a>`).join('');
  const first = (b.pages || [])[0];
  const href = first ? readHref(b.book_id, first.pdf_page, '', first.line) : '#';
  return `<div class="card vbook"><label class="cmpck" title="${tr('Choose for Compare (2 to 4 books)')}"><input type="checkbox" data-cmp="${esc(b.book_id)}" ${CMP.ids.includes(b.book_id) ? 'checked' : ''} aria-label="${tr('Compare')} ${esc(b.author || '')}"></label><span class="t"><a class="n" href="${href}">${esc(b.author || '[anon.]')}, <i>${esc(b.title || '')}</i></a> <span class="mute small">${esc(b.year || tr('n.d.'))} · ${esc(b.lang || '')}${b.volume ? ' · vol. ' + esc(b.volume) : ''} · ${tr('{n} refs', { n: b.ref_hits })}</span></span><span class="pp">${pages}</span></div>`;
}

export function byGenre(books, pm) {
  if (!books.length) return `<div class="card empty">${tr('No book in the library cites this passage.')}</div>`;
  const order = ['exegetical', "translator's handbook", 'patristic', 'background', 'homiletic', 'devotional', 'other'];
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
