/* The Filters popup of the search (P8.3g): search mode, where to search, Gospel, language, genre,
   author, year, number of results; the badge counts the filters that differ from the defaults. */
import { esc } from './dom.js';
import { tr } from './i18n.js';
import { STATE } from './state.js';
import { LANG, MODE } from './text.js';

/** @type {[string, string, boolean][]} where to search: key, label, on by default */
export const WHERE = [['body', 'Commentary text', true], ['footnote', 'Footnotes', true], ['scripture', 'Quoted scripture', true], ['heading', 'Pericope headings', true], ['back', 'Bibliography and index', false]];
export const EXAMPLES = [['Mc 4,26-34', ''], ['αὐτομάτη', 'gk'], ['"regno di Dio"', ''], ['messianic secret', ''], ['Mt 2,13 fuga in Egitto', ''], ['Chúa Giêsu nói gì về hạt giống tự mọc?', '']];
export const FILTER_KEYS = ['mode', 'where', 'gospel', 'lang', 'genre', 'author', 'year', 'k'];
/* how many filters differ from the defaults (the badge on the Filters button) */
export function activeFilters(p) {
  const out = [];
  const where = p.where ? p.where.split(',') : null;
  if (p.mode && p.mode !== 'auto') out.push(['mode', tr(MODE[p.mode] || p.mode)]);
  if (where) out.push(['where', where[0] === 'none' ? tr('nothing') : where.map(w => tr((WHERE.find(x => x[0] === w) || [w, w])[1])).join(', ')]);
  if (p.gospel) out.push(['gospel', tr(p.gospel === 'Matt' ? 'Matthew' : p.gospel)]);
  if (p.lang) out.push(['lang', tr(LANG[p.lang] || p.lang)]);
  if (p.genre) out.push(['genre', tr(p.genre)]);
  if (p.author) out.push(['author', p.author]);
  if (p.year_from || p.year_to) out.push(['year', `${p.year_from || '…'}–${p.year_to || '…'}`]);
  if (p.k && p.k !== '20') out.push(['k', tr('{n} results', { n: p.k })]);
  return out;
}
export const FLABEL = { mode: 'Search mode', where: 'Search in', gospel: 'Gospel', lang: 'Language', genre: 'Genre', author: 'Author', year: 'Year', k: 'Results' };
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
      <select name="gospel">${opt('', tr('Any'), p.gospel)}${opt('Mark', tr('Mark'), p.gospel)}${opt('Matt', tr('Matthew'), p.gospel)}</select></fieldset>
    <fieldset><legend class="label">${tr('Language')}</legend>
      <select name="lang">${opt('', tr('Any'), p.lang)}${langs.map(([k, n]) => opt(k, `${esc(tr(LANG[k] || k))} (${esc(n)})`, p.lang)).join('')}</select></fieldset>
    <fieldset><legend class="label">${tr('Genre')}</legend>
      <select name="genre">${opt('', tr('Any'), p.genre)}${genres.map(([g, n]) => opt(g, `${esc(tr(g))} (${esc(n)})`, p.genre)).join('')}</select></fieldset>
    <fieldset><legend class="label">${tr('Author')}</legend><input type="text" name="author" value="${esc(p.author || '')}" placeholder="${tr('family name, e.g. Marcus')}"></fieldset>
    <fieldset><legend class="label">${tr('Year')}</legend>
      <div class="yr"><input type="number" name="year_from" min="0" max="2100" placeholder="${tr('from')}" value="${esc(p.year_from || '')}" aria-label="${tr('Year from')}"><span>–</span><input type="number" name="year_to" min="0" max="2100" placeholder="${tr('to')}" value="${esc(p.year_to || '')}" aria-label="${tr('Year to')}"></div></fieldset>
    <fieldset><legend class="label">${tr('Results')}</legend>
      <select name="k">${['20', '10', '50'].map(n => opt(n, n, p.k || '20')).join('')}</select></fieldset>`;
}
