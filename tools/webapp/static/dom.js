/* DOM helpers shared by every module: element lookup, the one HTML escape, the toast. */

/**
 * The first element matching a selector. Typed as an input element so that `.value`, `.checked`
 * and `.disabled` type-check on form controls; for other elements those are simply unused.
 * @param {string} s
 * @param {ParentNode} [el]
 * @returns {HTMLInputElement}
 */
export const $ = (s, el = document) => el.querySelector(s);
/**
 * Every element matching a selector.
 * @param {string} s
 * @param {ParentNode} [el]
 * @returns {NodeListOf<HTMLInputElement>}
 */
export const $$ = (s, el = document) => el.querySelectorAll(s);
/**
 * The element matching `s` around an event's target (event delegation).
 * @param {Event} e
 * @param {string} s
 * @returns {HTMLElement | null}
 */
export const closest = (e, s) => (e.target instanceof Element ? e.target.closest(s) : null);
/** the page's view (everything but the menu and the chat panel) */
export const view = $('#view');
/**
 * Escape text for HTML (element content and quoted attribute values). Every value that comes from
 * the server, the URL or the user goes through this before it is put in a template string.
 * @param {unknown} s
 */
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
/**
 * URL query parameters from an object of strings or numbers (URLSearchParams with numbers).
 * @param {Record<string, string | number | boolean>} o
 */
export const toQuery = o => new URLSearchParams(/** @type {Record<string, string>} */ (/** @type {unknown} */ (o)));

export let toastT = 0;
/** a short message at the bottom of the screen */
export function toast(/** @type {string} */ msg) {
  const el = $('#toast'); el.textContent = msg; el.classList.add('on');
  clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('on'), 1800);
}
