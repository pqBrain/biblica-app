/* Biblica AI panel (P8.3d, P8.3g, P8.3q): built once in #dock and kept across pages, always on
   the right. #/ask is the workspace with this panel as its main pane (it fills the page until a
   book is open). A citation chip opens its page in the workspace's Reader, the same reader as
   Search (P8.3q: the panel no longer has a preview of its own); from Verse or Settings it goes to
   #/read with the page. */
/* ---------- panel ---------- */
import { osisLabel } from '../text.js';
import { api, apiPost } from '../api.js';
import { J, bookLabel, clearJourney, docNow, reading, verseNow } from './journey.js';
import { copyAnswer, md, splitUps } from './markdown.js';
import { S, fold, forgetConv, listConvs, mounted, openConv, persist, setWeb } from './store.js';
import { resume, send, stop, toolLabel } from './stream.js';
import { t } from './strings.js';
import { $, $$, closest, esc, toast } from '../dom.js';
import { isAskFull, toggleChat } from '../layout.js';
import { STATE } from '../state.js';
import { BiblicaApp } from '../workspace.js';

import { appendHTML, setHTML } from '../html.js';
export const full = () => isAskFull();

/* the model sometimes gives neighbouring printed pages one pdf page (the search chunk's first
   page): "p. 333" and "p. 334" both @349. Trust the printed page in the label and move by the
   difference, once, when the cited pdf page prints another number. */
/** @param {import('../types').CitedPage} p @returns {Promise<import('../types').CitedPage>} */
export async function fixPdf(p) {
  if (!p.pdf) return p;
  let r; try { r = await api('/api/read', { book: p.book, pdf: p.pdf }); } catch { return p; }
  const pg = (r.pages || [])[0];
  if (!pg || !/^\d+$/.test(String(pg.printed_page || ''))) return p;
  const want = ([...String(p.label || '').matchAll(/\bpp?\.\s*(\d+)/g)].pop() || [])[1];
  const d = want ? +want - +pg.printed_page : 0;
  return d && Math.abs(d) <= 40 ? { ...p, pdf: p.pdf + d, cited: p.pdf + d, fixed: true } : { ...p, fixed: true };
}
/** the hide button of every pane (results, Reader, Biblica AI): a chevron toward the edge it folds to (P8.3t), the same place */
export const HIDE_ICON = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M8 5l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
/* build the panel inside #dock (once at start, again when the interface language changes) */
export function mountDock() {
  const dock = document.getElementById('dock'); if (!dock) return;
  const old = document.getElementById('chat-root');
  const draft = old ? $('#chat-input').value : '';
  if (old) old.remove();
  appendHTML(dock, `<div id="chat-root" class="chat-dock">
    <section class="chat-main">
      <header class="chat-head">
        <h2>${esc(t('title'))}</h2>
        <span class="grow"></span>
        <button type="button" class="btn sm" id="chat-hist" aria-pressed="false" title="${esc(t('histTip'))}" aria-label="${esc(t('hist'))}">${I_HIST}<span class="cl">${esc(t('hist'))}</span></button>
        <button type="button" class="btn sm" id="chat-new" title="${esc(t('newc'))}" aria-label="${esc(t('newc'))}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4.5v11M4.5 10h11" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span class="cl">${esc(t('newc'))}</span></button>
        <button type="button" class="btn sm icon2 pane-hide" id="chat-hide" data-hide="chat" title="${esc(t('hideChat'))}" aria-label="${esc(t('hideChat'))}">${HIDE_ICON}</button>
      </header>
      <div class="chat-list" id="chat-list" aria-live="polite"></div>
      <form class="chat-form" id="chat-form">
        <textarea id="chat-input" rows="1" maxlength="4000" placeholder="${esc(t('ph'))}" aria-label="${esc(t('ph'))}" title="${esc(t('phTip'))}"></textarea>
        <button type="button" class="btn web-tog" id="chat-web" aria-pressed="false">${I_WEB}<span class="cl">${esc(t('webOn'))}</span></button>
        <button type="submit" class="btn primary" id="chat-send">${esc(t('send'))}</button>
        <button type="button" class="btn danger" id="chat-stop" hidden>${esc(t('stop'))}</button>
      </form>
    </section>
  </div>`);
  $('#chat-new').onclick = newConversation;
  $('#chat-hist').onclick = () => showHistory(!S.hist);
  $('#chat-hide').onclick = () => toggleChat(false);
  $('#chat-form').onsubmit = e => { e.preventDefault(); send($('#chat-input').value); };
  $('#chat-stop').onclick = stop;
  const ta = $('#chat-input');
  ta.value = draft;
  ta.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(ta.value); } };
  ta.oninput = () => { ta.style.height = 'auto'; ta.style.height = Math.min(220, ta.scrollHeight) + 'px'; };
  $('#chat-list').addEventListener('click', onListClick);
  $('#chat-web').onclick = () => { setWeb(!S.web); renderWeb(); };
  layout();
  renderWeb();
  renderList();
  setBusyUi();
  if (!S.info) api('/api/chat/info').then(i => { S.info = i; renderWeb(); }).catch(() => {});
}
/* the panel is the right pane, or fills the page when it is the only pane (P8.3r) */
export function layout() {
  const root = $('#chat-root'); if (!root) return;
  root.classList.toggle('chat-dock', !full());
}
/* the #/ask route: the chat is the main pane; the question box takes the focus */
export function enterAsk() {
  if (!$('#chat-root')) mountDock();
  layout();
  const ta = $('#chat-input'); if (ta && !matchMedia('(pointer: coarse)').matches) ta.focus({ preventScroll: true });
  const list = $('#chat-list'); if (list) list.scrollTop = list.scrollHeight;
}
document.addEventListener('biblica:layout', () => layout());
window.addEventListener('hashchange', () => setTimeout(() => { layout(); renderHello(); }, 0));
document.addEventListener('biblica:journey', () => renderHello());
/* P8.9b: an answer that made a new version of the file open in the Reader opens it there (and a
   first file opens beside the chat on a wide screen) */
