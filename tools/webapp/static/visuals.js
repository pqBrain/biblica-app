/* The Visuals page (#/visual?view=…&item=…&ref=…): a catalogue of everything the five views can
   show (every place, person, dated event and Gospel episode, and the chapters for cross
   references), so nobody has to know which verse has a visual. A passage (ref=) is the second way
   in: the same views for its verses (visual.js draws them). */
import { apiCached } from './api.js';
import { $, $$, esc, view } from './dom.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { LS, SCROLL, restoreScroll } from './state.js';
import { osisLabel } from './text.js';
import { KINDS, draftNote, drawGenealogy, drawMap, drawParallels, drawTimeline, drawVisual } from './visual.js';
import { drawXref } from './xref.js';
import { drawJourneys } from './journeys.js';
import { drawEvents } from './events.js';
import { jumps } from './pick.js';
import { drawProfile } from './profile.js';

const ABOUT = /** @type {Record<string, string>} */ ({
  event: 'The story of the Bible step by step: what happens, where, who takes part and the verses. Holy Week first; pick another part above the map.',
  way: 'Paul’s three missionary journeys and the voyage to Rome, as Acts tells them. Choose one and walk it stop by stop.',
  map: 'Every place named in the Bible. Tap one to see it on the map, its verses and who is named there.',
  xref: 'Which places of the Bible point to each other. See the whole Bible, one book, two books side by side, or one chapter.',
  par: 'Every Gospel episode found in more than one Gospel, side by side. Tap a reference to mark it.',
  gen: 'Every person named in the Bible. Tap a name to see the family, the verses and the places.',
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
    // `v`: a tab may still hold the answer of 0.1.68 for the cross references, which had only the books
    const d = await apiCached('/api/visual', kind === 'xref' ? { list: kind, v: '2' } : { list: kind });
    if (d.error) throw new Error(d.error);
    if (!el.isConnected) return;
    if (kind === 'way' || kind === 'event') {
      const map = await apiCached('/api/visual', { map: '1' });
      if (!el.isConnected) return;
      if (kind === 'way') drawJourneys(el, d, map, item);
      else { drawEvents(el, d, map, item); draftNote(/** @type {Element} */ (el.firstElementChild), kind); }
    } else if (kind === 'time') {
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
      await drawXref(el, d, item);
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
        await drawProfile(card, 'place', id(open), name(open));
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
        const p = d.people.find((/** @type {any[]} */ x) => x[0] === item);
        if (p) await drawProfile(card, 'person', item, name(p));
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
  setHTML(view, `<div class="vz-page${jumps() ? '' : ' vz-quiet'}">
    <h1>${tr('Visuals')}</h1>
    <div class="vseg vz-tabs" role="tablist" aria-label="${tr('Visuals')}">${KINDS.map(([k, n]) => `<button type="button" role="tab" data-viz="${k}" aria-selected="${k === kind}">${tr(n)}</button>`).join('')}</div>
    <p class="vz-lead">${tr('Discover the Bible through pictures: tap, follow, and read when you wish.')}</p>
    <label class="vz-jump"><input type="checkbox" id="vzjump"${jumps() ? ' checked' : ''}> ${tr('Open Bible verses from the pictures')}</label>
    ${ref ? `<p class="vz-about"><a href="${link({ view: kind })}">← ${tr('Show everything')}</a> · <a class="vz-read" href="#/verse?ref=${encodeURIComponent(ref)}">${tr('Read the text and the commentaries →')}</a></p>
      ${kind === 'event' || kind === 'way' ? '<div id="viz-body"></div>' : `<section class="card viz" aria-label="${tr(KINDS.find(([k]) => k === kind)?.[1] || '')}"><div id="viz-body"></div></section>`}`
    : `<p class="vz-about">${tr(ABOUT[kind])}</p><div id="viz-body"></div>`}
    <details class="vz-by"${ref ? ' open' : ''}><summary>${tr('See the pictures of one passage')}</summary>
      <form class="vz-form" id="vzf"><label for="vzref">${tr('Passage')}</label>
        <input id="vzref" type="text" value="${esc(shown)}" placeholder="Mc 4,35-41" autocomplete="off">
        <button class="btn">${tr('Show')}</button></form></details>
  </div>`);
  const page = $('.vz-page');
  $('#vzjump').onchange = e => {
    LS.set('vz.jump', /** @type {HTMLInputElement} */ (e.target).checked);
    page.classList.toggle('vz-quiet', !jumps());
  };
  /* until the box is ticked the references are plain text: no click, by mouse or keyboard,
     leaves the pictures for a verse */
  page.addEventListener('click', e => {
    if (!jumps() && /** @type {Element} */ (e.target).closest('a[href^="#/verse"], a[href^="#/bible"]')) e.preventDefault();
  }, true);
  /* with the box ticked, a tap on a person goes to the commentaries instead of the family */
  page.addEventListener('click', e => {
    const a = /** @type {Element} */ (e.target).closest('[data-ref].viz-gen-p');
    if (!a || !jumps()) return;
    e.preventDefault();
    location.hash = '#/verse?ref=' + encodeURIComponent(a.getAttribute('data-ref') || '');
  });
  const go = (/** @type {Record<string, string>} */ q) => { if (location.hash === link(q)) Visuals(q); else location.hash = link(q); };
  $('#vzf').onsubmit = e => { e.preventDefault(); const v = $('#vzref').value.trim(); if (v) go({ view: kind, ref: v === shown ? ref : v }); };
  $$('[data-viz]', view).forEach(b => b.onclick = () => { const k = b.dataset.viz || 'map'; go(ref ? { view: k, ref } : { view: k }); });
  (ref ? drawVisual($('#viz-body'), ref, kind) : drawCatalogue($('#viz-body'), kind, p.item || ''))
    .then(() => { SCROLL.locked = false; if (ref || !p.item) restoreScroll(); });
}
