/* ---------- Bible (P8.36): one chapter in 1 to 4 texts side by side ----------
   #/bible?book=Mark&ch=4&v=sblgnt,web_c&at=26. The server (tools/bible_align.py) puts the verses
   that say the same thing on one row, although the texts number them differently (Psalm 51 of the
   Hebrew is Psalm 50 of the Vulgate); a cell whose own number differs from the row's shows it.
   The first column's text gives the chapters. The chosen texts are kept in this browser, apart for
   the Old Testament, the deuterocanonical books and the New Testament. */
import { apiCached } from './api.js';
import { noteVerse } from './chat/journey.js';
import { $, $$, closest, esc, toast, view } from './dom.js';
import { tr } from './i18n.js';
import { LS, SCROLL, restoreScroll } from './state.js';
import { bk, cleanWord } from './text.js';

import { setHTML } from './html.js';

const MAX = 4;
const NT = new Set('Matt Mark Luke John Acts Rom 1Cor 2Cor Gal Eph Phil Col 1Thess 2Thess 1Tim 2Tim Titus Phlm Heb Jas 1Pet 2Pet 1John 2John 3John Jude Rev'.split(' '));
const DC = new Set('Tob Jdt 1Macc 2Macc Wis Sir Bar 1Esd 2Esd 3Macc 4Macc PrMan AddEsth EpJer PrAzar Sus Bel'.split(' '));
/** @param {string} b */
const group = b => NT.has(b) ? 'nt' : DC.has(b) ? 'dc' : 'ot';
/** the language of a text, after its short name in the column menus */
const LANG_NAME = /** @type {Record<string, string>} */ ({ hbo: 'Hebrew', grc: 'Greek', la: 'Latin', en: 'English', vi: 'Vietnamese' });

/** @param {string} book @param {number} ch @param {string[] | null} vs @param {Record<string, string>} [more] */
const href = (book, ch, vs, more = {}) => '#/bible?' + new URLSearchParams({ book, ch: String(ch), ...(vs ? { v: vs.join(',') } : {}), ...more });

