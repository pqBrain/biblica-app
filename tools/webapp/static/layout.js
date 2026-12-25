/* ---------- layout (P8.3g, P8.3q, P8.3r) ----------
   One shell for every page: the menu (left), the page, and Biblica AI (right). Search, Read and
   Ask are one workspace of three panes that the user shows or hides (P8.3r, P8.3t): the chevron in
   each pane's header folds it into a rail where it was, a click on the rail opens it again, and
   Alt+1 / Alt+2 / Alt+3 do both. From 768 to 899 px the top bar's switches pick the tab. At least one pane stays open; from 900 to 1199 px at most two show (the
   pane turned on longest ago gives way); below 900 px the panes are tabs (Results / Book / Ask)
   and the switches pick the tab. On Verse and Settings, Biblica AI is the right panel (a drawer
   below 1200 px) and a switch goes back to the workspace. What the user chose is kept in
   localStorage (key biblica.ui): menu, the three panes and the order they were turned on, focus
   mode, page mode (one page or two-page spread), pane widths. */
import { REPORT } from './report.js';
import { $, $$, closest, toast } from './dom.js';
import { tr } from './i18n.js';
import { LS, STATE } from './state.js';
import { WS, tabbarGo, wsTabs } from './workspace.js';

export const UI = Object.assign({ side: null, res: true, rd: true, chat: true, order: ['chat', 'res', 'rd'], focus: false, spread: false, resW: 0, chatW: 0 }, (() => { const v = LS.get('biblica.ui'); return v && typeof v === 'object' ? v : {}; })());
export function saveUi() { LS.set('biblica.ui', UI); }
export const MQ = { wide: window.matchMedia('(min-width: 1200px)'), narrow: window.matchMedia('(max-width: 899px)'), big: window.matchMedia('(min-width: 1400px)') };
export const DOCK = { over: false };                 // the chat drawer on Verse and Settings below 1200 px (not remembered)
export const PANES = /** @type {const} */ (['res', 'rd', 'chat']);
/** each pane's name in the menu and its tab below 900 px */
export const PANE_NAME = { res: 'Results', rd: 'Read', chat: 'Biblica AI' };
/** a pane's name: the same on every page and every width (P8.3s) */
export function paneName(/** @type {string} */ k) { return PANE_NAME[k]; }
export const PANE_TAB = { res: 'res', rd: 'book', chat: 'ask' };
/** P8.3s: no left menu any more (a top bar), so it never folds */
export function sideMini() { return false; }
/** P8.3s: the panes chosen on the Verse workspace are its own (the Book stays off there until a
    book is opened); Search, Read and Ask share the others */
const VERSE_PANES = { res: true, rd: false, chat: true, order: ['chat', 'rd', 'res'] };
function PS() {
  if (WS.name !== 'verse' || !wsMode()) return UI;
  if (!UI.verse || typeof UI.verse !== 'object') UI.verse = { ...VERSE_PANES, order: [...VERSE_PANES.order] };
  return UI.verse;
}
function wsMode() { const sh = $('#shell'); return !!sh && sh.classList.contains('ws-mode'); }
/** the #/ask route (a link to Ask: it turns Biblica AI on) */
export function askRoute() { const sh = $('#shell'); return !!sh && sh.classList.contains('ask-route'); }
/** the panes on screen in the workspace (900 px and wider): those the user turned on, never none,
    at most two below 1200 px (the one turned on longest ago gives way, until the screen widens) */
