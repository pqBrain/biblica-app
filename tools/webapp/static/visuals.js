/* The Visuals page (#/visual?ref=…&view=…): the five views of a passage (visual.js draws them),
   with ready-made examples that show what to type. Without a passage it lists the views and their
   examples. */
import { $, $$, esc, view } from './dom.js';
import { setHTML } from './html.js';
import { tr } from './i18n.js';
import { SCROLL, restoreScroll } from './state.js';
import { osisLabel } from './text.js';
import { KINDS, drawVisual } from './visual.js';

/** per view: what it shows, and examples [passage, what you see] */
const GUIDE = /** @type {Record<string, { about: string, examples: [string, string][] }>} */ ({
  map: { about: 'The places a passage names, on a map. Drag to move, + and − to zoom.',
    examples: [['Acts.13.1-Acts.14.28', 'Paul’s first missionary journey'], ['Matt.2.1-Matt.2.23', 'The childhood of Jesus']] },
  xref: { about: 'Arcs from the passage to the other places in the Bible it is linked with. Click an arc or a reference to read it.',
    examples: [['Matt.2.13-Matt.2.15', '“Out of Egypt I called my son”'], ['John.1.1-John.1.18', 'The prologue of John']] },
  par: { about: 'The same episode in the four Gospels, side by side. Gospel passages only.',
    examples: [['Mark.4.35-Mark.4.41', 'The storm stilled'], ['Mark.6.30-Mark.6.44', 'Five thousand fed']] },
  gen: { about: 'The families of the people a passage names, and their ancestors.',
    examples: [['Matt.1.1-Matt.1.17', 'The genealogy of Jesus'], ['Gen.25.19-Gen.25.26', 'The family of Isaac']] },
  time: { about: 'When the events of a passage happened, and when its book was written.',
    examples: [['2Kgs.25.1-2Kgs.25.12', 'The fall of Jerusalem'], ['Luke.3.1-Luke.3.3', 'John the Baptist appears']] },
});

const link = (/** @type {string} */ ref, /** @type {string} */ kind) => '#/visual?' + new URLSearchParams({ ref, view: kind });
const examples = (/** @type {string} */ kind, /** @type {string} */ ref) => GUIDE[kind].examples.map(([r, what]) =>
  `<a class="vz-ex${r === ref ? ' on' : ''}" href="${link(r, kind)}"><b>${esc(osisLabel(r))}</b><span>${esc(tr(what))}</span></a>`).join('');

/** @param {Record<string, string>} p */
export function Visuals(p) {
  const ref = p.ref || '';
  const kind = KINDS.some(([k]) => k === p.view) ? p.view : ref ? 'map' : '';
  // only an OSIS code is turned into a label: typed words stay as typed
  const shown = /^[1-4]?[A-Z][A-Za-z]+\.\d/.test(ref) && !/\s/.test(ref) ? osisLabel(ref) : ref;
  setHTML(view, `<div class="vz-page">
    <h1>${tr('Visuals')}</h1>
    <form class="vz-form" id="vzf"><label for="vzref">${tr('Passage')}</label>
      <input id="vzref" type="text" value="${esc(shown)}" placeholder="Mc 4,35-41" autocomplete="off">
      <button class="btn primary">${tr('Show')}</button>
      ${ref ? `<a class="small" href="#/verse?ref=${encodeURIComponent(ref)}">${tr('Read the text and the commentaries →')}</a>` : ''}</form>
    <p class="small mute">${tr('Type a passage ({a}) or a whole chapter ({b}), then choose a view. Or tap an example.', { a: '<code>Mc 4,35-41</code>', b: '<code>Mt 2</code>' })}</p>
    ${ref ? `<div class="vseg vz-tabs" role="tablist" aria-label="${tr('Visuals')}">${KINDS.map(([k, n]) => `<button type="button" role="tab" data-viz="${k}" aria-selected="${k === kind}">${tr(n)}</button>`).join('')}</div>
      <p class="vz-about">${tr(GUIDE[kind].about)}</p><div class="vz-exs">${examples(kind, ref)}</div>
      <section class="card viz" aria-label="${tr(KINDS.find(([k]) => k === kind)?.[1] || '')}"><div id="viz-body"></div></section>`
    : `<div class="vz-guide">${KINDS.map(([k, n]) => `<section class="card vz-card"><h2>${tr(n)}</h2><p class="small">${tr(GUIDE[k].about)}</p><div class="vz-exs">${examples(k, '')}</div></section>`).join('')}</div>`}
  </div>`);
  const go = (/** @type {string} */ r, /** @type {string} */ k) => { if (location.hash === link(r, k)) Visuals({ ref: r, view: k }); else location.hash = link(r, k); };
  $('#vzf').onsubmit = e => { e.preventDefault(); const v = $('#vzref').value.trim(); if (v) go(v === shown ? ref : v, kind || 'map'); };
  $$('[data-viz]', view).forEach(b => b.onclick = () => go(ref, b.dataset.viz || 'map'));
  if (ref) drawVisual($('#viz-body'), ref, kind).then(() => { SCROLL.locked = false; restoreScroll(); });
  else restoreScroll();
}
