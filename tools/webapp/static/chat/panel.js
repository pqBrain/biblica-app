/* Ask Biblica panel (P8.3d, P8.3g, P8.3q): built once in #dock and kept across pages, always on
   the right. #/ask is the workspace with this panel as its main pane (it fills the page until a
   book is open). A citation chip opens its page in the workspace's Reader, the same reader as
   Search (P8.3q: the panel no longer has a preview of its own); from Verse or Settings it goes to
   #/read with the page. */
/* ---------- panel ---------- */
import { api, apiPost } from '../api.js';
import { J, bookLabel, clearJourney, reading, verseNow } from './journey.js';
import { copyAnswer, md, splitUps } from './markdown.js';
import { S, mounted, persist, setWeb } from './store.js';
import { send, stop, toolLabel } from './stream.js';
import { t } from './strings.js';
import { $, $$, closest, esc, toast } from '../dom.js';
import { isAskFull, toggleChat } from '../layout.js';
import { STATE } from '../state.js';
import { BiblicaApp } from '../workspace.js';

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
/** the hide button of every pane (results, Reader, Ask Biblica): a chevron toward the edge it folds to (P8.3t), the same place */
export const HIDE_ICON = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M8 5l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
/* build the panel inside #dock (once at start, again when the interface language changes) */
export function mountDock() {
  const dock = document.getElementById('dock'); if (!dock) return;
  const old = document.getElementById('chat-root');
  const draft = old ? $('#chat-input').value : '';
  if (old) old.remove();
  dock.insertAdjacentHTML('beforeend', `<div id="chat-root" class="chat-dock">
    <section class="chat-main">
      <header class="chat-head">
        <h2>${esc(t('title'))}</h2>
        <span class="grow"></span>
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

/* ---------- P8.8: the reading journey, P8.8b: in place of the example questions ----------
   A new conversation opens on what the user has open (a book page, a passage, the last search)
   with two or three one-click questions about it; the examples show only when there is nothing.
   The journey is always sent (kept on this device; × forgets it). */
/** @returns {{ head: string, label: string, ask: [string, string, boolean?][] }} */
export function suggestions() {
  const r = reading(), v = verseNow(), q = J.searches[0] || '';
  if (r) {
    const l = bookLabel(r, t('page'));
    return { head: t('ctxRead'), label: l, ask: [[t('sSum'), t('pSum')(l)], [t('sCmp'), t('pCmp')(l)], [t('sMore'), t('pMore')(l, q)]] };
  }
  if (v) return { head: t('ctxVerse'), label: v, ask: [[t('sViews'), t('pVerse')(v)], [t('sChurch'), t('pVerseChurch')(v), true]] };
  if (q) return { head: t('ctxTopic'), label: `«${q}»`, ask: [[t('sViews'), t('pTopic')(q)], [t('sChurch'), t('pTopicChurch')(q), true]] };
  return { head: '', label: '', ask: [] };
}
/** the empty conversation: the journey's questions, or the examples */
export function helloHtml() {
  const s = suggestions();
  if (!s.ask.length) return `<div class="chat-hello"><p>${esc(t('hello'))}</p><div class="chat-ex">${t('ex').map(x => `<button type="button" class="btn ex" data-ask="${esc(x)}">${esc(x)}</button>`).join('')}</div></div>`;
  return `<div class="chat-hello"><p>${esc(t('hello'))}</p>
    <div class="ctx-what"><span><b>${esc(s.head)}:</b> <span class="ctx-label">${esc(s.label)}</span></span><button type="button" class="ibtn ctx-clear" data-ctxclear title="${esc(t('ctxClear'))}" aria-label="${esc(t('ctxClear'))}">×</button></div>
    <div class="chat-ex">${s.ask.map(([lab, p, web]) => `<button type="button" class="btn ex ctx-ask" data-ask="${esc(p)}"${web ? ' data-web="1"' : ''} title="${esc(p)}">${esc(lab)}</button>`).join('')}</div></div>`;
}
function renderHello() { if (mounted() && !S.messages.length) renderList(); }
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
  if (!S.messages.length) {
    list.innerHTML = helloHtml();
    return;
  }
  const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
  list.innerHTML = S.messages.map(msgHtml).join('');
  if (nearBottom || S.busy) list.scrollTop = list.scrollHeight;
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
    for (const x of dirty) {
      const i = S.messages.indexOf(x), el = $(`.msg.asst[data-i="${i}"]`, list);
      if (i < 0) continue;
      if (!el) { dirty.clear(); return renderList(); }
      const tmp = document.createElement('div'); tmp.innerHTML = msgHtml(x, i);
      el.replaceWith(tmp.firstElementChild);
    }
    dirty.clear();
    if (nearBottom) list.scrollTop = list.scrollHeight;
  });
}

export function onListClick(e) {
  const nx = closest(e, '[data-ask]');
  if (nx) { if (nx.dataset.web && !S.web) { setWeb(true); renderWeb(); } send(nx.dataset.ask); return; }
  if (closest(e, '[data-ctxclear]')) { clearJourney(); renderList(); return; }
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
  S.conv = null; S.messages = []; persist(); renderList(); layout();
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
