/* Biblica web UI (P8.3a, split into ES modules in P8.3j). The entry point: index.html loads this
   module (no bundler, no build step); every other module is imported from here, directly or not.
   Routes (hash): #/search?q=…  #/read?book=…&pdf=…&hl=…  #/verse?ref=…  #/ask  #/settings

   Module map (each file says what it holds):
     dom.js        $, $$, esc (the one HTML escape), toast
     state.js      STATE, session/local storage, scroll keeping, last places (Back keeps your place)
     api.js        api(), apiPost(), the per-tab answer cache
     i18n.js       VI labels and tr()
     text.js       folding, highlighting, Bible reference labels, citation copy
     layout.js     the shell: menu, panes, chat panel, focus mode, pane widths
     chrome.js     the sidebar: language, theme button, server status
     router.js     hash routes to views
     workspace.js  the Search workspace (results | book | Ask)
     search.js     the results pane;  filters.js  the Filters popup
     pdfview.js    the PDF strip of the middle pane;  reader.js  its toolbar, drawer, text readers
     pagetext.js   a page's markdown as HTML;  report.js  "report a text error"
     verse.js      the Verse workspace and word study;  compare.js, positions.js  its tabs
     settings.js   the PDF source settings
     chat/*.js     Ask Biblica: strings, store, markdown, panel, stream, preview */
import { mountDock } from './chat/panel.js';
import { resume } from './chat/stream.js';
import { applyChrome, loadStatus } from './chrome.js';
import { $ } from './dom.js';
import { tr } from './i18n.js';
import { DOCK, MQ, UI, applyLayout, dragWidth, followViewport, phoneNav, saveUi, sideMini, toggleChat } from './layout.js';
import { route } from './router.js';
import { initPlaces } from './state.js';

applyChrome();
$('#side-status').textContent = tr('Connecting…');
initPlaces();
for (const m of Object.values(MQ)) m.addEventListener('change', () => { if (MQ.wide.matches) DOCK.over = false; applyLayout(); });
$('#side-tg').addEventListener('click', () => { UI.side = sideMini() ? 'open' : 'mini'; saveUi(); applyLayout(); });
$('#dock-fab').addEventListener('click', () => toggleChat(true));
dragWidth($('#dock-gutter'), 'chatW', x => $('#shell').getBoundingClientRect().right - x, 300, 760);
applyLayout();
followViewport();
phoneNav();
loadStatus().then(route);
// the chat panel (built once, kept across pages), and an answer that was coming when the page closed
mountDock();
resume();
