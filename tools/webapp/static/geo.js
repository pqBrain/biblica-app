/* What the maps of the Visuals page share: the web-map (Mercator) projection, the vector base and
   the satellite pictures and photos of the pack (/api/media; without one the vector base shows). */
import { apiCached } from './api.js';

/** a latitude in Mercator degrees, so that a map tile is a square @param {number} lat */
export const merc = lat => Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)) * 180 / Math.PI;
export const px = (/** @type {number} */ lon) => lon;
export const py = (/** @type {number} */ lat) => -merc(lat);

/** @type {WeakMap<object, Record<string, string>>} */
const drawn = new WeakMap();
/** a path over the base map's outlines ("lon,lat lon,lat …")
 * @param {string[]} list @param {string} cls @param {boolean} closed */
export function outline(list, cls, closed) {
  const made = drawn.get(list) || {};
  made[cls] ||= list.map(s => 'M' + s.split(' ').map(t => {
    const [lon, lat] = t.split(/[ ,]/).map(Number);
    return `${lon} ${py(lat).toFixed(4)}`;
  }).join('L') + (closed ? 'Z' : '')).join('');
  drawn.set(list, made);
  return `<path class="${cls}" d="${made[cls]}" vector-effect="non-scaling-stroke"/>`;
}

/** @returns {Promise<any>} {on, v, zoom, photos} — off when there is no pack or it cannot be read */
export const media = () => apiCached('/api/media', {}).then(m => (m?.on ? m : { on: false, photos: {} })).catch(() => ({ on: false, photos: {} }));

/** the photo of a place: its address and its credit, or null
 * @param {any} m media() @param {string} key "source name@first verse" @param {'small' | 'large'} [size] */
export function photoOf(m, key, size = 'small') {
  const p = m?.photos?.[key];
  if (!p) return null;
  const [author, license, source, about] = p;
  return { src: '/api/media/photo?' + new URLSearchParams({ v: m.v, key, size }), author, license, source, about };
}

const NS = 'http://www.w3.org/2000/svg';

/** the satellite pictures under an SVG map, kept up with its window
 * @param {SVGSVGElement} svg @param {SVGGElement} layer @param {any} m media() */
export function satellite(svg, layer, m) {
  if (m?.on) svg.closest('.viz-map')?.classList.add('sat');
  /** @type {Map<string, SVGImageElement>} */
  const shown = new Map();
  /** @type {Set<string>} */
  const missing = new Set();
  return (/** @type {{ cx: number, cy: number, w: number }} */ view) => {
    if (!m?.on) return;
    const box = svg.viewBox.baseVal;
    const x0 = box.x, x1 = box.x + box.width, y0 = box.y, y1 = box.y + box.height;
    const wide = (svg.clientWidth || 600) * Math.min(1.5, window.devicePixelRatio || 1);
    const z = Math.max(4, Math.min(m.zoom, Math.round(Math.log2(360 * wide / view.w / 256))));
    /* the wider levels stay underneath: the pack has the closest ones only where places are */
    const levels = [...new Set([Math.min(z, 6), Math.min(z, 8), Math.min(z, 10), z - 1 < 4 ? z : z - 1, z])].sort((a, b) => a - b);
    const want = new Set();
    for (const l of levels) {
      const n = 2 ** l, s = 360 / n;
      const span = (/** @type {number} */ a) => Math.max(0, Math.min(n - 1, Math.floor((a + 180) / s)));
      if ((span(x1) - span(x0) + 1) * (span(y1) - span(y0) + 1) > 80) continue;
      for (let x = span(x0); x <= span(x1); x++) {
        for (let y = span(y0); y <= span(y1); y++) {
          const k = `${l}/${x}/${y}`;
          want.add(k);
          if (shown.has(k) || missing.has(k)) continue;
          const img = document.createElementNS(NS, 'image');
          img.setAttribute('x', String(-180 + x * s));
          img.setAttribute('y', String(-180 + y * s));
          img.setAttribute('width', String(s * 1.003));
          img.setAttribute('height', String(s * 1.003));
          img.setAttribute('preserveAspectRatio', 'none');
          img.dataset.z = String(l);
          img.addEventListener('error', () => { img.remove(); shown.delete(k); missing.add(k); });
          img.setAttribute('href', '/api/media/tile?' + new URLSearchParams({ v: m.v, z: String(l), x: String(x), y: String(y) }));
          const above = [...layer.children].find(c => Number(/** @type {SVGElement} */ (c).dataset.z) > l);
          layer.insertBefore(img, above || null);
          shown.set(k, img);
        }
      }
    }
    for (const [k, img] of shown) if (!want.has(k)) { img.remove(); shown.delete(k); }
  };
}

/** drag, two fingers, wheel with Ctrl: a window on the map that the caller draws. A press that did
 * not move is a tap. @param {SVGSVGElement} svg
 * @param {{ get: () => { cx: number, cy: number, w: number }, set: (v: { cx: number, cy: number, w: number }) => void,
 *   min: () => number, tap: (hit: Element) => void }} on */
export function handle(svg, on) {
  /** @type {Map<number, { x: number, y: number }>} */
  const fingers = new Map();
  let press = { x: 0, y: 0, at: /** @type {Element | null} */ (null) }, many = false;
  const zoom = (/** @type {number} */ k, /** @type {number} */ x, /** @type {number} */ y) => {
    const v = on.get(), r = svg.getBoundingClientRect(), u = v.w / (r.width || 600);
    const w = Math.min(70, Math.max(on.min(), v.w * k)), by = 1 - w / v.w;
    on.set({ cx: v.cx + (x - r.left - r.width / 2) * u * by, cy: v.cy + (y - r.top - r.height / 2) * u * by, w });
  };
  svg.addEventListener('pointerdown', e => {
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (fingers.size === 1) { many = false; press = { x: e.clientX, y: e.clientY, at: /** @type {Element} */ (e.target).closest('[data-place], [data-stop]') }; }
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener('pointermove', e => {
    const was = fingers.get(e.pointerId);
    if (!was) return;
    const now = { x: e.clientX, y: e.clientY };
    fingers.set(e.pointerId, now);
    if (fingers.size === 2) {
      many = true;
      const other = /** @type {{ x: number, y: number }} */ ([...fingers].find(([k]) => k !== e.pointerId)?.[1]);
      const before = Math.hypot(was.x - other.x, was.y - other.y), after = Math.hypot(now.x - other.x, now.y - other.y);
      if (before > 0 && after > 0) zoom(before / after, (now.x + other.x) / 2, (now.y + other.y) / 2);
      return;
    }
    const v = on.get(), u = v.w / (svg.clientWidth || 600);
    on.set({ ...v, cx: v.cx - (now.x - was.x) * u, cy: v.cy - (now.y - was.y) * u });
  });
  svg.addEventListener('pointerup', e => {
    fingers.delete(e.pointerId);
    if (!many && press.at && Math.hypot(e.clientX - press.x, e.clientY - press.y) < 6) on.tap(press.at);
  });
  svg.addEventListener('pointercancel', e => { fingers.delete(e.pointerId); });
  svg.addEventListener('wheel', e => {
    if (!e.ctrlKey && !e.metaKey) return;        // a plain wheel scrolls the page
    e.preventDefault();
    zoom(Math.exp(e.deltaY / 200), e.clientX, e.clientY);
  }, { passive: false });
}
