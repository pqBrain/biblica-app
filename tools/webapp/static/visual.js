/* Verse workspace, Visuals: the places of the passage on a map, its cross references as arcs over
   the 73 books, and its Gospel parallels (tools/visual.py, data/viz/). Loaded on demand: nothing
   is asked of the server until the reader opens one. */
import { apiCached } from './api.js';
import { $, $$, esc } from './dom.js';
import { drawGenealogy } from './genealogy.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { GOSPEL_VI, bk, osisLabel } from './text.js';
import { drawTimeline } from './timeline.js';

const KINDS = [['map', 'Map'], ['xref', 'Cross references'], ['par', 'Gospel parallels'], ['gen', 'Genealogy'], ['time', 'Timeline']];
const GOSPELS = ['Matt', 'Mark', 'Luke', 'John'];
/* Views whose text and Vietnamese wording AI drafted and the owner has not reviewed: each gets a line
   saying so. Remove a view from this list once it is reviewed. */
const UNREVIEWED = ['par', 'gen', 'time'];
const href = (/** @type {string} */ osis) => '#/verse?ref=' + encodeURIComponent(osis);
const label = (/** @type {string} */ osis) => esc(osisLabel(osis));

/** @returns {string} the empty card the Verse workspace puts under the Bible texts */
export function visualCard() {
  return `<section class="card viz" id="viz" aria-label="${tr('Visuals')}">
    <div class="viz-bar"><span class="viz-l">${tr('Visuals')}</span><div class="vseg" role="tablist">${KINDS.map(([k, n]) => `<button type="button" role="tab" data-viz="${k}" aria-selected="false">${tr(n)}</button>`).join('')}</div></div>
    <div id="viz-body"></div></section>`;
}

/** @param {string} ref @param {string} open the visual to show at once ('' for none) @param {(k: string) => void} remember */
export function bindVisuals(ref, open, remember) {
  const card = $('#viz'); if (!card) return;
  let shown = '';
  const show = async (/** @type {string} */ kind) => {
    shown = kind;
    $$('[data-viz]', card).forEach(b => b.setAttribute('aria-selected', String(b.dataset.viz === kind)));
    const el = $('#viz-body', card);
    if (!kind) { setHTML(el, ''); return; }
    setHTML(el, `<div class="viz-pad"><span class="spinner"></span>${tr('Loading…')}</div>`);
    try {
      const d = await apiCached('/api/visual', { ref });
      const map = kind === 'map' && d.places?.length ? await apiCached('/api/visual', { map: '1' }) : null;
      if (shown !== kind || !el.isConnected) return;
      if (d.error) throw new Error(d.error);
      if (kind === 'map') drawMap(el, d, map);
      else if (kind === 'xref') drawArcs(el, d);
      else if (kind === 'par') drawParallels(el, d);
      else if (kind === 'gen') drawGenealogy(el, d);
      else drawTimeline(el, d);
      if (UNREVIEWED.includes(kind)) {
        const note = el.appendChild(document.createElement('div'));
        note.className = 'viz-foot';
        note.textContent = tr('Draft written by AI, not yet reviewed by the library owner.');
      }
    } catch (e) { if (shown === kind) setHTML(el, `<div class="viz-pad err">${esc(e.message)}</div>`); }
  };
  $$('[data-viz]', card).forEach(b => b.onclick = () => { const k = b.dataset.viz === shown ? '' : b.dataset.viz; remember(k); show(k); });
  if (KINDS.some(([k]) => k === open)) show(open);
}

/* ---------- map ---------- */
const COS = Math.cos(33 * Math.PI / 180);
const px = (/** @type {number} */ lon) => lon * COS;
const py = (/** @type {number} */ lat) => -lat;