document.addEventListener('biblica:answer', (/** @type {any} */ e) => {
  const a = e.detail; if (!a || !a.text) return;
  const ids = [...String(a.text).matchAll(/\/api\/chat\/file\?id=([A-Za-z0-9_-]{22})/g)].map(x => x[1]);
  if (!ids.length) return;
  const open = docNow();
  if (open && open.file !== ids[ids.length - 1]) BiblicaApp.openFile(ids[ids.length - 1], false);
  else if (!open && matchMedia('(min-width: 1200px)').matches) BiblicaApp.openFile(ids[ids.length - 1], false);
});

/* ---------- P8.8: the reading journey, P8.8b: in place of the example questions ----------
   A new conversation opens on what the user has open (a book page, a passage, the last search)
   with two or three one-click questions about it; the examples show only when there is nothing.
   The journey is always sent (kept on this device; × forgets it). */
/** @returns {{ head: string, label: string, ask: [string, string, boolean?, boolean?][] }} (web, fill the box) */
export function suggestions() {
  const r = reading(), v = verseNow(), q = J.searches[0] || '', d = docNow();
  if (d) {
    const l = `«${d.title}»`;
    return { head: t('ctxDoc'), label: l, ask: [[t('dSum'), t('pDocSum')(l)], [t('dShort'), t('pDocShort')(l)], [t('dMore'), t('pDocMore')(l)], [t('dEdit'), t('pDocEdit')(l), false, true]] };
  }
  if (r) {
    const l = bookLabel(r, t('page'));
    return { head: t('ctxRead'), label: l, ask: [[t('sSum'), t('pSum')(l)], [t('sCmp'), t('pCmp')(l)], [t('sMore'), t('pMore')(l, q)]] };
  }
  if (v) {
    const r = /^[1-4]?[A-Za-z]+\.\d/.test(v) ? osisLabel(v) : v;      // P8.36: "Mc 1", not the code Mark.1
    return { head: t('ctxVerse'), label: r, ask: [[t('sViews'), t('pVerse')(r)], [t('sChurch'), t('pVerseChurch')(r), true]] };
  }
  if (q) return { head: t('ctxTopic'), label: `«${q}»`, ask: [[t('sViews'), t('pTopic')(q)], [t('sChurch'), t('pTopicChurch')(q), true]] };
  return { head: '', label: '', ask: [] };
}
/** the empty conversation: the journey's questions, or the examples */
export function helloHtml() {
  const s = suggestions();
  if (!s.ask.length) return `<div class="chat-hello"><p>${esc(t('hello'))}</p><div class="chat-ex">${t('ex').map(x => `<button type="button" class="btn ex" data-ask="${esc(x)}">${esc(x)}</button>`).join('')}</div></div>`;
  return `<div class="chat-hello"><p>${esc(t('hello'))}</p>
    <div class="ctx-what"><span><b>${esc(s.head)}:</b> <span class="ctx-label">${esc(s.label)}</span></span><button type="button" class="ibtn ctx-clear" data-ctxclear title="${esc(t('ctxClear'))}" aria-label="${esc(t('ctxClear'))}">×</button></div>
    <div class="chat-ex">${s.ask.map(([lab, p, web, fill]) => `<button type="button" class="btn ex ctx-ask" ${fill ? 'data-fill' : 'data-ask'}="${esc(p)}"${web ? ' data-web="1"' : ''} title="${esc(p)}">${esc(lab)}</button>`).join('')}</div></div>`;
}
function renderHello() { if (mounted() && !S.messages.length && !S.hist) renderList(); }
/** the web search switch: pressed = also the Catholic web sources; hidden when the server has web off */
export function renderWeb() {
  const b = /** @type {HTMLButtonElement | null} */ (document.getElementById('chat-web')); if (!b) return;
  b.hidden = !!(S.info && S.info.web === false);
  b.setAttribute('aria-pressed', String(S.web));
  b.classList.toggle('on', S.web);
  b.title = t(S.web ? 'webTipOn' : 'webTipOff');
  b.setAttribute('aria-label', `${t('webOn')}: ${t(S.web ? 'webTipOn' : 'webTipOff')}`);
}

