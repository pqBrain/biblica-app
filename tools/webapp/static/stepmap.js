/* The base map with marked points, to walk one by one: Paul's journeys and the events of the
   Visuals page. */
import { esc } from './dom.js';
import { handle, media, outline, px, py, satellite } from './geo.js';
import { setHTML } from './html.js';
import { tr } from './i18n.js';

const RATIO = 0.62;

/** the frame: land, lakes and zoom buttons; `under` is drawn below the points (a route)
 * @param {any} map /api/visual?map=1 @param {string} label @param {string} [under] */
export function mapFrame(map, label, under = '') {
  return `<div class="viz-map"><svg role="img" aria-label="${label}">
      <g>${outline(map.land, 'viz-land', true)}${outline(map.lakes, 'viz-water', true)}</g><g class="viz-sat"></g>${under}<g class="viz-pts"></g></svg>
      <div class="viz-zoom"><button type="button" data-z="0.6" aria-label="${tr('Zoom in')}">+</button><button type="button" data-z="1.667" aria-label="${tr('Zoom out')}">−</button><button type="button" data-z="0" aria-label="${tr('Fit the places')}">⤢</button></div></div>`;
}

/** Marks the points on a mapFrame inside `card`; points of one label are one mark.
 * @param {Element} card @param {{ label: string, lon: number, lat: number }[]} points
 * @param {(i: number) => void} tap a tap on the mark of point i */
export function stepMap(card, points, tap) {
  const svg = /** @type {SVGSVGElement} */ (card.querySelector('svg'));
  const pts = /** @type {Element} */ (card.querySelector('.viz-pts'));
  const xs = points.map(p => px(p.lon)), ys = points.map(p => py(p.lat));
  let m = /** @type {any} */ ({ on: false });
  let sat = (/** @type {any} */ _view) => {};
  const fit = () => ({ cx: (Math.min(...xs) + Math.max(...xs)) / 2, cy: (Math.min(...ys) + Math.max(...ys)) / 2,
    w: Math.max(6, (Math.max(...xs) - Math.min(...xs)) * 1.2, (Math.max(...ys) - Math.min(...ys)) * 1.25 / RATIO) });
  let view = fit();
  /** @type {number[]} */
  let on = [];
  const draw = () => {
    const h = view.w * RATIO;
    svg.setAttribute('viewBox', `${view.cx - view.w / 2} ${view.cy - h / 2} ${view.w} ${h}`);
    sat(view);
    const u = view.w / Math.max(280, svg.clientWidth || 600);   // one screen pixel
    /** @type {Map<string, number>} */
    const towns = new Map();
    points.forEach((p, i) => { if (!towns.has(p.label) || on.includes(i)) towns.set(p.label, i); });
    /** @type {number[][]} */
    const taken = [];
    // the marked points are drawn last, on top, and name themselves first
    const order = [...towns.values()].sort((a, b) => Number(on.includes(b)) - Number(on.includes(a)) || a - b);
    setHTML(pts, order.map(i => {
      const p = points[i], x = px(p.lon), y = py(p.lat), w = (p.label.length * 6.4 + 8) * u, hh = 14 * u, lit = on.includes(i);
      const spot = [[x + 7 * u, y - hh / 2], [x - 7 * u - w, y - hh / 2]].find(([lx, ly]) => !taken.some(t => lx < t[0] + t[2] && t[0] < lx + w && ly < t[1] + hh && t[1] < ly + hh));
      if (spot) taken.push([spot[0], spot[1], w]);
      return `<g class="vj-stop${lit ? ' on' : ''}" data-stop="${i}"><title>${esc(p.label)}</title><circle cx="${x}" cy="${y}" r="${(lit ? 6.5 : 4.5) * u}" vector-effect="non-scaling-stroke"/>${spot ? `<text class="viz-name" x="${spot[0]}" y="${y + 4 * u}" font-size="${12 * u}" stroke-width="${3 * u}">${esc(p.label)}</text>` : ''}</g>`;
    }).reverse().join(''));
  };
  card.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', () => {
    const k = Number(/** @type {HTMLElement} */ (b).dataset.z);
    view = k ? { ...view, w: Math.min(60, Math.max(m.on ? 0.08 : 1, view.w * k)) } : fit();
    draw();
  }));
  handle(svg, { get: () => view, set: v => { view = v; draw(); }, min: () => (m.on ? 0.08 : 1),
    tap: hit => tap(Number(hit.getAttribute('data-stop'))) });
  media().then(got => {
    if (!got.on || !card.isConnected) return;
    m = got;
    sat = satellite(svg, /** @type {SVGGElement} */ (card.querySelector('.viz-sat')), m);
    draw();
  });
  return {
    /** marks these points; one outside the window comes to the middle @param {number[]} marked */
    show(marked) {
      on = marked;
      const seen = (/** @type {number} */ i) => Math.abs(xs[i] - view.cx) <= view.w * 0.45 && Math.abs(ys[i] - view.cy) <= view.w * RATIO * 0.45;
      if (marked.length && !marked.some(seen)) view = { ...view, cx: xs[marked[0]], cy: ys[marked[0]] };
      draw();
    },
  };
}
