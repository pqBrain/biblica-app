/* Ask Biblica panel (P8.3d, P8.3g): built once in #dock and kept across pages; #/ask shows the same
   panel full width. A chip opens the cited page in the middle PDF pane of the Search workspace when
   it is on screen; elsewhere the preview in the panel (preview.js). */
/* ---------- panel ---------- */
import { api, apiPost } from '../api.js';
import { copyAnswer, md } from './markdown.js';
import { fixPdf, openPreview, renderPreview } from './preview.js';
import { LS_NOSAVE, LS_PREV, S, mounted, persist, save } from './store.js';
import { send, stop, toolLabel } from './stream.js';
import { t } from './strings.js';
import { $, $$, closest, esc, toast, view } from '../dom.js';
import { toggleChat } from '../layout.js';
import { STATE } from '../state.js';
import { BiblicaApp } from '../workspace.js';

export const full = () => document.getElementById('shell')?.classList.contains('ask-full');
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
        <button type="button" class="btn sm" id="chat-toggle" hidden>${esc(S.previewOn ? t('hide') : t('show'))}</button>
        <button type="button" class="btn sm" id="chat-new" title="${esc(t('newc'))}" aria-label="${esc(t('newc'))}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4.5v11M4.5 10h11" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span class="cl">${esc(t('newc'))}</span></button>
        <a class="btn sm icon2" id="chat-full" href="#/ask" title="${esc(t('full'))}" aria-label="${esc(t('full'))}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M11.5 3.5h5v5M8.5 16.5h-5v-5M16.5 3.5l-5.5 5.5M3.5 16.5 9 11" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></a>
        <a class="btn sm" id="chat-back" href="#" hidden>${esc(t('dock'))}</a>
        <button type="button" class="btn sm icon2" id="chat-hide" title="${esc(t('hideChat'))}" aria-label="${esc(t('hideChat'))}"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7.5 4.5 13 10l-5.5 5.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
      </header>
      <aside class="chat-preview" id="chat-preview" aria-label="${esc(t('preview'))}"></aside>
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
  $('#chat-toggle').onclick = () => setPreview(!S.previewOn);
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
  $('#chat-preview').addEventListener('click', e => { if (closest(e, '#pv-open')) setPreview(false); });
  layout();
  renderList();
  renderPreview();
  setBusyUi();
  if (!S.info) api('/api/chat/info').then(i => { S.info = i; const c = $('#chat-model'); if (c) c.textContent = i.model; }).catch(() => {});
}
/* full width (#/ask) or the side panel: the buttons and the preview beside or above the list */
export function layout() {
  const root = $('#chat-root'); if (!root) return;
  const f = full();
  // the Search workspace has its own PDF pane: the side panel's page preview is not needed there
  if (!f && S.preview && BiblicaApp.canOpen()) S.preview = null;
  root.classList.toggle('chat-dock', !f);
  root.classList.toggle('with-preview', !!(S.previewOn && (f || S.preview)));
  $('#chat-toggle').hidden = !f;
  $('#chat-full').hidden = f;
  $('#chat-hide').hidden = f;
  const back = $('#chat-back'); back.hidden = !f;
  if (f) { const prev = STATE.from || '#/search'; back.setAttribute('href', /^#\/ask/.test(prev) ? '#/search' : prev); }
}
/* the #/ask route: the same panel, full width */
export function mount() {
  if (!$('#chat-root')) mountDock();
  view.innerHTML = '';
  layout(); renderPreview();
  const ta = $('#chat-input'); if (ta) ta.focus();
  const list = $('#chat-list'); if (list) list.scrollTop = list.scrollHeight;
}
window.addEventListener('hashchange', () => setTimeout(() => { layout(); renderPreview(); }, 0));

export function setPreview(on) {
  S.previewOn = on; save(LS_PREV, on);
  if (!on && !full()) S.preview = null;          // the side panel: closing the preview drops it
  const root = $('#chat-root'); if (!root) return;
  layout();
  $('#chat-toggle').textContent = on ? t('hide') : t('show');
  renderPreview();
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
    // the Search workspace is on screen: the page opens in its middle PDF pane
    if (!full() && BiblicaApp.canOpen()) {
      fixPdf(p).then(q => { if (!BiblicaApp.openPage(q)) openPreview(q); });
      return;
    }
    openPreview(p);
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
  S.conv = null; S.messages = []; S.preview = null; persist(); renderList(); layout(); renderPreview();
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