export function setBusyUi() {
  if (!mounted()) return;
  $('#chat-send').hidden = S.busy; $('#chat-stop').hidden = !S.busy;
}

export function msgHtml(m, i) {
  if (m.role === 'user') return `<div class="msg user${m.queued ? ' queued' : ''}"><div class="who">${esc(t('you'))}</div><div class="bubble">${esc(m.text).replace(/\n/g, '<br>')}</div>${m.queued ? `<div class="msg-q small mute">${esc(t('queuedMsg'))}</div>` : ''}</div>`;
  const st = m.live ? `<div class="msg-status" role="status"><span class="spinner"></span><span class="st">${esc(m.status || t('thinking'))}</span> <span class="el small mute"></span></div>` : '';
  const steps = (m.steps || []).length ? `<details class="msg-steps"${m.live && !m.text ? ' open' : ''}><summary>${esc(m.steps.length + ' ' + t('tools'))}</summary><ol>${m.steps.map(s => `<li><b>${esc(toolLabel(s.name))}</b> ${esc(s.res || s.detail || '')}</li>`).join('')}</ol></details>` : '';
  const err = m.error ? `<div class="msg-err">${esc(m.error)}${m.setup && !(STATE.status && STATE.status.public) ? ` <a href="#/settings?s=ai" class="msg-setup">${esc(t('openAi'))} →</a>` : ''}</div>` : '';
  // P8.3s: one quiet row of icons under an answer: copy, then helpful / not helpful
  const fb = fbHtml(m, i);
  const { body, ups } = splitUps(m.text);
  const next = !m.live && ups.length ? `<div class="msg-next"><span class="small mute">${esc(t('askNext'))}:</span>${ups.map(u => `<button type="button" class="btn sm ex nx" data-ask="${esc(u)}">${esc(u)}</button>`).join('')}</div>` : '';
  const tools = !m.live && m.text ? `<div class="msg-tools${fb ? ' msg-fb' : ''}"><button type="button" class="ibtn" data-copy="${i}" title="${esc(t('copy'))}" aria-label="${esc(t('copy'))}">${I_COPY}</button>${fb}</div>` : '';
  return `<div class="msg asst" data-i="${i}"><div class="who">${esc(t('asst'))}</div><div class="bubble">${steps}<div class="md">${md(body)}</div>${st}${err}${next}</div>${tools}</div>`;
}

