/* Ask Biblica panel: the page preview a citation chip opens (outside the Search workspace). */

/* the model sometimes gives neighbouring printed pages one pdf page (the search chunk's first
   page): "p. 333" and "p. 334" both @349. Trust the printed page in the label and move by the
   difference, once, when the cited pdf page prints another number. */
import { api } from '../api.js';
import { md } from './markdown.js';
import { full, layout, setPreview } from './panel.js';
import { S } from './store.js';
import { t } from './strings.js';
import { $, esc, toQuery } from '../dom.js';
import { readHref } from '../text.js';

export async function fixPdf(p) {
  if (!p.pdf) return p;
  let r; try { r = await api('/api/read', { book: p.book, pdf: p.pdf }); } catch { return p; }
  const pg = (r.pages || [])[0];
  if (!pg || !/^\d+$/.test(String(pg.printed_page || ''))) return p;
  const want = ([...String(p.label || '').matchAll(/\bpp?\.\s*(\d+)/g)].pop() || [])[1];
  const d = want ? +want - +pg.printed_page : 0;
  return d && Math.abs(d) <= 40 ? { ...p, pdf: p.pdf + d, cited: p.pdf + d, fixed: true } : { ...p, fixed: true };
}

/* ---------- PDF preview ---------- */
export function openPreview(p) {
  S.preview = p;
  if (!S.previewOn) setPreview(true); else { layout(); renderPreview(); }
}

export async function renderPreview() {
  const pane = $('#chat-preview'); if (!pane) return;
  if (!S.previewOn || (!full() && !S.preview)) { pane.innerHTML = ''; return; }
  const p = S.preview;
  if (!p) { pane.innerHTML = `<div class="empty small">${esc(t('pickCite'))}</div>`; return; }
  pane.innerHTML = `<div class="pv-head"><div class="pv-label">${esc(p.label || '')}</div><button type="button" class="btn sm" id="pv-close" title="${esc(t('hide'))}">×</button></div><div class="empty"><span class="spinner"></span>${esc(t('loading'))}</div>`;
  $('#pv-close').onclick = () => setPreview(false);
  let r;
  const hl = p.pdf && p.pdf === p.cited ? p.hl : '';
  try { r = await api('/api/read', { book: p.book, pdf: p.pdf, line: p.pdf ? null : p.line, hl }); }
  catch (e) { if (S.preview === p) $('.empty', pane).outerHTML = `<div class="empty err">${esc(e.message)}</div>`; return; }
  if (S.preview !== p || !$('#chat-preview')) return;
  const m = r.meta || r.book || {};
  const pg = (r.pages || [])[0];
  // The model sometimes gives neighbouring printed pages one pdf page (the search chunk's
  // first page): "p. 333" and "p. 334" both @349. Trust the printed page in the label and
  // move by the difference, once, when the cited pdf page prints another number.
  if (!p.fixed && p.pdf && p.pdf === p.cited && pg && /^\d+$/.test(String(pg.printed_page || ''))) {
    const want = ([...String(p.label || '').matchAll(/\bpp?\.\s*(\d+)/g)].pop() || [])[1];
    const d = want ? +want - +pg.printed_page : 0;
    if (d && Math.abs(d) <= 40) { S.preview = { ...p, pdf: p.pdf + d, cited: p.pdf + d, fixed: true }; return renderPreview(); }
  }
  const title =`${m.author ? esc(m.author) + ', ' : ''}<i>${esc(m.title || '')}</i>${m.year ? ' (' + esc(m.year) + ')' : ''}`;
  const hasPdf = !r.pageless && m.has_pdf && pg && pg.pdf_page;
  const where = pg ? `${pg.printed_page ? t('page') + ' ' + esc(pg.printed_page) + ' · ' : ''}${t('pdf')} ${esc(pg.pdf_page)}` : '';
  const rh = readHref(p.book, pg ? pg.pdf_page : null, hl, p.line);
  pane.innerHTML = `<div class="pv-head"><div class="pv-label">${title}<div class="small mute">${where}</div></div><button type="button" class="btn sm" id="pv-close" title="${esc(t('hide'))}">×</button></div>
    <div class="pv-tools">
      <button type="button" class="btn sm" id="pv-prev" ${r.prev ? '' : 'disabled'}>${esc(t('prev'))}</button>
      <button type="button" class="btn sm" id="pv-next" ${r.next ? '' : 'disabled'}>${esc(t('next'))}</button>
      <span class="grow"></span>
      <a class="btn sm" id="pv-open" href="${rh}">${esc(t('openReader'))}</a>
      ${hasPdf ? `<a class="btn sm" href="/api/pdf?${new URLSearchParams({ book: p.book })}#page=${pg.pdf_page}" target="_blank" rel="noopener">${esc(t('openPdf'))}</a>` : ''}
    </div>
    ${hasPdf ? `<div class="pdfwrap noblocks" id="pv-wrap"><div class="pdfload" id="pv-load"><span class="spinner"></span>${esc(t('loading'))}</div><img id="pv-img" alt="PDF ${esc(pg.pdf_page)}" hidden></div><div class="small mute" id="pv-note"></div>`
      : `<div class="small mute">${esc(t('noPdf'))}</div><div class="pv-text serif">${md((pg && pg.markdown) || r.markdown || (r.chunks || []).map(c => c.markdown).join('\n\n') || '')}</div>`}`;
  $('#pv-close').onclick = () => setPreview(false);
  const go = pdf => { S.preview = { ...p, pdf }; renderPreview(); };
  $('#pv-prev').onclick = () => r.prev && go(r.prev);
  $('#pv-next').onclick = () => r.next && go(r.next);
  if (r.pageless) {
    $('#pv-prev').disabled = !r.prev_line; $('#pv-next').disabled = !r.next_line;
    $('#pv-prev').onclick = () => r.prev_line && (S.preview = { ...p, line: r.prev_line }, renderPreview());
    $('#pv-next').onclick = () => r.next_line && (S.preview = { ...p, line: r.next_line }, renderPreview());
  }
  if (hasPdf) loadImage(p, r, pg.pdf_page);
}

