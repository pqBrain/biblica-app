/* The Visuals page, events step by step: the parts of biblical history, the events of one part in
   order, and for each its place on the map, who takes part and its verses (tools/visual.py,
   data/viz/events.json). */
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { jumps, readLinks } from './pick.js';
import { mapFrame, stepMap } from './stepmap.js';
import { osisLabel } from './text.js';

const PARTS = /** @type {Record<string, string>} */ ({ primeval: 'The beginnings', fathers: 'The patriarchs', exodus: 'The exodus',
  land: 'Joshua and the judges', united: 'Saul, David and Solomon', kings: 'Two kingdoms and the prophets', exile: 'The exile',
  return: 'The return', childhood: 'The childhood of Jesus', ministry: 'The public ministry', passion: 'Holy Week',
  church: 'The first Christians', paul: 'Paul’s mission' });
const link = (/** @type {Record<string, string>} */ q) => '#/visual?' + new URLSearchParams(q);

/** `only`: the events of one passage, shown alone, without the parts of history
 * @param {Element} el @param {any} d /api/visual?list=event @param {any} map the base map @param {string} item event id
 * @param {string[]} [only] */
export function drawEvents(el, d, map, item, only) {
  const open = d.events.find((/** @type {any} */ e) => e.id === item);
  const part = open?.s || (PARTS[item] ? item : 'passion');
  const events = /** @type {any[]} */ (d.events.filter((/** @type {any} */ e) => only ? only.includes(e.id) : e.s === part));
  const title = (/** @type {any} */ e) => UILANG === 'vi' ? e.vi : e.en;
  const name = (/** @type {any} */ p) => UILANG === 'vi' ? p.name : p.en;
  const spots = events.flatMap((e, k) => e.places.map((/** @type {any} */ p) => ({ label: name(p), lon: p.lon, lat: p.lat, k })));
  const parts = only ? '' : `<div class="vj-tabs ve-parts" role="group">${Object.keys(PARTS).map(s =>
    `<a href="${link({ view: 'event', item: s })}"${s === part ? ' aria-current="true"' : ''}>${tr(PARTS[s])}</a>`).join('')}</div>`;
  setHTML(el, `<section class="card viz">${parts}
    <div class="vj-step"><button type="button" class="btn small" data-step="-1">◀ ${tr('Previous')}</button><b aria-live="polite"></b><button type="button" class="btn small" data-step="1">${tr('Next')} ▶</button></div>
    <div class="ve-now"></div>
    ${spots.length ? mapFrame(map, tr('Map of these events')) : ''}
    <ol class="vj-list">${events.map((e, i) => `<li><button type="button" data-event="${i}"><b>${i + 1}</b>${esc(title(e))} <small>${esc(osisLabel(e.refs[0]))}</small></button></li>`).join('')}</ol>
    <div class="viz-foot">${tr('Events, their order and places: Theographic Bible Metadata (CC BY-SA 4.0). Base map: Natural Earth.')}</div></section>`);
  const card = /** @type {Element} */ (el.firstElementChild);
  // on a phone the parts are one row to swipe: the open one in sight
  const bar = /** @type {HTMLElement} */ (card.querySelector('.ve-parts'));
  const current = /** @type {HTMLElement} */ (bar?.querySelector('[aria-current]'));
  if (current) bar.scrollLeft = current.offsetLeft - bar.offsetLeft - (bar.clientWidth - current.offsetWidth) / 2;
  const list = [...card.querySelectorAll('.vj-list button')];
  const head = /** @type {Element} */ (card.querySelector('.vj-step b'));
  const now = /** @type {Element} */ (card.querySelector('.ve-now'));
  // with the box ticked a tap on a step, in the list or on the map, goes to the commentaries,
  // like every picture of this page
  const tap = (/** @type {number} */ i) => {
    if (jumps()) location.hash = '#/verse?ref=' + encodeURIComponent(events[i].refs[0]);
    else { choose(i); now.scrollIntoView({ block: 'nearest' }); }
  };
  const chart = spots.length ? stepMap(card, spots, i => tap(spots[i].k)) : null;
  let at = 0;
  /** @param {number} i */
  function choose(i) {
    at = i;
    const e = events[i];
    list.forEach((b, k) => b.toggleAttribute('aria-current', k === i));
    head.textContent = `${tr('Event {n} of {t}', { n: i + 1, t: events.length })}`;
    const people = e.people.map((/** @type {any[]} */ p) => { const who = esc((UILANG === 'vi' && p[2]) || p[1]); return p[0] ? `<a href="${link({ view: 'gen', item: p[0] })}">${who}</a>` : who; }).join(', ');
    const places = e.places.map((/** @type {any} */ p) => p.key ? `<a href="${link({ view: 'map', item: p.key })}">${esc(name(p))}</a>` : esc(name(p))).join(', ');
    setHTML(now, `<h2>${esc(title(e))}</h2>
      <p>${e.refs.map((/** @type {string} */ r) => `<a href="#/verse?ref=${encodeURIComponent(r)}">${esc(osisLabel(r))}</a>`).join(' · ')}</p>
      ${people ? `<p><span class="mute">${tr('Who takes part')}:</span> ${people}</p>` : ''}
      <p><span class="mute">${tr('Where')}:</span> ${places || tr('no place on the map')}</p>
      <p class="ve-read">${readLinks(e.refs[0])}</p>`);
    chart?.show(spots.flatMap((s, n) => s.k === i ? [n] : []));
  }
  choose(Math.max(0, events.indexOf(open)));
  card.querySelectorAll('[data-step]').forEach(b => b.addEventListener('click', () => {
    choose((at + Number(/** @type {HTMLElement} */ (b).dataset.step) + events.length) % events.length);
  }));
  list.forEach((b, i) => b.addEventListener('click', () => tap(i)));
}