const I_WEB = '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M2.8 10h14.4M10 2.8c2.1 2.2 3 4.6 3 7.2s-.9 5-3 7.2c-2.1-2.2-3-4.6-3-7.2s.9-5 3-7.2z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>';
const I_HIST = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.6 10a6.4 6.4 0 1 0 1.9-4.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M3.2 3.6v3.2h3.2" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/><path d="M10 6.6V10l2.4 1.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const I_COPY = '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="7" y="7" width="9.5" height="9.5" rx="2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M13 7V5.5a2 2 0 0 0-2-2H5.5a2 2 0 0 0-2 2V11a2 2 0 0 0 2 2H7" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>';
const I_UP = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M6.5 9 9.6 3.5c1.2 0 2 .9 1.8 2.1L11 8.5h4.1a1.6 1.6 0 0 1 1.6 1.9l-1 5a1.6 1.6 0 0 1-1.6 1.3H6.5zM3.5 9h3v7.7h-3z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
const I_DOWN = '<svg viewBox="0 0 20 20" aria-hidden="true" style="transform:rotate(180deg)"><path d="M6.5 9 9.6 3.5c1.2 0 2 .9 1.8 2.1L11 8.5h4.1a1.6 1.6 0 0 1 1.6 1.9l-1 5a1.6 1.6 0 0 1-1.6 1.3H6.5zM3.5 9h3v7.7h-3z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
/* P8.3l: thumbs up / down per answer the server saved, then an optional short comment (P8.3s: icons
   on the row of the copy button) */
export function fbHtml(m, i) {
  if (m.live || !m.done || !m.saved || !m.turn) return '';
  const on = v => m.fb === v ? ' on' : '';
  const thumbs = `<button type="button" class="ibtn fb${on(1)}" data-fb="${i}" data-r="1" aria-pressed="${m.fb === 1}" title="${esc(t('fbUp'))}" aria-label="${esc(t('fbUp'))}">${I_UP}</button><button type="button" class="ibtn fb${on(-1)}" data-fb="${i}" data-r="-1" aria-pressed="${m.fb === -1}" title="${esc(t('fbDown'))}" aria-label="${esc(t('fbDown'))}">${I_DOWN}</button>`;
  const more = m.fb && !m.fbSent ? `<div class="fb-more"><span class="small">${esc(t('fbThanks'))}</span><textarea rows="2" maxlength="1000" class="fb-text" data-fbtext="${i}" placeholder="${esc(t('fbPh'))}" aria-label="${esc(t('fbPh'))}"></textarea><button type="button" class="btn sm" data-fbsend="${i}">${esc(t('fbSend'))}</button></div>`
    : m.fbSent ? `<span class="small mute">${esc(t('fbSent'))}</span>` : '';
  return thumbs + more;
}

