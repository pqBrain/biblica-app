/* The Filters popup of the search (P8.3g): search mode, where to search, Gospel, language, genre,
   author, year, number of results, and (P8.3q) the authors and books left out; the badge counts
   the filters that differ from the defaults. */
import { esc } from './dom.js';
import { tr } from './i18n.js';
import { LS, STATE } from './state.js';
import { LANG, MODE } from './text.js';

/* P8.3q: authors (family names) and books (book ids) left out: `xauthor` and `xbook` in the URL,
   comma-separated. A book id is not readable, so the label of every book seen in the results is
   kept in this browser (biblica.booknames) for the chips and the Filters popup. */
/** @param {string | undefined} v @returns {string[]} */
export function splitList(v) { return [...new Set(String(v || '').split(/[,;]/).map(x => x.trim()).filter(Boolean))]; }
const BN = 'biblica.booknames';
/** @param {string} id */
export function bookName(id) { const m = LS.get(BN) || {}; return m[id] || id; }
/** keep "Author, Title (year)" of the books of these hits */
export function rememberBooks(/** @type {any[]} */ hits) {
  const m = LS.get(BN) || {}; let n = 0;
  for (const h of hits || []) {
    const id = h.book_id || h.path; if (!id || m[id]) continue;
    const au = String(h.author || '').split(';')[0].split(',')[0].trim();
    m[id] = `${au ? au + ', ' : ''}${String(h.title || h.path || id).slice(0, 70)}${h.year ? ' (' + h.year + ')' : ''}`; n++;
  }
  if (!n) return;
  const ks = Object.keys(m); for (const k of ks.slice(0, Math.max(0, ks.length - 800))) delete m[k];
  LS.set(BN, m);
}
/** the family names of a hit's authors ("Marcus, Joel; Doe, J." -> Marcus, Doe) */
export function familyNames(/** @type {string | undefined} */ a) {
  return [...new Set(String(a || '').split(';').map(x => x.split(',')[0].trim()).filter(x => x && x !== '[anon.]'))].slice(0, 3);
}

/** @type {[string, string, boolean][]} where to search: key, label, on by default */
export const WHERE = [['body', 'Commentary text', true], ['footnote', 'Footnotes', true], ['scripture', 'Quoted scripture', true], ['heading', 'Pericope headings', true], ['back', 'Bibliography and index', false]];
export const EXAMPLES = [['Mc 4,26-34', ''], ['αὐτομάτη', 'gk'], ['"regno di Dio"', ''], ['messianic secret', ''], ['Mt 2,13 fuga in Egitto', ''], ['Chúa Giêsu nói gì về hạt giống tự mọc?', '']];
export const FILTER_KEYS = ['mode', 'where', 'gospel', 'lang', 'genre', 'author', 'xauthor', 'xbook', 'year', 'k'];
/* how many filters differ from the defaults (the badge on the Filters button); an author or book
   left out is one chip each, removed on its own (its third item is the value) */