function drawMap(/** @type {Element} */ el, /** @type {any} */ d, /** @type {any} */ map) {
  if (!d.places.length) { setHTML(el, `<div class="viz-pad mute">${tr('No place is named in this passage.')}</div>`); return; }
  const name = (/** @type {any} */ p) => UILANG === 'vi' ? p.name : p.en;
  const shapes = (/** @type {string[]} */ list, /** @type {string} */ cls, /** @type {boolean} */ closed) =>
    `<path class="${cls}" d="${list.map(s => 'M' + s.split(' ').join('L') + (closed ? 'Z' : '')).join('')}" vector-effect="non-scaling-stroke"/>`;
  setHTML(el, `<div class="viz-map"><svg role="img" aria-label="${tr('Map of the places of this passage')}">
      <g transform="scale(${COS} -1)">${shapes(map.land, 'viz-land', true)}${shapes(map.lakes, 'viz-water', true)}${shapes(map.rivers, 'viz-river', false)}</g><g class="viz-pts"></g></svg>
    <div class="viz-zoom"><button type="button" data-z="0.6" aria-label="${tr('Zoom in')}">+</button><button type="button" data-z="1.667" aria-label="${tr('Zoom out')}">−</button><button type="button" data-z="0" aria-label="${tr('Fit the places')}">⤢</button></div></div>
    <ul class="viz-places">${d.places.map((/** @type {any} */ p) => `<li><b>${esc(name(p))}</b>${UILANG === 'vi' && p.name !== p.en ? ` <span class="mute">${esc(p.en)}</span>` : ''}${p.score < 500 ? ` <span class="mute">(${tr('location uncertain')})</span>` : ''} ${p.verses.slice(0, 4).map((/** @type {string} */ v) => `<a href="${href(v)}">${label(v)}</a>`).join(', ')}${p.n > 4 ? '…' : ''}</li>`).join('')}</ul>
    <div class="viz-foot">${d.places_total > d.places.length ? tr('{n} of {t} places shown.', { n: d.places.length, t: d.places_total }) + ' ' : ''}${tr('Places: OpenBible.info (CC BY 4.0). Base map: Natural Earth.')}</div>`);
  const svg = /** @type {SVGSVGElement} */ (el.querySelector('svg'));
  const pts = /** @type {Element} */ (el.querySelector('.viz-pts'));
  const xs = d.places.map((/** @type {any} */ p) => px(p.lon)), ys = d.places.map((/** @type {any} */ p) => py(p.lat));
  const ratio = 0.62;
  const fit = () => {
    const w = Math.max(3, (Math.max(...xs) - Math.min(...xs)) * 1.3, (Math.max(...ys) - Math.min(...ys)) * 1.3 / ratio);
    return { cx: (Math.min(...xs) + Math.max(...xs)) / 2, cy: (Math.min(...ys) + Math.max(...ys)) / 2, w };
  };
  let view = fit();
  const draw = () => {
    const h = view.w * ratio;
    svg.setAttribute('viewBox', `${view.cx - view.w / 2} ${view.cy - h / 2} ${view.w} ${h}`);
    const u = view.w / Math.max(280, svg.clientWidth || 600);   // one screen pixel
    /** @type {number[][]} */
    const taken = [];
    const marks = [...d.places].sort((a, b) => b.n - a.n).map(p => {
      const x = px(p.lon), y = py(p.lat), text = name(p), w = (text.length * 6.6 + 8) * u, hh = 14 * u;
      // the label right of its point, else left of it; left out when both would cover another
      const spot = [[x + 6 * u, y - hh / 2], [x - 6 * u - w, y - hh / 2]].find(([lx, ly]) => !taken.some(t => lx < t[0] + t[2] && t[0] < lx + w && ly < t[1] + hh && t[1] < ly + hh));
      if (spot) taken.push([spot[0], spot[1], w]);
      return `<g><title>${esc(text)}</title><circle class="viz-dot${p.score < 500 ? ' unsure' : ''}" cx="${x}" cy="${y}" r="${4 * u}" vector-effect="non-scaling-stroke"/>${spot ? `<text class="viz-name" x="${spot[0]}" y="${y + 4 * u}" font-size="${12 * u}" stroke-width="${3 * u}">${esc(text)}</text>` : ''}</g>`;
    }).join('');
    setHTML(pts, marks);
  };
  draw();
  el.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', () => {
    const k = Number(/** @type {HTMLElement} */ (b).dataset.z);
    view = k ? { ...view, w: Math.min(60, Math.max(0.5, view.w * k)) } : fit();
    draw();
  }));
  /** @type {{ x: number, y: number } | null} */
  let drag = null;
  svg.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY }; svg.setPointerCapture(e.pointerId); });
  svg.addEventListener('pointermove', e => {
    if (!drag) return;
    const u = view.w / (svg.clientWidth || 600);
    view = { ...view, cx: view.cx - (e.clientX - drag.x) * u, cy: view.cy - (e.clientY - drag.y) * u };
    drag = { x: e.clientX, y: e.clientY };
    draw();
  });
  for (const t of ['pointerup', 'pointercancel']) svg.addEventListener(t, () => { drag = null; });
}

