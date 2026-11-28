/* Ask Biblica panel: its state, and the conversation kept in this browser (localStorage). */

export const LS_KEY = 'biblica.chat.v1', LS_PREV = 'biblica.chat.preview', LS_NOSAVE = 'biblica.chat.nosave';

/** @param {string} k @param {any} d */
export const load = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } };
/** @param {string} k @param {any} v */
export const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } };

/** @type {import('../types').ChatState} */
export const S = {
  conv: null, messages: [], busy: false, turn: null,
  previewOn: load(LS_PREV, true), preview: null, info: null, nosave: load(LS_NOSAVE, false) === true,
};
Object.assign(S, (() => { const s = load(LS_KEY, null); return s && Array.isArray(s.messages) ? { conv: s.conv || null, messages: s.messages } : {}; })());
export const persist = () => save(LS_KEY, { conv: S.conv, messages: S.messages.slice(-60).map(m => ({ ...m, live: false, status: '' })) });
export const mounted = () => !!document.getElementById('chat-root');
