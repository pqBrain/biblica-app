/* The Visuals page, People: one tree from Adam to Jesus to drag through, the two genealogies side
   by side from David on, the other children folded until asked for (tools/viz_genealogy.py tree).
   A tap stays in the picture: it opens the person beside the tree. */
import { apiCached } from './api.js';
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { bibleHref } from './pick.js';
import { drawProfile } from './profile.js';
import { bk, osisLabel } from './text.js';

const PITCH = 60, W = 146, H = 40, SIDE = 165, BRANCH = 500, COL = 158;
/** passages a reader can jump to: [OSIS, where the view lands] */
const PASSAGES = [['Matt.1.1-Matt.1.17', 'first'], ['Luke.3.23-Luke.3.38', 'last'], ['Gen.5.1-Gen.5.32', 'first'], ['Gen.11.10-Gen.11.26', 'first'], ['1Sam.16.1-1Sam.16.13', 'last']];
/** [first row, name, first book, last book or chapters] */
const ERAS = /** @type {[number, string, string, string][]} */ ([[0, 'The beginnings', 'Gen', '1–11'], [20, 'The patriarchs', 'Gen', '12–50'],
  [25, 'The exodus', 'Exod', 'Josh'], [30, 'The judges', 'Judg', '1Sam'], [34, 'The kings', '2Sam', '2Kgs'], [54, 'Exile and return', 'Ezra', 'Neh'],
  [56, 'Before the New Testament', '', ''], [74, 'The Gospels', 'Matt', 'Luke']]);
const books = (/** @type {string} */ a, /** @type {string} */ b) => !a ? '' : /^\d+–/.test(b) ? `${bk(a)} ${b}` : `${bk(a)} – ${bk(b)}`;

/** the lines of the tree as rows: a place for every man of the spine
 * @param {any} d /api/visual?list=tree */
export function layout(d) {
  const { trunk, matthew, luke, end } = d.spine;
  const fork = trunk.length - 1, join = trunk.length + luke.length;
  /* Matthew's shorter line is spread so that the men both name stand level */
  const knots = [[-1, fork], ...d.same.map((/** @type {number[]} */ [m, l]) => [m, trunk.length + l]), [matthew.length, join]];
  const mrow = (/** @type {number} */ i) => {
    const k = knots.findIndex(x => x[0] >= i);
    const [a, ra] = knots[k - 1], [b, rb] = knots[k];
    return ra + (i - a) * (rb - ra) / (b - a);
  };
  /** @type {Map<string, { id: string, row: number, x: number, line: string, mref: string, lref: string, mother: string, up: string, down: string[] }>} */
  const spine = new Map();
  const put = (/** @type {any[]} */ [id, mref, lref, mother], /** @type {number} */ row, /** @type {number} */ x, /** @type {string} */ line) =>
    spine.set(id, { id, row, x, line, mref, lref, mother, up: '', down: [] });
  trunk.forEach((/** @type {any[]} */ r, /** @type {number} */ i) => put(r, i, 0, 'trunk'));
  matthew.forEach((/** @type {any[]} */ r, /** @type {number} */ i) => put(r, mrow(i), -SIDE, 'matthew'));
  luke.forEach((/** @type {any[]} */ r, /** @type {number} */ i) => put(r, trunk.length + i, SIDE, 'luke'));
  end.forEach((/** @type {any[]} */ r, /** @type {number} */ i) => put(r, join + i, 0, 'end'));
  const chain = (/** @type {any[][]} */ rows) => rows.map(r => r[0]);
  const link = (/** @type {string[]} */ ids) => ids.slice(1).forEach((id, i) => {
    const up = /** @type {any} */ (spine.get(ids[i])), down = /** @type {any} */ (spine.get(id));
    if (!up.down.includes(id)) up.down.push(id);
    down.up = down.up ? `${down.up} ${up.id}` : up.id;
  });
  link([...chain(trunk), ...chain(matthew), ...chain(end)]);
  link([trunk[fork][0], ...chain(luke), end[0][0]]);
  return { spine, fork, join, same: d.same.map((/** @type {number[]} */ [m, l]) => [matthew[m][0], luke[l][0]]) };
}

/** where the boxes of the unfolded branches go: each branch takes the first free columns outside
 * the lines @param {ReturnType<typeof layout>} tree @param {Record<string, string[]>} kids @param {Set<string>} open */
