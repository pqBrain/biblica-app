/* Biblica AI panel: its state, and the conversation kept in this browser (localStorage). */

export const LS_KEY = 'biblica.chat.v1', LS_NOSAVE = 'biblica.chat.nosave', LS_WEB = 'biblica.chat.web';

/** @param {string} k @param {any} d */
export const load = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } };
/** @param {string} k @param {any} v */
export const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } };

/** @type {import('../types').ChatState} */
export const S = {
  conv: null, messages: [], busy: false, turn: null,
  info: null, nosave: load(LS_NOSAVE, false) === true, hist: false, histQ: '',
  web: load(LS_WEB, false) === true,      // P8.8b: library only unless the user turns web search on
};
Object.assign(S, (() => { const s = load(LS_KEY, null); return s && Array.isArray(s.messages) ? { conv: s.conv || null, messages: s.messages } : {}; })());
const clean = m => { const { pinned, ...rest } = /** @type {any} */ (m); return { ...rest, live: false, status: '' }; };
export const persist = () => {
  save(LS_KEY, { conv: S.conv, messages: S.messages.slice(-60).map(clean) });
  remember();
};

/* ---------- P8.9: the conversations of this device (history to search and reopen) ----------
   Kept in this browser only (localStorage), newest first, at most MAX_CONVS conversations of at
   most MAX_MSGS messages; when the browser is out of space the oldest go first. */
export const LS_LIST = 'biblica.chat.list.v1', MAX_CONVS = 60, MAX_MSGS = 40;
/** @typedef {{ conv: string, title: string, t: number, n: number, messages: import('../types').ChatMessage[] }} SavedConv */
/** @returns {SavedConv[]} */
export const listConvs = () => { const l = load(LS_LIST, []); return Array.isArray(l) ? l.filter(c => c && c.conv && Array.isArray(c.messages)) : []; };
function writeList(/** @type {SavedConv[]} */ l) {
  for (let k = l.length; k > 0; k = Math.floor(k * 0.7)) {
    try { localStorage.setItem(LS_LIST, JSON.stringify(l.slice(0, k))); return; } catch { /* full: keep fewer */ }
  }
}
/** the open conversation goes to the top of the list (once it has a question) */
function remember() {
  const qs = S.messages.filter(m => m.role === 'user');
  if (!S.conv || !qs.length) return;
  const title = String(qs[0].text || '').replace(/\s+/g, ' ').trim().slice(0, 120);
  const done = S.messages.filter(m => m.role === 'asst' && !m.live && m.text);
  const item = { conv: S.conv, title, t: Date.now(), n: qs.length, messages: S.messages.slice(-MAX_MSGS).map(clean) };
  const old = listConvs().find(c => c.conv === S.conv);
  if (old && old.n === item.n && (old.messages || []).length === item.messages.length && !done.length) item.t = old.t;
  writeList([item, ...listConvs().filter(c => c.conv !== S.conv)].slice(0, MAX_CONVS));
}
export function forgetConv(/** @type {string} */ conv) { writeList(listConvs().filter(c => c.conv !== conv)); }
/** reopen a saved conversation as the open one */
export function openConv(/** @type {string} */ conv) {
  const c = listConvs().find(x => x.conv === conv); if (!c) return false;
  S.conv = c.conv; S.messages = c.messages.map(clean);
  save(LS_KEY, { conv: S.conv, messages: S.messages });
  return true;
}
/** accent- and case-insensitive text for the history search */
export const fold = (/** @type {string} */ s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'd').toLowerCase();
export const setWeb = (/** @type {boolean} */ on) => { S.web = !!on; save(LS_WEB, S.web); };
export const mounted = () => !!document.getElementById('chat-root');
