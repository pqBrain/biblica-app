/* ---------- Positions: one best passage per author for a claim on this passage ---------- */
import { apiCached } from './api.js';
import { cmpLabel, pinParam } from './compare.js';
import { $, $$, esc, toast } from './dom.js';
import { UILANG, tr } from './i18n.js';
import { SCROLL, restoreScroll } from './state.js';
import { LANG, cleanSnippet, genreChips, highlight, osisLabel, pageLabel, readHref, refLabel } from './text.js';
import { CMP, VERSE, verseState } from './verse.js';

export const POS = { claim: '', k: '8', r: null, ref: '' };
export function drawPositions(ref, pm) {
  const el = $('#vlist');
  if (POS.ref !== ref) { POS.r = null; POS.ref = ref; }
  const q0 = new URLSearchParams(location.hash.split('?')[1] || '');
  if (q0.get('claim')) POS.claim = q0.get('claim');          // the URL wins (Back, reload, bookmark)
  if (q0.get('k')) POS.k = q0.get('k');
  if (POS.r && (POS.rkey !== POS.claim + '|' + POS.k)) POS.r = null;
  el.innerHTML = `<form class="card pos-form" id="pos-f">
      <label for="pos-claim" class="label">${tr('Claim or idea on {ref}', { ref: esc(osisLabel(pm.osis)) })}</label>
      <div class="qbar"><input id="pos-claim" type="search" value="${esc(POS.claim)}" placeholder="${tr("e.g. the seed grows by itself, without the farmer's work")}" aria-label="${tr('Claim')}">
        <select id="pos-k" aria-label="${tr('Authors')}">${[5, 8, 12].map(n => `<option value="${n}">${tr('{n} authors', { n })}</option>`).join('')}</select>
        <button class="btn primary">${tr('Find positions')}</button></div>
      <p class="small mute" style="margin:0">${tr('One passage per author: first those that comment this passage, then those that cite it, then citations in passing; passages from outside the range only when too few authors treat it (each is marked). The rank is relevance to the claim, not agreement: read each passage to see who holds, qualifies or rejects it. For a classified answer (agree / disagree / different reading), use Ask.')}</p>
    </form><div id="pos-out"></div>`;
  $('#pos-k').value = POS.k;
  $('#pos-f').onsubmit = e => { e.preventDefault(); POS.claim = $('#pos-claim').value.trim(); POS.k = $('#pos-k').value; verseState({ claim: POS.claim, k: POS.k === '8' ? '' : POS.k }); runPositions(ref, pm); };
  if (POS.r) renderPositions(POS.r, pm); else if (POS.claim) runPositions(ref, pm); else { restoreScroll(); $('#pos-claim').focus(); }
}
export let posSeq = 0;
export async function runPositions(ref, pm) {
  const my = ++posSeq, out = $('#pos-out');
  if (!POS.claim) { out.innerHTML = ''; return; }
  out.innerHTML = `<div class="card empty"><span class="spinner"></span>${tr('Finding one passage per author…')}</div>`;
  try {
    const r = await apiCached('/api/positions', { claim: POS.claim, ref, k_authors: POS.k });
    if (my !== posSeq || !$('#pos-out')) return;
    POS.r = r; POS.rkey = POS.claim + '|' + POS.k; renderPositions(r, pm);
  } catch (e) {
    if (my !== posSeq || !$('#pos-out')) return;
    if (e.status === 503) { out.innerHTML = `<div class="card empty"><span class="spinner"></span>${tr('Loading the search models…')}</div>`; setTimeout(() => my === posSeq && runPositions(ref, pm), 2000); return; }
    out.innerHTML = `<div class="card empty err">${esc(e.message)}</div>`;
  }
}
export function rangeChip(p) {
  if (p.in_range === undefined) return '';
  const t = { 'comments': ['ok', 'comments this passage'], 'cites': ['', 'cites it'], 'cites in passing': ['weak', 'cites it in passing'], 'outside the range': ['warn', 'outside the range'] }[p.range_match] || ['', p.range_match];
  t[1] = tr(t[1] || '');
  const tip = p.range_match === 'outside the range' ? tr('Added because too few authors cite or comment this range') : `${tr('Matched:')} ${(p.range_refs || []).map(refLabel).join(', ') || (p.passage ? refLabel(p.passage) : '')}`;
  return `<span class="chip ${t[0]}" title="${esc(tip)}">${esc(t[1])}</span>`;
}
export function renderPositions(r, pm) {
  const out = $('#pos-out'); if (!out) return;
  const ps = r.positions || [];
  if (!ps.length) { SCROLL.locked = false; out.innerHTML = `<div class="card empty">${tr('Not found in the library: no passage citing {ref} matches this claim. Try other words or another language.', { ref: esc(osisLabel(pm.osis)) })}</div>`; return; }
  out.innerHTML = `<div class="rbar"><p style="margin:0"><strong>${tr('{n} authors', { n: ps.length })}</strong> · ${esc(r.elapsed_s)} s</p>
      <button type="button" class="btn primary" id="pos-cmp">${tr('Compare chosen ({n}) →', { n: CMP.ids.length })}</button></div>
    <div class="results">${ps.map(p => {
      const href = readHref(p.book_id, p.pdf_page, p.snippet, p.line);
      const chosen = CMP.ids.includes(p.book_id);
      return `<article class="card hit">
        <div class="hit-h"><span class="chip acc tab">#${esc(p.rank)}</span><a class="hit-t" href="${href}">${esc(p.author || '[anon.]')}, <i>${esc(p.full_title || p.title || '')}</i></a><span class="chip">${esc(p.year || tr('n.d.'))}</span>${genreChips(p.genre)}${rangeChip(p)}</div>
        <p class="hit-s">${highlight(cleanSnippet(p.snippet), POS.claim)}</p>
        <div class="hit-f"><span class="tab">${p.pdf_page ? pageLabel(p.printed_page, p.pdf_page) : `<span style="color:var(--warn);font-weight:600">${tr('no page numbers (DOCX)')}</span>`}</span>
          <span>${esc(tr(LANG[p.lang] || p.lang || ''))}</span>
          <span class="refs">${p.passage ? `<a class="ref" href="#/verse?ref=${encodeURIComponent(p.passage)}" title="${tr('The pericope this passage comments')}">${tr('on {ref}', { ref: esc(refLabel(p.passage)) })}</a>` : ''}${[...new Set([...(p.range_refs || []), ...(p.refs || [])])].slice(0, 4).map(o => `<a class="ref" href="#/verse?ref=${encodeURIComponent(o)}">${esc(refLabel(o))}</a>`).join('')}</span>
          <span class="grow"></span>
          <label class="ck small" style="display:inline-flex;gap:4px;align-items:center"><input type="checkbox" data-pos-cmp="${esc(p.book_id)}" data-chunk="${esc(p.id)}" ${chosen ? 'checked' : ''}> ${tr('Compare')}</label>
          <button type="button" class="btn" style="height:26px;font-size:12px;padding:0 9px" data-cite="${esc(p.book_id)}|${esc(p.printed_page || '')}|${esc(p.pdf_page || '')}">${tr('Cite')}</button>
          <a class="open" href="${href}">${tr('Open')}</a></div></article>`;
    }).join('')}</div>
    <p class="small mute">${UILANG === 'en' ? esc(r.note || '') : ''}</p>`;
  $$('[data-pos-cmp]', out).forEach(c => c.onchange = () => {
    const id = c.dataset.posCmp;
    if (c.checked) {
      if (!CMP.ids.includes(id)) {
        if (CMP.ids.length >= 4) { c.checked = false; toast(tr('Compare takes at most 4 books')); return; }
        CMP.ids.push(id);
      }
      CMP.pins[id] = c.dataset.chunk;
    } else { CMP.ids = CMP.ids.filter(x => x !== id); delete CMP.pins[id]; }
    verseState({ cmp: CMP.ids.join(','), pin: pinParam() });
    $('#cmp-tab').textContent = cmpLabel();
    $('#pos-cmp').textContent = tr('Compare chosen ({n}) →', { n: CMP.ids.length });
  });
  $('#pos-cmp').onclick = () => VERSE.setTab('compare');
  restoreScroll();
}