export async function loadImage(p, r, pdf) {
  const img = /** @type {HTMLImageElement} */ (document.getElementById('pv-img')), wrap = $('#pv-wrap'), note = $('#pv-note');
  const alive = () => document.getElementById('pv-img') === img && S.preview === p;
  for (let i = 0; i < 1500 && alive(); i++) {
    let st; try { st = await api('/api/pdf_state', { book: p.book }); } catch (e) { st = { state: 'none', reason: e.message }; }
    if (!alive()) return;
    if (st.state === 'downloading') {
      const pc = st.total ? Math.round(100 * st.done / st.total) : 0;
      $('#pv-load').innerHTML = `<div class="bar"><i style="width:${pc}%"></i></div>`;
      await new Promise(res => setTimeout(res, 400)); continue;
    }
    if (st.state === 'none') { $('#pv-load').innerHTML = `<div class="err">${esc(st.error || st.reason || 'no PDF')}</div>`; return; }
    break;
  }
  if (!alive()) return;
  img.onerror = () => { wrap.innerHTML = `<div class="empty err">The PDF page could not be shown.</div>`; };
  img.onload = () => {
    img.hidden = false; const ld = $('#pv-load'); if (ld) ld.remove();
    const g = r.geometry, blocks = (r.blocks || []).filter(b => b.bbox), hl = new Set(r.hl_blocks || []);
    if (!g || !blocks.length) { note.textContent = t('noBox'); return; }
    const ar = img.naturalWidth / img.naturalHeight, gar = g.width / g.height;
    if (g.rotation || Math.abs(ar - gar) / gar > 0.03) { note.textContent = t('noBox'); return; }
    for (const b of blocks) {
      if (!hl.has(b.id)) continue;
      const [x0, y0, x1, y1] = b.bbox, d = document.createElement('div');
      d.className = 'bb hl';
      Object.assign(d.style, { left: (x0 / g.width * 100) + '%', top: (y0 / g.height * 100) + '%', width: ((x1 - x0) / g.width * 100) + '%', height: ((y1 - y0) / g.height * 100) + '%' });
      wrap.appendChild(d);
    }
    const h = $('.bb.hl', wrap);
    note.textContent = h ? t('boxOk') : '';
    if (h) h.scrollIntoView({ block: 'center', behavior: 'smooth' });
  };
  img.src = '/api/page.png?' + toQuery({ book: p.book, pdf, w: 1000 });
}