export function branches(tree, kids, open) {
  /** @type {Map<string, { x: number, row: number, up: string }>} */
  const at = new Map();
  const taken = { '-1': /** @type {number[]} */ ([]), 1: /** @type {number[]} */ ([]) };
  const width = (/** @type {string} */ id) => (open.has(id) && kids[id]?.length ? kids[id].reduce((n, k) => n + width(k), 0) : 1);
  for (const p of [...tree.spine.values()].sort((a, b) => a.row - b.row)) {
    if (!open.has(p.id) || !kids[p.id]?.length) continue;
    const side = p.line === 'luke' ? 1 : -1, sky = taken[side];
    /** @type {Set<number>} */
    const rows = new Set();
    const walk = (/** @type {string} */ id, /** @type {number} */ row) => { rows.add(row); if (open.has(id)) (kids[id] || []).forEach(k => walk(k, row + 1)); };
    const first = Math.round(p.row) + 1;
    kids[p.id].forEach(k => walk(k, first));
    const from = Math.max(0, ...[...rows].map(r => sky[r] || 0));
    let next = from;
    const place = (/** @type {string} */ id, /** @type {number} */ row, /** @type {string} */ up) => {
      const w = width(id), x = side * (BRANCH + (next + (w - 1) / 2) * COL);
      at.set(id, { x, row, up });
      if (open.has(id) && kids[id]?.length) kids[id].forEach(k => place(k, row + 1, id));
      else next++;
    };
    kids[p.id].forEach(k => place(k, first, p.id));
    rows.forEach(r => { sky[r] = next; });
  }
  return at;
}

/** the steps from the spine down to `id`, to unfold it @param {Record<string, string[]>} kids @param {string} id */
function pathTo(kids, id) {
  /** @type {Record<string, string>} */
  const up = {};
  for (const [p, list] of Object.entries(kids)) list.forEach(c => { up[c] = p; });
  const out = [];
  for (let at = up[id]; at && !out.includes(at); at = up[at]) out.push(at);
  return out;
}

