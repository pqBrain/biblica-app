/* The views of the Visuals page (visuals.js): the places of the passage on a map, its cross references as arcs over
   the 73 books, and its Gospel parallels, genealogy and timeline (tools/visual.py, data/viz/). */
import { apiCached } from './api.js';
import { esc } from './dom.js';
import { drawEvents } from './events.js';
import { drawGenealogy } from './genealogy.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { GOSPEL_VI, bk, osisLabel } from './text.js';
import { drawJourneys } from './journeys.js';
import { bibleHref, picker, readLinks } from './pick.js';
import { drawTimeline } from './timeline.js';
import { drawTree } from './tree.js';
import { handle, media, outline, px, py, satellite } from './geo.js';

export { drawArcs, drawGenealogy, drawMap, drawParallels, drawTimeline };
export const KINDS = [['map', 'Places'], ['event', 'Events'], ['way', 'Paul’s journeys'], ['xref', 'Cross references'], ['par', 'Gospel parallels'], ['gen', 'People'], ['time', 'Timeline']];
const GOSPELS = ['Matt', 'Mark', 'Luke', 'John'];
/* Views whose text and Vietnamese wording AI drafted and the owner has not reviewed: each gets a line
   saying so. Remove a view from this list once it is reviewed. */
const UNREVIEWED = ['event', 'par', 'gen', 'time'];
/* Daniel 3 after verse 23 is numbered as the Aramaic here; Catholic Bibles read it 3,91-97. */
const catholic = (/** @type {string} */ osis) => osis.replace(/Dan\.3\.(\d+)/g, (m, v) => Number(v) >= 24 ? `Dan.3.${Number(v) + 67}` : m);
const label = (/** @type {string} */ osis) => esc(osisLabel(catholic(osis)));

/** the line under a view whose text AI drafted @param {Element} el @param {string} kind */
export function draftNote(el, kind) {
  if (!UNREVIEWED.includes(kind)) return;
  const note = el.appendChild(document.createElement('div'));
  note.className = 'viz-foot';
  note.textContent = tr('Draft written by AI, not yet reviewed by the library owner.');
}

/** Draws one view of a passage into `el`; a later call on the same page wins (the element is gone).
 * @param {Element} el @param {string} ref @param {string} kind one of KINDS */
export async function drawVisual(el, ref, kind) {
  setHTML(el, `<div class="viz-pad"><span class="spinner"></span>${tr('Loading…')}</div>`);
  try {
    const d = await apiCached('/api/visual', { ref });
    if (d.error) throw new Error(d.error);
    const told = kind === 'event' ? d.events?.length : kind === 'way' ? d.journey : null;
    const map = (kind === 'map' && d.places?.length) || told ? await apiCached('/api/visual', { map: '1' }) : null;
    const list = told ? await apiCached('/api/visual', { list: kind }) : null;
    if (!el.isConnected) return;
    if (kind === 'event' || kind === 'way') {
      if (!told) setHTML(el, `<div class="card viz viz-pad mute">${tr(kind === 'way' ? 'Paul’s journeys do not pass through this passage.' : 'No event of the list is told in this passage.')}</div>`);
      else if (kind === 'way') drawJourneys(el, list, map, d.journey);
      else drawEvents(el, list, map, '', d.events);
      if (told) draftNote(/** @type {Element} */ (el.firstElementChild), kind);
      return;
    }
    if (kind === 'map') await drawMap(el, d, map);
    else if (kind === 'xref') drawArcs(el, d);
    else if (kind === 'par') drawParallels(el, d);
    else if (kind === 'gen') await drawFamilies(el, d, ref);
    else drawTimeline(el, d);
    draftNote(el, kind);
  } catch (e) {
    const song = /^Daniel 3,24-90 /.test(e.message);     // a passage we can read, but have nothing for
    if (el.isConnected) setHTML(el, `<div class="viz-pad err">${e.status === 400 && !song ? tr('Not a Bible reference: {ref}. Write it like {ex}.', { ref: esc(ref), ex: '<code>Mc 4,35-41</code>' }) : esc(tr(e.message))}</div>`);
  }
}

