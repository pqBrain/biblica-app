/* The Visuals page: a tap on a part of a picture stays in the picture. It selects the part and
   shows this panel. Verse references open the Bible tab, and only once the reader ticked the box. */
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { tr } from './i18n.js';
import { LS } from './state.js';
import { osisLabel } from './text.js';

/** the reader's tick box, off at first: verse references are then plain text */
export const jumps = () => LS.get('vz.jump') === true;

/** a passage in the Bible tab, at its first verse (OSIS) @param {string} osis */
export function bibleHref(osis) {
  const [book, ch, v] = osis.split('-')[0].split('.');
  return '#/bible?' + new URLSearchParams({ book, ch: ch || '1', ...(v ? { at: v } : {}) });
}

/** the two ways from a picture to the text of a passage (OSIS, a range counts from its start)
 * @param {string} osis */
export function readLinks(osis) {
  return `<span class="vz-read"><a class="btn small" href="${esc(bibleHref(osis))}">${tr('Read in the Bible')}</a> <a class="btn small" href="#/verse?ref=${encodeURIComponent(osis)}">${tr('Commentaries on it')}</a> <a class="btn small" href="#/search?q=${encodeURIComponent(osisLabel(osis))}">${tr('Search this passage')}</a></span>`;
}

/** the panel at the foot of one view: show(html) fills it, show('') removes it
 * @param {Element} el @param {() => void} [closed] */
export function picker(el, closed) {
  /** @type {HTMLElement | null} */
  let panel = null;
  /** @param {string} html */
  const show = html => {
    panel?.remove();
    panel = null;
    if (!html) return;
    panel = el.appendChild(document.createElement('div'));
    panel.className = 'viz-pick';
    setHTML(panel, `<div>${html}</div><button type="button" class="viz-pick-x" aria-label="${tr('Close')}">×</button>`);
    panel.querySelector('button')?.addEventListener('click', () => { show(''); closed?.(); });
  };
  return show;
}