export function panes() {
  const s = PS(), on = { res: !!s.res, rd: !!s.rd, chat: !!s.chat };
  if (!on.res && !on.rd && !on.chat) on.res = true;
  if (!MQ.wide.matches && on.res && on.rd && on.chat) {
    const order = [...(Array.isArray(s.order) ? s.order : []), ...PANES];
    const old = order.find(k => k in on && on[k]); if (old) on[old] = false;
  }
  return on;
}
/** turn a pane on and make it the newest (it is the last to give way on a narrow screen) */
export function bump(/** @type {'res' | 'rd' | 'chat'} */ k) {
  const s = PS();
  s[k] = true;
  s.order = [...(Array.isArray(s.order) ? s.order : PANES).filter(x => x !== k && PANES.includes(x)), k];
}
export function resOn() { return wsMode() && MQ.narrow.matches ? WS.tab === 'res' : panes().res; }
export function rdOn() { return wsMode() && MQ.narrow.matches ? WS.tab === 'book' : panes().rd; }
export function chatOpen() {
  if (wsMode()) return MQ.narrow.matches ? WS.tab === 'ask' : panes().chat;
  return MQ.wide.matches ? !!UI.chat : DOCK.over;
}
/** Biblica AI fills the page: the only pane, or its tab below 900 px */
export function isAskFull() { return $('#shell').classList.contains('ask-full'); }
export function sideToggleLabel() {
  const b = $('#side-tg'); if (!b) return;
  const l = sideMini() ? tr('Show the menu') : tr('Hide the menu');
  b.title = l; b.setAttribute('aria-label', l); b.setAttribute('aria-expanded', String(!sideMini()));
}
export function applyLayout() {
  const sh = $('#shell'); if (!sh) return;
  const ws = wsMode(), nar = MQ.narrow.matches;
  const p = panes(), n = Object.values(p).filter(Boolean).length;
  const fill = ws && (nar ? WS.tab === 'ask' : p.chat && n === 1);
  sh.classList.toggle('ask-full', fill);
  sh.classList.toggle('side-mini', sideMini());
  sh.classList.toggle('chat-on', chatOpen() || fill);
  sh.classList.toggle('chat-pane', ws && !nar && p.chat && !fill);
  sh.classList.toggle('chat-over', !ws && !MQ.wide.matches && DOCK.over);
  sh.classList.toggle('res-off', ws && !nar && !p.res);
  sh.classList.toggle('rd-off', ws && !nar && !p.rd);
  sh.classList.toggle('focus', ws && !!UI.focus);
  sh.style.setProperty('--res-w', UI.resW ? UI.resW + 'px' : '');
  sh.style.setProperty('--chat-w', UI.chatW ? UI.chatW + 'px' : '');
  if (!UI.resW) sh.style.removeProperty('--res-w');
  if (!UI.chatW) sh.style.removeProperty('--chat-w');
  const fab = $('#dock-fab');
  if (fab) fab.hidden = true;                         // P8.3s: the top bar's Biblica AI switch
  sideToggleLabel();
  // the top bar's switches: on = the pane is on screen (below 900 px: the tab on screen);
  // on Settings only Biblica AI is a pane (the right panel)
  $$('[data-pane]').forEach((a, i) => {
    const k = a.dataset.pane || 'res';
    const on = ws ? (nar ? WS.tab === PANE_TAB[k] : !!p[k]) : k === 'chat' && chatOpen();
    a.classList.toggle('on', on);
    a.setAttribute('aria-pressed', String(on));
    const l = $('.nl', a); if (l) l.textContent = tr(paneName(k));
    a.title = tr('Show or hide the {p} pane (Alt+{n})', { p: tr(paneName(k)), n: i + 1 });
  });
  // P8.3t: from 900 px a folded pane is a rail where it was (on Settings only Biblica AI)
  $$('[data-rail]').forEach(b => {
    const k = /** @type {'res' | 'rd' | 'chat'} */ (b.dataset.rail);
    b.hidden = nar || (ws ? p[k] || !!UI.focus : k !== 'chat' || chatOpen());
    const l = $('.rail-l', b); if (l) l.textContent = tr(paneName(k));
    b.title = tr('Show or hide the {p} pane (Alt+{n})', { p: tr(paneName(k)), n: PANES.indexOf(k) + 1 });
  });
  // a pane's own hide button goes when it is the only pane left
  $$('[data-hide]').forEach(b => { b.hidden = !nar && ws && n === 1 && !!p[b.dataset.hide || '']; });
  $$('[data-tg="focus"]').forEach(b => { b.setAttribute('aria-pressed', String(!!UI.focus)); b.title = UI.focus ? tr('Leave focus mode (Esc)') : tr('Focus: only the book (F)'); });
  wsTabs();
  document.dispatchEvent(new Event('biblica:layout'));     // the chat panel sets its buttons
}
/**
 * Show or hide a pane of the workspace. The last pane on screen does not hide; turning one on
 * from 900 to 1199 px with two already on hides the one turned on longest ago (and says so).
 * @param {'res' | 'rd' | 'chat'} k
 * @param {boolean} [on]
 */
