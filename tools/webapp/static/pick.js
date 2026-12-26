/* The Visuals page: a tap on a part of a picture stays in the picture. It selects the part and
   shows this panel; opening the Bible text is the reader's own second tap, on a button here. */
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { tr } from './i18n.js';
import { LS } from './state.js';
import { osisLabel } from './text.js';

/** the reader's tick box, off at first: a tap on a picture then opens the commentaries at once */
export const jumps = () => LS.get('vz.jump') === true;

/** the two ways from a picture to the text of a passage (OSIS, a range counts from its start)
 * @param {string} osis */
export function readLinks(osis) {
  const [book, ch, v] = osis.split('-')[0].split('.');
  const bible = new URLSearchParams({ book, ch: ch || '1', ...(v ? { at: v } : {}) });
  return `<span class="vz-read"><a class="btn small" href="${esc('#/bible?' + bible)}">${tr('Read in the Bible')}</a> <a class="btn small" data-jump href="#/verse?ref=${encodeURIComponent(osis)}">${tr('Commentaries on it')}</a> <a class="btn small" href="#/search?q=${encodeURIComponent(osisLabel(osis))}">${tr('Search this passage')}</a></span>`;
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
    setHTML(panel, html);
    const go = /** @type {HTMLAnchorElement | null} */ (panel.querySelector('a[data-jump]'));
    if (go && jumps()) { panel.remove(); panel = null; location.hash = go.hash; return; }
    setHTML(panel, `<div>${html}</div><button type="button" class="viz-pick-x" aria-label="${tr('Close')}">×</button>`);
    panel.querySelector('button')?.addEventListener('click', () => { show(''); closed?.(); });
  };
  return show;
}