export function renderList() {
  const list = $('#chat-list'); if (!list) return;
  const hb = $('#chat-hist'); if (hb) { hb.setAttribute('aria-pressed', String(S.hist)); hb.classList.toggle('on', S.hist); }
  if (S.hist) { renderHistory(list); return; }
  if (!S.messages.length) {
    setHTML(list, helloHtml());
    return;
  }
  const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
  const top = list.scrollTop;
  setHTML(list, S.messages.map(msgHtml).join(''));
  // P8.9: once an answer is writing, the reader reads it from its top: the list stays put
  const reading = S.messages.some(m => m.live && m.text);
  if (reading) list.scrollTop = top;
  else if (nearBottom || S.busy) list.scrollTop = list.scrollHeight;
}
/* ---------- P8.9: the history of this device: search, reopen, delete ---------- */
export function showHistory(/** @type {boolean} */ on) {
  if (on && S.busy) { toast(t('busy')); return; }
  S.hist = on; S.histQ = on ? S.histQ : '';
  renderList();
  if (on) { const q = /** @type {HTMLInputElement | null} */ (document.getElementById('hist-q')); if (q && !matchMedia('(pointer: coarse)').matches) q.focus(); }
}
function histItems() {
  const q = fold(S.histQ).trim(), words = q.split(/\s+/).filter(Boolean);
  return listConvs().filter(c => !words.length || words.every(w => fold(c.title).includes(w) || c.messages.some(m => fold(m.text).includes(w))));
}
function histRows() {
  const all = listConvs();
  if (!all.length) return `<p class="small mute hist-empty">${esc(t('histNone'))}</p>`;
  const items = histItems();
  if (!items.length) return `<p class="small mute hist-empty">${esc(t('histNoHit'))}</p>`;
  return `<ul class="hist-list">${items.map(c => `<li class="hist-item${c.conv === S.conv ? ' cur' : ''}"><button type="button" class="hist-open" data-hopen="${esc(c.conv)}"><span class="hist-title">${esc(c.title || '…')}</span><span class="small mute">${esc(new Date(c.t).toLocaleString(document.documentElement.lang || undefined, { dateStyle: 'medium', timeStyle: 'short' }))} · ${esc(t('histQs')(c.n))}</span></button><button type="button" class="ibtn" data-hdel="${esc(c.conv)}" title="${esc(t('histDel'))}" aria-label="${esc(t('histDel'))}">×</button></li>`).join('')}</ul>`;
}
function renderHistory(/** @type {HTMLElement} */ list) {
  setHTML(list, `<div class="hist"><div class="hist-head"><button type="button" class="btn sm" data-hback>${esc(t('histBack'))}</button><span class="small mute">${esc(t('histNote'))}</span></div>
    <input type="search" id="hist-q" class="hist-q" placeholder="${esc(t('histSearch'))}" aria-label="${esc(t('histSearch'))}" value="${esc(S.histQ)}">
    <div id="hist-rows">${histRows()}</div></div>`);
  list.scrollTop = 0;
  const q = /** @type {HTMLInputElement} */ (document.getElementById('hist-q'));
  q.oninput = () => { S.histQ = q.value; const r = document.getElementById('hist-rows'); if (r) setHTML(r, histRows()); };
}
export const dirty = new Set();
export let raf = 0;
export function renderMsg(m) {
  dirty.add(m);
  if (raf) return;
  raf = requestAnimationFrame(() => {
    raf = 0;
    const list = $('#chat-list'); if (!list) { dirty.clear(); return; }
    const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 120;
    let follow = nearBottom, pin = null;
    for (const x of dirty) {
      const i = S.messages.indexOf(x), el = $(`.msg.asst[data-i="${i}"]`, list);
      if (i < 0) continue;
      if (!el) { dirty.clear(); return renderList(); }
      const tmp = document.createElement('div'); setHTML(tmp, msgHtml(x, i));
      const nu = /** @type {HTMLElement} */ (tmp.firstElementChild);
      el.replaceWith(nu);
      // P8.9: the answer is read from the top: when its text starts, show its top once, then
      // leave the scrolling to the reader (no following the stream to the bottom)
      if (x.live && x.text) { follow = false; if (!x.pinned) { x.pinned = true; pin = nu; } }
    }
    dirty.clear();
    if (S.hist) return;
    if (pin) list.scrollTop = Math.max(0, pin.offsetTop - list.offsetTop - 8);
    else if (follow) list.scrollTop = list.scrollHeight;
  });
}

