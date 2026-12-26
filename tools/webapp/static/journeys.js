/* The Visuals page, Paul's journeys: the route of one journey on the map and its stops in the
   order of Acts, to walk one by one (tools/visual.py, data/viz/journeys.json). */
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { picker, readLinks } from './pick.js';
import { mapFrame, stepMap } from './stepmap.js';
import { px, py } from './geo.js';
import { osisLabel } from './text.js';

const TITLES = /** @type {Record<string, string>} */ ({ first: 'First journey', second: 'Second journey', third: 'Third journey', rome: 'Voyage to Rome' });

/** @param {Element} el @param {any} d /api/visual?list=way @param {any} map the base map @param {string} item journey id */
export function drawJourneys(el, d, map, item) {
  const j = d.journeys.find((/** @type {any} */ x) => x.id === item) || d.journeys[0];
  const stops = /** @type {any[]} */ (j.stops);
  const name = (/** @type {any} */ s) => UILANG === 'vi' ? s.name : s.en;
  const legs = j.legs.map((/** @type {number[][]} */ l) => `<path class="vj-leg" d="M${l.map(([x, y]) => `${px(x)} ${py(y).toFixed(4)}`).join('L')}" vector-effect="non-scaling-stroke"/>`).join('');
  setHTML(el, `<section class="card viz"><div class="vj-tabs" role="group">${d.journeys.map((/** @type {any} */ x) =>
      `<a href="#/visual?${new URLSearchParams({ view: 'way', item: x.id })}"${x === j ? ' aria-current="true"' : ''}>${tr(TITLES[x.id])}</a>`).join('')}</div>
    <div class="vj-step"><button type="button" class="btn small" data-step="-1">◀ ${tr('Previous')}</button><b aria-live="polite"></b><button type="button" class="btn small" data-step="1">${tr('Next')} ▶</button></div>
    ${mapFrame(map, tr('Map of this journey'), legs)}
    <ol class="vj-list">${stops.map((s, i) => `<li><button type="button" data-stop="${i}"><b>${i + 1}</b>${esc(name(s))} <small>${esc(osisLabel(s.ref))}</small></button></li>`).join('')}</ol>
    <div class="viz-foot">${tr('Stops and routes: Theographic Bible Metadata (CC BY-SA 4.0); the routes between towns are reconstructions. Base map: Natural Earth.')}</div></section>`);
  const card = /** @type {Element} */ (el.firstElementChild);
  const chart = stepMap(card, stops.map(s => ({ label: name(s), lon: s.lon, lat: s.lat })), k => choose(k, true));
  const list = [...card.querySelectorAll('.vj-list button')];
  const title = /** @type {Element} */ (card.querySelector('.vj-step b'));
  const show = picker(card, () => choose(-1));
  let at = -1;
  /** @param {number} i @param {boolean} [tap] by the reader's tap: the panel (or, ticked, the commentaries) */
  function choose(i, tap) {
    at = i;
    list.forEach((b, k) => b.toggleAttribute('aria-current', k === i));
    title.textContent = i < 0 ? tr(TITLES[j.id]) : `${tr('Stop {n} of {t}', { n: i + 1, t: stops.length })}: ${name(stops[i])}, ${osisLabel(stops[i].ref)}`;
    chart.show(i < 0 ? [] : [i]);
    if (tap) show(`<b>${i + 1}. ${esc(name(stops[i]))}</b> <span class="mute">${esc(osisLabel(stops[i].ref))}</span> ${readLinks(stops[i].ref)}`);
  }
  choose(-1);
  card.querySelectorAll('[data-step]').forEach(b => b.addEventListener('click', () => {
    show('');
    const step = Number(/** @type {HTMLElement} */ (b).dataset.step);
    choose(at < 0 ? 0 : (at + step + stops.length) % stops.length);
  }));
  list.forEach((b, i) => b.addEventListener('click', () => choose(i, true)));
}
