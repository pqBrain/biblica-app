/* State shared by the views, and keeping the user's place (P8.3e).
   Every view is a URL (hash), so Back/Forward and reload land on the same view. On top of that:
   - answers of the slow API calls (search, positions, compare, passage map, Bible text, word
     study) are kept in sessionStorage for the tab (api.js), so Back shows the results at once
     instead of searching again;
   - the scroll position of each URL is kept, and restored once the view has drawn;
   - the sidebar links go back to the last search, verse and page, not to an empty page. */
import { $ } from './dom.js';

/**
 * @type {{ status: import('./types').Status | null, search: import('./types').SearchState | null,
 *          lastSearchHash: string, from?: string | null }}
 */
export const STATE = { status: null, search: null, lastSearchHash: '#/search' };

/**
 * Who is asking (GET /api/me, P8.16). With the roles switch off (`enforce` false: today's open
 * site) everybody is `admin` and nothing is hidden; on, a reader does not see the admin entries.
 * `beta` lists the features only administrators see (web.json `beta`).
 * @type {import('./types').Me}
 */
export const ME = { email: null, role: 'admin', beta: [], enforce: false, local: false };
/** is this beta feature on for me? @param {string} name */
export const beta = name => ME.beta.includes(name);

/** sessionStorage as JSON (this tab); never throws */
export const SS = {
  /** @param {string} k @returns {any} */
  get(k) { try { const v = sessionStorage.getItem(k); return v == null ? null : JSON.parse(v); } catch { return null; } },
  /** @param {string} k @param {any} v */
  set(k, v) { try { sessionStorage.setItem(k, JSON.stringify(v)); return true; } catch { return false; } },
  /** @param {string} k */
  del(k) { try { sessionStorage.removeItem(k); } catch { /* storage off */ } },
};
/** localStorage as JSON (this browser); never throws */
export const LS = {
  /** @param {string} k @returns {any} */
  get(k) { try { const v = localStorage.getItem(k); return v == null ? null : JSON.parse(v); } catch { return null; } },
  /** @param {string} k @param {any} v */
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage off */ } },
};

/** the citation style of the Cite buttons and the citation box (P8.7): Chicago by default,
    Biblicum (Pontifical Biblical Institute) as option 2; kept in this browser */
export const CITE_STYLES = /** @type {const} */ (['chicago', 'biblicum']);
/** @returns {'chicago' | 'biblicum'} */
export function citeStyle() { const v = LS.get('citeStyle'); return v === 'biblicum' ? 'biblicum' : 'chicago'; }
export function setCiteStyle(/** @type {string} */ v) { if (v === 'chicago' || v === 'biblicum') LS.set('citeStyle', v); }

/** the window's scroll: `locked` while a view draws (its old scroll is not saved meanwhile) */
export const SCROLL = { locked: false, y: 0, hash: location.hash, t: 0 };
if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
window.addEventListener('scroll', () => {
  if (SCROLL.locked) return;
  SCROLL.y = window.scrollY; SCROLL.hash = location.hash;
  clearTimeout(SCROLL.t);
  const h = location.hash, y = window.scrollY;
  SCROLL.t = setTimeout(() => saveScroll(h, y), 150);
}, { passive: true });
/** keep a scroll position (of a URL, or of a pane: key `res:<search>`) for this tab */
export function saveScroll(/** @type {string} */ h, /** @type {number} */ y) {
  const m = SS.get('scroll') || {};
  m[h] = Math.round(y);
  const ks = Object.keys(m); if (ks.length > 80) delete m[ks[0]];
  SS.set('scroll', m);
}
/* called by a view once its content is drawn: back to where the user was on this URL */
export function restoreScroll() {
  const y = (SS.get('scroll') || {})[location.hash];
  SCROLL.locked = false;
  if (y) window.scrollTo(0, y);
}
/** @type {Record<'search' | 'verse' | 'read' | 'bible', string>} the last URL of each sidebar place */
export const LAST = Object.assign({ search: '#/search', verse: '#/verse', read: '#/read', bible: '#/bible', visual: '#/visual' }, SS.get('last') || {});
export function setLast(/** @type {string} */ name, /** @type {string} */ h) {
  if (!(name in LAST)) return;
  LAST[name] = h; SS.set('last', LAST);
  const a = $(`[data-nav="${name}"]`); if (a) a.setAttribute('href', h);
  if (name === 'search') STATE.lastSearchHash = h;
}
/** at start: the sidebar links go to the last places of this tab */
export function initPlaces() {
  STATE.lastSearchHash = LAST.search;
  STATE.from = SS.get('from') || null;
  for (const [k, h] of Object.entries(LAST)) { const a = $(`[data-nav="${k}"]`); if (a) a.setAttribute('href', h); }
}
