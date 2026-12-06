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

const FMT = /** @type {Record<string, string>} */ ({ pdf: 'PDF', docx: 'Word', xlsx: 'Excel', pptx: 'PowerPoint', html: 'HTML' });
const I_DL = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3.5v9m0 0-3.5-3.5M10 12.5l3.5-3.5M4 15.5h12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';

function head(/** @type {any} */ m) {
  return `<div class="rd-head">
    <div class="rd-title">${m ? `<span class="serif"><b>${esc(m.title || m.name || '')}</b></span> <span class="mute small">${esc([FMT[m.format] || m.format, m.version > 1 ? tr('version {n}', { n: m.version }) : '', new Date((m.t || 0) * 1000).toLocaleDateString()].filter(Boolean).join(' · '))}</span>` : `<span class="mute">${tr('File')}</span>`}</div>
    <button type="button" class="btn icon rd-hide pane-hide" data-tg="rd" data-hide="rd" title="${tr('Hide the Book pane')}" aria-label="${tr('Hide the Book pane')}">${ICON.hide}</button>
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

/** @param {{ file: string }} p */
export async function DocReader(p) {
  const pane = $('#rd'); if (!pane) return;
  if (READER.cleanup) { READER.cleanup(); READER.cleanup = null; }
  READER.ready = false;
  pane.classList.remove('mtext');
  pane.innerHTML = `${head(null)}<div class="card empty" style="margin:16px"><span class="spinner"></span>${tr('Opening the file…')}</div>`;
  let m;
  try { m = await api('/api/chat/file', { id: p.file, view: 1 }); } catch (e) {
    if ($('#rd') === pane && WS.rp.file === p.file) pane.innerHTML = `${head(null)}<div class="card empty err" style="margin:16px">${esc(/** @type {Error} */ (e).message)}</div>`;
    return;
  }
  if ($('#rd') !== pane || WS.rp.file !== p.file) return;       // another file or book was opened meanwhile
  noteDoc(m);
  pane.innerHTML = `${head(m)}
  <div class="rbar2 doc-bar">
    <a class="btn primary sm doc-dl" href="${esc(m.url)}" download>${I_DL}<span>${tr('Download')} ${esc(FMT[m.format] || m.format)}</span></a>
    <span class="small mute doc-tip">${tr('Ask Biblica AI to change this file: it makes a new version.')}</span>
  </div>
  <div class="rd-body"><div class="rd-text doc-text" id="doc-text">${body(m)}</div></div>`;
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
