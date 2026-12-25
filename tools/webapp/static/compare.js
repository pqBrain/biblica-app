/* Verse workspace, Compare tab (decision 0027): 2 to 4 books side by side on the passage. */
import { apiCached } from './api.js';
import { $, $$, closest, esc } from './dom.js';
import { tr } from './i18n.js';
import { SCROLL, restoreScroll } from './state.js';
import { LANG, osisLabel, pageLabel, readHref } from './text.js';
import { CMP, VERSE, verseState } from './verse.js';

import { setHTML } from './html.js';
export async function drawCompare(ref, books, pm) {
  const el = $('#vlist'), mine = VERSE.draw;     // another tab or passage drawn meanwhile: drop the answer
  if (CMP.ids.length < 2) {
    setHTML(el, `<div class="card empty">${tr('Tick 2 to 4 books in {a} or {b} (the box before each title), then come back here to read their passages on {ref} side by side.', { a: `<a href="#" data-goto="genre">${tr('Books by genre')}</a>`, b: `<a href="#" data-goto="year">${tr('By year')}</a>`, ref: esc(osisLabel(pm.osis)) })}${CMP.ids.length ? `<br><br>${tr('Chosen:')} ${CMP.ids.length}` : ''}</div>`);
    $$('[data-goto]', el).forEach(a => a.onclick = e => { e.preventDefault(); VERSE.setTab(a.dataset.goto); });
    restoreScroll();
    return;
  }
  setHTML(el, `<div class="card empty"><span class="spinner"></span>${tr('Loading {n} books…', { n: CMP.ids.length })}</div>`);
  let r;
  const pin = Object.entries(CMP.pins).filter(([b]) => CMP.ids.includes(b)).map(([b, c]) => `${b}:${c}`).join(',');
  try { r = await apiCached('/api/compare', { ref, books: CMP.ids.join(','), pin }); }
  catch (e) {
    if (mine !== VERSE.draw || !el.isConnected) return;
    SCROLL.locked = false; setHTML(el, `<div class="card empty err">${esc(e.message)}</div>`); return;
  }
  if (mine !== VERSE.draw || !el.isConnected) return;
  setHTML(el, `<div class="cmp" style="grid-template-columns:repeat(${r.books.length}, minmax(260px, 1fr))">${r.books.map(b => compareCol(b, pm)).join('')}</div>
    <p class="small mute">${tr('The passages of each book that cite or comment {ref} (verse index), best first, shown in reading order; bibliography and index pages are left out.', { ref: esc(osisLabel(pm.osis)) })}</p>`);
  restoreScroll();
}
export function compareCol(b, pm) {
  if (b.error) return `<section class="card cmp-col"><p class="err">${esc(b.error)}</p></section>`;
  const head = `<header class="cmp-h"><div class="serif" style="font-weight:700;font-size:16px">${esc(b.author || '[anon.]')}, <i>${esc(b.title || '')}</i></div>
    <div class="small mute">${esc(b.year || tr('n.d.'))} · ${esc(tr(LANG[b.lang] || b.lang || ''))}${b.volume ? ' · vol. ' + esc(b.volume) : ''} · ${tr('{n} passages cite it', { n: b.n_citing_chunks })}</div>
    <button type="button" class="reset small" data-uncmp="${esc(b.book_id)}">${tr('Remove')}</button></header>`;
  if (!b.passages.length) return `<section class="card cmp-col">${head}<p class="mute small">${tr('No passage of this book cites {ref} outside its bibliography and index.', { ref: esc(osisLabel(pm.osis)) })}</p></section>`;
  return `<section class="card cmp-col">${head}${b.passages.map(ps => {
    const hl = ps.text.slice(0, 300);
    const href = readHref(b.book_id, ps.pdf_page, hl, ps.line);
    return `<article class="cmp-p${ps.pinned ? ' pinned' : ''}">${ps.pinned ? `<span class="small" style="color:var(--acc-ink);font-weight:600">${tr('Chosen in Positions')}</span>` : ''}
      <div class="hit-f"><span class="tab">${ps.pdf_page ? pageLabel(ps.printed_page, ps.pdf_page) : `<span style="color:var(--warn);font-weight:600">${tr('no page numbers')}</span>`}</span>
        ${(ps.cited || []).slice(0, 3).map(c => `<span class="chip">${esc(c.replace(/\s+/g, ' '))}</span>`).join('')}</div>
      <p class="hit-s cmp-t">${markCited(ps.text, ps.cited)}</p>
      <div class="hit-f"><span class="grow"></span><button type="button" class="btn" style="height:26px;font-size:12px;padding:0 9px" data-cite="${esc(b.book_id)}|${esc(ps.printed_page || '')}|${esc(ps.pdf_page || '')}">${tr('Cite')}</button>
        <a class="open" href="${href}">${tr('Open in Reader')}</a></div></article>`;
  }).join('')}</section>`;
}
/* mark the references to the range inside a compared passage */
export function markCited(text, cited) {
  let h = esc(text);
  for (const c of [...new Set(cited || [])].filter(x => x.length >= 3).sort((a, b) => b.length - a.length)) {
    const e = esc(c.replace(/\s+/g, ' '));
    h = h.split(e).join(`<mark>${e}</mark>`);
  }
  return h;
}
document.addEventListener('click', e => {
  const u = closest(e, '[data-uncmp]'); if (!u) return;
  CMP.ids = CMP.ids.filter(x => x !== u.dataset.uncmp);
  delete CMP.pins[u.dataset.uncmp];
  verseState({ cmp: CMP.ids.join(','), pin: pinParam() });
  const t = $('#cmp-tab'); if (t) t.textContent = cmpLabel();
  if (VERSE.setTab) VERSE.setTab('compare');
});

export function cmpLabel() { return tr('Compare · {n} chosen', { n: CMP.ids.length }); }
export function pinParam() { return Object.entries(CMP.pins).map(([b, c]) => `${b}:${c}`).join(','); }