export function setPane(k, on) {
  const before = panes();
  on = on === undefined ? !before[k] : !!on;
  if (!on) {
    if (before[k] && Object.values(before).filter(Boolean).length === 1) { toast(tr('At least one pane stays open')); return; }
    PS()[k] = false;
    if (k === 'rd') UI.focus = false;
  } else {
    bump(k);
    if (k !== 'rd') UI.focus = false;
    const after = panes(), gone = PANES.find(x => before[x] && !after[x]);
    if (gone) toast(tr('Narrow screen: {p} hidden to make room', { p: tr(PANE_NAME[gone]) }));
  }
  saveUi(); applyLayout();
  if (k === 'chat' && on) { const l = $('#chat-list'); if (l) l.scrollTop = l.scrollHeight; const ta = $('#chat-input'); if (ta && !matchMedia('(pointer: coarse)').matches) setTimeout(() => ta.focus({ preventScroll: true }), 50); }
}
/** a switch of the menu: in the workspace it shows or hides the pane (below 900 px it picks the
    tab); from Verse or Settings it goes back to the workspace with that pane on */
export function paneClick(/** @type {'res' | 'rd' | 'chat'} */ k) {
  if (MQ.narrow.matches) { tabbarGo(PANE_TAB[k]); return; }
  if (!wsMode()) { if (k === 'chat') { toggleChat(); return; } bump(k); saveUi(); location.hash = STATE.lastSearchHash || '#/search'; return; }
  setPane(k);
}
export function toggleChat(on) {
  if (wsMode() && !MQ.narrow.matches) { setPane('chat', on); return; }
  if (wsMode()) { if (on === false || (on === undefined && WS.tab === 'ask')) tabbarGo(WS.rp && WS.rp.book ? 'book' : 'res'); else tabbarGo('ask'); return; }
  on = on === undefined ? !chatOpen() : !!on;
  if (MQ.wide.matches) { UI.chat = on; saveUi(); } else DOCK.over = on;
  applyLayout();
  if (on) { const l = $('#chat-list'); if (l) l.scrollTop = l.scrollHeight; }
  if (on && !MQ.wide.matches) { const ta = $('#chat-input'); if (ta) setTimeout(() => ta.focus({ preventScroll: true }), 50); }
}
export function toggleRes(on) { setPane('res', on); }
export function toggleRd(on) { setPane('rd', on); }
export function toggleFocus(on) { UI.focus = on === undefined ? !UI.focus : !!on; if (UI.focus) PS().rd = true; saveUi(); applyLayout(); }
document.addEventListener('click', e => {
  const sw = /** @type {HTMLElement | null} */ (closest(e, '[data-pane], [data-rail]'));
  if (sw) { e.preventDefault(); paneClick(/** @type {any} */ (sw.dataset.pane || sw.dataset.rail)); return; }
  const t = closest(e, '[data-tg]'); if (!t) return;
  e.preventDefault();
  if (t.dataset.tg === 'chat') toggleChat();
  else if (t.dataset.tg === 'res') { if (MQ.narrow.matches) tabbarGo('res'); else setPane('res'); }
  else if (t.dataset.tg === 'rd') { if (MQ.narrow.matches) tabbarGo('book'); else setPane('rd'); }
  else if (t.dataset.tg === 'focus') toggleFocus();
});
/* Alt+1 / Alt+2 / Alt+3: the switches of the menu (by key position, so it works with any layout) */
document.addEventListener('keydown', e => {
  if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  const k = { Digit1: 'res', Digit2: 'rd', Digit3: 'chat' }[e.code]; if (!k) return;
  e.preventDefault(); paneClick(/** @type {any} */ (k));
});
/* drag a pane edge to resize it (results pane, chat panel); double-click goes back to the default width */
export function dragWidth(handle, key, edge, min, max) {
  if (!handle) return;
  handle.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    e.preventDefault(); handle.setPointerCapture(e.pointerId);
    const sh = $('#shell'); sh.classList.add('dragging');
    const move = ev => {
      const w = Math.round(edge(ev.clientX));
      // the room left for the panes that take the rest (the book needs 420 px when it is on)
      const room = window.innerWidth - (key === 'resW' ? (chatOpen() && MQ.wide.matches ? (UI.chatW || 360) : 0) : (resOn() ? (UI.resW || 340) : 0)) - (rdOn() ? 420 : 300);
      UI[key] = Math.max(min, Math.min(max, room, w));
      sh.style.setProperty(key === 'resW' ? '--res-w' : '--chat-w', UI[key] + 'px');
    };
    const up = () => { handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', up); handle.removeEventListener('pointercancel', up); sh.classList.remove('dragging'); saveUi(); };
    handle.addEventListener('pointermove', move); handle.addEventListener('pointerup', up); handle.addEventListener('pointercancel', up);
  });
  handle.addEventListener('dblclick', () => { UI[key] = 0; saveUi(); applyLayout(); });
}

