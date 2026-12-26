/* The Visuals page, under an opened person or place: every verse that names it, book by book, and
   the places and people named in the same verses, each a tap away (tools/visual.py profile). */
import { apiCached } from './api.js';
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { bk, osisLabel } from './text.js';
import { bibleHref } from './pick.js';

const link = (/** @type {Record<string, string>} */ q) => '#/visual?' + new URLSearchParams(q);

/** @param {Element} el where the profile is added @param {'person' | 'place'} kind
 * @param {string} key a person id, or a place's source name "@" first verse @param {string} name as shown */
export async function drawProfile(el, kind, key, name) {
  const d = await apiCached('/api/visual', { about: `${kind}:${key}` });
  if (!el.isConnected || d.error || !d.verses.length) return;
  /** @type {Map<string, string[]>} */
  const books = new Map();
  for (const v of d.verses) {
    const b = v.split('.')[0];
    books.set(b, [...(books.get(b) || []), v]);
  }
  const verse = (/** @type {string} */ v) => {
    const [, c, n] = v.split('.');
    return `<a href="${esc(bibleHref(v))}" title="${esc(osisLabel(v))}">${c}${UILANG === 'vi' ? ',' : ':'}${n}</a>`;
  };
  const chips = (/** @type {string} */ title, /** @type {string[]} */ list) =>
    list.length ? `<h4>${title}</h4><div class="vp-chips">${list.join('')}</div>` : '';
  const places = d.places.map((/** @type {any[]} */ [en, first, vi, n]) => `<a href="${link({ view: 'map', item: `${en}@${first}` })}">${esc(UILANG === 'vi' ? vi : en)} <small>${n}</small></a>`);
  const people = d.people.map((/** @type {any[]} */ [id, en, vi, n]) => `<a href="${link({ view: 'gen', item: id })}">${esc((UILANG === 'vi' && vi) || en)} <small>${n}</small></a>`);
  const box = el.appendChild(document.createElement('div'));
  box.className = 'vp';
  setHTML(box, `<h4>${tr('Named in {n} verses', { n: d.verses.length })}</h4>
    <div class="vp-books">${[...books].map(([b, list]) => `<details><summary>${esc(bk(b))} <small>${list.length}</small></summary><div class="vp-verses">${list.map(verse).join('')}</div></details>`).join('')}</div>
    ${chips(tr('Places in the same verses'), places)}${chips(tr('People in the same verses'), people)}
    <p><a class="btn small" href="#/search?q=${encodeURIComponent(name)}">${tr('Search the commentaries for “{name}”', { name: esc(name) })}</a></p>`);
}
