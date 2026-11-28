/* ---------- layout (P8.3g) ----------
   One shell for every page: the menu (left, full or icons only), the page, and the Ask Biblica
   panel (right, on every page). Search is a workspace: results | PDF strip | Ask. What the user
   chose is kept in localStorage (key biblica.ui): menu, results pane, chat, focus mode, page mode
   (one page or two-page spread), pane widths. Below 1200 px the chat is a drawer over the page;
   below 900 px the workspace panes are tabs (Results / Book) and the chat a full-screen drawer. */
import { $, $$, closest } from './dom.js';
import { tr } from './i18n.js';
import { LS } from './state.js';
import { WS, tabbarGo, wsTabs } from './workspace.js';

export const UI = Object.assign({ side: null, res: true, chat: true, focus: false, spread: false, resW: 0, chatW: 0 }, (() => { const v = LS.get('biblica.ui'); return v && typeof v === 'object' ? v : {}; })());
export function saveUi() { LS.set('biblica.ui', UI); }
export const MQ = { wide: window.matchMedia('(min-width: 1200px)'), narrow: window.matchMedia('(max-width: 899px)'), big: window.matchMedia('(min-width: 1600px)') };
export const DOCK = { over: false };                 // the chat drawer on screens below 1200 px (not remembered)
export function sideMini() { return UI.side ? UI.side === 'mini' : !MQ.big.matches; }
export function chatOpen() { return MQ.wide.matches ? !!UI.chat : DOCK.over; }
export function isAskFull() { return $('#shell').classList.contains('ask-full'); }
export function sideToggleLabel() {
  const b = $('#side-tg'); if (!b) return;
  const l = sideMini() ? tr('Show the menu') : tr('Hide the menu');
  b.title = l; b.setAttribute('aria-label', l); b.setAttribute('aria-expanded', String(!sideMini()));
}
export function applyLayout() {
  const sh = $('#shell'); if (!sh) return;
  const ws = sh.classList.contains('ws-mode');
  sh.classList.toggle('side-mini', sideMini());
  sh.classList.toggle('chat-on', chatOpen() || isAskFull());
  sh.classList.toggle('chat-over', !MQ.wide.matches && DOCK.over && !isAskFull());
  sh.classList.toggle('res-off', !UI.res);
  sh.classList.toggle('focus', ws && !!UI.focus);
  sh.style.setProperty('--res-w', UI.resW ? UI.resW + 'px' : '');
  sh.style.setProperty('--chat-w', UI.chatW ? UI.chatW + 'px' : '');
  if (!UI.resW) sh.style.removeProperty('--res-w');
  if (!UI.chatW) sh.style.removeProperty('--chat-w');
  const fab = $('#dock-fab');
  if (fab) fab.hidden = chatOpen() || isAskFull() || (ws && !!UI.focus) || (ws && MQ.narrow.matches);
  sideToggleLabel();
  $$('[data-tg="chat"]').forEach(b => { b.setAttribute('aria-pressed', String(chatOpen())); });
  $$('[data-tg="res"]').forEach(b => { b.setAttribute('aria-pressed', String(!!UI.res)); });
  $$('[data-tg="focus"]').forEach(b => { b.setAttribute('aria-pressed', String(!!UI.focus)); b.title = UI.focus ? tr('Leave focus mode (Esc)') : tr('Focus: only the book (F)'); });
  wsTabs();
}
export function toggleChat(on) {
  on = on === undefined ? !chatOpen() : !!on;
  if (MQ.wide.matches) { UI.chat = on; saveUi(); } else DOCK.over = on;
  if (on && UI.focus) { UI.focus = false; saveUi(); }
  applyLayout();
  if (on) { const l = $('#chat-list'); if (l) l.scrollTop = l.scrollHeight; }
  if (on && !MQ.wide.matches) { const ta = $('#chat-input'); if (ta) setTimeout(() => ta.focus({ preventScroll: true }), 50); }
}
export function toggleRes(on) { UI.res = on === undefined ? !UI.res : !!on; if (UI.res && UI.focus) UI.focus = false; saveUi(); applyLayout(); }
export function toggleFocus(on) { UI.focus = on === undefined ? !UI.focus : !!on; saveUi(); applyLayout(); }
document.addEventListener('click', e => {
  const t = closest(e, '[data-tg]'); if (!t) return;
  e.preventDefault();
  if (t.dataset.tg === 'chat') toggleChat();
  else if (t.dataset.tg === 'res') { if (MQ.narrow.matches) { WS.tab = 'res'; wsTabs(); } else toggleRes(); }
  else if (t.dataset.tg === 'focus') toggleFocus();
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
      const room = window.innerWidth - (key === 'resW' ? (UI.chat && MQ.wide.matches ? (UI.chatW || 360) : 0) : (UI.res ? (UI.resW || 340) : 0)) - 420;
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
  more.addEventListener('click', () => {
    const on = !side.classList.contains('more-open');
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
 * layout viewport and scrolls it, which pushed the fixed panels (Ask Biblica, the filters sheet)
 * above the top of the screen. `.kb` on <html> with --vv-h/--vv-t (the visible height and its
 * offset) lets touch.css fit them into what stays visible above the keyboard.
 */
export function followViewport() {
  const vv = window.visualViewport, root = document.documentElement;
  if (!vv) return;
  const fit = () => {
    const kb = window.innerHeight - vv.height > 120;
    root.classList.toggle('kb', kb);
    if (kb) {
      root.style.setProperty('--vv-h', Math.round(vv.height) + 'px');
      root.style.setProperty('--vv-t', Math.round(vv.offsetTop) + 'px');
    } else {
      root.style.removeProperty('--vv-h'); root.style.removeProperty('--vv-t');
    }
  };
  vv.addEventListener('resize', fit); vv.addEventListener('scroll', fit); fit();
}