let turn = 0;                                        // the last request: an older answer is dropped
/** @param {Record<string, string>} p */
export async function Bible(p) {
  const book = p.book || 'Mark', ch = Math.max(1, parseInt(p.ch || '1', 10) || 1), mine = ++turn;
  const vs = (p.v || (LS.get('bible.v') || {})[group(book)] || '').split(',').filter(Boolean);
  noteVerse(`${book}.${ch}`);                        // P8.8: the reading journey
  if (!$('#bible')) setHTML(view, `<div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div>`);
  let r;
  try { r = await apiCached('/api/bible_chapter', { book, ch, versions: vs.join(','), num: p.num || '' }); } catch (e) { r = { error: e.message }; }
  if (mine !== turn || !/^#\/bible\b/.test(location.hash)) return;
  SCROLL.locked = false;
  if (r.error || r.status === 'not_available') { setHTML(view, `<div class="card empty err">${esc(r.error || tr('The Bible texts are not on this computer.'))}</div>`); return; }
  draw(r, p, book, ch);
}

/** @param {any} r @param {Record<string, string>} p @param {string} book @param {number} ch */
function draw(r, p, book, ch) {
  const found = !!r.rows, b = found ? r.book : book, c = found ? r.chapter : ch;
  const cols = /** @type {any[]} */ (r.versions), ids = cols.map(t => t.version);
  const me = found ? r.books.find((/** @type {any} */ x) => x.book === b) : null;
  const keep = (/** @type {string} */ to) => p.v && group(to) === group(b) ? ids : null;
  const nav = (/** @type {[string, number] | null} */ to, /** @type {string} */ cls, /** @type {string} */ label, /** @type {string} */ sign) => to
    ? `<a class="btn bb-${cls}" href="${esc(href(to[0], to[1], keep(to[0])))}" aria-label="${label}: ${esc(bk(to[0]))} ${esc(to[1])}" title="${label}">${sign}</a>`
    : `<span class="btn bb-${cls} off" aria-hidden="true">${sign}</span>`;
  const opts = (/** @type {string} */ part) => r.books.filter((/** @type {any} */ x) => x.part === part)
    .map((/** @type {any} */ x) => `<option value="${esc(x.book)}" ${x.book === b ? 'selected' : ''}>${esc(x.name)}</option>`).join('');
  const groups = found ? [['ot', tr('Old Testament')], ['nt', tr('New Testament')], ['extra', tr('Other books')]]
    .map(([k, l]) => { const o = opts(k); return o ? `<optgroup label="${l}">${o}</optgroup>` : ''; }).join('') : '';
  const colOpts = (/** @type {string} */ sel) => r.available.filter((/** @type {any} */ t) => t.version === sel || (!ids.includes(t.version) && t.books.includes(b)))
    .map((/** @type {any} */ t) => `<option value="${esc(t.version)}" ${t.version === sel ? 'selected' : ''}>${esc(t.name)} · ${tr(LANG_NAME[t.lang] || t.lang)}</option>`).join('');
  const left = r.available.filter((/** @type {any} */ t) => !ids.includes(t.version) && t.books.includes(b));
  const heads = cols.map((t, i) => `<div class="bb-col"><select data-col="${i}" aria-label="${tr('Text of column {n}', { n: i + 1 })}" title="${esc(t.title)}">${colOpts(t.version)}</select>${cols.length > 1 ? `<button type="button" class="bb-x" data-rm="${i}" aria-label="${tr('Remove {v}', { v: esc(t.name) })}" title="${tr('Remove {v}', { v: esc(t.name) })}">×</button>` : ''}</div>`).join('');
  const add = left.length && cols.length < MAX ? `<select id="bb-add" aria-label="${tr('Add a text')}"><option value="">+ ${tr('Add a text')}</option>${colOpts('')}</select>` : '';
  const missing = cols.filter(t => r.missing.includes(t.version)).map(t => t.name);
  const notes = [
    missing.length ? tr('{v} does not have this book.', { v: missing.join(', ') }) : '',
    r.note === 'unmapped' ? tr('The texts order and number the verses of this book differently, and no open table matches them: a row holds verses with the same number, not always the same content.') : '',
  ].filter(Boolean);
  setHTML(view, `<div class="bible" id="bible">
    <h1 class="bb-h">${found ? `${esc(me.name)} ${esc(c)}` : tr('Bible')}</h1>
    <div class="bb-bar">${found ? `${nav(r.prev, 'prev', tr('Previous chapter'), '‹')}
      <select id="bb-book" aria-label="${tr('Book of the Bible')}">${groups}</select>
      <select id="bb-ch" aria-label="${tr('Chapter')}">${me.chapters.map((/** @type {number} */ n) => `<option ${n === c ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>
      ${nav(r.next, 'next', tr('Next chapter'), '›')}` : ''}<span class="grow"></span>${add}</div>
    ${notes.map(n => `<p class="bb-note">${esc(n)}</p>`).join('')}
    <section class="card bb" style="--n:${cols.length}" aria-label="${tr('Bible texts')}">
      <div class="bb-row bb-top"><span class="bb-n"></span>${heads}</div>
      ${found ? r.rows.map((/** @type {any} */ row) => rowHtml(row, r, cols)).join('') : `<div class="empty">${tr('None of the chosen texts has this chapter. Choose another text above.')}${c > 1 ? `<br><a class="btn" href="${esc(href(b, 1, p.v ? ids : null))}">${esc(bk(b))} 1</a>` : ''}</div>`}
    </section>
    ${found ? `<div class="bb-bar bb-end">${nav(r.prev, 'prev', tr('Previous chapter'), '‹')}<span class="grow"></span>${nav(r.next, 'next', tr('Next chapter'), '›')}</div>` : ''}
    <div class="bb-foot">${cols.map(t => `<div>${esc(t.attribution || t.title)} ${esc(t.licence || '')}</div>`).join('')}</div></div>`);
  wire(b, c, ids, r);
  const at = p.at && $(`#bible [data-v="${CSS.escape(p.at)}"]`);
  if (at) { at.classList.add('on'); at.scrollIntoView({ block: 'center' }); } else restoreScroll();
}

/** One row: the number (opens the Verse workspace) and a cell per text. @param {any} row @param {any} r @param {any[]} cols */
function rowHtml(row, r, cols) {
  const lead = (row.cells[r.anchor] || Object.values(row.cells)[0])[0];
  const osis = lead.osis, own = !!row.cells[r.anchor];
  const cell = (/** @type {any} */ t) => {
    const vs = row.cells[t.version] || [];
    const click = t.lang === 'grc' || t.lang === 'hbo';
    const body = vs.map((/** @type {any} */ v) => {
      const same = v.chapter === r.chapter && v.verse === lead.verse && v.book === r.book;
      const num = same && own ? '' : `<sup class="bb-own">${esc(v.book === r.book && v.chapter === r.chapter ? v.verse : v.book === r.book ? `${v.chapter},${v.verse}` : `${bk(v.book)} ${v.chapter},${v.verse}`)}</sup> `;
      // Hebrew words joined by a maqaf are words of their own (as on the Verse page)
      return num + (click ? v.text.replace(/[^\s־]*־|[^\s־]+/g, (/** @type {string} */ w) => `<span class="w" data-ref="${esc(v.osis)}">${esc(w)}</span>`) : esc(v.text));
    }).join(' ');
    return `<div class="bb-c bb-${esc(t.lang)}${vs.length ? '' : ' none'}" lang="${esc(t.lang)}" ${t.lang === 'hbo' ? 'dir="rtl"' : 'dir="ltr"'} data-name="${esc(t.name)}">${body || '<span aria-hidden="true">–</span>'}</div>`;
  };
  return `<div class="bb-row" data-v="${esc(own ? lead.verse : '')}"><a class="bb-n" href="#/verse?ref=${encodeURIComponent(osis)}" title="${tr('Open the verse workspace')}">${own ? esc(lead.verse) : '+'}</a>${cols.map(cell).join('')}</div>`;
}

/** @param {string} b @param {number} c @param {string[]} ids @param {any} r */
function wire(b, c, ids, r) {
  const go = (/** @type {string[]} */ vs) => {
    const all = LS.get('bible.v') || {}; all[group(b)] = vs.join(','); LS.set('bible.v', all);
    // another first column can number the chapters differently: `num` says whose number this is
    location.hash = href(b, c, vs, vs[0] !== ids[0] && r.anchor ? { num: r.anchor } : {});
  };
  const book = $('#bb-book'), ch = $('#bb-ch'), add = $('#bb-add');
  if (book) book.onchange = () => { location.hash = href(book.value, 1, group(book.value) === group(b) ? ids : null); };
  if (ch) ch.onchange = () => { location.hash = href(b, +ch.value, ids); };
  if (add) add.onchange = () => { if (add.value) go([...ids, add.value]); };
  $$('[data-col]', view).forEach(s => s.onchange = () => go(ids.map((v, i) => i === +(s.dataset.col || 0) ? s.value : v)));
  $$('[data-rm]', view).forEach(x => x.onclick = () => go(ids.filter((_, i) => i !== +(x.dataset.rm || 0))));
  $('#bible').addEventListener('click', e => {
    const w = closest(e, '.w'); if (!w || String(getSelection() || '')) return;
    const word = cleanWord(w.textContent || ''); if (!word) { toast(tr('No passages.')); return; }
    location.hash = '#/verse?' + new URLSearchParams({ ref: w.dataset.ref || '', w: word });
  });
}
