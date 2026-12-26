/* The Places view of the Visuals page: every place in a list, the one that is open on the
   satellite map (or the plain one, without the picture pack), and beside it its photo, its
   events and its verses. Choosing another place keeps the page. */
import { apiCached } from './api.js';
import { esc } from './dom.js';
import { handle, media, outline, photoOf, px, py, satellite } from './geo.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { bibleHref, readLinks } from './pick.js';
import { drawProfile } from './profile.js';
import { osisLabel } from './text.js';

const KIND = /** @type {Record<string, string>} */ ({ settlement: 'Town', region: 'Region', mountain: 'Mountain', 'mountain range': 'Mountain range',
  'mountain pass': 'Pass', hill: 'Hill', river: 'River', valley: 'Valley', wadi: 'Valley', gate: 'Gate', island: 'Island', 'body of water': 'Water',
  spring: 'Spring', well: 'Well', pool: 'Pool', campsite: 'Camp', structure: 'Building', garden: 'Garden', field: 'Field' });

/** "source name@first verse": 123 names stand for more than one place */
const idOf = (/** @type {any} */ p) => `${p.en}@${p.verses[0]}`;
const link = (/** @type {Record<string, string>} */ q) => '#/visual?' + new URLSearchParams(q);
const RATIO = 0.8;

