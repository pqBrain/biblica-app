/* The Visuals page (#/visual?view=…&item=…&ref=…): a catalogue of everything the five views can
   show (every place, person, dated event and Gospel episode, and the chapters for cross
   references), so nobody has to know which verse has a visual. A passage (ref=) is the second way
   in: the same views for its verses (visual.js draws them). */
import { apiCached } from './api.js';
import { $, $$, esc, view } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { SCROLL, restoreScroll } from './state.js';
import { bk, osisLabel } from './text.js';
import { KINDS, draftNote, drawGenealogy, drawMap, drawParallels, drawTimeline, drawVisual } from './visual.js';

const ABOUT = /** @type {Record<string, string>} */ ({
  map: 'Every place named in the Bible. Tap one to see it on the map.',
  xref: 'Arcs linking a chapter with other places in the Bible. Every chapter of 66 books has them: pick a book, then a chapter.',
  par: 'Every Gospel episode found in more than one Gospel, side by side. Tap a reference to read it.',
  gen: 'Every person with family recorded in the Bible. Tap a name to see the family and ancestors.',
  time: 'Every dated event of biblical history on one line.',
});

const link = (/** @type {Record<string, string>} */ q) => '#/visual?' + new URLSearchParams(q);
/** search without accents or case @param {string} s */
const fold = s => s.normalize('NFD').replace(/\p{M}/gu, '').replace(/đ/gi, 'd').toLowerCase();

/** a search box over `rows`: hides those without the typed words, and counts the rest
 * @param {Element} el @param {string} rows selector @param {string} what placeholder */
function searchBox(el, rows, what) {
  const all = /** @type {HTMLElement[]} */ ([...el.querySelectorAll(rows)]);
  const text = all.map(r => fold(r.textContent || ''));
  const box = document.createElement('div');
  box.className = 'vz-find';
  setHTML(box, `<input type="search" placeholder="${esc(what)}" aria-label="${esc(what)}" autocomplete="off"><span class="small mute" aria-live="polite">${all.length}</span>`);
  el.prepend(box);
  const input = /** @type {HTMLInputElement} */ (box.querySelector('input'));
  input.oninput = () => {
    const words = fold(input.value).split(/\s+/).filter(Boolean);
    let n = 0;
    all.forEach((r, i) => { r.hidden = !words.every(w => text[i].includes(w)); if (!r.hidden) n++; });
    /** @type {Element} */ (box.querySelector('span')).textContent = String(n);
  };
}

/** the list of one view, and above it the item that is open
 * @param {Element} el @param {string} kind @param {string} item */
