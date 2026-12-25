/* ---------- streaming (P8.3i: answers survive a dropped connection) ----------
   The server keeps every event of a turn (numbered: SSE `id:`) for 30 minutes and runs the
   answer to the end whether or not this page is listening. So when the stream drops (iOS
   Safari, a locked phone, the tunnel), the page reconnects to GET /api/chat/stream?turn=…&after=N
   with backoff and gets what it missed, once. After a reload the unfinished answer is resumed
   from the start of its events. A message sent while an answer is running waits in this page
   (shown as "will be sent") and goes out when the answer ends; the server also queues a second
   question of a conversation behind the first instead of refusing it. */
import { apiPost } from '../api.js';
import { renderList, renderMsg, setBusyUi } from './panel.js';
import { journeyContext } from './journey.js';
import { splitUps } from './markdown.js';
import { S, persist } from './store.js';
import { t } from './strings.js';
import { $, toast } from '../dom.js';
import { UILANG } from '../i18n.js';
import { STATE } from '../state.js';

/* P8.3p: "/login", "/help"…: a command of the Claude CLI, not a question. Answered here with the
   setup help; never sent to the model (the server refuses it too, code "command"). */
export const SLASH = /^\/[A-Za-z][\w-]*(\s.*)?$/s;
const VENDOR = { anthropic: 'Anthropic', openai: 'OpenAI', gemini: 'Gemini', openai_compat: 'OpenAI-compatible', claude_cli: 'Claude' };
const setupError = code => (code === 'no_provider' && STATE.status && STATE.status.public) ? t('noProviderPublic') : t(code === 'command' ? 'command' : 'noProvider');

/* the asset version the server wrote into the imports (logged with each turn) */
const UI_VERSION = (() => { try { return new URL(import.meta.url).searchParams.get('v') || ''; } catch { return ''; } })();

export const rid = n => { const b = new Uint8Array(n); crypto.getRandomValues(b); return btoa(String.fromCharCode(...b)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''); };
export const STALL_MS = 20000;
/* tries in a row without a byte before the page gives up (about 8 minutes of trying). Not the clock: a phone that
   was locked for an hour must still fetch the answer the server finished meanwhile. */
export const GIVE_UP_TRIES = 35;
export let live = null;            // the running stream: { a, ctrl, last, stopped }
export let wake = null;            // resolves the backoff wait early (page visible again, online)
export const nap = ms => new Promise(res => { const id = setTimeout(() => { wake = null; res(); }, ms); wake = () => { clearTimeout(id); wake = null; res(); }; });

/** P8.9: the earlier questions and answers of this conversation (a reopened one may be unknown
    to the server), at most 6, the answers without their follow-up questions */
export function priorPairs(/** @type {any} */ a) {
  const out = [], i = S.messages.indexOf(a);
  for (let k = 0; k < (i < 0 ? S.messages.length : i) - 1; k++) {
    const q = S.messages[k], r = S.messages[k + 1];
    if (q.role === 'user' && r.role === 'asst' && r.text && !r.live) out.push([q.text.slice(0, 4000), splitUps(r.text).body.slice(0, 6000)]);
  }
  return out.slice(-6);
}

export async function send(text) {
  text = String(text || '').trim();
  if (!text) return;
  const ta = $('#chat-input'); if (ta) { ta.value = ''; ta.style.height = ''; }
  S.hist = false; S.histQ = '';       // asked from the history list: back to the conversation
  if (SLASH.test(text) && text.length < 40) {
    S.messages.push({ role: 'user', text }, { role: 'asst', text: '', error: setupError('command'), setup: true });
    renderList(); persist();
    return;
  }
  if (S.busy) {             // queue it behind the running answer (not an error any more)
    // its id is made now: a second tab that takes over this conversation sends the same question once
    S.messages.push({ role: 'user', text, queued: true, cmid: rid(12) });
    renderList(); persist(); toast(t('queuedToast'));
    return;
  }
  begin({ role: 'user', text });
}

export function begin(u) {
  if (!S.conv) S.conv = rid(18);
  let i = S.messages.indexOf(u);
  if (i < 0) { S.messages.push(u); i = S.messages.length - 1; }
  u.queued = false;
  /** @type {import('../types').ChatMessage} */
  const a = { role: 'asst', text: '', live: true, pending: true, status: t('starting'), steps: [], cmid: u.cmid || rid(12), seq: 0, q: u.text, t0: Date.now(), web: S.web };
  S.messages.splice(i + 1, 0, a);
  S.busy = true; setBusyUi(); renderList(); persist();
  run(a, true);
}