/* ---------- cross references ---------- */
function drawArcs(/** @type {Element} */ el, /** @type {any} */ d) {
  if (!d.xrefs.items.length) {
    setHTML(el, `<div class="viz-pad mute">${d.deutero ? tr('The open cross-reference data does not cover the deuterocanonical books.') : tr('No cross reference for this passage.')}</div>`);
    return;
  }
  const W = 1000, H = 300;
  /** @type {Record<string, { at: number, n: number }>} */
  const at = {};
  let total = 0;
  for (const [b, n] of d.books) { at[b] = { at: total, n }; total += n; }
  const xOf = (/** @type {string} */ osis) => { const [b, c, v] = osis.split('-')[0].split('.'); return at[b] ? (at[b].at + Number(c) - 1 + Math.min(Number(v) || 1, 60) / 60) / total * W : null; };
  const from = xOf(d.osis) ?? 0;
  const top = Math.max(...d.xrefs.items.map((/** @type {any} */ i) => i.votes));
  const arcs = d.xrefs.items.slice(0, 150).reverse().map((/** @type {any} */ i) => {
    const to = xOf(i.to); if (to === null) return '';
    const rx = Math.abs(to - from) / 2, ry = Math.min(H - 12, Math.max(6, rx * 0.8));
    const s = Math.sqrt(i.votes / top);
    return `<a href="${href(i.to)}"><path class="viz-arc" d="M${from} ${H}A${rx} ${ry} 0 0 ${to > from ? 1 : 0} ${to} ${H}" stroke-width="${(0.7 + 2.6 * s).toFixed(2)}" opacity="${(0.25 + 0.6 * s).toFixed(2)}"><title>${label(i.to)}</title></path></a>`;
  }).join('');
  let free = 0;   // where the next book name may start: a name that would touch the one before is left out
  const axis = d.books.map((/** @type {[string, number]} */ [b, n], /** @type {number} */ k) => {
    const x = at[b].at / total * W, w = n / total * W, name = bk(b), half = name.length * 3.6;
    const fits = w > 17 && x + w / 2 - half > free;
    if (fits) free = x + w / 2 + half + 6;
    return `<rect class="viz-bk${k % 2 ? ' alt' : ''}" x="${x}" y="${H}" width="${w}" height="9"><title>${esc(name)}</title></rect>${fits ? `<text class="viz-bkn" x="${x + w / 2}" y="${H + 24}" text-anchor="middle">${esc(name)}</text>` : ''}`;
  }).join('');
  const row = (/** @type {any} */ i) => `<li><a href="${href(i.to)}">${label(i.to)}</a> <span class="mute">← ${label(i.from)} · ${i.votes}</span></li>`;
  setHTML(el, `<svg class="viz-arcs" viewBox="0 0 ${W} ${H + 30}" role="img" aria-label="${tr('Cross references of this passage across the books of the Bible')}">${arcs}${axis}<path class="viz-from" d="M${from} ${H - 8}l5 -9h-10z"/></svg>
    <ol class="viz-refs">${d.xrefs.items.slice(0, 24).map(row).join('')}</ol>
    ${d.xrefs.items.length > 24 ? `<details class="viz-more"><summary>${tr('All {n} cross references', { n: d.xrefs.items.length })}</summary><ol class="viz-refs">${d.xrefs.items.slice(24).map(row).join('')}</ol></details>` : ''}
    <div class="viz-foot">${d.deutero ? tr('The open cross-reference data does not cover the deuterocanonical books.') + ' ' : ''}${tr('Cross references: OpenBible.info (CC BY 4.0); the number is its readers’ votes. The data has none from or to the deuterocanonical books.')}</div>`);
}

/* ---------- Gospel parallels ---------- */
function drawParallels(/** @type {Element} */ el, /** @type {any} */ d) {
  if (!d.parallels.length) { setHTML(el, `<div class="viz-pad mute">${tr('No Gospel parallel is listed for this passage.')}</div>`); return; }
  const chapters = Object.fromEntries(d.books);
  const cell = (/** @type {string} */ g, /** @type {string[]} */ parts) => parts.length ? parts.map(p => {
    const [, c, v] = p.split('-')[0].split('.');
    const where = ((Number(c) - 1 + Number(v) / 80) / chapters[g] * 100).toFixed(1);
    return `<a href="${href(p)}">${label(p)}</a><span class="viz-pos" aria-hidden="true"><i style="left:${where}%"></i></span>`;
  }).join('') : '<span class="mute">—</span>';
  const gname = (/** @type {string} */ g) => UILANG === 'vi' ? GOSPEL_VI[g] : g;
  setHTML(el, `<div class="viz-scroll"><table class="viz-par"><thead><tr><th>${tr('Passage')}</th>${GOSPELS.map(g => `<th>${esc(gname(g))}</th>`).join('')}</tr></thead>
    <tbody>${d.parallels.map((/** @type {any} */ r) => `<tr><th scope="row">${esc(UILANG === 'vi' ? r.title_vi : r.title)}</th>${GOSPELS.map(g => `<td>${cell(g, r[g])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <div class="viz-foot">${tr('The mark under a reference shows where the passage sits in its Gospel.')}</div>`);
}
