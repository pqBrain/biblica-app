/* ---------- P8.9b: a file Biblica AI made, read in the Reader ----------
   #/ask?file=<id> (or #/search?…&file=<id>, #/read?file=<id>) shows a file the chat made in the
   middle pane, like a book: its title, version and format, the content drawn from the markdown
   the model wrote (slides as cards, tables as tables, citation chips that open their page), and
   a download button. The chat sees the open file in the reading journey, so "shorten slide 3"
   makes a new version, which opens here in its place. */
import { api } from './api.js';
import { noteDoc } from './chat/journey.js';
import { fixPdf } from './chat/panel.js';
import { md } from './chat/markdown.js';
import { $, $$, closest, esc } from './dom.js';
import { tr } from './i18n.js';
import { applyLayout } from './layout.js';
import { READER } from './pdfview.js';
import { ICON, readerKeys } from './reader.js';
import { BiblicaApp, WS, wsHref } from './workspace.js';

import { setHTML } from './html.js';
const FMT = /** @type {Record<string, string>} */ ({ pdf: 'PDF', docx: 'Word', xlsx: 'Excel', pptx: 'PowerPoint', html: 'HTML' });
const I_DL = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3.5v9m0 0-3.5-3.5M10 12.5l3.5-3.5M4 15.5h12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';

function head(/** @type {any} */ m) {
  return `<div class="rd-head">
    <div class="rd-title">${m ? `<span class="serif"><b>${esc(m.title || m.name || '')}</b></span> <span class="mute small">${esc([FMT[m.format] || m.format, m.version > 1 ? tr('version {n}', { n: m.version }) : '', new Date((m.t || 0) * 1000).toLocaleDateString()].filter(Boolean).join(' · '))}</span>` : `<span class="mute">${tr('File')}</span>`}</div>
    <button type="button" class="btn icon rd-hide pane-hide" data-tg="rd" data-hide="rd" title="${tr('Hide the Read pane')}" aria-label="${tr('Hide the Read pane')}">${ICON.hide}</button>
    ${m ? `<button type="button" class="btn icon" id="b-close" title="${tr('Close the file')}" aria-label="${tr('Close the file')}">${ICON.close}</button>` : ''}
  </div>`;
}

/** the content as the file shows it: slides (pptx) one card per `---` part, else one page */
function body(/** @type {any} */ m) {
  const parts = String(m.content || '').replace(/\r/g, '').split(/\n-{3,}\s*\n/);
  if (m.format === 'pptx' || (m.format === 'pdf' && parts.length > 1)) {
    return parts.map((s, i) => `<section class="card doc-slide" aria-label="${tr('Slide {n}', { n: i + 1 })}"><div class="doc-n small mute">${i + 1} / ${parts.length}</div><div class="md doc-md">${md(s)}</div></section>`).join('');
  }
  return `<section class="card doc-page"><div class="md doc-md">${md(m.content || '')}</div></section>`;
}

/* owner, 2026-12-07: two views of a file, as its format looks (Original) or as text (Text);
   Word opens on the text, the other formats on the original */
