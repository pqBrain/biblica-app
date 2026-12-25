/* Citation graph in a book's details (P7.1): "Cited by" (library books that cite this book's
   work, with pages) and "This book cites" (its most-cited works and scholars), from
   GET /api/citations. Lazy: fetched the first time the Book section of the drawer opens.
   Every value from the API goes through esc(). Touch: each link is a block at least 40 px tall,
   text is 14 px, long titles wrap (no sideways scroll at 320 px). */
import { api } from './api.js';
import { $, esc } from './dom.js';
import { tr } from './i18n.js';
import { openHref } from './workspace.js';

import { setHTML } from './html.js';
const LIMIT = 8;
const TXT = 'font-size:14px;overflow-wrap:anywhere';
const LINK = 'display:block;padding:10px 0;font-size:14px;overflow-wrap:anywhere';

/* the empty box the drawer's Book section holds */
export const citeBox = (/** @type {string | undefined} */ book) => book ? `<div class="card" id="citebox" data-book="${esc(book)}" style="margin-top:10px"></div>` : '';

function pageList(/** @type {any} */ b) {
  const ps = (b.pages || []).slice(0, 8).map(p => /^pdf /.test(p) ? esc(p) : `${tr('p.')} ${esc(p)}`);
  return ps.join(', ') + ((b.pages || []).length > 8 ? ' …' : '');
}

function bookLabel(/** @type {any} */ b) {
  return `<b>${esc(b.author || '')}</b>${b.author ? ', ' : ''}<i>${esc(b.title || b.book_id)}</i>${b.year ? ` (${esc(b.year)})` : ''}`;
}

function citedBy(/** @type {any} */ r) {
  const bs = r.citing_books || [];
  if (!bs.length) return `<p class="mute" style="${TXT}">${tr('No library book cites this one yet.')}</p>`;
  const li = bs.map((/** @type {any} */ b, /** @type {number} */ i) => {
    const first = (b.pdf_pages || [])[0];
    const head = b.in_library && first != null
      ? `<a href="${esc(openHref(b.book_id, first))}" style="${LINK}">${bookLabel(b)}</a>`
      : `<div style="${TXT};padding-top:6px">${bookLabel(b)}</div>`;
    return `<li style="margin:0 0 6px"${i >= LIMIT ? ' hidden' : ''}>${head}
      <div class="mute" style="${TXT}">${esc(b.n_cites)} ${tr('citations')} · ${pageList(b)}</div></li>`;
  }).join('');
  return `<ul style="list-style:none;padding:0;margin:6px 0">${li}</ul>${bs.length > LIMIT ? `<button type="button" class="btn sm" data-more>${tr('Show more')}</button>` : ''}`;
}

function cites(/** @type {any} */ r) {
  const ws = r.works || [], as = r.authors || [];
  if (!ws.length) return `<p class="mute" style="${TXT}">${tr('No citations found in this book.')}</p>`;
  const wl = ws.map((/** @type {any} */ w, /** @type {number} */ i) => {
    const head = w.in_library
      ? `<a href="${esc(openHref(w.in_library, 1))}" style="${LINK}">${esc(w.label)} · ${tr('in the library')}</a>`
      : `<div style="${TXT};padding-top:6px">${esc(w.label)}</div>`;
    return `<li style="margin:0 0 6px"${i >= LIMIT ? ' hidden' : ''}>${head}<div class="mute" style="${TXT}">${esc(w.n)} ${tr('citations')} · ${(w.pages || []).slice(0, 8).map((/** @type {string} */ p) => esc(p)).join(', ')}</div></li>`;
  }).join('');
  const al = as.slice(0, 12).map((/** @type {any} */ a) => `${esc(a.display)} <span class="mute">(${esc(a.n)})</span>`).join(' · ');
  return `<ul style="list-style:none;padding:0;margin:6px 0">${wl}</ul>${ws.length > LIMIT ? `<button type="button" class="btn sm" data-more>${tr('Show more')}</button>` : ''}
    <div class="label" style="margin-top:12px">${tr('Scholars cited most')}</div><p style="${TXT};margin:4px 0">${al}</p>`;
}

/* fill #citebox with its book's lists, once per rendered drawer */
export async function loadCitations() {
  const box = $('#citebox');
  const book = box && box.dataset.book;
  if (!box || !book || box.dataset.done) return;
  box.dataset.done = '1';
  setHTML(box, `<div class="label">${tr('Citations')}</div><div class="mute" style="${TXT}"><span class="spinner"></span>${tr('Loading…')}</div>`);
  /** @type {any} */ let by;
  /** @type {any} */ let out;
  try {
    [by, out] = await Promise.all([api('/api/citations', { book, limit: 30 }),
      api('/api/citations', { book, direction: 'cites', limit: 30 })]);
  } catch (e) {
    by = { error: String(/** @type {Error} */ (e).message || e) }; out = by;
    delete box.dataset.done;                          // opening the section again asks again
  }
  if (!box.isConnected) return;                       // the reader moved on meanwhile
  if (by.not_available) { setHTML(box, `<p class="mute" style="${TXT}">${tr('Citation graph not available.')}</p>`); return; }
  setHTML(box, `<div class="label">${tr('Cited by')}${by.n_books ? ` <span class="mute">(${esc(by.n_books)} ${tr('books')})</span>` : ''}</div>
    ${by.error ? `<p class="mute" style="${TXT}">${esc(by.error)}</p>` : citedBy(by)}
    <div class="label" style="margin-top:14px">${tr('This book cites')}</div>
    ${out.error ? `<p class="mute" style="${TXT}">${esc(out.error)}</p>` : cites(out)}
    <p class="mute" style="${TXT};margin:10px 0 0">${tr('Found by rules in footnotes and bibliographies; check the page.')}</p>`);
  box.querySelectorAll('[data-more]').forEach(b => {
    /** @type {HTMLElement} */ (b).onclick = () => {
      b.previousElementSibling?.querySelectorAll('li[hidden]').forEach(li => li.removeAttribute('hidden'));
      b.remove();
    };
  });
}
