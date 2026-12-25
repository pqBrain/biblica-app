/* The sidebar: interface language (VI / EN), theme button, server status line. */
import { api, cacheRelease } from './api.js';
import { mountDock } from './chat/panel.js';
import { $, $$, closest, esc } from './dom.js';
import { UILANG, setLang, tr } from './i18n.js';
import { sideToggleLabel } from './layout.js';
import { route } from './router.js';
import { ME, STATE, beta, saveScroll } from './state.js';
import { WS, wsTabs } from './workspace.js';

import { appendHTML, setHTML } from './html.js';
export const NAV = { search: 'Library', bible: 'Bible', verse: 'Verse', visual: 'Visuals', settings: 'Settings', sources: 'Library sources' };
/** the pages' names on a narrow phone (below 420 px) */
export const NAV_SHORT = { search: 'Library', bible: 'Bible', verse: 'Verse', visual: 'Visual' };
/** three pages must fit a 320 px bar: "Câu Kinh Thánh" beside "Kinh Thánh" does not (P8.36) */
const SHORT_VI = /** @type {Record<string, string>} */ ({ verse: 'Câu' });
export function applyChrome() {
  document.documentElement.lang = UILANG;
  $$('[data-nav]').forEach(a => {
    const l = NAV[a.dataset.nav]; if (!l) return;
    const s = $('.nl', a); if (s) s.textContent = tr(l); else a.textContent = tr(l);
    const sh = $('.ns', a); if (sh) sh.textContent = (UILANG === 'vi' && SHORT_VI[a.dataset.nav || '']) || tr(NAV_SHORT[a.dataset.nav] || l);
    a.title = tr(l);
  });
  const pn = $('#panes'); if (pn) pn.setAttribute('aria-label', tr('Panes'));
  $$('[data-uilang]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.uilang === UILANG)));
  const g = $('.side-lang'); if (g) g.setAttribute('aria-label', tr('Language'));
  const f = $('#rp-float'); if (f) f.textContent = tr('Ask Biblica AI');
  const na = $('#nav-admin .nl'); if (na) na.textContent = tr('Admin');
  const sr = $('#side-report .nl'); if (sr) sr.textContent = tr('Report an error on this page');
  const mo = $('#side-more'); if (mo) { mo.title = tr('Menu'); mo.setAttribute('aria-label', tr('Menu')); }
  const sb = $('nav.side'); if (sb) sb.setAttribute('aria-label', tr('Main'));
  const fab = $('#dock-fab'); if (fab) { $('.nl', fab).textContent = tr('Biblica AI'); fab.title = tr('Show Biblica AI'); }
  const dk = $('#dock'); if (dk) dk.setAttribute('aria-label', tr('Biblica AI'));
  sideToggleLabel();
  drawThemeButton();
  fitTopBar();
}
/* owner, 2026-12-16: on a phone the top bar ran off the screen ("Câu Kinh Thán…"): the CSS
   breakpoints cannot know how wide the labels are in each language and font, so the bar
   measures itself and steps down until it fits: 1 short page names, 2 the brand's icon alone,
   3 narrower pills. Re-run on resize and when the web fonts arrive (they are wider). */
const FIT_MAX = 3;
export function fitTopBar() {
  const bar = /** @type {HTMLElement|null} */ (document.querySelector('nav.side.top'));
  if (!bar) return;
  let lv = 0;
  bar.dataset.fit = '0';
  while (lv < FIT_MAX && bar.scrollWidth > bar.clientWidth + 1) bar.dataset.fit = String(++lv);
}
let fitQueued = false;
const fitSoon = () => { if (fitQueued) return; fitQueued = true; requestAnimationFrame(() => { fitQueued = false; fitTopBar(); }); };
window.addEventListener('resize', fitSoon);
if (document.fonts) { document.fonts.ready.then(fitSoon); document.fonts.addEventListener('loadingdone', fitSoon); }
/* switch the interface language (the sidebar's VI / EN) */
export function setUiLang(l) {
  if (l !== 'vi' && l !== 'en') return;
  setLang(l);
  applyChrome();
  if (STATE.status) { drawStatus(STATE.status); drawRoles(); } else $('#side-status').textContent = tr('Connecting…');
  // P8.3k: the Search workspace is drawn once and only redrawn for a new search or book, so it
  // is rebuilt here: the results come from the tab cache (scroll kept), the book reopens at the
  // page on screen (&at=); the pane on screen (phone tabs) and an unsent query are kept.
  const ws = $('#ws'), tab = WS.tab, q = $('#q') ? $('#q').value : null;
  if (ws) { if ($('#res-sc')) saveScroll('res:' + WS.sKey, $('#res-sc').scrollTop); ws.remove(); }
  route();
  if (ws && $('#ws')) { WS.tab = tab; wsTabs(); if (q != null && $('#q')) $('#q').value = q; }
  mountDock();                       // the chat panel's labels
}
document.addEventListener('click', e => { const b = closest(e, '[data-uilang]'); if (b) setUiLang(b.dataset.uilang); });
/* P8.3i: light / dark / follow the device (theme.js); light is the default for everyone */
export const THEME_ICON = {
  light: '<circle cx="10" cy="10" r="3.4" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
  dark: '<path d="M15.5 12.3A6.2 6.2 0 0 1 7.7 4.5a6.2 6.2 0 1 0 7.8 7.8z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>',
  system: '<rect x="3" y="4" width="14" height="9.5" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M7.5 16.5h5M10 13.5v3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
};
export const THEME_NAME = { light: 'Light', dark: 'Dark', system: 'Device' };
export function drawThemeButton() {
  const b = $('#side-theme'), th = window.BiblicaTheme; if (!b || !th) return;
  const p = th.get(), n = th.next();
  setHTML($('svg', b), THEME_ICON[p]);
  $('.nl', b).textContent = tr(THEME_NAME[p]);
  const tip = tr('Theme: {now} (click for {next})', { now: tr(THEME_NAME[p]).toLowerCase(), next: tr(THEME_NAME[n]).toLowerCase() });
  b.title = tip; b.setAttribute('aria-label', tip);
}
document.addEventListener('click', e => { if (closest(e, '#side-theme') && window.BiblicaTheme) { window.BiblicaTheme.set(window.BiblicaTheme.next()); drawThemeButton(); } });
document.addEventListener('biblica-theme', drawThemeButton);

export function drawStatus(s) {
  // owner, 2026-12-07: "Version: v0.1.26" (the GitHub release, never a git hash), then the data
  // release by date (2026.12.07.2), laid out as a short two-line list that is easy to read; the
  // book count lives in Library sources
  const v = String(s.app_version || ''), ver = /^\d/.test(v) ? 'v' + v : v;
  const dv = String(s.data_version || ''), stamp = /^index-(\d{4})(\d{2})(\d{2})T/.exec(dv);
  const data = s.data_release || (stamp ? `${stamp[1]}.${stamp[2]}.${stamp[3]}` : '');
  const rows = [[tr('Version'), ver], [tr('Data'), data]].filter(r => r[1]);
  setHTML($('#side-status'), `<div class="st-line"><span class="dot ${s.models_ready ? 'ok' : 'wait'}"></span>${s.models_ready ? tr('Operational') : tr('Loading models…')}</div>`
    + (rows.length ? `<dl class="st-ver">${rows.map(([k, x]) => `<dt>${k}</dt><dd>${esc(x)}</dd>`).join('')}</dl>` : '')
    + (s.signed_in ? `<a class="st-out" href="/logout">${tr('Sign out')}</a>` : ''));
}
const UPDATE_BUSY = ['checking', 'downloading', 'testing', 'waiting_chat', 'applying'];
/** P8.5e: a banner while the updater works, and for an hour after it applied or rolled back. */
export function drawUpdateBanner(s) {
  /** @type {HTMLElement | null} */
  let el = document.getElementById('update-banner');
  const u = /** @type {any} */ (s.update);
  const last = u && u.last;
  const recent = last && last.at && (Date.now() - Date.parse(last.at)) < 3600e3 && ['applied', 'rolled_back', 'refused'].includes(last.result);
  const busy = u && UPDATE_BUSY.includes(u.state) && u.state !== 'checking';
  if (s.public || !u || !(busy || recent)) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement('div'); el.id = 'update-banner'; el.setAttribute('role', 'status'); /** @type {HTMLElement} */ ($('nav.side')).after(el); }   // before a folded pane's rail, which else keeps the first line for itself
  el.className = 'update-banner ' + (busy ? 'busy' : last.result === 'applied' ? 'ok' : 'warn');
  setHTML(el, busy
    ? `<span class="spinner"></span>${tr('Updating Biblica ({what} {v})…', { what: tr(u.channel === 'data' ? 'data' : 'app'), v: esc(u.target || '') })}`
    : `${esc(last.message_vi || '')} <a href="#/settings">${tr('Details')}</a>`);
}
/** P8.16: who am I. A server without /api/me, or the switch off, leaves today's menu as it is. */
export async function loadMe() {
  try { Object.assign(ME, await api('/api/me')); } catch { /* an older server: the open site */ }
}
/** P8.16: with the roles on, Library sources and Settings live in the admin area, and only an administrator
    sees the way there (P8.48: the same tab, #/admin); the beta feature `whoami` shows the signed-in email in the status. */