/**
 * P8.3m. Below 768 px (touch.css): one navigation, the tab bar at the bottom (tabbarGo); the
 * header keeps the name and a menu button (side-more) that opens Verse workspace, Settings,
 * VI / EN and the theme (side-pan, on wider screens plain items of the sidebar).
 */
export function phoneNav() {
  const bar = $('#tabbar'), more = $('#side-more'), side = $('nav.side');
  if (bar) bar.addEventListener('click', e => { const b = closest(e, '[data-bt]'); if (b) tabbarGo(b.dataset.bt || ''); });
  if (!more || !side) return;
  const close = () => { side.classList.remove('more-open'); more.setAttribute('aria-expanded', 'false'); };
  const rep = $('#side-report');
  if (rep) rep.addEventListener('click', () => { close(); if (REPORT.open && $('#rp-open')) { if (!panes().rd) setPane('rd', true); REPORT.open(); } });
  more.addEventListener('click', () => {
    const on = !side.classList.contains('more-open');
    if (rep) rep.hidden = !(on && $('#rp-open') && WS.name !== 'settings');   // P8.3s: a book is open
    side.classList.toggle('more-open', on); more.setAttribute('aria-expanded', String(on));
  });
  document.addEventListener('pointerdown', e => {
    if (side.classList.contains('more-open') && !closest(e, '#side-pan, #side-more')) close();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  $('#side-pan').addEventListener('click', e => { if (closest(e, 'a[data-nav]')) close(); });
  window.addEventListener('hashchange', close);
}
/**
 * Follow the visual viewport (P8.3m). When the on-screen keyboard opens, iOS Safari keeps the
 * layout viewport and scrolls it, which pushed the fixed panels (Biblica AI, the filters sheet)
 * above the top of the screen. `.kb` on <html> with --vv-h/--vv-t (the visible height and its
 * offset) lets touch.css fit them into what stays visible above the keyboard.
 */
export function followViewport() {
  const vv = window.visualViewport, root = document.documentElement;
  if (!vv) return;
  const fit = () => {
    // a pinch zoom shrinks the visual viewport too: at scale 1 it is this tall
    const tall = vv.height * (vv.scale || 1), kb = window.innerHeight - tall > 120;
    root.classList.toggle('kb', kb);
    if (kb) {
      root.style.setProperty('--vv-h', Math.round(tall) + 'px');
      root.style.setProperty('--vv-t', Math.round(vv.offsetTop) + 'px');
    } else {
      root.style.removeProperty('--vv-h'); root.style.removeProperty('--vv-t');
    }
  };
  vv.addEventListener('resize', fit); vv.addEventListener('scroll', fit); fit();
}