/* The tree opened at the passage, and under it, folded, the families of the people named there.
   A passage whose people are not in the tree (Peter, Zebedee's sons) shows the families alone. */
async function drawFamilies(/** @type {Element} */ el, /** @type {any} */ d, /** @type {string} */ ref) {
  const family = await apiCached('/api/visual', { list: 'tree' });
  if (!el.isConnected) return;
  const g = d.genealogy;
  if (family.error || !g || ![...g.named, ...g.alone].some((/** @type {string} */ id) => family.people[id])) { drawGenealogy(el, d); return; }
  setHTML(el, `<div class="vz-tree"></div><details class="vz-families"><summary>${tr('Families of the people of this passage')}</summary><div></div></details>`);
  drawTree(/** @type {Element} */ (el.querySelector('.vz-tree')), family, { ref });
  drawGenealogy(/** @type {Element} */ (el.querySelector('.vz-families > div')), d);
}

/* ---------- map ---------- */
async function drawMap(/** @type {Element} */ el, /** @type {any} */ d, /** @type {any} */ map) {
  if (!d.places.length) { setHTML(el, `<div class="viz-pad mute">${tr('No place is named in this passage.')}</div>`); return; }
  const name = (/** @type {any} */ p) => UILANG === 'vi' ? p.name : p.en;
  const m = await media();
  if (!el.isConnected) return;
  setHTML(el, `<div class="viz-map"><svg role="img" aria-label="${tr('Map of the places of this passage')}">
      <g>${outline(map.land, 'viz-land', true)}${outline(map.lakes, 'viz-water', true)}${outline(map.rivers, 'viz-river', false)}</g><g class="viz-sat"></g><g class="viz-pts"></g></svg>
    <div class="viz-zoom"><button type="button" data-z="0.6" aria-label="${tr('Zoom in')}">+</button><button type="button" data-z="1.667" aria-label="${tr('Zoom out')}">−</button><button type="button" data-z="0" aria-label="${tr('Fit the places')}">⤢</button></div></div>
    <ul class="viz-places">${d.places.map((/** @type {any} */ p) => `<li><button type="button" class="viz-place" data-place="${d.places.indexOf(p)}">${esc(name(p))}</button>${UILANG === 'vi' && p.name !== p.en ? ` <span class="mute">${esc(p.en)}</span>` : ''}${p.score < 500 ? ` <span class="mute">(${tr('location uncertain')})</span>` : ''} ${p.verses.slice(0, 4).map((/** @type {string} */ v) => `<a href="${bibleHref(v)}">${label(v)}</a>`).join(', ')}${p.n > 4 ? '…' : ''}</li>`).join('')}</ul>
    <div class="viz-foot">${d.places_total > d.places.length ? tr('{n} of {t} places shown.', { n: d.places.length, t: d.places_total }) + ' ' : ''}${m.on ? tr('Satellite pictures: Copernicus Sentinel-2 (ESA) and NASA Blue Marble.') + ' ' : ''}${tr('Places: OpenBible.info (CC BY 4.0). Base map: Natural Earth.')}</div>`);
  const svg = /** @type {SVGSVGElement} */ (el.querySelector('svg'));
  const pts = /** @type {Element} */ (el.querySelector('.viz-pts'));
  const sat = satellite(svg, /** @type {SVGGElement} */ (el.querySelector('.viz-sat')), m);
  const xs = d.places.map((/** @type {any} */ p) => px(p.lon)), ys = d.places.map((/** @type {any} */ p) => py(p.lat));
  const ratio = 0.62;
  const fit = () => {
    const w = Math.max(d.places.length > 1 ? (m.on ? 0.12 : 3) : (m.on ? 1.4 : 7), (Math.max(...xs) - Math.min(...xs)) * 1.3, (Math.max(...ys) - Math.min(...ys)) * 1.3 / ratio);
    return { cx: (Math.min(...xs) + Math.max(...xs)) / 2, cy: (Math.min(...ys) + Math.max(...ys)) / 2, w };
  };
  let view = fit();
  /** @type {any} */
  let chosen = null;
  const show = picker(el, () => { chosen = null; draw(); });
  const choose = (/** @type {number} */ i) => {
    chosen = d.places[i];
    draw();
    show(`<b>${esc(name(chosen))}</b> <span class="mute">${chosen.verses.slice(0, 6).map((/** @type {string} */ v) => label(v)).join(', ')}${chosen.n > 6 ? '…' : ''}</span> ${readLinks(chosen.verses[0])}`);
  };
  el.querySelectorAll('button[data-place]').forEach(b => b.addEventListener('click', () => {
    const p = d.places[Number(/** @type {HTMLElement} */ (b).dataset.place)];
    view = { ...view, cx: px(p.lon), cy: py(p.lat) };
    choose(d.places.indexOf(p));
  }));
  const draw = () => {
    const h = view.w * ratio;
    svg.setAttribute('viewBox', `${view.cx - view.w / 2} ${view.cy - h / 2} ${view.w} ${h}`);
    sat(view);
    const u = view.w / Math.max(280, svg.clientWidth || 600);   // one screen pixel
    /** @type {number[][]} */
    const taken = [];
    const marks = [...d.places].sort((a, b) => b.n - a.n).map(p => {
      const x = px(p.lon), y = py(p.lat), text = name(p), w = (text.length * 6.6 + 8) * u, hh = 14 * u;
      // the label right of its point, else left of it; left out when both would cover another
      const spot = [[x + 6 * u, y - hh / 2], [x - 6 * u - w, y - hh / 2]].find(([lx, ly]) => !taken.some(t => lx < t[0] + t[2] && t[0] < lx + w && ly < t[1] + hh && t[1] < ly + hh));
      if (spot) taken.push([spot[0], spot[1], w]);
      return `<g data-place="${d.places.indexOf(p)}"><title>${esc(text)}</title><circle class="viz-dot${p.score < 500 ? ' unsure' : ''}${p === chosen ? ' on' : ''}" cx="${x}" cy="${y}" r="${4 * u}" vector-effect="non-scaling-stroke"/>${spot ? `<text class="viz-name" x="${spot[0]}" y="${y + 4 * u}" font-size="${12 * u}" stroke-width="${3 * u}">${esc(text)}</text>` : ''}</g>`;
    }).join('');
    setHTML(pts, marks);
  };
  draw();
  el.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', () => {
    const k = Number(/** @type {HTMLElement} */ (b).dataset.z);
    view = k ? { ...view, w: Math.min(60, Math.max(m.on ? 0.08 : 0.5, view.w * k)) } : fit();
    draw();
  }));
  handle(svg, { get: () => view, set: v => { view = v; draw(); }, min: () => (m.on ? 0.08 : 0.5),
    tap: hit => choose(Number(hit.getAttribute('data-place'))) });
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
  const drawn = d.xrefs.items.slice(0, 150).reverse();
  const arcs = drawn.map((/** @type {any} */ i, /** @type {number} */ k) => {
    const to = xOf(i.to); if (to === null) return '';
    const rx = Math.abs(to - from) / 2, ry = Math.min(H - 12, Math.max(6, rx * 0.8));
    const s = Math.sqrt(i.votes / top);
    return `<path class="viz-arc" data-i="${k}" role="button" tabindex="0" d="M${from} ${H}A${rx} ${ry} 0 0 ${to > from ? 1 : 0} ${to} ${H}" stroke-width="${(0.7 + 2.6 * s).toFixed(2)}" opacity="${(0.25 + 0.6 * s).toFixed(2)}"><title>${label(i.to)}</title></path>`;
  }).join('');
  let free = 0;   // where the next book name may start: a name that would touch the one before is left out
  const axis = d.books.map((/** @type {[string, number]} */ [b, n], /** @type {number} */ k) => {
    const x = at[b].at / total * W, w = n / total * W, name = bk(b), half = name.length * 3.6;
    const fits = w > 17 && x + w / 2 - half > free;
    if (fits) free = x + w / 2 + half + 6;
    return `<rect class="viz-bk${k % 2 ? ' alt' : ''}" x="${x}" y="${H}" width="${w}" height="9"><title>${esc(name)}</title></rect>${fits ? `<text class="viz-bkn" x="${x + w / 2}" y="${H + 24}" text-anchor="middle">${esc(name)}</text>` : ''}`;
  }).join('');
  const row = (/** @type {any} */ i) => `<li><a href="${bibleHref(i.to)}">${label(i.to)}</a> <span class="mute">← ${label(i.from)} · ${i.votes}</span></li>`;
  setHTML(el, `<svg class="viz-arcs" viewBox="0 0 ${W} ${H + 30}" role="img" aria-label="${tr('Cross references of this passage across the books of the Bible')}">${arcs}${axis}<path class="viz-from" d="M${from} ${H - 8}l5 -9h-10z"/></svg>
    <ol class="viz-refs">${d.xrefs.items.slice(0, 24).map(row).join('')}</ol>
    ${d.xrefs.items.length > 24 ? `<details class="viz-more"><summary>${tr('All {n} cross references', { n: d.xrefs.items.length })}</summary><ol class="viz-refs">${d.xrefs.items.slice(24).map(row).join('')}</ol></details>` : ''}
    <div class="viz-foot">${d.deutero ? tr('The open cross-reference data does not cover the deuterocanonical books.') + ' ' : ''}${tr('Cross references: OpenBible.info (CC BY 4.0); the number is its readers’ votes. The data has none from or to the deuterocanonical books.')}</div>`);
  const show = picker(el, () => el.querySelectorAll('.viz-arc').forEach(a => a.classList.remove('on')));
  el.querySelectorAll('.viz-arc').forEach(a => {
    const act = () => {
      const i = drawn[Number(a.getAttribute('data-i'))];
      el.querySelectorAll('.viz-arc').forEach(x => x.classList.toggle('on', x === a));
      show(`<b>${label(i.from)} → ${label(i.to)}</b> <span class="mute">${i.votes}</span> ${readLinks(i.to)}`);
    };
    a.addEventListener('click', act);
    a.addEventListener('keydown', e => { if (/** @type {KeyboardEvent} */ (e).key === 'Enter') act(); });
  });
}