export function onListClick(e) {
  const fl = closest(e, '[data-fill]');
  if (fl) { const ta = /** @type {HTMLTextAreaElement} */ (/** @type {unknown} */ ($('#chat-input'))); ta.value = fl.dataset.fill || ''; ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); return; }
  const fc = /** @type {HTMLAnchorElement | null} */ (closest(e, '.file-chip'));
  if (fc && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
    const id = new URLSearchParams(fc.getAttribute('href').split('?')[1] || '').get('id');
    if (id) { e.preventDefault(); BiblicaApp.openFile(id); return; }
  }
  const nx = closest(e, '[data-ask]');
  if (nx) { if (nx.dataset.web && !S.web) { setWeb(true); renderWeb(); } send(nx.dataset.ask); return; }
  if (closest(e, '[data-ctxclear]')) { clearJourney(); renderList(); return; }
  if (closest(e, '[data-hback]')) { showHistory(false); return; }
  const ho = closest(e, '[data-hopen]');
  if (ho) { if (openConv(ho.dataset.hopen)) { S.hist = false; S.histQ = ''; renderList(); const l = $('#chat-list'); if (l) l.scrollTop = 0; resume(); } return; }
  const hd = closest(e, '[data-hdel]');
  if (hd) { const c = hd.dataset.hdel; forgetConv(c); if (c === S.conv) { S.conv = null; S.messages = []; persist(); } renderList(); return; }
  const chip = closest(e, '.cite-chip');
  if (chip) {
    e.preventDefault();
    $$('.cite-chip.on').forEach(c => c.classList.remove('on'));
    chip.classList.add('on');
    const p = { book: chip.dataset.book, pdf: chip.dataset.pdf ? +chip.dataset.pdf : null, line: chip.dataset.line ? +chip.dataset.line : null, hl: chip.dataset.hl || '', label: chip.textContent, cited: chip.dataset.pdf ? +chip.dataset.pdf : null };
    // the page opens in the workspace's Reader (here, or on #/read from another page)
    fixPdf(p).then(q => BiblicaApp.openPage(q));
    return;
  }
  const fb = closest(e, '[data-fb]');
  if (fb) {
    const m = S.messages[+fb.dataset.fb], r = +fb.dataset.r;
    apiPost('/api/chat/feedback', { turn: m.turn, rating: r })
      .then(() => { m.fb = r; m.fbSent = false; persist(); renderMsg(m); })
      .catch(() => toast(t('fbFail')));
    return;
  }
  const fs = closest(e, '[data-fbsend]');
  if (fs) {
    const i = +fs.dataset.fbsend, m = S.messages[i];
    const ta = $(`[data-fbtext="${i}"]`);
    const comment = ta ? ta.value.trim() : '';
    if (!comment) return;
    apiPost('/api/chat/feedback', { turn: m.turn, rating: m.fb, comment })
      .then(() => { m.fbSent = true; persist(); renderMsg(m); })
      .catch(() => toast(t('fbFail')));
    return;
  }
  const cp = closest(e, '[data-copy]');
  if (cp) {
    const m = S.messages[+cp.dataset.copy];
    copyAnswer(m.text);
  }
}

export function newConversation() {
  if (S.busy || S.messages.some(m => m.queued)) { toast(t('busy')); return; }
  S.conv = null; S.messages = []; S.hist = false; persist(); renderList(); layout();
  $('#chat-input').focus();
}

/* P8.3l: the feedback comment box stays in view when the on-screen keyboard opens (the shell
   follows visualViewport, P8.3m; this scrolls the list so the box sits above the keyboard) */
if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', () => {
    const el = document.activeElement;
    if (el && el.classList && el.classList.contains('fb-text')) setTimeout(() => el.scrollIntoView({ block: 'nearest' }), 50);
  });
}