const DOC_MODE = /** @type {Record<string, string>} */ ({});
function textView(/** @type {any} */ m) {
  return `<section class="card doc-page"><div class="md doc-md">${md(String(m.content || '').replace(/\r/g, ''))}</div></section>`;
}
/** column letters of a sheet: 0 -> A, 26 -> AA */
function colName(/** @type {number} */ i) { let s = ''; for (i++; i > 0; i = Math.floor((i - 1) / 26)) s = String.fromCharCode(65 + (i - 1) % 26) + s; return s; }
function sheetHtml(/** @type {any} */ sh) {
  const nc = Math.max(1, ...sh.rows.map((/** @type {string[]} */ r) => r.length));
  const cols = Array.from({ length: nc }, (_, i) => i);
  return `<div class="doc-grid-w"><table class="doc-grid"><thead><tr><th></th>${cols.map(i => `<th>${colName(i)}</th>`).join('')}</tr></thead><tbody>${sh.rows.map((/** @type {string[]} */ r, /** @type {number} */ i) => `<tr><th>${i + 1}</th>${cols.map(j => `<td>${esc(r[j] || '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
async function formatView(/** @type {any} */ m, /** @type {HTMLElement} */ box) {
  if (m.format === 'pptx') { setHTML(box, body(m).replace(/class="card doc-slide"/g, 'class="card doc-slide doc-169"')); return; }
  setHTML(box, `<div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div>`);
  let pv;
  try { pv = await api('/api/chat/file', { id: m.file_id, preview: 1 }); } catch (e) { setHTML(box, `<div class="card empty err">${esc(/** @type {Error} */ (e).message)}</div>`); return; }
  if (!box.isConnected || DOC_SHOWN !== m.file_id + ':format') return;
  if (pv.kind === 'pages') {
    const w = Math.min(2000, Math.round(Math.max(600, box.clientWidth) * (window.devicePixelRatio || 1)));
    setHTML(box, pv.sizes.map((/** @type {number[]} */ sz, /** @type {number} */ i) => `<figure class="card doc-pg" style="aspect-ratio:${sz[0]} / ${sz[1]}"><img loading="lazy" alt="${tr('Page {n}', { n: i + 1 })}" src="/api/chat/file?${new URLSearchParams({ id: m.file_id, page: String(i + 1), w: String(w) })}"></figure>`).join(''));
  } else if (pv.kind === 'sheets') {
    const tabs = pv.sheets.length > 1 ? `<div class="doc-tabs" role="tablist">${pv.sheets.map((/** @type {any} */ sh, /** @type {number} */ i) => `<button type="button" role="tab" data-sheet="${i}" aria-selected="${i === 0}">${esc(sh.name)}</button>`).join('')}</div>` : '';
    setHTML(box, `<section class="card doc-sheets">${tabs}<div id="doc-sheet">${pv.sheets.length ? sheetHtml(pv.sheets[0]) : ''}</div></section>`);
    $$('[data-sheet]', box).forEach(b => b.onclick = () => {
      $$('[data-sheet]', box).forEach(x => x.setAttribute('aria-selected', String(x === b)));
      const el = $('#doc-sheet'); if (el) setHTML(el, sheetHtml(pv.sheets[+(b.dataset.sheet || 0)]));
    });
  } else setHTML(box, textView(m));
}
let DOC_SHOWN = '';
function drawDoc(/** @type {any} */ m) {
  const box = $('#doc-text'); if (!box) return;
  const mode = DOC_MODE[m.file_id] || (m.format === 'docx' || m.format === 'html' ? 'text' : 'format');
  DOC_SHOWN = m.file_id + ':' + mode;
  $$('#rd [data-dmode]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.dmode === mode)));
  if (mode === 'text') setHTML(box, textView(m)); else formatView(m, box);
}

/** @param {{ file: string }} p */
export async function DocReader(p) {
  const pane = $('#rd'); if (!pane) return;
  if (READER.cleanup) { READER.cleanup(); READER.cleanup = null; }
  READER.ready = false;
  pane.classList.remove('mtext');
  setHTML(pane, `${head(null)}<div class="card empty" style="margin:16px"><span class="spinner"></span>${tr('Opening the file…')}</div>`);
  let m;
  try { m = await api('/api/chat/file', { id: p.file, view: 1 }); } catch (e) {
    if ($('#rd') === pane && WS.rp.file === p.file) setHTML(pane, `${head(null)}<div class="card empty err" style="margin:16px">${esc(/** @type {Error} */ (e).message)}</div>`);
    return;
  }
  if ($('#rd') !== pane || WS.rp.file !== p.file) return;       // another file or book was opened meanwhile
  noteDoc(m);
  setHTML(pane, `${head(m)}
  <div class="rbar2 doc-bar">
    <a class="btn primary sm doc-dl" href="${esc(m.url)}" download>${I_DL}<span>${tr('Download')} ${esc(FMT[m.format] || m.format)}</span></a>
    <span class="small mute doc-tip">${tr('Ask Biblica AI to change this file: it makes a new version.')}</span>
    <span class="grow"></span>${m.format === 'html' ? '' : `<div class="rmode" role="tablist" aria-label="${tr('View')}"><button type="button" role="tab" data-dmode="format" aria-selected="false">${esc(FMT[m.format] || m.format)}</button><button type="button" role="tab" data-dmode="text" aria-selected="false">${tr('Text')}</button></div>`}
  </div>
  <div class="rd-body"><div class="rd-text doc-text" id="doc-text"></div></div>`);
  drawDoc(m);
  $$('#rd [data-dmode]').forEach(b => b.onclick = () => { DOC_MODE[m.file_id] = b.dataset.dmode || 'text'; drawDoc(m); });
  $('#b-close').onclick = () => { location.hash = wsHref({}); };
  // a citation in the file opens its page in this Reader, as in the chat
  $('#doc-text').addEventListener('click', e => {
    const chip = /** @type {HTMLElement | null} */ (closest(e, '.cite-chip')); if (!chip) return;
    e.preventDefault();
    const q = { book: chip.dataset.book, pdf: chip.dataset.pdf ? +chip.dataset.pdf : null, line: chip.dataset.line ? +chip.dataset.line : null, hl: chip.dataset.hl || '', label: chip.textContent, cited: chip.dataset.pdf ? +chip.dataset.pdf : null };
    fixPdf(q).then(x => BiblicaApp.openPage(x));
  });
  $$('#doc-text a[href^="http"]').forEach(a => { a.setAttribute('target', '_blank'); a.setAttribute('rel', 'noopener noreferrer'); });
  readerKeys(null);
  applyLayout();
}
