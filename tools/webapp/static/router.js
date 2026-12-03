/* ---------- router ----------
   search, read and ask are routes of one workspace (workspace.js, P8.3q); verse and settings are
   pages of their own. Ask Biblica stays in the right panel on every page. */
import { enterAsk } from './chat/panel.js';
import { $, $$ } from './dom.js';
import { DOCK, MQ, applyLayout, bump, saveUi } from './layout.js';
import { Settings } from './settings.js';
import { SCROLL, SS, STATE, saveScroll, setLast } from './state.js';
import { Verse } from './verse.js';
import { Workspace, leaveWorkspace } from './workspace.js';

export function route() {
  const h = location.hash || '#/search';
  const [path, qs] = h.slice(1).split('?');
  const params = Object.fromEntries(new URLSearchParams(qs || ''));
  const name = (path.replace(/^\//, '') || 'search');
  const ws = !['verse', 'settings'].includes(name);   // search, read, ask, and unknown routes
  // the pages (Verse, Settings); the three panes' switches are set by applyLayout
  $$('[data-nav]:not([data-pane])').forEach(a => a.classList.toggle('on', a.dataset.nav === name));
  if (name === 'search' || name === 'verse' || name === 'read') setLast(name, h);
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
  ({ verse: Verse, settings: Settings }[name] || Verse)(params);
  if (name !== 'verse') SCROLL.locked = false;
}
window.addEventListener('hashchange', e => {
  // keep the scroll of the page we leave (the debounced save may not have run yet)
  const old = '#' + (String(e.oldURL).split('#')[1] || '');
  if (!SCROLL.locked && old === SCROLL.hash) saveScroll(old, SCROLL.y);
  route();
});