/* one answer, from the POST (or a resume) to its end, across reconnects */
export async function run(a, post) {
  let attempt = 0, reposts = 0;
  for (;;) {
    const ctrl = new AbortController();
    live = { a, ctrl, last: Date.now(), stopped: !!(live && live.a === a && live.stopped) };
    const cur = live;
    if (cur.stopped) { a.error = t('stopped'); break; }      // Stop pressed while waiting to reconnect
    try {
      let r;
      if (post) {
        r = await fetch('/api/chat', { method: 'POST', signal: ctrl.signal, cache: 'no-store', redirect: 'manual', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' }, body: JSON.stringify({ message: a.q, conversation: S.conv, cmid: a.cmid, save: !S.nosave, lang: UILANG, ui: UI_VERSION, context: journeyContext(), web: a.web !== false, prior: priorPairs(a) }) });
      } else {
        const qs = a.turn ? { turn: a.turn, after: a.seq } : { conversation: S.conv, cmid: a.cmid, after: a.seq };
        r = await fetch('/api/chat/stream?' + new URLSearchParams(qs), { signal: ctrl.signal, cache: 'no-store', redirect: 'manual', headers: { Accept: 'text/event-stream' } });
      }
      // the server never redirects here: Cloudflare Access does, to its sign-in page
      if (r.type === 'opaqueredirect') { a.error = t('signedOut'); break; }
      if (r.status === 404 && !post) {
        // the server does not have it: never received (re-send, same id: no double answer),
        // or gone (restarted, or older than 30 minutes)
        if (!a.turn && a.q && reposts++ < 2) { post = true; continue; }
        a.error = t('gone'); break;
      }
      if (!r.ok || !r.body) { const j = await r.json().catch(() => ({})); throw Object.assign(new Error(j.error || `${r.status} ${r.statusText}`), { http: r.status }); }
      await readStream(r, a, cur, () => { attempt = 0; });
      if (a.done || a.error) break;
      throw new Error('the connection closed');
    } catch (e) {
      if (cur.stopped) { if (!a.error) a.error = t('stopped'); break; }
      if (e.http && e.http < 500 && e.http !== 429) { a.error = `${t('failed')}: ${e.message}`; break; }
      if (attempt >= GIVE_UP_TRIES) { a.error = `${t('failed')}: ${e.message}`; break; }
      attempt++;
      post = false;
      a.status = t('reconnecting'); renderMsg(a);
      await nap(document.hidden ? 30000 : Math.min(15000, 1000 * 2 ** Math.min(attempt - 1, 4)));
    }
  }
  finish(a);
}

export async function readStream(r, a, cur, onData) {
  const rd = r.body.getReader(), dec = new TextDecoder();
  let buf = '';
  for (;;) {
    const { value, done } = await rd.read();
    if (done) return;
    cur.last = Date.now();
    buf += dec.decode(value, { stream: true });
    let k;
    while ((k = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, k); buf = buf.slice(k + 2);
      let ev = 'message', data = '', seq = null;
      for (const ln of block.split('\n')) {
        if (ln.startsWith('id:')) seq = +ln.slice(3).trim();
        else if (ln.startsWith('event:')) ev = ln.slice(6).trim();
        else if (ln.startsWith('data:')) data += ln.slice(5).trim();
      }
      if (!data) continue;
      if (seq != null) { if (seq <= a.seq) continue; a.seq = seq; }   // each event once
      let d; try { d = JSON.parse(data); } catch { continue; }
      onData();
      onEvent(a, ev, d);
    }
  }
}

export function finish(a) {
  if (!a.done && !a.error) a.error = a.text ? '' : t('failed');
  a.live = false; a.pending = false; a.status = '';
  if (live && live.a === a) live = null;
  S.busy = false; S.turn = null;
  setBusyUi(); renderMsg(a); persist();
  if (a.done && !a.error) document.dispatchEvent(new CustomEvent('biblica:answer', { detail: a }));
  const next = S.messages.find(m => m.role === 'user' && m.queued);
  if (next) begin(next);              // at once: another conversation opened in between would get it
}

export const toolLabel = name => t({ search: 'searching', read: 'reading', positions: 'positions', word_study: 'word_study', passage_map: 'passage_map', bible_text: 'bible_text', cite: 'citing', catholic_search: 'web', web_search: 'web', WebSearch: 'web', web_read: 'web_read', make_file: 'make_file', file_content: 'file_content' }[name] || 'tool') || name;
export function onEvent(a, ev, d) {
  if (ev === 'meta') { if (d.conversation) S.conv = d.conversation; a.turn = d.turn; S.turn = d.turn; a.model = d.model; persist(); }
  else if (ev === 'queue') a.status = d.behind ? t('behind') : t('queue')(d.position);
  else if (ev === 'status') {
    if (d.phase === 'starting') a.status = t('starting');
    else if (d.phase === 'thinking' && !d.after) a.status = a.text ? t('writing') : t('thinking');
    if (d.model) a.model = d.model;
  } else if (ev === 'tool') {
    a.steps.push({ name: d.name, detail: d.detail });
    a.status = `${toolLabel(d.name)}${d.detail ? ': ' + d.detail : ''}…`;
  } else if (ev === 'tool_done') {
    const s = [...a.steps].reverse().find(x => x.name === d.name && x.res == null);
    if (s) s.res = d.detail || '';
    a.status = `${t('step')} ${a.steps.length} · ${toolLabel(d.name)}${d.detail ? ': ' + d.detail : ''} · ${t('thinkingShort')}`;
  } else if (ev === 'delta') {
    if (a.ttft == null) a.ttft = Math.round((Date.now() - (a.t0 || Date.now())) / 100) / 10;
    a.text += d.text; a.status = t('writing');
  } else if (ev === 'answer') {               // the saved answer, whole: replaces what had arrived
    a.text = d.text; a.error = '';
  } else if (ev === 'done') {
    a.done = true; a.model = d.model || a.model; a.seconds = d.seconds; a.ttft = d.ttft_s ?? a.ttft;
    a.saved = !!d.saved; a.provider = d.provider; if (d.turn) a.turn = d.turn;
  } else if (ev === 'error') {
    a.error = d.code === 'stopped' ? t('stopped') : d.code === 'timeout' ? t('timeout') : d.code === 'quota' ? t('quota') : d.code === 'rate' ? t('rate') : d.code === 'no_text' ? t('noText')
      : d.code === 'no_provider' || d.code === 'command' ? setupError(d.code)
      : (d.code === 'auth' || d.code === 'no_credit') && !(STATE.status && STATE.status.public) ? t(d.code === 'auth' ? 'keyRefused' : 'noCredit').replace('{p}', VENDOR[d.provider] || d.provider || 'AI')
      : `${t('failed')}: ${d.message}`;
    a.setup = ['no_provider', 'command', 'auth', 'no_credit'].includes(d.code) && !(STATE.status && STATE.status.public);
  }
  renderMsg(a);
}

export async function stop() {
  const cur = live;
  // queued messages go back to the input box (Stop means "not now")
  const q = S.messages.filter(m => m.role === 'user' && m.queued);
  if (q.length) {
    S.messages = S.messages.filter(m => !q.includes(m));
    const ta = $('#chat-input'); if (ta) ta.value = [...q.map(m => m.text), ta.value.trim()].filter(Boolean).join('\n\n');
  }
  if (!cur) { renderList(); persist(); return; }
  cur.stopped = true;
  const a = cur.a;
  // a server that does not answer must not hold Stop back: the abort below ends this page's part
  const told = apiPost('/api/chat/stop', a.turn ? { turn: a.turn } : { conversation: S.conv, cmid: a.cmid }).catch(() => {});
  await Promise.race([told, new Promise(res => setTimeout(res, 2500))]);
  cur.ctrl.abort();
  if (wake) wake();
}

/* a stream that went quiet (no byte, not even the 5 s heartbeat) is dead: reconnect */
setInterval(() => {
  if (live && !live.stopped && Date.now() - live.last > STALL_MS) { live.last = Date.now(); live.ctrl.abort(); }
  const el = $('.msg-status .el');
  if (el && live) el.textContent = Math.round((Date.now() - (live.a.t0 || Date.now())) / 1000) + ' ' + t('secs');
}, 1000);
/* the phone locked or the app switched: on return, check the stream at once */
export const revive = () => {
  if (document.hidden || !live || live.stopped) return;
  if (wake) wake();
  else if (Date.now() - live.last > 6000) { live.last = Date.now(); live.ctrl.abort(); }
};
document.addEventListener('visibilitychange', revive);
window.addEventListener('pageshow', revive);
window.addEventListener('online', revive);
window.addEventListener('focus', revive);

/* on load, and when a conversation is reopened from the history: an answer that was still coming
   when the page closed (or is coming in another tab) is resumed (replayed from its first event);
   a message that was waiting is sent */
export function resume() {
  const a = [...S.messages].reverse().find(m => m.role === 'asst' && m.pending);
  if (a && a.cmid && S.conv) {
    Object.assign(a, { text: '', steps: [], seq: 0, live: true, error: '', done: false, status: t('resuming') });
    S.busy = true; setBusyUi(); renderList();
    run(a, false);
    return;
  }
  if (a) { a.pending = false; a.live = false; if (!a.text) a.error = t('gone'); }
  const next = S.messages.find(m => m.role === 'user' && m.queued);
  if (next) begin(next);
  else recover();
}

/* an answer this page gave up on may have been finished and saved on the server: get it */
async function recover() {
  const conv = S.conv;
  const lost = S.messages.filter(m => m.role === 'asst' && m.turn && m.error && !m.done && !m.lost && m.error !== t('stopped')).slice(-3);
  for (const a of lost) {
    try {
      const r = await fetch('/api/chat/stream?' + new URLSearchParams({ turn: String(a.turn), after: '0', saved: '1' }), { cache: 'no-store', headers: { Accept: 'text/event-stream' } });
      if (r.status === 404) { a.lost = true; persist(); continue; }
      if (!r.ok || !r.body || S.conv !== conv) return;
      await readStream(r, Object.assign(a, { seq: 0 }), { last: 0 }, () => {});
      persist();
    } catch { return; }
  }
}
