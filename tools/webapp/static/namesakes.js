/* A search that is only a name several people of the Bible bear (Giuse, Maria, Gioan): a row of
   the people, each leading to their profile on the Visuals page (/api/visual?who=, P8.66). The
   search itself is not changed. */
import { apiCached } from './api.js';
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { osisLabel } from './text.js';

/** @param {Element} el an empty box above the results @param {string} q */
export async function showNamesakes(el, q) {
  if (!q || q.length > 40 || /\d/.test(q)) return;      // a question or a reference, not a name
  let people;
  try { people = (await apiCached('/api/visual', { who: q })).namesakes; } catch { return; }
  if (!people?.length || !el.isConnected) return;
  const name = (/** @type {any} */ p) => (UILANG === 'vi' && p.vi) || p.en;
  const chip = (/** @type {any} */ p) => {
    const parent = p.father || p.mother;
    const of = parent ? tr(p.gender === 'F' ? 'daughter of {p}' : 'son of {p}', { p: name(parent) }) + ' · ' : '';
    return `<li><a href="#/visual?${new URLSearchParams({ view: 'gen', item: p.id })}"><b>${esc(name(p))}</b> <small>${esc(of + osisLabel(p.first))}</small></a></li>`;
  };
  setHTML(el, `<details class="who"><summary>${tr('{n} people in the Bible bear this name', { n: people.length })}</summary><ul class="vz-list">${people.map(chip).join('')}</ul></details>`);
}