async function drawCatalogue(el, kind, item) {
  setHTML(el, `<div class="viz-pad"><span class="spinner"></span>${tr('Loading…')}</div>`);
  try {
    const d = await apiCached('/api/visual', { list: kind });
    if (d.error) throw new Error(d.error);
    if (!el.isConnected) return;
    if (kind === 'time') {
      setHTML(el, '<section class="card viz"></section>');
      const card = /** @type {Element} */ (el.firstElementChild);
      drawTimeline(card, { ...d, all: true });
      draftNote(card, kind);
      searchBox(card, '.viz-tl-ev', tr('Find an event'));
    } else if (kind === 'par') {
      setHTML(el, '<section class="card viz"></section>');
      const card = /** @type {Element} */ (el.firstElementChild);
      drawParallels(card, d);
      draftNote(card, kind);
      searchBox(card, 'tbody tr', tr('Find an episode'));
    } else if (kind === 'xref') {
      const book = d.books.find((/** @type {[string, number]} */ [b]) => b === item);
      setHTML(el, `${book ? `<section class="card vz-pick"><h2>${esc(bk(book[0]))}: ${tr('choose a chapter')}</h2><div class="vz-chs">${Array.from({ length: book[1] }, (_, i) =>
        `<a href="${link({ view: kind, ref: `${book[0]}.${i + 1}` })}">${i + 1}</a>`).join('')}</div></section>` : ''}
        <ul class="vz-list vz-books">${d.books.map((/** @type {[string, number]} */ [b]) => `<li><a href="${link({ view: kind, item: b })}"${b === item ? ' aria-current="true"' : ''}>${esc(bk(b))}</a></li>`).join('')}</ul>`);
      el.querySelector('.vz-pick')?.scrollIntoView({ block: 'nearest' });
    } else if (kind === 'map') {
      const name = (/** @type {any} */ p) => UILANG === 'vi' ? p.name : p.en;
      const places = [...d.places].sort((a, b) => name(a).localeCompare(name(b), UILANG));
      // 123 names stand for more than one place (Babylon the city and the land): the first verse tells them apart
      const id = (/** @type {any} */ p) => `${p.en}@${p.verses[0]}`;
      const open = d.places.find((/** @type {any} */ p) => id(p) === item) || d.places.find((/** @type {any} */ p) => p.en === item);
      setHTML(el, `${open ? '<section class="card viz vz-item"></section>' : ''}<div class="vz-all"><ul class="vz-list">${places.map((/** @type {any} */ p) =>
        `<li><a href="${link({ view: kind, item: id(p) })}"${p === open ? ' aria-current="true"' : ''}><b>${esc(name(p))}</b>${name(p) !== p.en ? ` <span class="mute">${esc(p.en)}</span>` : ''} <small>${p.verses[0] ? esc(osisLabel(p.verses[0])) : ''}${p.n > 1 ? ` +${p.n - 1}` : ''}</small></a></li>`).join('')}</ul></div>`);
      searchBox(/** @type {Element} */ (el.querySelector('.vz-all')), 'li', tr('Find a place'));
      if (open) {
        const map = await apiCached('/api/visual', { map: '1' });
        const card = el.querySelector('.vz-item');
        if (!card?.isConnected) return;
        drawMap(card, { places: [open], places_total: 1 }, map);
        card.scrollIntoView({ block: 'nearest' });
      }
    } else {
      const name = (/** @type {any[]} */ p) => (UILANG === 'vi' && p[2]) || p[1];
      setHTML(el, `${item ? '<section class="card viz vz-item"></section>' : ''}<p><a href="${link({ view: kind, ref: 'Matt.1.1-Matt.1.17' })}">${tr('Two genealogies of Jesus: Matthew 1 and Luke 3')} →</a></p>
        <div class="vz-all"><p class="small mute">${tr('The most often named come first.')}</p><ul class="vz-list">${d.people.map((/** @type {any[]} */ p) =>
        `<li><a href="${link({ view: kind, item: p[0] })}"${p[0] === item ? ' aria-current="true"' : ''}><b>${esc(name(p))}</b>${name(p) !== p[1] ? ` <span class="mute">${esc(p[1])}</span>` : ''} <small>${p[3] ? esc(osisLabel(p[3])) : ''}</small></a></li>`).join('')}</ul></div>`);
      searchBox(/** @type {Element} */ (el.querySelector('.vz-all')), 'li', tr('Find a person'));
      if (item) {
        const one = await apiCached('/api/visual', { person: item });
        const card = el.querySelector('.vz-item');
        if (!card?.isConnected) return;
        if (one.error) throw new Error(one.error);
        drawGenealogy(card, one);
        draftNote(card, kind);
        card.scrollIntoView({ block: 'nearest' });
      }
    }
  } catch (e) {
    if (el.isConnected) setHTML(el, `<div class="viz-pad err">${esc(e.message)}</div>`);
  }
}

/** @param {Record<string, string>} p */
export function Visuals(p) {
  const ref = p.ref || '';
  const kind = KINDS.some(([k]) => k === p.view) ? p.view : 'map';
  // only an OSIS code is turned into a label: typed words stay as typed
  const shown = /^[1-4]?[A-Z][A-Za-z]+\.\d/.test(ref) && !/\s/.test(ref) ? osisLabel(ref) : ref;
  setHTML(view, `<div class="vz-page">
    <h1>${tr('Visuals')}</h1>
    <div class="vseg vz-tabs" role="tablist" aria-label="${tr('Visuals')}">${KINDS.map(([k, n]) => `<button type="button" role="tab" data-viz="${k}" aria-selected="${k === kind}">${tr(n)}</button>`).join('')}</div>
    <form class="vz-form" id="vzf"><label for="vzref">${tr('Or by passage')}</label>
      <input id="vzref" type="text" value="${esc(shown)}" placeholder="Mc 4,35-41" autocomplete="off">
      <button class="btn">${tr('Show')}</button></form>
    ${ref ? `<p class="vz-about"><a href="${link({ view: kind })}">← ${tr('Show everything')}</a> · <a href="#/verse?ref=${encodeURIComponent(ref)}">${tr('Read the text and the commentaries →')}</a></p>
      <section class="card viz" aria-label="${tr(KINDS.find(([k]) => k === kind)?.[1] || '')}"><div id="viz-body"></div></section>`
    : `<p class="vz-about">${tr(ABOUT[kind])}</p><div id="viz-body"></div>`}
  </div>`);
  const go = (/** @type {Record<string, string>} */ q) => { if (location.hash === link(q)) Visuals(q); else location.hash = link(q); };
  $('#vzf').onsubmit = e => { e.preventDefault(); const v = $('#vzref').value.trim(); if (v) go({ view: kind, ref: v === shown ? ref : v }); };
  $$('[data-viz]', view).forEach(b => b.onclick = () => { const k = b.dataset.viz || 'map'; go(ref ? { view: k, ref } : { view: k }); });
  (ref ? drawVisual($('#viz-body'), ref, kind) : drawCatalogue($('#viz-body'), kind, p.item || ''))
    .then(() => { SCROLL.locked = false; if (ref || !p.item) restoreScroll(); });
}