/** @param {Element} el @param {any} d /api/visual?list=map @param {any} map /api/visual?map=1 @param {string} item */
export async function drawPlaces(el, d, map, item) {
  const m = await media();
  if (!el.isConnected) return;
  const name = (/** @type {any} */ p) => (UILANG === 'vi' && p.name) || p.en;
  const places = [...d.places].sort((a, b) => name(a).localeCompare(name(b), UILANG));
  const busiest = [...d.places].sort((a, b) => b.n - a.n);
  const find = (/** @type {string} */ id) => d.places.find((/** @type {any} */ p) => idOf(p) === id) || busiest.find(p => p.en === id);
  let chosen = find(item) || find('Jerusalem') || busiest[0];
  const thumb = (/** @type {any} */ p) => {
    const ph = photoOf(m, idOf(p));
    return ph ? `<img src="${esc(ph.src)}" alt="" loading="lazy" width="56" height="42">` : '<i aria-hidden="true"></i>';
  };
  setHTML(el, `<section class="card viz vpl">
    <div class="vpl-list"><ul>${places.map(p => `<li><a href="${link({ view: 'map', item: idOf(p) })}" data-id="${esc(idOf(p))}">${thumb(p)}<span><b>${esc(name(p))}</b>${name(p) !== p.en ? ` <span class="mute">${esc(p.en)}</span>` : ''} <small>${p.verses[0] ? esc(osisLabel(p.verses[0])) : ''}${p.n > 1 ? ` +${p.n - 1}` : ''}</small></span></a></li>`).join('')}</ul></div>
    <div class="vpl-map"><div class="viz-map"><svg role="img" aria-label="${tr('Map of the places of the Bible')}">
        <g>${outline(map.land, 'viz-land', true)}${outline(map.lakes, 'viz-water', true)}${outline(map.rivers, 'viz-river', false)}</g><g class="viz-sat"></g><g class="viz-pts"></g></svg>
      <div class="viz-zoom"><button type="button" data-z="0.6" aria-label="${tr('Zoom in')}">+</button><button type="button" data-z="1.667" aria-label="${tr('Zoom out')}">−</button></div>
      <div class="vpl-how"><button type="button" data-how="wide">${tr('Whole region')}</button><button type="button" data-how="near">${tr('Close view')}</button></div></div>
      <div class="viz-foot">${m.on ? tr('Satellite pictures: Copernicus Sentinel-2 (ESA) and NASA Blue Marble.') + ' ' : ''}${tr('Places: OpenBible.info (CC BY 4.0). Base map: Natural Earth.')}</div></div>
    <aside class="vpl-side" aria-live="polite"></aside></section>`);
  const card = /** @type {Element} */ (el.firstElementChild);
  const svg = /** @type {SVGSVGElement} */ (card.querySelector('svg'));
  const pts = /** @type {Element} */ (card.querySelector('.viz-pts'));
  const side = /** @type {HTMLElement} */ (card.querySelector('.vpl-side'));
  const list = /** @type {HTMLElement} */ (card.querySelector('.vpl-list'));
  const sat = satellite(svg, /** @type {SVGGElement} */ (card.querySelector('.viz-sat')), m);
  const near = m.on ? 0.3 : 3, wide = m.on ? 9 : 14;
  let view = { cx: 0, cy: 0, w: m.on ? 1.4 : 6 };

  const draw = () => {
    const shape = svg.clientHeight && svg.clientWidth ? svg.clientHeight / svg.clientWidth : RATIO;
    const h = view.w * shape;
    svg.setAttribute('viewBox', `${view.cx - view.w / 2} ${view.cy - h / 2} ${view.w} ${h}`);
    sat(view);
    const u = view.w / Math.max(280, svg.clientWidth || 600);   // one screen pixel
    const seen = busiest.filter(p => p !== chosen && Math.abs(px(p.lon) - view.cx) < view.w / 2 && Math.abs(py(p.lat) - view.cy) < h / 2).slice(0, 60);
    /** @type {number[][]} */
    const taken = [];
    const marks = [chosen, ...seen].map((p, i) => {
      const x = px(p.lon), y = py(p.lat), text = name(p), w = (text.length * 6.8 + 8) * u, hh = 15 * u;
      const spot = [[x + 8 * u, y - hh / 2], [x - 8 * u - w, y - hh / 2]].find(([lx, ly]) => !taken.some(t => lx < t[0] + t[2] && t[0] < lx + w && ly < t[1] + hh && t[1] < ly + hh));
      if (spot) taken.push([spot[0], spot[1], w]);
      return `<g data-place="${esc(idOf(p))}"><title>${esc(text)}</title><circle class="viz-dot${p.score < 500 ? ' unsure' : ''}${i ? '' : ' on'}" cx="${x}" cy="${y}" r="${(i ? 4.5 : 8) * u}" vector-effect="non-scaling-stroke"/>${spot ? `<text class="viz-name" x="${spot[0]}" y="${y + 4 * u}" font-size="${(i ? 12 : 15) * u}" stroke-width="${3 * u}">${esc(text)}</text>` : ''}</g>`;
    });
    setHTML(pts, marks.reverse().join(''));
  };

  const fill = async () => {
    const p = chosen, id = idOf(p), ph = photoOf(m, id, 'large');
    const kind = KIND[p.type] ? tr(KIND[p.type]) : '';
    setHTML(side, `${ph ? `<figure><img src="${esc(ph.src)}" alt="${esc(name(p))}">
        <figcaption>${UILANG !== 'vi' && ph.about ? `${esc(ph.about)}. ` : ''}${tr('Photo')}: ${esc(ph.author)} · ${esc(ph.license)}${ph.source.includes('wikimedia.org') ? ' · Wikimedia Commons' : ''}</figcaption></figure>` : ''}
      <h2>${esc(name(p))}</h2>
      <p class="mute">${[kind, name(p) !== p.en ? esc(p.en) : '', p.score < 500 ? tr('location uncertain') : ''].filter(Boolean).join(' · ')}</p>
      <p>${p.verses.slice(0, 4).map((/** @type {string} */ v) => `<a href="${esc(bibleHref(v))}">${esc(osisLabel(v))}</a>`).join(' · ')}${p.n > 4 ? ' …' : ''}</p>
      <p>${readLinks(p.verses[0])}</p><div class="vpl-events"></div><div class="vpl-profile"></div>`);
    side.scrollTop = 0;
    const events = await apiCached('/api/visual', { list: 'event' }).catch(() => null);
    if (chosen !== p || !side.isConnected) return;
    const mine = (events?.events || []).filter((/** @type {any} */ e) => e.places.some((/** @type {any} */ x) => x.key === id));
    if (mine.length) setHTML(/** @type {Element} */ (side.querySelector('.vpl-events')), `<h4>${tr('What happens here')}</h4><ul>${mine.slice(0, 12).map((/** @type {any} */ e) => `<li><a href="${link({ view: 'event', item: e.id })}">${esc(UILANG === 'vi' ? e.vi : e.en)}</a></li>`).join('')}</ul>`);
    drawProfile(/** @type {Element} */ (side.querySelector('.vpl-profile')), 'place', id, name(p)).catch(() => {});
  };

  /** @param {any} p @param {boolean} [scroll] bring its line of the list into sight */
  const choose = (p, scroll) => {
    chosen = p;
    view = { ...view, cx: px(p.lon), cy: py(p.lat) };
    list.querySelectorAll('a').forEach(a => {
      const on = a.getAttribute('data-id') === idOf(p);
      a.toggleAttribute('aria-current', on);
      const ul = a.closest('ul');
      if (on && scroll && ul) ul.scrollTop = /** @type {HTMLElement} */ (a).offsetTop - ul.offsetTop - ul.clientHeight / 3;
    });
    draw();
    fill();
  };
  const pick = (/** @type {string} */ id, /** @type {boolean} */ fromMap) => {
    const p = find(id);
    if (!p || p === chosen) return;
    history.pushState(null, '', link({ view: 'map', item: id }));
    choose(p, fromMap);
  };
  list.addEventListener('click', e => {
    const a = /** @type {Element} */ (e.target).closest('a[data-id]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    pick(a.getAttribute('data-id') || '', false);
    if (window.matchMedia('(max-width: 900px)').matches) svg.scrollIntoView({ block: 'start' });
  });
  handle(svg, {
    get: () => view,
    set: v => { view = v; draw(); },
    min: () => (m.on ? 0.08 : 0.5),
    tap: hit => pick(hit.getAttribute('data-place') || '', true),
  });
  card.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', () => {
    view = { ...view, w: Math.min(70, Math.max(m.on ? 0.08 : 0.5, view.w * Number(/** @type {HTMLElement} */ (b).dataset.z))) };
    draw();
  }));
  card.querySelectorAll('[data-how]').forEach(b => b.addEventListener('click', () => {
    view = { cx: px(chosen.lon), cy: py(chosen.lat), w: /** @type {HTMLElement} */ (b).dataset.how === 'wide' ? wide : near };
    draw();
  }));
  new ResizeObserver(() => { if (card.isConnected) draw(); }).observe(svg);
  choose(chosen, true);
  return list;
}
