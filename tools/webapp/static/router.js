/* ---------- router ----------
   search, read and ask are routes of one workspace (workspace.js, P8.3q); verse and settings are
   pages of their own. Biblica AI stays in the right panel on every page. */
import { Bible } from './bible.js';
import { enterAsk } from './chat/panel.js';
import { $, $$, toast } from './dom.js';
import { DOCK, MQ, applyLayout } from './layout.js';
import { Settings } from './settings.js';
import { Sources } from './sources.js';
import { ME, SCROLL, SS, STATE, saveScroll, setLast } from './state.js';
import { Visuals } from './visuals.js';
import { Workspace, leaveWorkspace } from './workspace.js';

export function route() {
  const h = location.hash || '#/search';
  const [path, qs] = h.slice(1).split('?');
  const params = Object.fromEntries(new URLSearchParams(qs || ''));
  const name = (path.replace(/^\//, '') || 'search');
  // the visuals were a card of the Verse workspace until P8.56: its links open the Visuals page
  if (name === 'verse' && params.viz && params.ref) { location.replace('#/visual?' + new URLSearchParams({ ref: params.ref, view: params.viz })); return; }
  // P8.20: the pipeline page is folded into Library sources; its old link opens it there
  if (name === 'pipeline') { location.replace('#/sources?pipeline=1'); return; }
  // P8.16: with the roles on, Library sources, the pipeline and Settings are tabs of /admin; a reader goes to Library
  if (ME.enforce && ['settings', 'sources', 'pipeline'].includes(name)) {
    location.replace(ME.role === 'admin' ? '#/admin/' + name + (qs ? '?' + qs : '') : '#/search');
    return;
  }
  // P8.48: the admin area is part of the app, in the same tab
  const adm = name === 'admin' || name.startsWith('admin/');
  if (adm && ME.role !== 'admin') { location.replace('#/search'); return; }
  $('#shell').classList.toggle('adm-mode', adm);
  $('.side .brand').setAttribute('href', adm ? SS.get('appHash') || '#/search' : '#/search');
  if (adm) { openAdmin(name, params); return; }
  if (MANAGE) MANAGE.leaveAdmin();
  SS.set('appHash', h);
  const ws = !['settings', 'sources', 'pipeline', 'bible', 'visual'].includes(name);   // search, read, ask, verse (P8.3s) and unknown routes
  // the pages (Verse, Settings); the three panes' switches are set by applyLayout
  // P8.3s: two pages in the top bar, Library (search, read, ask) and Verse workspace
  const page = name === 'pipeline' ? 'sources' : ['verse', 'bible', 'visual', 'settings', 'sources'].includes(name) ? name : 'search';   // P4.40: the pipeline page sits under Library sources
  $$('[data-nav]').forEach(a => { a.classList.toggle('on', a.dataset.nav === page); if (a.dataset.nav === page) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  if (name === 'search' || name === 'verse' || name === 'read' || name === 'bible' || name === 'visual') setLast(name, h);
  if (name !== 'ask') { STATE.from = h; SS.set('from', h); }   // where Ask's back link goes
  if ($('#rp-float')) $('#rp-float').hidden = true;
  const sh = $('#shell');
  sh.classList.toggle('ws-mode', ws);
  sh.classList.toggle('ask-route', name === 'ask');
  if (!MQ.wide.matches) DOCK.over = false;          // a drawer closes when the page changes
  if (ws) {
    SCROLL.locked = false; window.scrollTo(0, 0);
    Workspace(params, name); applyLayout();
    if (name === 'ask') enterAsk();
    return;
  }
  leaveWorkspace();
  // the view restores its own scroll once drawn (restoreScroll); until then nothing is saved
  SCROLL.locked = true;
  window.scrollTo(0, 0);
  document.onkeydown = null;
  applyLayout();
  if (name === 'bible') { Bible(params); return; }      // unlocks the scroll itself, once drawn
  if (name === 'visual') { Visuals(params); SCROLL.locked = false; return; }
  if (name === 'sources') Sources(params); else Settings(params);
  SCROLL.locked = false;
}
/** the admin module, loaded the first time an administrator opens the admin area: a reader's browser never asks for it
 * @type {typeof import('./manage.js') | null} */
let MANAGE = null;
/** @param {string} name @param {Record<string, string>} params */
async function openAdmin(name, params) {
  $$('[data-nav]').forEach(a => { const on = a.dataset.nav === 'admin'; a.classList.toggle('on', on); if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  if ($('#rp-float')) $('#rp-float').hidden = true;
  DOCK.over = false;
  leaveWorkspace();
  // the admin pages scroll with the window: the workspace's fixed-height, clipped view must not stay on
  $('#shell').classList.remove('ws-mode', 'ask-route');
  document.onkeydown = null;
  SCROLL.locked = true;
  window.scrollTo(0, 0);
  if ($('#ws')) $('#ws').remove();
  applyLayout();
  SCROLL.locked = false;
  const at = location.hash;
  try { MANAGE = MANAGE || await import('./manage.js'); }
  catch (e) { toast(e.message); return; }
  if (location.hash === at) MANAGE.Admin(name, params);
}
window.addEventListener('hashchange', e => {
  // keep the scroll of the page we leave (the debounced save may not have run yet)
  const old = '#' + (String(e.oldURL).split('#')[1] || '');
  if (!SCROLL.locked && old === SCROLL.hash) saveScroll(old, SCROLL.y);
  route();
});
