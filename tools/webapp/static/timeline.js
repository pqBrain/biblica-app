/* Verse workspace, Visuals, Timeline: the time a passage tells, on a line of biblical history, the
   dated events near it, and, kept apart, the usual estimate of when its book was written
   (tools/viz_timeline.py, data/viz/timeline-*.tsv). What cannot be dated gets no year. */
import { esc } from './dom.js';
import { safeUrl, setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { picker, readLinks } from './pick.js';
import { osisLabel } from './text.js';

const href = (/** @type {string} */ osis) => '#/verse?ref=' + encodeURIComponent(osis);
const link = (/** @type {string} */ osis) => `<a href="${href(osis)}">${esc(osisLabel(osis))}</a>`;
const field = (/** @type {any} */ r, /** @type {string} */ k) => (UILANG === 'vi' && r[k + '_vi']) || r[k] || '';

/* ---------- years: -587 is 587 BCE; there is no year 0 ---------- */
const era = (/** @type {string} */ s, /** @type {number} */ y) => tr(y < 0 ? '{y} BCE' : '{y} CE', { y: s });
/** two values with one era when they share it @param {number} a @param {number} b @param {string} sep @param {(y: number) => string} f */
const pair = (a, b, sep, f) => a === b || (f(a) === f(b) && a < 0 === b < 0) ? era(f(a), a)
  : a < 0 === b < 0 ? era(f(a) + sep + f(b), a) : era(f(a), a) + sep + era(f(b), b);
const abs = (/** @type {number} */ y) => String(Math.abs(y));
/** @param {number} y */
const century = y => {
  const n = Math.ceil(Math.abs(y) / 100);
  return UILANG === 'vi' ? String(n) : n + (n % 10 === 1 && n !== 11 ? 'st' : n % 10 === 2 && n !== 12 ? 'nd' : n % 10 === 3 && n !== 13 ? 'rd' : 'th');
};
/** "7th–6th century BCE", "1st century BCE–1st century CE" @param {number} a @param {number} b */
const centuries = (a, b) => {
  const word = (/** @type {string} */ t) => tr('{t} century', { t });
  const p = century(a), q = century(b);
  return a < 0 !== b < 0 ? era(word(p), a) + '–' + era(word(q), b) : era(word(p === q ? p : `${p}–${q}`), a);
};
/** @param {{ start?: number, end?: number, form?: string }} r @returns {string} '' without a date */
function when(r) {
  if (r.start === undefined || r.end === undefined) return '';
  switch (r.form) {
    case 'or': return pair(r.start, r.end, ` ${tr('or')} `, abs);
    case 'after': return tr('after {t}', { t: era(abs(r.start), r.start) });
    case 'before': return tr('before {t}', { t: era(abs(r.end), r.end) });
    case 'cent': return centuries(r.start, r.end);
    case 'about': return tr('c. {t}', { t: pair(r.start, r.end, '–', abs) });
    default: return pair(r.start, r.end, '–', abs);
  }
}

/* ---------- the line: an undated part on the left (not to scale), then 1250 BCE to 110 CE ---------- */
const LEFT = 18, FIRST = -1250, LAST = 110;
const x = (/** @type {number} */ y) => LEFT + (100 - LEFT) * ((y > 0 ? y - 1 : y) - FIRST) / (LAST - FIRST);
const ZONES = /** @type {[string, string, string][]} */ ([['primeval', 'Primeval history', 'Gen.1.1-Gen.1.31'], ['ancestors', 'The ancestors', 'Gen.12.1-Gen.12.9'], ['exodus', 'Exodus and desert', 'Exod.14.1-Exod.14.31']]);
const TICKS = [-1200, -1000, -800, -600, -400, -200, 1];
const pc = (/** @type {number} */ n) => n.toFixed(2) + '%';

/** the mark of a date on the line: one bar, or two points for "a or b" @param {any} r @param {string} cls @param {string} text */
function mark(r, cls, text) {
  if (r.start === undefined) return '';
  const at = (/** @type {number} */ a, /** @type {number} */ b, /** @type {string} */ more = '') =>
    `<i class="${cls}${more}" style="left:${pc(x(a))};width:${pc(Math.max(0, x(b) - x(a)))}" title="${esc(text)}"></i>`;
  if (r.form === 'or' && r.end - r.start > 2) return at(r.start, r.start) + at(r.end, r.end);
  if (r.form === 'after') return at(r.start, r.start + 60, ' after');
  return at(r.start, r.end);
}

const KIND = /** @type {Record<string, string>} */ ({
  told: 'told as events of this time', story: 'a story with a literary setting', oracle: 'prophetic words placed in this time',
  poem: 'poetry, prayer or wisdom', letter: 'a letter or address to its readers', vision: 'visions', none: '' });

/** @param {Element} el @param {any} d the /api/visual answer; d.timeline is viz_timeline.timeline() */
export function drawTimeline(el, d) {
  const t = d.timeline;
  if (!t?.passages?.length && !(d.all && t?.events.length)) { setHTML(el, `<div class="viz-pad mute">${tr('The timeline has nothing for this passage.')}</div>`); return; }
  const order = Object.keys(t.sources);
  const src = (/** @type {string[]} */ ids) => ids.length ? ` <span class="viz-tl-src">${ids.map(s =>
    `<a href="${esc(safeUrl(t.sources[s].url))}" target="_blank" rel="noopener noreferrer" title="${esc(t.sources[s].label)}">[${order.indexOf(s) + 1}]</a>`).join('')}</span>` : '';
  /* a note: escaped, then its [Book.c.v] marks as links */
  const note = (/** @type {any} */ r) => esc(field(r, 'note')).replace(/\[([\w.]+(?:-[\w.]+)?)\]/g, (_, o) => link(o));
  const part = (/** @type {any} */ r) => osisLabel(r.from === r.to ? r.from : `${r.from}-${r.to}`);
  const undated = (/** @type {any} */ r) => r.zone && r.kind === 'none' || r.kind === 'story' || r.kind === 'oracle' ? tr('Cannot be dated')
    : r.kind === 'vision' ? tr('No dated event') : tr('No narrated time');
  const kind = (/** @type {any} */ r) => { const k = r.kind === 'oracle' && r.start === undefined ? 'prophetic words' : KIND[r.kind]; return k ? tr(k) : ''; };

  const now = t.passages.map((/** @type {any} */ r) => `<li>${t.passages.length > 1 ? `<span class="viz-tl-part">${esc(part(r))}</span> ` : ''}<b class="viz-tl-when">${esc(when(r) || undated(r))}</b>${kind(r) ? ` <span class="viz-tl-kind">${esc(kind(r))}</span>` : ''}${field(r, 'note') ? `<span class="viz-tl-note">${note(r)}${src(r.src)}</span>` : src(r.src)}</li>`).join('');

  const on = (/** @type {any} */ p) => t.passages.some((/** @type {any} */ r) => r.start !== undefined && (r.start === r.end ? p.start <= r.start && r.start < p.end : r.start < p.end && p.start < r.end));
  const band = (/** @type {string} */ ref, /** @type {string} */ name, /** @type {string} */ span, /** @type {number} */ a, /** @type {number} */ b, /** @type {string} */ cls) =>
    `<button type="button" aria-pressed="false" class="viz-tl-band${cls}" data-ref="${esc(ref)}" data-name="${esc(name)}" data-span="${esc(span)}" style="left:${pc(a)};width:${pc(b - a)}" title="${esc(name + (span ? ', ' + span : ''))}"><span>${esc(name)}</span></button>`;
  const zones = ZONES.map(([id, name, ref], i) => band(ref, tr(name), tr('Cannot be dated'), i * (LEFT - 1) / 3, (i + 1) * (LEFT - 1) / 3,
    ' undated' + (t.passages.some((/** @type {any} */ r) => r.zone === id) ? ' on' : ''))).join('');
  const periods = t.periods.map((/** @type {any} */ p, /** @type {number} */ i) => band(p.ref, field(p, 'title'), when({ ...p, form: 'about' }), x(p.start), x(p.end), (i % 2 ? ' alt' : '') + (on(p) ? ' on' : ''))).join('');
  /* the names of the lit periods in words: on a phone the bands are too narrow for them */
  const lit = t.periods.filter(on);
  const names = lit.length && lit.length < 4 ? `<div class="viz-tl-lit">${lit.map((/** @type {any} */ p) => `<a href="${href(p.ref)}">${esc(field(p, 'title'))}</a> ${esc(when({ ...p, form: 'about' }))}`).join(' · ')}</div>` : '';
  const ticks = TICKS.map((y, i) => `<span class="viz-tl-tick${i % 2 ? '' : ' minor'}" style="left:${pc(x(y))}">${y === 1 ? tr('1 CE') : -y}</span>`).join('');
  const told = t.passages.map((/** @type {any} */ r) => mark(r, 'viz-tl-told', `${part(r)}: ${when(r)}`)).join('');
  const wrote = t.written.map((/** @type {any} */ r) => mark(r, 'viz-tl-wrote', `${tr('Writing')}: ${when(r)}`)).join('');
  const strip = `<div class="viz-tl-strip" role="group" aria-label="${tr('Timeline of biblical history')}">
      <div class="viz-tl-row">${told}</div><div class="viz-tl-bands">${zones}${periods}</div><div class="viz-tl-row">${wrote}</div>
      <div class="viz-tl-axis"><span class="viz-tl-tick undated">${tr('undated')}</span>${ticks}</div></div>${names}
    <div class="viz-tl-key">${told ? `<span><i class="viz-tl-told"></i>${tr('time the passage tells')}</span>` : ''}${wrote ? `<span><i class="viz-tl-wrote"></i>${tr('time of writing (scholars’ estimate)')}</span>` : ''}<span><i class="viz-tl-un"></i>${tr('no date possible; not to scale')}</span></div>`;

  /* the events, each with its place between the first and the last one shown */
  const dated = [...t.events, ...t.passages].filter(r => r.start !== undefined);
  const span = t.events.length > 1;
  const lo = Math.min(...dated.map(r => r.start)), hi = Math.max(...dated.map(r => r.end));
  const at = (/** @type {number} */ y) => hi > lo ? (y - lo) / (hi - lo) * 100 : 0;
  const row = (/** @type {any} */ e) => {
    const tag = e.link === 'told' ? `<span class="viz-tl-tag">${tr('in this passage')}</span>` : e.link === 'see' ? `<span class="viz-tl-tag see">${tr('related to this passage')}</span>` : '';
    const refs = e.refs.map(link).join('; ');
    return `<li class="viz-tl-ev ${e.link || 'near'}" data-a="${e.start}" data-b="${e.end}"><span class="viz-tl-when">${esc(when(e))}${span ? `<span class="viz-tl-pos" aria-hidden="true"><i style="left:${pc(at(e.start))};width:${pc(at(e.end) - at(e.start))}"></i></span>` : ''}</span>
      <div><b>${esc(field(e, 'title'))}</b> ${tag}<div class="viz-tl-refs">${refs ? (e.told ? '' : tr('cf.') + ' ') + refs : tr('not told in the Bible')}${src(e.src)}</div>${field(e, 'note') ? `<div class="viz-tl-note">${note(e)}</div>` : ''}</div></li>`;
  };
  const events = t.events.length ? `<h4 class="viz-tl-h">${tr(d.all ? 'All dated events' : 'Events in and around the passage')}</h4><ol class="viz-tl-evs">${t.events.map(row).join('')}</ol>` : '';
  const written = t.written.length ? `<h4 class="viz-tl-h">${tr('When it was written')} <span class="mute">${tr('a different question; estimates in critical scholarship, often disputed')}</span></h4>
    <ul class="viz-tl-now wr">${t.written.map((/** @type {any} */ r) => `<li>${t.written.length > 1 ? `<span class="viz-tl-part">${esc(part(r))}</span> ` : ''}<b class="viz-tl-when">${esc(when(r) || tr('No agreed date'))}</b> <span class="viz-tl-note">${note(r)}${src(r.src)}</span></li>`).join('')}</ul>` : '';
  const more = t.passages_total > t.passages.length ? tr('{n} of {t} parts shown.', { n: t.passages.length, t: t.passages_total }) + ' ' : '';
  setHTML(el, `<div class="viz-tl">${now ? `<ul class="viz-tl-now">${now}</ul>` : ''}${strip}${events}${written}</div>
    <div class="viz-foot">${more}${tr('Most dates before the 9th century BCE rest on the Bible’s own figures and are approximate; most others depend on a reading of the sources. No date is given for primeval history, the ancestors and the exodus.')}
    <details class="viz-tl-srcs"><summary>${tr('Sources of the dates ({n})', { n: order.length })}</summary><ol>${order.map(s => `<li><a href="${esc(safeUrl(t.sources[s].url))}" target="_blank" rel="noopener noreferrer">${esc(t.sources[s].label)}</a></li>`).join('')}</ol></details></div>`);
  /* a tap on a period: its events alone, with its passage one tap further */
  const bands = /** @type {HTMLElement[]} */ ([...el.querySelectorAll('.viz-tl-band')]);
  const rows = /** @type {HTMLElement[]} */ ([...el.querySelectorAll('.viz-tl-ev')]);
  const clear = () => { bands.forEach(b => b.setAttribute('aria-pressed', 'false')); rows.forEach(r => r.classList.remove('off')); };
  const show = picker(el, clear);
  bands.forEach(b => b.addEventListener('click', () => {
    const was = b.getAttribute('aria-pressed') === 'true';
    clear();
    if (was) { show(''); return; }
    b.setAttribute('aria-pressed', 'true');
    const p = t.periods.find((/** @type {any} */ x) => x.ref === b.dataset.ref && field(x, 'title') === b.dataset.name);
    let n = rows.length;
    if (p) {
      n = 0;
      rows.forEach(r => { const out = Number(r.dataset.b) < p.start || Number(r.dataset.a) >= p.end; r.classList.toggle('off', out); if (!out) n++; });
    }
    show(`<b>${esc(b.dataset.name || '')}</b> <span class="mute">${esc(b.dataset.span || '')}${p ? ' · ' + tr('{n} events below', { n }) : ''}</span> ${readLinks(b.dataset.ref || '')}`);
  }));
}