/** @returns {[string, string, string?][]} */
export function activeFilters(p) {
  /** @type {[string, string, string?][]} */
  const out = [];
  const where = p.where ? p.where.split(',') : null;
  if (p.mode && p.mode !== 'auto') out.push(['mode', tr(MODE[p.mode] || p.mode)]);
  if (where) out.push(['where', where[0] === 'none' ? tr('nothing') : where.map(w => tr((WHERE.find(x => x[0] === w) || [w, w])[1])).join(', ')]);
  if (p.gospel) out.push(['gospel', tr(p.gospel === 'Matt' ? 'Matthew' : p.gospel)]);
  if (p.lang) out.push(['lang', tr(LANG[p.lang] || p.lang)]);
  if (p.genre) out.push(['genre', tr(p.genre)]);
  if (p.author) out.push(['author', p.author]);
  for (const a of splitList(p.xauthor)) out.push(['xauthor', a, a]);
  for (const b of splitList(p.xbook)) out.push(['xbook', bookName(b), b]);
  if (p.year_from || p.year_to) out.push(['year', `${p.year_from || '…'}–${p.year_to || '…'}`]);
  if (p.k && p.k !== '20') out.push(['k', tr('{n} results', { n: p.k })]);
  return out;
}
export const FLABEL = { mode: 'Search mode', where: 'Search in', gospel: 'Gospel', lang: 'Language', genre: 'Genre', author: 'Author', xauthor: 'Not by', xbook: 'Not in', year: 'Year', k: 'Results' };
export function filterFields(p) {
  const s = STATE.status || /** @type {Partial<import('./types').Status>} */ ({});
  const where = p.where ? p.where.split(',') : WHERE.filter(w => w[2]).map(w => w[0]);
  const langs = Object.entries(s.langs || {}).filter(([k]) => k !== '?').sort((a, b) => b[1] - a[1]);
  const genres = Object.entries(s.genres || {}).sort((a, b) => b[1] - a[1]);
  const opt = (v, l, cur) => `<option value="${esc(v)}"${String(cur || '') === v ? ' selected' : ''}>${l}</option>`;
  return `
    <fieldset><legend class="label">${tr('Search mode')}</legend>
      <select name="mode" aria-label="${tr('Search mode')}">${Object.entries(MODE).map(([k, l]) => opt(k, esc(tr(l)), p.mode || 'auto')).join('')}</select></fieldset>
    <fieldset><legend class="label">${tr('Search in')}</legend>
      ${WHERE.map(([k, l]) => `<label class="ck"><input type="checkbox" name="where" value="${k}" ${where.includes(k) ? 'checked' : ''}> ${tr(l)}</label>`).join('')}</fieldset>
    <fieldset><legend class="label">${tr('Gospel')}</legend>
      <select name="gospel">${opt('', tr('Any'), p.gospel)}${opt('Mark', tr('Mark'), p.gospel)}${opt('Matt', tr('Matthew'), p.gospel)}${opt('Luke', tr('Luke'), p.gospel)}${opt('John', tr('John'), p.gospel)}</select></fieldset>
    <fieldset><legend class="label">${tr('Language')}</legend>
      <select name="lang">${opt('', tr('Any'), p.lang)}${langs.map(([k, n]) => opt(k, `${esc(tr(LANG[k] || k))} (${esc(n)})`, p.lang)).join('')}</select></fieldset>
    <fieldset><legend class="label">${tr('Genre')}</legend>
      <select name="genre">${opt('', tr('Any'), p.genre)}${genres.map(([g, n]) => opt(g, `${esc(tr(g))} (${esc(n)})`, p.genre)).join('')}</select></fieldset>
    <fieldset><legend class="label">${tr('Author')}</legend><input type="text" name="author" value="${esc(p.author || '')}" placeholder="${tr('family name, e.g. Marcus')}"></fieldset>
    <fieldset><legend class="label">${tr('Year')}</legend>
      <div class="yr"><input type="number" name="year_from" min="0" max="2100" placeholder="${tr('from')}" value="${esc(p.year_from || '')}" aria-label="${tr('Year from')}"><span>–</span><input type="number" name="year_to" min="0" max="2100" placeholder="${tr('to')}" value="${esc(p.year_to || '')}" aria-label="${tr('Year to')}"></div></fieldset>
    <fieldset><legend class="label">${tr('Results')}</legend>
      <select name="k">${['20', '10', '50'].map(n => opt(n, n, p.k || '20')).join('')}</select></fieldset>
    <fieldset class="fx-wide"><legend class="label">${tr('Leave out authors')}</legend><input type="text" name="xauthor" value="${esc(splitList(p.xauthor).join(', '))}" placeholder="${tr('family names, comma-separated, e.g. Marcus, Gundry')}"></fieldset>
    <fieldset class="fx-wide"><legend class="label">${tr('Leave out books')}</legend>
      ${splitList(p.xbook).map(b => `<label class="ck"><input type="checkbox" name="xbook" value="${esc(b)}" checked> ${esc(bookName(b))}</label>`).join('') || `<span class="small mute">${tr('No book left out. Use ⊘ on a result to leave its book or author out.')}</span>`}</fieldset>`;
}
