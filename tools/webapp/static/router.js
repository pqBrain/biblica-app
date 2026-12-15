/* ---------- router ----------
   search, read and ask are routes of one workspace (workspace.js, P8.3q); verse and settings are
   pages of their own. Biblica AI stays in the right panel on every page. */
import { Bible } from './bible.js';
import { enterAsk } from './chat/panel.js';
import { $, $$ } from './dom.js';
import { DOCK, MQ, applyLayout, bump, saveUi } from './layout.js';
import { Settings } from './settings.js';
import { Sources } from './sources.js';
import { ME, SCROLL, SS, STATE, saveScroll, setLast } from './state.js';
import { Workspace, leaveWorkspace } from './workspace.js';

export function route() {
  const h = location.hash || '#/search';
  const [path, qs] = h.slice(1).split('?');
  const params = Object.fromEntries(new URLSearchParams(qs || ''));
  const name = (path.replace(/^\//, '') || 'search');
  // P8.20: the pipeline page is folded into Library sources; its old link opens it there
  if (name === 'pipeline') { location.replace('#/sources?pipeline=1'); return; }
  // P8.16: with the roles on, Library sources, the pipeline and Settings are tabs of /admin; a reader goes to Library
  if (ME.enforce && ['settings', 'sources', 'pipeline'].includes(name)) {
    if (ME.role === 'admin') location.replace('/admin#/' + name + (qs ? '?' + qs : '')); else location.replace('#/search');
    return;
  }
  const ws = !['settings', 'sources', 'pipeline', 'bible'].includes(name);   // search, read, ask, verse (P8.3s) and unknown routes
  // the pages (Verse, Settings); the three panes' switches are set by applyLayout
  // P8.3s: two pages in the top bar, Library (search, read, ask) and Verse workspace
  const page = name === 'pipeline' ? 'sources' : ['verse', 'bible', 'settings', 'sources'].includes(name) ? name : 'search';   // P4.40: the pipeline page sits under Library sources
  $$('[data-nav]').forEach(a => { a.classList.toggle('on', a.dataset.nav === page); if (a.dataset.nav === page) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  if (name === 'search' || name === 'verse' || name === 'read' || name === 'bible') setLast(name, h);
  if (name !== 'ask') { STATE.from = h; SS.set('from', h); }   // where Ask's back link goes
  if ($('#rp-float')) $('#rp-float').hidden = true;
  const sh = $('#shell');
  sh.classList.toggle('ws-mode', ws);
  sh.classList.toggle('ask-route', name === 'ask');
  if (!MQ.wide.matches) DOCK.over = false;          // a drawer closes when the page changes
  if (ws) {
    if (name === 'ask' && !MQ.narrow.matches) { bump('chat'); saveUi(); }   // a link to Ask turns it on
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
  if (name === 'sources') Sources(params); else Settings(params);
  SCROLL.locked = false;
}
window.addEventListener('hashchange', e => {
  // keep the scroll of the page we leave (the debounced save may not have run yet)
  const old = '#' + (String(e.oldURL).split('#')[1] || '');
  if (!SCROLL.locked && old === SCROLL.hash) saveScroll(old, SCROLL.y);
  route();
});
