/* The one place that writes HTML into the page (P8.15, front-end hardening A).
 *
 * Every other module sets markup only through `setHTML`, `appendHTML`, `insertHTML` or
 * `replaceHTML`; `tools/webapp/test_html_sinks.py` fails when a module writes `innerHTML`,
 * `outerHTML` or `insertAdjacentHTML` directly. The server's CSP says `require-trusted-types-for
 * 'script'` and `trusted-types biblica`, so the browser also refuses any other write.
 *
 * Two kinds of markup reach these functions:
 *   - the `html` tagged template: every interpolation is escaped unless it is itself markup
 *     (a SafeHtml from `html` or `trusted`) or an array of those; null, undefined and false give
 *     nothing. Use it for new code.
 *   - a plain string already built from `esc()` (the existing templates of this front end).
 *     It is the caller's promise that every value in it was escaped; `html` and `trusted` make
 *     that promise visible. Nothing in a string is sanitized here: this module is the single
 *     door, not a sanitizer.
 */

/** the Trusted Types policy name; the server's CSP lists exactly this one */
export const POLICY_NAME = 'biblica';

/** the one script URL the page loads by hand: the service worker (P8.24), with its ?v= */
const SW_URL = /^\/sw\.js(\?v=\d+)?$/;

/** @type {{ createHTML(s: string): unknown, createScriptURL(s: string): unknown } | null} */
let policy = null;
try {
  const tt = /** @type {any} */ (window).trustedTypes;
  if (tt && tt.createPolicy) policy = tt.createPolicy(POLICY_NAME, {
    createHTML: (/** @type {string} */ s) => s,
    // P8.24: navigator.serviceWorker.register() is a Trusted Types sink; only /sw.js passes
    createScriptURL: (/** @type {string} */ s) => { if (!SW_URL.test(s)) throw new TypeError('script URL not allowed: ' + s); return s; },
  });
} catch (e) { policy = null; }   // a duplicate policy name or a page without the directive: plain strings

/**
 * The service worker's URL as a TrustedScriptURL when Trusted Types are on (P8.24).
 * @param {string} u `/sw.js` or `/sw.js?v=<digits>`; anything else throws
 * @returns {any}
 */
export function swScriptUrl(u) {
  if (!SW_URL.test(u)) throw new TypeError('script URL not allowed: ' + u);
  return policy ? policy.createScriptURL(u) : u;
}

/** Markup the caller vouches for: built by `html` or marked with `trusted`. */
export class SafeHtml {
  /** @param {string} s */
  constructor(s) { this.s = s; }
  toString() { return this.s; }
}

/**
 * Escape text for HTML element content and quoted attribute values.
 * @param {unknown} s
 */
export const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c] || c));

/**
 * Mark a string as markup that is safe as it is (pre-built from escaped parts, or a static
 * literal such as an inline SVG). The few raw places say so here, so they are easy to find.
 * @param {string | SafeHtml} s
 */
export const trusted = s => (s instanceof SafeHtml ? s : new SafeHtml(String(s ?? '')));

/** @param {unknown} v @returns {string} */
function part(v) {
  if (v instanceof SafeHtml) return v.s;
  if (Array.isArray(v)) return v.map(part).join('');
  if (v === null || v === undefined || v === false) return '';
  return escapeHtml(v);
}

/**
 * Tagged template: html`<b>${userText}</b>` escapes `userText`.
 * @param {TemplateStringsArray} strings
 * @param {...unknown} values
 * @returns {SafeHtml}
 */
export function html(strings, ...values) {
  let out = strings[0];
  for (let i = 0; i < values.length; i++) out += part(values[i]) + strings[i + 1];
  return new SafeHtml(out);
}

/**
 * A URL that is safe as an `href` or `src`: relative, `#`, http(s), mailto or biblica: only;
 * anything else (`javascript:`, `data:`, `vbscript:` ...) becomes `#`.
 * @param {unknown} u
 */
export function safeUrl(u) {
  const s = String(u ?? '').trim();
  // browsers drop tab, newline and control characters inside a scheme, so strip them first
  const flat = s.replace(/[\u0000- \u007f-\u009f]/g, '');
  const m = flat.match(/^([a-zA-Z][a-zA-Z0-9+.-]*):/);
  if (!m) return s;
  return /^(https?|mailto|biblica)$/i.test(m[1]) ? s : '#';
}

/**
 * @param {string | SafeHtml} m
 * @returns {string}  (a TrustedHTML when the browser has Trusted Types; typed string for tsc)
 */
function make(m) {
  const s = m instanceof SafeHtml ? m.s : String(m ?? '');
  return /** @type {string} */ (policy ? policy.createHTML(s) : s);
}

/** el.innerHTML = markup @param {Element} el @param {string | SafeHtml} m */
export function setHTML(el, m) { el.innerHTML = make(m); }
/** el.insertAdjacentHTML('beforeend', markup) @param {Element} el @param {string | SafeHtml} m */
export function appendHTML(el, m) { el.insertAdjacentHTML('beforeend', make(m)); }
/** el.insertAdjacentHTML(pos, markup) @param {Element} el @param {InsertPosition} pos @param {string | SafeHtml} m */
export function insertHTML(el, pos, m) { el.insertAdjacentHTML(pos, make(m)); }
/** el.outerHTML = markup @param {Element} el @param {string | SafeHtml} m */
export function replaceHTML(el, m) { el.outerHTML = make(m); }
/** el.innerHTML read as a string (reading is not a sink; this keeps every mention of the property here) @param {Element} el */
export function readHTML(el) { return el.innerHTML; }
/** el.outerHTML read as a string @param {Element} el */
export function readOuterHTML(el) { return el.outerHTML; }
