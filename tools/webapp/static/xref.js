/* The Visuals page, Cross references without a passage, after OpenBible.info's two pictures:
   the whole Bible as arcs over one axis of the 73 books (tap a book to see its arcs alone), and two
   books side by side with a line for each reference between them (tap a chapter to filter).
   tools/visual.py xref_map / xref_pair. */
import { apiCached } from './api.js';
import { $, esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { bk, osisLabel } from './text.js';
import { bibleHref } from './pick.js';

const link = (/** @type {Record<string, string>} */ q) => '#/visual?' + new URLSearchParams(q);
const num = (/** @type {number} */ n) => n.toLocaleString(UILANG === 'vi' ? 'vi' : 'en');
const NT = 'Matt';
const BLUE = '37,70,235', RED = '225,40,40';

/** Daniel 3 after verse 23 is numbered as the Aramaic here; Catholic Bibles count the Greek song
 * first (3,24-90), so it reads 3,91-97. @param {string} b @param {number} c @param {number} v */
const shownVerse = (b, c, v) => b === 'Dan' && c === 3 && v >= 24 ? v + 67 : v;
const label = (/** @type {string} */ b, /** @type {number} */ c, /** @type {number} */ v) => osisLabel(`${b}.${c}.${shownVerse(b, c, v)}`);
const verse = (/** @type {string} */ b, /** @type {number} */ c, /** @type {number} */ v) => `<a href="${esc(bibleHref(`${b}.${c}.${v}`))}">${esc(label(b, c, v))}</a>`;

/** @param {Element} el @param {any} d the catalogue: books [osis, chapters, buckets], total, arcs
 *  @param {string} item '' | 'Gen' | 'Gen~Mark' */
export async function drawXref(el, d, item) {
  const [a, b = ''] = item.split('~');
  const books = /** @type {[string, number, number][]} */ (d.books);
  const one = books.find(x => x[0] === a), two = books.find(x => x[0] === b);
  const options = (/** @type {string} */ chosen, /** @type {string} */ none) => `<option value="">${tr(none)}</option>` +
    books.map(([x]) => `<option value="${x}"${x === chosen ? ' selected' : ''}>${esc(bk(x))}</option>`).join('');
  setHTML(el, `<div class="vx-pick"><label>${tr('First book')} <select id="vxa">${options(one ? a : '', 'Whole Bible')}</select></label>
      <label>${tr('Second book')} <select id="vxb"${one ? '' : ' disabled'}>${options(two ? b : '', 'None')}</select></label></div>
    <section class="card viz" id="vxview"></section>`);
  const go = (/** @type {string} */ x, /** @type {string} */ y) => { location.hash = link({ view: 'xref', ...(x ? { item: y ? `${x}~${y}` : x } : {}) }); };
  $('#vxa').onchange = () => go($('#vxa').value, $('#vxa').value ? b : '');
  $('#vxb').onchange = () => go(a, $('#vxb').value);
  const card = /** @type {HTMLElement} */ ($('#vxview'));
  if (one && two) {
    setHTML(card, `<div class="viz-pad"><span class="spinner"></span>${tr('Loading…')}</div>`);
    const pair = await apiCached('/api/visual', { pair: `${a}~${b}` });
    if (card.isConnected) drawPair(card, pair);
  } else drawWhole(card, d, one ? a : '', x => go(x, ''));
}

/* ---------- the whole Bible ---------- */
function drawWhole(/** @type {HTMLElement} */ el, /** @type {any} */ d, /** @type {string} */ chosen, /** @type {(b: string) => void} */ pick) {
  const books = /** @type {[string, number, number][]} */ (d.books);
  let total = 0;
  const spans = books.map(([b, chapters, width]) => { const s = { b, chapters, at: total, width }; total += width; return s; });
  const newFrom = /** @type {{ at: number }} */ (spans.find(s => s.b === NT)).at;
  const mine = spans.find(s => s.b === chosen);
  setHTML(el, `<div class="vx-head"><b>${mine ? esc(bk(chosen)) : tr('{n} cross references', { n: num(d.total) })}</b>
      <span class="vx-key"><i style="background:rgb(${BLUE})"></i>${tr('to the Old Testament')} <i style="background:rgb(${RED})"></i>${tr('to the New Testament')}</span>
      <span class="small mute">${tr('Above the line: the target comes later in the Bible. Below: earlier. Tap a book.')}</span></div>
    <div class="vx-whole"><canvas role="img" aria-label="${tr('Cross references across the whole Bible')}"></canvas><span class="vx-tip" hidden></span></div>
    ${mine ? `<div class="vx-chs"><p class="small">${/^(Tob|Jdt|1Macc|2Macc|Wis|Sir|Bar)$/.test(chosen) ? tr('The open data has no cross references for the deuterocanonical books yet.') : tr('A chapter’s references one by one:')}</p><div class="vz-chs">${Array.from({ length: mine.chapters }, (_, i) =>
      `<a href="${link({ view: 'xref', ref: `${chosen}.${i + 1}` })}">${i + 1}</a>`).join('')}</div></div>` : ''}
    <div class="viz-foot">${tr('Cross references: OpenBible.info (CC BY 4.0). The open data has none from or to the deuterocanonical books, so their places on the line stay empty.')}</div>`);
  const canvas = /** @type {HTMLCanvasElement} */ (el.querySelector('canvas'));
  const tip = /** @type {HTMLElement} */ (el.querySelector('.vx-tip'));
  const W = Math.max(280, canvas.parentElement?.clientWidth || 600), H = Math.round(Math.min(560, Math.max(320, W * 0.7)));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = W * dpr; canvas.height = H * dpr;
  canvas.style.height = H + 'px';
  const c = /** @type {CanvasRenderingContext2D} */ (canvas.getContext('2d'));
  c.scale(dpr, dpr);
  const mid = H / 2, x = (/** @type {number} */ i) => (i + 0.5) / total * W;
  const text = getComputedStyle(el).color;
  const arcs = /** @type {number[]} */ (d.arcs);
  c.lineWidth = 0.6;
  for (let k = 0; k < arcs.length; k += 3) {
    const [i, j, n] = [arcs[k], arcs[k + 1], arcs[k + 2]];
    const own = mine ? [i, j].some(p => p >= mine.at && p < mine.at + mine.width) : true;
    if (!own) continue;
    const x1 = x(i), x2 = x(j), rx = Math.abs(x2 - x1) / 2;
    // one arc for all references between two places: darker the more there are
    const alpha = Math.min(mine ? 0.7 : 0.45, (mine ? 0.16 : 0.018) * Math.sqrt(n));
    c.strokeStyle = `rgba(${j >= newFrom ? RED : BLUE},${alpha.toFixed(3)})`;
    c.beginPath();
    c.ellipse((x1 + x2) / 2, mid, rx, rx / (W / 2) * (mid - 18), 0, x2 > x1 ? Math.PI : 0, x2 > x1 ? 2 * Math.PI : Math.PI);
    c.stroke();
  }
  /* the axis: the books, shaded in turn, the chosen one solid; names where they fit */
  c.font = '11px system-ui, sans-serif';
  c.textAlign = 'center';
  let free = 0;
  spans.forEach((s, k) => {
    const x0 = s.at / total * W, w = s.width / total * W;
    c.fillStyle = text;
    c.globalAlpha = s.b === chosen ? 0.9 : k % 2 ? 0.14 : 0.3;
    c.fillRect(x0, mid - 2, w, 4);
    const name = bk(s.b), half = c.measureText(name).width / 2, cx = Math.max(half, Math.min(W - half, x0 + w / 2));
    if (s.b === chosen || cx - half > free) {
      c.globalAlpha = s.b === chosen ? 1 : 0.65;
      c.fillText(name, cx, H - 3);
      free = Math.max(free, cx + half + 5);
    }
  });
  c.globalAlpha = 1;
  const bookAt = (/** @type {MouseEvent} */ e) => {
    const at = e.offsetX / canvas.clientWidth * total;
    return spans.find(s => at < s.at + s.width) || spans[spans.length - 1];
  };
  canvas.addEventListener('pointermove', e => {
    tip.hidden = false;
    tip.textContent = bk(bookAt(e).b);
    tip.style.left = Math.max(0, Math.min(W - 48, e.offsetX - 24)) + 'px';
  });
  canvas.addEventListener('pointerleave', () => { tip.hidden = true; });
  canvas.addEventListener('click', e => { const s = bookAt(e); pick(s.b === chosen ? '' : s.b); });
}

/* ---------- two books ---------- */
function drawPair(/** @type {HTMLElement} */ el, /** @type {any} */ d) {
  if (d.error) { setHTML(el, `<div class="viz-pad err">${esc(d.error)}</div>`); return; }
  const [[a, va], [b, vb]] = /** @type {[string, number[]][]} */ (d.books);
  const links = /** @type {number[][]} */ (d.links);
  const W = Math.max(280, el.clientWidth || 600), side = Math.min(70, W * 0.16);
  const H = Math.round(Math.max(420, Math.min(1300, Math.max(va.length, vb.length) * 15)));
  /** y of a verse in one column, and of each chapter's middle */
  const column = (/** @type {number[]} */ verses) => {
    const sum = verses.reduce((n, v) => n + v, 0);
    const before = verses.map((_, i) => verses.slice(0, i).reduce((n, v) => n + v, 0));
    const y = (/** @type {number} */ c, /** @type {number} */ v) => 6 + (before[c - 1] + Math.min(v, verses[c - 1]) - 0.5) / sum * (H - 12);
    return { y, mids: verses.map((n, i) => y(i + 1, n / 2 + 0.5)) };
  };
  const left = column(va), right = column(vb);
  const x1 = side, x2 = W - side, third = (x2 - x1) / 3;
  const opacity = links.length > 800 ? 0.25 : links.length > 200 ? 0.4 : 0.6;
  const paths = links.map(([ca, v1, cb, v2], i) => {
    const y1 = left.y(ca, v1), y2 = right.y(cb, v2);
    return `<path data-i="${i}" d="M${x1} ${y1.toFixed(1)}C${x1 + third} ${y1.toFixed(1)} ${x2 - third} ${y2.toFixed(1)} ${x2} ${y2.toFixed(1)}"><title>${esc(label(a, ca, v1))} ↔ ${esc(label(b, cb, v2))}</title></path>`;
  }).join('');
  const marks = (/** @type {number[]} */ mids, /** @type {number} */ x, /** @type {string} */ sideName, /** @type {string} */ anchor) => {
    let free = 0;
    return mids.map((y, i) => {
      if (y - 6 < free) return '';
      free = y + 6;
      return `<text role="button" tabindex="0" data-side="${sideName}" data-ch="${i + 1}" x="${x}" y="${(y + 4).toFixed(1)}" text-anchor="${anchor}">${i + 1}</text>`;
    }).join('');
  };
  setHTML(el, `<div class="vx-head"><b>${esc(bk(a))} ↔ ${esc(bk(b))}</b><span>${tr('{n} cross references', { n: num(links.length) })}</span>
      <span class="small mute">${d.deutero.length ? tr('The open data has no cross references for the deuterocanonical books yet.') : tr('Tap a chapter number or a line.')}</span></div>
    <div class="vx-books"><b>${esc(bk(a))}</b><b>${esc(bk(b))}</b></div>
    <svg class="vx-pair" viewBox="0 0 ${W} ${H}" style="--o:${opacity}"><g class="vx-lines">${paths}</g>${marks(left.mids, side - 8, 'a', 'end')}${marks(right.mids, W - side + 8, 'b', 'start')}</svg>
    <div class="vx-list" aria-live="polite"></div>
    <div class="viz-foot">${tr('Cross references: OpenBible.info (CC BY 4.0), strongest first by its readers’ votes.')}</div>`);
  const list = /** @type {Element} */ (el.querySelector('.vx-list'));
  const all = /** @type {SVGPathElement[]} */ ([...el.querySelectorAll('path')]);
  const row = (/** @type {number[]} */ [ca, v1, cb, v2, votes]) => `<li>${verse(a, ca, v1)} ↔ ${verse(b, cb, v2)} <span class="mute">${votes}</span></li>`;
  const show = (/** @type {(l: number[], i: number) => boolean} */ keep, /** @type {string} */ title, /** @type {boolean} */ filtered) => {
    const found = links.filter(keep);
    all.forEach((p, i) => { p.classList.toggle('on', filtered && keep(links[i], i)); p.classList.toggle('off', filtered && !keep(links[i], i)); });
    setHTML(list, links.length ? `<h4>${esc(title)} (${num(found.length)})${filtered ? ` <button type="button" class="btn small">${tr('Show everything')}</button>` : ''}</h4>
      <ol class="viz-refs">${found.slice(0, 40).map(row).join('')}</ol>${found.length > 40 ? `<details class="viz-more"><summary>${tr('All {n} cross references', { n: num(found.length) })}</summary><ol class="viz-refs">${found.slice(40).map(row).join('')}</ol></details>` : ''}` : '');
    list.querySelector('button')?.addEventListener('click', everything);
  };
  const everything = () => show(() => true, tr('Strongest'), false);
  everything();
  el.querySelectorAll('text').forEach(t => {
    const act = () => {
      const col = t.getAttribute('data-side') === 'a' ? 0 : 2, ch = Number(t.getAttribute('data-ch'));
      el.querySelectorAll('text').forEach(x => x.classList.toggle('on', x === t));
      show(l => l[col] === ch, `${bk(col ? b : a)} ${ch}`, true);
    };
    t.addEventListener('click', act);
    t.addEventListener('keydown', e => { if (/** @type {KeyboardEvent} */ (e).key === 'Enter') act(); });
  });
  el.querySelector('.vx-lines')?.addEventListener('click', e => {
    const i = Number(/** @type {Element} */ (e.target).getAttribute('data-i'));
    const [ca, v1, cb, v2] = links[i];
    show((_, k) => k === i, `${label(a, ca, v1)} ↔ ${label(b, cb, v2)}`, true);
  });
}
