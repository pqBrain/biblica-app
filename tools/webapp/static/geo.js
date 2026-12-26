/* What the maps of the Visuals page share: the web-map (Mercator) projection, the vector base, the
   satellite pictures over it (a free outside service) and the photos of places (Wikimedia Commons). */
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

/** the photos of places that Wikimedia Commons serves: key → [small, large, author, licence, about]
 * @returns {Promise<Record<string, string[]>>} */
export const photos = () => apiCached('/api/visual', { list: 'photos' }).then(d => d?.photos || {}).catch(() => ({}));

/** the photo of a place: its address and its credit, or null
 * @param {Record<string, string[]>} all photos() @param {string} key "source name@first verse" @param {'small' | 'large'} [size] */
export function photoOf(all, key, size = 'small') {
  const p = all[key];
  if (!p) return null;
  const [small, large, author, license, about] = p;
  return { src: size === 'large' ? large : small, author, license, about };
}

/** a photo that does not come leaves the page as if the place had none @param {Element | null} box */
export function withoutBroken(box) {
  box?.addEventListener('error', e => {
    const img = /** @type {Element} */ (e.target);
    const figure = img.closest('figure');
    if (figure) figure.remove();
    else if (img.closest('li')) img.replaceWith(document.createElement('i'));
    else img.remove();
  }, true);
}

const NS = 'http://www.w3.org/2000/svg';
/* EOX serves these free of charge and without a key, and slows down who asks for too much. So:
   one level and a coarse one under it, and nothing while the map is still moving. Only the 2016
   mosaic is CC BY; the later years may not be used commercially (decision 0188). */
const TILES = 'https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/';
const SHARPEST = 14, UNDER = 3, REST = 150, RETRY = 20000, GIVE_UP = 4;
const CREDIT = 'EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016 & 2017), CC BY 4.0';

/** the satellite pictures under an SVG map, kept up with its window. When the service does not
 * answer, the drawn map underneath shows as before.
 * @param {SVGSVGElement} svg @param {SVGGElement} layer */
export function satellite(svg, layer) {
  const map = svg.closest('.viz-map');
  const credit = document.createElement('small');
  credit.className = 'viz-credit';
  credit.textContent = CREDIT;
  credit.hidden = true;                       // it and the picture colours wait for the first picture
  map?.append(credit);
  /** @type {Map<string, SVGImageElement>} */
  const shown = new Map();
  /** @type {Set<string>} */
  const missing = new Set();
  let came = 0, failed = 0, timer = 0, first = true;
  let width = 1;
  const load = () => {
    if (failed >= GIVE_UP && !came) return;
    const box = svg.viewBox.baseVal;
    const x0 = box.x, x1 = box.x + box.width, y0 = box.y, y1 = box.y + box.height;
    const wide = (svg.clientWidth || 600) * Math.min(1.5, window.devicePixelRatio || 1);
    const z = Math.max(4, Math.min(SHARPEST, Math.round(Math.log2(360 * wide / width / 256))));
    const want = new Set();
    for (const l of new Set([Math.max(4, z - UNDER), z])) {
      const n = 2 ** l, s = 360 / n;
      const span = (/** @type {number} */ a) => Math.max(0, Math.min(n - 1, Math.floor((a + 180) / s)));
      if ((span(x1) - span(x0) + 1) * (span(y1) - span(y0) + 1) > 80) continue;
      for (let x = span(x0); x <= span(x1); x++) {
        for (let y = span(y0); y <= span(y1); y++) {
          const k = `${l}/${y}/${x}`;
          want.add(k);
          if (shown.has(k) || missing.has(k)) continue;
          const img = document.createElementNS(NS, 'image');
          img.setAttribute('x', String(-180 + x * s));
          img.setAttribute('y', String(-180 + y * s));
          img.setAttribute('width', String(s * 1.003));
          img.setAttribute('height', String(s * 1.003));
          img.setAttribute('preserveAspectRatio', 'none');
          img.dataset.z = String(l);
          img.addEventListener('load', () => {
            if (++came > 1) return;
            map?.classList.add('sat');
            credit.hidden = false;
          });
          img.addEventListener('error', () => {
            img.remove();
            shown.delete(k);
            missing.add(k);
            setTimeout(() => missing.delete(k), RETRY);
            failed++;
          });
          img.setAttribute('href', `${TILES}${k}.jpg`);
          const above = [...layer.children].find(c => Number(/** @type {SVGElement} */ (c).dataset.z) > l);
          layer.insertBefore(img, above || null);
          shown.set(k, img);
        }
      }
    }
    for (const [k, img] of shown) if (!want.has(k)) { img.remove(); shown.delete(k); }
  };
  return (/** @type {{ cx: number, cy: number, w: number }} */ view) => {
    width = view.w;
    clearTimeout(timer);
    if (first) { first = false; load(); } else timer = window.setTimeout(load, REST);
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
