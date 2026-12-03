/* Ask Biblica panel (P8.3d, P8.3g, P8.3q): built once in #dock and kept across pages, always on
   the right. #/ask is the workspace with this panel as its main pane (it fills the page until a
   book is open). A citation chip opens its page in the workspace's Reader, the same reader as
   Search (P8.3q: the panel no longer has a preview of its own); from Verse or Settings it goes to
   #/read with the page. */
/* ---------- panel ---------- */
import { api, apiPost } from '../api.js';
import { copyAnswer, md } from './markdown.js';
import { LS_NOSAVE, S, mounted, persist, save } from './store.js';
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
/** the hide button of every pane (results, Reader, Ask Biblica): the same mark, the same place */
export const HIDE_ICON = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 10h10" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>';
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
        <span class="chip acc" id="chat-model" title="${esc(t('model'))}">${esc(S.info ? S.info.model : 'sonnet')}</span>
        <span class="grow"></span>
        <button type="button" class="btn sm" id="chat-new" title="${esc(t('newc'))}" aria-label="${esc(t('newc'))}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4.5v11M4.5 10h11" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span class="cl">${esc(t('newc'))}</span></button>
        <button type="button" class="btn sm icon2 pane-hide" id="chat-hide" data-hide="chat" title="${esc(t('hideChat'))}" aria-label="${esc(t('hideChat'))}">${HIDE_ICON}</button>
      </header>
      <div class="chat-list" id="chat-list" aria-live="polite"></div>
      <form class="chat-form" id="chat-form">
        <textarea id="chat-input" rows="1" maxlength="4000" placeholder="${esc(t('ph'))}" aria-label="${esc(t('ph'))}" title="${esc(t('phTip'))}"></textarea>
        <button type="submit" class="btn primary" id="chat-send">${esc(t('send'))}</button>
        <button type="button" class="btn danger" id="chat-stop" hidden>${esc(t('stop'))}</button>
      </form>
      <div class="chat-save small mute" id="chat-save"><span id="chat-save-note">${esc(S.nosave ? t('noSaveOn') : t('saveNote'))}</span>
        <label class="chat-nosave"><input type="checkbox" id="chat-nosave"${S.nosave ? ' checked' : ''}> ${esc(t('noSave'))}</label></div>
    </section>
  </div>`);
  $('#chat-new').onclick = newConversation;
  $('#chat-hide').onclick = () => toggleChat(false);
  $('#chat-form').onsubmit = e => { e.preventDefault(); send($('#chat-input').value); };
  $('#chat-stop').onclick = stop;
  /** @type {HTMLInputElement} */ ($('#chat-nosave')).onchange = e => {
    S.nosave = /** @type {HTMLInputElement} */ (e.target).checked; save(LS_NOSAVE, S.nosave);
    $('#chat-save-note').textContent = S.nosave ? t('noSaveOn') : t('saveNote');
  };
  const ta = $('#chat-input');
  ta.value = draft;
  ta.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(ta.value); } };
  ta.oninput = () => { ta.style.height = 'auto'; ta.style.height = Math.min(220, ta.scrollHeight) + 'px'; };
  $('#chat-list').addEventListener('click', onListClick);
  layout();
  renderList();
  setBusyUi();
  if (!S.info) api('/api/chat/info').then(i => { S.info = i; const c = $('#chat-model'); if (c) c.textContent = i.model; }).catch(() => {});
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
window.addEventListener('hashchange', () => setTimeout(layout, 0));

export function setBusyUi() {
  if (!mounted()) return;
  $('#chat-send').hidden = S.busy; $('#chat-stop').hidden = !S.busy;
}

export function msgHtml(m, i) {
  if (m.role === 'user') return `<div class="msg user${m.queued ? ' queued' : ''}"><div class="who">${esc(t('you'))}</div><div class="bubble">${esc(m.text).replace(/\n/g, '<br>')}</div>${m.queued ? `<div class="msg-q small mute">${esc(t('queuedMsg'))}</div>` : ''}</div>`;
  const st = m.live ? `<div class="msg-status" role="status"><span class="spinner"></span><span class="st">${esc(m.status || t('thinking'))}</span> <span class="el small mute"></span></div>` : '';
  const steps = (m.steps || []).length ? `<details class="msg-steps"${m.live && !m.text ? ' open' : ''}><summary>${esc(m.steps.length + ' ' + t('tools'))}</summary><ol>${m.steps.map(s => `<li><b>${esc(toolLabel(s.name))}</b> ${esc(s.res || s.detail || '')}</li>`).join('')}</ol></details>` : '';
  const err = m.error ? `<div class="msg-err">${esc(m.error)}${m.setup && !(STATE.status && STATE.status.public) ? ` <a href="#/settings?s=ai" class="msg-setup">${esc(t('openAi'))} →</a>` : ''}</div>` : '';
  const meta = !m.live && (m.model || m.seconds) ? `<span class="small mute">${esc([m.model, m.seconds != null ? m.seconds + ' ' + t('secs') : '', m.ttft != null ? t('first') + ' ' + m.ttft + ' ' + t('secs') : ''].filter(Boolean).join(' · '))}</span>` : '';
  const tools = !m.live && m.text ? `<div class="msg-tools"><button type="button" class="btn sm" data-copy="${i}">${esc(t('copy'))}</button>${meta}</div>` : (meta ? `<div class="msg-tools">${meta}</div>` : '');
  return `<div class="msg asst" data-i="${i}"><div class="who">${esc(t('asst'))}</div><div class="bubble">${steps}<div class="md">${md(m.text)}</div>${st}${err}</div>${tools}${fbHtml(m, i)}</div>`;
}

/* P8.3l: thumbs up / down per answer the server saved, then an optional short comment */
export function fbHtml(m, i) {
  if (m.live || !m.done || !m.saved || !m.turn) return '';
  const on = v => m.fb === v ? ' on' : '';
  const thumbs = `<button type="button" class="btn sm fb${on(1)}" data-fb="${i}" data-r="1" aria-pressed="${m.fb === 1}" title="${esc(t('fbUp'))}" aria-label="${esc(t('fbUp'))}">👍</button><button type="button" class="btn sm fb${on(-1)}" data-fb="${i}" data-r="-1" aria-pressed="${m.fb === -1}" title="${esc(t('fbDown'))}" aria-label="${esc(t('fbDown'))}">👎</button>`;
  const more = m.fb && !m.fbSent ? `<div class="fb-more"><span class="small">${esc(t('fbThanks'))}</span><textarea rows="2" maxlength="1000" class="fb-text" data-fbtext="${i}" placeholder="${esc(t('fbPh'))}" aria-label="${esc(t('fbPh'))}"></textarea><button type="button" class="btn sm" data-fbsend="${i}">${esc(t('fbSend'))}</button></div>`
    : m.fbSent ? `<span class="small mute">${esc(t('fbSent'))}</span>` : '';
  return `<div class="msg-fb"><span class="small mute">${esc(t('fbAsk'))}</span>${thumbs}${more}</div>`;
}

export function renderList() {
  const list = $('#chat-list'); if (!list) return;
  if (!S.messages.length) {
    list.innerHTML = `<div class="chat-hello"><p>${esc(t('hello'))}</p><div class="chat-ex">${t('ex').map(x => `<button type="button" class="btn ex">${esc(x)}</button>`).join('')}</div></div>`;
    $$('.ex', list).forEach(b => b.onclick = () => send(b.textContent));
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
  if (S.messages.length && !confirm(t('confirmNew'))) return;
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