/* ---------- Gospel parallels ---------- */
function drawParallels(/** @type {Element} */ el, /** @type {any} */ d) {
  if (!d.parallels.length) { setHTML(el, `<div class="viz-pad mute">${tr('No Gospel parallel is listed for this passage.')}</div>`); return; }
  const chapters = Object.fromEntries(d.books);
  const cell = (/** @type {string} */ g, /** @type {string[]} */ parts) => parts.length ? parts.map(p => {
    const [, c, v] = p.split('-')[0].split('.');
    const where = ((Number(c) - 1 + Number(v) / 80) / chapters[g] * 100).toFixed(1);
    return `<button type="button" class="viz-cell" aria-pressed="false" data-ref="${esc(p)}">${label(p)}</button><span class="viz-pos" aria-hidden="true"><i style="left:${where}%"></i></span>`;
  }).join('') : '<span class="mute">—</span>';
  const gname = (/** @type {string} */ g) => UILANG === 'vi' ? GOSPEL_VI[g] : g;
  setHTML(el, `<div class="viz-scroll"><table class="viz-par"><thead><tr><th>${tr('Passage')}</th>${GOSPELS.map(g => `<th>${esc(gname(g))}</th>`).join('')}</tr></thead>
    <tbody>${d.parallels.map((/** @type {any} */ r) => `<tr><th scope="row">${esc(UILANG === 'vi' ? r.title_vi : r.title)}</th>${GOSPELS.map(g => `<td>${cell(g, r[g])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <div class="viz-foot">${tr('The mark under a reference shows where the passage sits in its Gospel.')}</div>`);
  const cells = /** @type {HTMLElement[]} */ ([...el.querySelectorAll('.viz-cell')]);
  const clear = () => cells.forEach(c => c.setAttribute('aria-pressed', 'false'));
  const show = picker(el, clear);
  cells.forEach(c => c.addEventListener('click', () => {
    clear();
    c.setAttribute('aria-pressed', 'true');
    const title = c.closest('tr')?.querySelector('th')?.textContent || '';
    show(`<b>${esc(title)}</b> <span class="mute">${label(c.dataset.ref || '')}</span> ${readLinks(c.dataset.ref || '')}`);
  }));
}