/** @param {Element} el @param {any} d /api/visual?list=tree @param {{ item?: string, ref?: string }} [start] */
export function drawTree(el, d, start = {}) {
  const tree = layout(d);
  const P = d.people, kids = /** @type {Record<string, string[]>} */ (d.kids);
  const name = (/** @type {string} */ id) => (UILANG === 'vi' && P[id]?.[1]) || P[id]?.[0] || id;
  /** @type {Set<string>} */
  const open = new Set();
  /** @type {Set<string>} */
  let lit = new Set();
  let chosen = '', passage = start.ref || '';
  let z = 1, tx = 0, ty = 0;
  const last = tree.join + d.spine.end.length - 1;

  setHTML(el, `<div class="vt">
    <div class="vt-bar"><div class="vt-passages" role="group" aria-label="${tr('Passage')}">${PASSAGES.map(([r]) => `<button type="button" data-ref="${r}" aria-pressed="false">${esc(osisLabel(r))}</button>`).join('')}</div>
      <div class="vt-zoom"><button type="button" data-z="0.8" aria-label="${tr('Zoom out')}">−</button><button type="button" data-z="1.25" aria-label="${tr('Zoom in')}">+</button><button type="button" data-z="0">${tr('Whole tree')}</button></div></div>
    <div class="vt-key"><span class="trunk">${tr('Common line')}</span><span class="matthew">${tr('Matthew 1: through Solomon')}</span><span class="luke">${tr('Luke 3: through Nathan')}</span></div>
    <div class="vt-body">
      <div class="vt-canvas" tabindex="0" role="application" aria-label="${tr('Family tree from Adam to Jesus: drag to move, arrows to scroll')}">
        <div class="vt-world"></div><div class="vt-eras" aria-hidden="true"></div>
        <span class="vt-hint">${tr('Drag to see earlier and later generations')}</span>
        <div class="vt-map" aria-hidden="true"><i></i></div>
      </div>
      <aside class="vt-side" aria-live="polite"></aside>
    </div>
    <div class="viz-foot">${tr('People and family links: Theographic Bible Metadata (CC BY-SA 4.0), with changes by Biblica.')}</div></div>`);
  const root = /** @type {HTMLElement} */ (el.querySelector('.vt'));
  const canvas = /** @type {HTMLElement} */ (root.querySelector('.vt-canvas'));
  const world = /** @type {HTMLElement} */ (root.querySelector('.vt-world'));
  const eras = /** @type {HTMLElement} */ (root.querySelector('.vt-eras'));
  const side = /** @type {HTMLElement} */ (root.querySelector('.vt-side'));
  const window_ = /** @type {HTMLElement} */ (root.querySelector('.vt-map i'));
  setHTML(eras, ERAS.map(([, n, a, b]) => `<div><b>${tr(n)}</b><small>${esc(books(a, b))}</small></div>`).join(''));
  const y = (/** @type {number} */ row) => 40 + row * PITCH;
  const height = y(last) + 60;
  /** @type {{ x0: number, x1: number }} */
  let span = { x0: -260, x1: 260 };

  const box = (/** @type {string} */ id, /** @type {number} */ x, /** @type {number} */ row, /** @type {string} */ cls) =>
    `<button type="button" class="vt-p ${cls}${P[id][2] === 'F' ? ' f' : ''}${lit.has(id) ? ' lit' : ''}${id === chosen ? ' on' : ''}" data-id="${id}" style="left:${x - W / 2}px;top:${y(row) - H / 2}px">${esc(name(id))}</button>`;

  const draw = () => {
    const side_ = branches(tree, kids, open);
    const xs = [...side_.values()].map(b => b.x);
    span = { x0: Math.min(-460, ...xs.map(x => x - 90)), x1: Math.max(460, ...xs.map(x => x + 90)) };
    const paths = { trunk: '', matthew: '', luke: '', same: '', side: '' };
    const out = [];
    for (const p of tree.spine.values()) {
      for (const c of p.down) {
        const q = /** @type {any} */ (tree.spine.get(c));
        const kind = q.line === 'matthew' || p.line === 'matthew' ? 'matthew' : q.line === 'luke' || p.line === 'luke' ? 'luke' : 'trunk';
        const y0 = y(p.row) + H / 2, y1 = y(q.row) - H / 2, mid = Math.min(40, (y1 - y0) / 2);
        paths[kind] += p.x === q.x ? `M${p.x} ${y0}V${y1}` : `M${p.x} ${y0}C${p.x} ${y0 + mid} ${q.x} ${y1 - mid} ${q.x} ${y1}`;
      }
      out.push(box(p.id, p.x, p.row, p.line));
      const n = kids[p.id]?.length;
      if (n) {
        const cx = p.x === 0 ? -160 : p.x + Math.sign(p.x) * 150;
        out.push(`<button type="button" class="vt-fold" data-fold="${p.id}" aria-expanded="${open.has(p.id)}" style="left:${cx - 48}px;top:${y(p.row) - 15}px">${open.has(p.id) ? '−' : '+'} ${tr('{n} more', { n })}</button>`);
        paths.side += `M${cx + (cx < p.x ? 48 : -48)} ${y(p.row)}H${p.x + (cx < p.x ? -W / 2 : W / 2)}`;
      }
      if (p.mother && P[p.mother]) {
        const mx = p.line === 'matthew' ? p.x - 150 : p.x + 150;
        const my = y(p.row) + (p.line === 'matthew' ? 36 : 0);
        out.push(`<button type="button" class="vt-mother" data-id="${p.mother}" style="left:${mx - 60}px;top:${my - 14}px">${tr('mother: {name}', { name: esc(name(p.mother)) })}</button>`);
      }
    }
    for (const [a, b] of tree.same) {
      const p = /** @type {any} */ (tree.spine.get(a)), q = /** @type {any} */ (tree.spine.get(b));
      paths.same += `M${p.x + W / 2} ${y(p.row)}L${q.x - W / 2} ${y(q.row)}`;
    }
    for (const [id, b] of side_) {
      const inner = tree.spine.has(b.up);
      const from = inner ? /** @type {any} */ (tree.spine.get(b.up)) : side_.get(b.up);
      const n = kids[id]?.length;
      const x0 = inner ? (from.x === 0 ? -160 : from.x + Math.sign(from.x) * 150) : from.x;
      const y0 = inner ? y(from.row) + 15 : y(from.row) + H / 2 + (kids[b.up]?.length ? 8 : 0);
      paths.side += `M${x0} ${y0}V${y(b.row) - H / 2 - 8}H${b.x}V${y(b.row) - H / 2}`;
      out.push(box(id, b.x, b.row, 'side'));
      if (n) out.push(`<button type="button" class="vt-fold small" data-fold="${id}" aria-expanded="${open.has(id)}" style="left:${b.x + W / 2 - 34}px;top:${y(b.row) + H / 2 - 7}px">${open.has(id) ? '−' : '+'}${n}</button>`);
    }
    const tall = Math.max(height, ...[...side_.values()].map(b => y(b.row) + 60));
    setHTML(world, `<svg width="${span.x1 - span.x0}" height="${tall}" viewBox="${span.x0} 0 ${span.x1 - span.x0} ${tall}" style="left:${span.x0}px" aria-hidden="true">${Object.entries(paths).map(([k, v]) => `<path class="vt-l ${k}" d="${v}"/>`).join('')}</svg>${out.join('')}`);
    move();
  };

  /* the view never leaves the tree behind */
  const clamp = () => {
    const w = canvas.clientWidth || 600, h = canvas.clientHeight || 500;
    const slack = w / 2;
    tx = Math.min(slack - span.x0 * z, Math.max(w - slack - span.x1 * z, tx));
    ty = Math.min(h / 3, Math.max(h * 2 / 3 - height * z, ty));
  };
  const move = () => {
    clamp();
    world.style.transform = `translate(${tx}px, ${ty}px) scale(${z})`;
    const h = canvas.clientHeight || 500;
    [...eras.children].forEach((e, i) => {
      const top = ty + (ERAS[i][0] === 0 ? 0 : (y(ERAS[i][0]) - PITCH / 2) * z);
      const bottom = ty + (i + 1 < ERAS.length ? (y(ERAS[i + 1][0]) - PITCH / 2) * z : height * z);
      const s = /** @type {HTMLElement} */ (e);
      s.hidden = bottom < 30 || top > h;
      s.style.transform = `translateY(${Math.min(Math.max(top, 0), Math.max(top, bottom - 44))}px)`;
    });
    window_.style.top = `${Math.max(0, Math.min(96, -ty / z / height * 100))}%`;
    window_.style.height = `${Math.max(4, Math.min(100, h / z / height * 100))}%`;
  };
  /** brings a person into the middle @param {string} id @param {number} [where] 0 top to 1 bottom */
  const goto = (id, where = 0.4) => {
    const p = tree.spine.get(id) || branches(tree, kids, open).get(id);
    if (!p) return;
    const narrowed = canvas.clientWidth < 560;
    tx = canvas.clientWidth / 2 - (narrowed || !tree.spine.has(id) ? p.x : p.x / 3) * z;
    ty = canvas.clientHeight * where - y(p.row) * z;
    world.classList.add('glide');
    move();
    setTimeout(() => world.classList.remove('glide'), 500);
  };
  /** unfolds what hides these people @param {string[]} ids */
  const unfold = ids => ids.forEach(id => { if (!tree.spine.has(id)) pathTo(kids, id).forEach(p => open.add(p)); });

  const person = async (/** @type {string} */ id) => {
    chosen = id;
    world.querySelectorAll('.vt-p').forEach(b => b.classList.toggle('on', /** @type {HTMLElement} */ (b).dataset.id === id));
    const p = tree.spine.get(id);
    const where = !p ? tr('Another branch of the family') : p.line === 'matthew' ? tr('Matthew’s genealogy') : p.line === 'luke' ? tr('Luke’s genealogy') : p.line === 'end' ? tr('Where the two lines meet') : tr('Common line');
    const tap = (/** @type {string} */ q) => `<button type="button" class="vt-go" data-go="${q}">${esc(name(q))}</button>`;
    const ref = (/** @type {string} */ r) => `<a class="vz-ref" href="${esc(bibleHref(r))}">${esc(osisLabel(r))}</a>`;
    const parents = p ? p.up.split(' ').filter(Boolean) : Object.keys(kids).filter(k => kids[k].includes(id));
    const next = p?.down || [], others = kids[id] || [];
    const refs = [...new Set([p?.mref, p?.lref, P[id][3]].filter(Boolean))];
    const list = (/** @type {string} */ t, /** @type {string[]} */ ids) => ids.length ? `<p><b>${t}</b><span class="vt-names">${ids.map(tap).join('')}</span></p>` : '';
    setHTML(side, `<h2>${esc(name(id))}</h2><p class="mute">${where}</p>
      ${id === 'jesus_905' ? `<p><b>${tr('Parents')}</b><span>${tr('Son of Mary. People took Joseph for his father (Luke 3:23).')}</span></p>` : list(parents.length > 1 ? tr('Father, in each line') : tr('Parent'), parents)}
      ${list(tr('The line goes on with'), next)}${list(tr('Other children'), others)}
      ${refs.length ? `<p><b>${tr('Named in')}</b><span class="vt-names">${refs.map(ref).join('')}</span></p>` : ''}
      <div class="vt-events"></div><div class="vt-profile"></div>`);
    side.scrollTop = 0;
    const events = await apiCached('/api/visual', { list: 'event' }).catch(() => null);
    if (chosen !== id || !side.isConnected) return;
    const mine = (events?.events || []).filter((/** @type {any} */ e) => e.people.some((/** @type {any[]} */ x) => x[0] === id));
    if (mine.length) setHTML(/** @type {Element} */ (side.querySelector('.vt-events')), `<details><summary>${tr('Events in this life ({n})', { n: mine.length })}</summary><ul>${mine.map((/** @type {any} */ e) => `<li><a href="#/visual?${new URLSearchParams({ view: 'event', item: e.id })}">${esc(UILANG === 'vi' ? e.vi : e.en)}</a></li>`).join('')}</ul></details>`);
    drawProfile(/** @type {Element} */ (side.querySelector('.vt-profile')), 'person', id, name(id)).catch(() => {});
  };

  const read = async (/** @type {string} */ ref, /** @type {string} */ land) => {
    passage = ref;
    root.querySelectorAll('[data-ref]').forEach(b => b.setAttribute('aria-pressed', String(/** @type {HTMLElement} */ (b).dataset.ref === ref)));
    const a = await apiCached('/api/visual', { ref }).catch(() => null);
    if (passage !== ref || !root.isConnected) return;
    const g = a?.genealogy;
    const ids = [...(g?.named || []), ...(g?.alone || [])].filter((/** @type {string} */ id) => P[id]);
    unfold(ids);
    const shown = branches(tree, kids, open);
    lit = new Set(ids.filter((/** @type {string} */ id) => tree.spine.has(id) || shown.has(id)));
    /* a genealogy of Jesus lights its own line, not the other one */
    const other = /^Matt\.1\./.test(ref) ? 'luke' : /^Luke\.3\./.test(ref) ? 'matthew' : '';
    for (const id of lit) if (other && tree.spine.get(id)?.line === other) lit.delete(id);
    /* each genealogy lights every person of its own line, also where the verse tags miss one */
    const line = ref === PASSAGES[0][0] ? 'mref' : ref === PASSAGES[1][0] ? 'lref' : '';
    if (line) for (const p of tree.spine.values()) if (/** @type {any} */ (p)[line]) lit.add(p.id);
    draw();
    const at = [...lit].map(id => ({ id, row: (tree.spine.get(id) || shown.get(id))?.row || 0 })).sort((p, q) => p.row - q.row);
    const hit = land === 'last' ? at[at.length - 1] : at[0];
    if (hit) { goto(hit.id, land === 'last' ? 0.7 : 0.15); person(hit.id); }
  };

  root.querySelectorAll('[data-ref]').forEach((b, i) => b.addEventListener('click', () => read(PASSAGES[i][0], PASSAGES[i][1])));
  const zoom = (/** @type {number} */ k, /** @type {number} */ cx, /** @type {number} */ cy) => {
    const to = Math.min(1.6, Math.max(0.12, z * k));
    tx = cx - (cx - tx) * to / z;
    ty = cy - (cy - ty) * to / z;
    z = to;
    move();
  };
  root.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', () => {
    const k = Number(/** @type {HTMLElement} */ (b).dataset.z);
    if (k) return zoom(k, canvas.clientWidth / 2, canvas.clientHeight / 2);
    z = Math.max(0.12, canvas.clientHeight / height);
    tx = canvas.clientWidth / 2;
    ty = 0;
    move();
    return undefined;
  }));

  /* drag, two fingers to zoom; a press that did not move is a tap */
  /** @type {Map<number, { x: number, y: number }>} */
  const fingers = new Map();
  let moved = false, far = 0;
  canvas.addEventListener('pointerdown', e => {
    if (/** @type {Element} */ (e.target).closest('.vt-map')) return;
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (fingers.size === 1) { moved = false; far = 0; }
  });
  canvas.addEventListener('pointermove', e => {
    const was = fingers.get(e.pointerId);
    if (!was) return;
    if (e.pointerType === 'mouse' && !e.buttons) { fingers.delete(e.pointerId); return; }
    const now = { x: e.clientX, y: e.clientY };
    far += Math.hypot(now.x - was.x, now.y - was.y);
    if (fingers.size === 2) {
      const other = /** @type {{ x: number, y: number }} */ ([...fingers].find(([k]) => k !== e.pointerId)?.[1]);
      const r = canvas.getBoundingClientRect();
      const before = Math.hypot(was.x - other.x, was.y - other.y), after = Math.hypot(now.x - other.x, now.y - other.y);
      if (before > 0) zoom(after / before, (now.x + other.x) / 2 - r.left, (now.y + other.y) / 2 - r.top);
      moved = true;
    } else if (moved || far > 6) {
      if (!moved) { moved = true; canvas.setPointerCapture(e.pointerId); canvas.classList.add('dragging'); }
      tx += now.x - was.x;
      ty += now.y - was.y;
      move();
    }
    fingers.set(e.pointerId, now);
  });
  for (const t of ['pointerup', 'pointercancel']) canvas.addEventListener(t, e => {
    fingers.delete(/** @type {PointerEvent} */ (e).pointerId);
    canvas.classList.remove('dragging');
  });
  canvas.addEventListener('click', e => {
    const b = /** @type {HTMLElement | null} */ (/** @type {Element} */ (e.target).closest('[data-id], [data-fold]'));
    if (!b || (moved && e.detail)) return;      // the end of a drag; a click from the keyboard has detail 0
    const fold = b.dataset.fold;
    if (fold) {
      if (open.has(fold)) open.delete(fold); else open.add(fold);
      draw();
      const first = kids[fold]?.[0];
      if (open.has(fold) && first) goto(first, 0.4);
      /** @type {HTMLElement | null} */ (world.querySelector(`[data-fold="${fold}"]`))?.focus({ preventScroll: true });
    } else if (b.dataset.id) person(b.dataset.id);
  });
  /* a focused box outside the window comes into it */
  world.addEventListener('focusin', e => {
    const b = /** @type {HTMLElement} */ (e.target);
    canvas.scrollTop = 0; canvas.scrollLeft = 0;
    if (!b.matches(':focus-visible')) return;
    const c = canvas.getBoundingClientRect(), r = b.getBoundingClientRect();
    if (r.top < c.top || r.bottom > c.bottom) ty += c.top + c.height / 2 - r.top;
    if (r.left < c.left || r.right > c.right) tx += c.left + c.width / 2 - r.left;
    move();
  });
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    const r = canvas.getBoundingClientRect();
    if (e.ctrlKey || e.metaKey) zoom(Math.exp(-e.deltaY / 200), e.clientX - r.left, e.clientY - r.top);
    else { tx -= e.deltaX; ty -= e.deltaY; move(); }
  }, { passive: false });
  canvas.addEventListener('keydown', e => {
    const step = /** @type {Record<string, number[]>} */ ({ ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [1, 0], ArrowRight: [-1, 0] })[e.key];
    if (!step) return;
    e.preventDefault();
    tx += step[0] * 80;
    ty += step[1] * 80;
    move();
  });
  const strip = /** @type {HTMLElement} */ (root.querySelector('.vt-map'));
  strip.addEventListener('click', e => {
    const r = strip.getBoundingClientRect();
    ty = canvas.clientHeight / 2 - (e.clientY - r.top) / r.height * height * z;
    move();
  });
  side.addEventListener('click', e => {
    const b = /** @type {HTMLElement | null} */ (/** @type {Element} */ (e.target).closest('[data-go]'));
    if (!b?.dataset.go) return;
    unfold([b.dataset.go]);
    draw();
    goto(b.dataset.go);
    person(b.dataset.go);
  });
  new ResizeObserver(() => { if (root.isConnected) move(); }).observe(canvas);

  /* a window narrower than the two lines with their chips starts smaller */
  z = Math.max(0.6, Math.min(1, canvas.clientWidth / 800));
  draw();
  if (start.item && P[start.item]) {
    unfold([start.item]);
    draw();
    goto(start.item);
    person(start.item);
  } else if (start.ref) read(start.ref, /^Luke\.3\./.test(start.ref) ? 'last' : 'first');
  else { goto('david_994', 0.35); person('david_994'); }
}