export function drawRoles() {
  if (!ME.enforce) return;
  document.querySelectorAll('[data-nav="sources"], [data-nav="settings"]').forEach(a => { /** @type {HTMLElement} */ (a).hidden = true; });
  const pan = $('#side-pan');
  if (ME.role === 'admin' && pan && !$('#nav-admin')) {
    // P8.20: one plain menu item like its neighbours (data-nav gives it their size; without it the icon had no size
    // and filled the menu)
    appendHTML(pan, `<a href="#/admin" id="nav-admin" data-nav="admin"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5l6 2.3v4.4c0 4-2.6 6.6-6 8.3-3.4-1.7-6-4.3-6-8.3V4.8z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg><span class="nl">${esc(tr('Admin'))}</span></a>`);
    const a = $('#nav-admin'); if (a) pan.insertBefore(a, pan.firstChild);
  }
  if (beta('whoami') && ME.email) {
    const st = $('#side-status');
    if (st && !$('#whoami')) appendHTML(st, `<div id="whoami" class="small mute">${esc(ME.email)} · ${esc(ME.role)}</div>`);
  }
}
export async function loadStatus() {
  try {
    const s = await api('/api/status'); STATE.status = s;
    cacheRelease(`${s.app_version} ${s.data_version}`);
    await loadMe();
    drawStatus(s);
    drawUpdateBanner(s);
    const u = /** @type {any} */ (s.update);
    if (s.models_ready && u && UPDATE_BUSY.includes(u.state)) setTimeout(loadStatus, 5000);
    // P8.3c: through the tunnel the Settings page (the OneDrive link) stays on the owner's Mac
    const st = $('[data-nav="settings"]'); if (st) st.hidden = !!s.public;
    drawRoles();                                                // P8.16: after the line above (it also sets `hidden`)
    if (!s.models_ready) setTimeout(loadStatus, 3000);
    return s;
  } catch (e) {
    setHTML($('#side-status'), `<span class="dot"></span><span class="err">${esc(e.message)}</span>`);
  }
}
