/* ---------- Settings > AI (P8.3p) ----------
   The AI providers of the Ask chat on this machine: an API key per vendor (write-only: the
   server answers with a mask such as sk-ant-…a1b2, never the key), the model, a Test button,
   and the order in which they answer. Talks to /api/admin/* (403 outside this computer unless
   Cloudflare Access lets the admin in). Labels in Vietnamese and English, kept in this module. */
import { $, esc, toast } from './dom.js';
import { UILANG } from './i18n.js';

import { setHTML } from './html.js';
const L = {
  en: {
    h: 'AI for Biblica AI', intro: 'The first ready provider of this list answers; if it fails before writing, the next one does. Tick the ones to use and move them to change the order.',
    local: 'AI settings can be changed only on the computer that runs Biblica (open http://127.0.0.1:8770/#/settings there).',
    active: 'Answering now: {p}', none: 'No AI is ready: paste a key below, or sign in to Claude (right-click the B icon > Sign in to Claude again).',
    ready: 'ready', notReady: 'not ready', key: 'API key', saved: 'Saved: {m}', noKey: 'no key', paste: 'Paste the API key', pasteOpt: 'API key (optional)',
    save: 'Save', test: 'Test', del: 'Delete key', model: 'Model', effort: 'Thinking', low: 'low (faster)', medium: 'medium', high: 'high (slower)',
    baseUrl: 'Base URL', modelId: 'Model id', getKey: 'Get a key', order: 'Order', up: 'Move up', down: 'Move down', use: 'Use',
    saveOrder: 'Save order', setup: 'Set up', edit: 'Edit', close: 'Close', saveCfg: 'Save model', orderSaved: 'Order saved', keyNow: 'Key: {m}', keySaved: 'Key saved. It is never shown again.', keyDeleted: 'Key deleted', cfgSaved: 'Saved', testing: 'Testing…',
    ok: 'Works: {s} s, model {m}', fail: 'Does not work: {e}', confirmDel: 'Delete the {p} key?', storage: 'Keys are kept on this computer only ({ks}); never in logs, chat history, data updates or GitHub.',
    cli: 'Uses your Claude subscription through the Claude app. To sign in: right-click the B icon next to the clock > Sign in to Claude again.',
    compat: 'Any OpenAI-compatible server: OpenRouter (https://openrouter.ai/api/v1), LM Studio (http://127.0.0.1:1234/v1), Ollama (http://127.0.0.1:11434/v1). Costs are not counted for it.',
    paid: 'Billed by the provider per question (a typical answer costs a few US cents).', free: 'Gemini has a free tier (Google may use free-tier data to improve its models).',
    E: {
      auth: 'the API key was refused: check it, or create a new one', no_credit: 'the account has no credit or reached its quota',
      rate_limited: 'too many requests right now: try again in a minute', connection: 'cannot reach the provider: check the Internet connection',
      bad_request: 'the request was refused: check the model name', overloaded: 'the provider is overloaded: try again later', server: 'the provider had an error: try again later',
      no_key: 'no key saved yet', unavailable: 'not set up yet (base URL and model)', no_provider: 'no provider',
    },
    why: { 'no API key': 'no key', 'the claude CLI is not logged in': 'Claude is not signed in', 'the claude CLI is not installed': 'the Claude app is not installed', cap: 'daily spend cap reached', 'no base URL': 'no base URL', 'no model': 'no model' },
  },
  vi: {
    h: 'AI cho Biblica AI', intro: 'Nhà cung cấp sẵn sàng đầu tiên trong danh sách sẽ trả lời; nếu lỗi trước khi viết, nhà cung cấp kế tiếp trả lời. Đánh dấu những nhà cung cấp muốn dùng và di chuyển để đổi thứ tự.',
    local: 'Chỉ thay đổi cài đặt AI được trên máy đang chạy Biblica (mở http://127.0.0.1:8770/#/settings trên máy đó).',
    active: 'Đang trả lời: {p}', none: 'Chưa có AI để trả lời: dán API key bên dưới, hoặc đăng nhập Claude (chuột phải biểu tượng B > Đăng nhập lại Claude).',
    ready: 'sẵn sàng', notReady: 'chưa sẵn sàng', key: 'API key', saved: 'Đã lưu: {m}', noKey: 'chưa có khóa', paste: 'Dán API key', pasteOpt: 'API key (không bắt buộc)',
    save: 'Lưu', test: 'Kiểm tra', del: 'Xóa khóa', model: 'Mô hình', effort: 'Mức suy nghĩ', low: 'thấp (nhanh hơn)', medium: 'vừa', high: 'cao (chậm hơn)',
    baseUrl: 'Địa chỉ gốc (base URL)', modelId: 'Mã mô hình', getKey: 'Lấy khóa', order: 'Thứ tự', up: 'Lên', down: 'Xuống', use: 'Dùng',
    saveOrder: 'Lưu thứ tự', setup: 'Thiết lập', edit: 'Sửa', close: 'Đóng', saveCfg: 'Lưu mô hình', orderSaved: 'Đã lưu thứ tự', keyNow: 'Khóa: {m}', keySaved: 'Đã lưu khóa. Khóa sẽ không bao giờ hiện lại.', keyDeleted: 'Đã xóa khóa', cfgSaved: 'Đã lưu', testing: 'Đang kiểm tra…',
    ok: 'Dùng được: {s} giây, mô hình {m}', fail: 'Không dùng được: {e}', confirmDel: 'Xóa khóa {p}?', storage: 'Khóa chỉ được lưu trên máy này ({ks}); không bao giờ nằm trong nhật ký, lịch sử trò chuyện, bản cập nhật dữ liệu hay GitHub.',
    cli: 'Dùng gói Claude của bạn qua ứng dụng Claude. Để đăng nhập: chuột phải biểu tượng B cạnh đồng hồ > Đăng nhập lại Claude.',
    compat: 'Mọi máy chủ tương thích OpenAI: OpenRouter (https://openrouter.ai/api/v1), LM Studio (http://127.0.0.1:1234/v1), Ollama (http://127.0.0.1:11434/v1). Chi phí của nó không được tính.',
    paid: 'Nhà cung cấp tính tiền theo từng câu hỏi (một câu trả lời thường tốn vài xu Mỹ).', free: 'Gemini có gói miễn phí (Google có thể dùng dữ liệu của gói miễn phí để cải thiện mô hình).',
    E: {
      auth: 'khóa API bị từ chối: kiểm tra lại, hoặc tạo khóa mới', no_credit: 'tài khoản hết tín dụng hoặc hết hạn mức',
      rate_limited: 'quá nhiều yêu cầu lúc này: thử lại sau một phút', connection: 'không kết nối được tới nhà cung cấp: kiểm tra Internet',
      bad_request: 'yêu cầu bị từ chối: kiểm tra tên mô hình', overloaded: 'nhà cung cấp đang quá tải: thử lại sau', server: 'nhà cung cấp gặp lỗi: thử lại sau',
      no_key: 'chưa lưu khóa', unavailable: 'chưa cấu hình (địa chỉ gốc và mô hình)', no_provider: 'không có nhà cung cấp',
    },
    why: { 'no API key': 'chưa có khóa', 'the claude CLI is not logged in': 'Claude chưa đăng nhập', 'the claude CLI is not installed': 'chưa cài ứng dụng Claude', cap: 'đã hết hạn mức chi tiêu hôm nay', 'no base URL': 'chưa có địa chỉ gốc', 'no model': 'chưa có mô hình' },
  },
};
const t = (k, o = {}) => String((L[UILANG] || L.en)[k] ?? L.en[k] ?? k).replace(/\{(\w+)\}/g, (_, x) => o[x] ?? '');
const msgOf = code => ((L[UILANG] || L.en).E[code]) || null;
const whyOf = w => ((L[UILANG] || L.en).why[w]) || w;

export const NAMES = { anthropic: 'Anthropic (Claude)', openai: 'OpenAI (GPT)', gemini: 'Google Gemini', claude_cli: UILANG === 'vi' ? 'Claude (đăng nhập)' : 'Claude (sign-in)', openai_compat: UILANG === 'vi' ? 'Máy chủ tương thích OpenAI' : 'OpenAI-compatible server' };
const KEY_URL = { anthropic: 'https://console.anthropic.com/settings/keys', openai: 'https://platform.openai.com/api-keys', gemini: 'https://aistudio.google.com/apikey' };
const KEYED = ['anthropic', 'openai', 'gemini', 'openai_compat'];

async function call(path, body) {
  const r = await fetch(path, body === undefined ? { cache: 'no-store', headers: { Accept: 'application/json' } }
    : { method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok) throw Object.assign(new Error(j.error || r.statusText), { status: r.status });
  return j;
}

/** The test result line for a provider: {ok, latency_s, model} or {ok:false, code, error}. */
export function testLine(res) {
  if (res.ok) return `<span class="ok">✓ ${esc(t('ok', { s: res.latency_s ?? '?', m: res.model || '' }))}</span>`;
  return `<span class="err">✗ ${esc(t('fail', { e: msgOf(res.code) || res.error || '?' }))}</span>`;
}

/* the section's own rules (kept here, not in app.css, so layout work there does not collide).
   P8.3s: one compact row per provider (use, order, state); its key and model open on demand */
const CSS = `.st-ai-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap }
.ai-now { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 13px; font-weight: 600 }
.ai-now.ok { background: var(--ok-bg); color: var(--ok) } .ai-now.warn { background: var(--warn-bg); color: var(--ink) }
.ai-list { list-style: none; margin: 4px 0 0; padding: 0; border: 1px solid var(--line); border-radius: 10px; overflow: hidden }
.ai-card + .ai-card { border-top: 1px solid var(--line) }
.ai-row { display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 6px 10px 6px 12px }
.ai-rank { width: 18px; text-align: center; color: var(--mute); font-size: 13px; font-variant-numeric: tabular-nums }
.ai-card:not(.used) .ai-rank { visibility: hidden }
.ai-use { display: flex; align-items: center; gap: 10px; min-width: 0; font-weight: 600; cursor: pointer }
.ai-use input { width: 18px; height: 18px; margin: 0; flex: none }
.ai-card:not(.used) .ai-use span { color: var(--mute); font-weight: 500 }
.ai-st { font-size: 12px; padding: 2px 8px; border-radius: 999px; background: var(--line2); color: var(--mute); white-space: nowrap }
.ai-st.ok { background: var(--ok-bg); color: var(--ok) }
.ai-row .grow { flex: 1 1 auto }
.ai-mv { width: 32px; min-height: 32px; padding: 0; justify-content: center; color: var(--ink2) }
.ai-mv:disabled { opacity: .35 }
.ai-row [data-open] { min-width: 84px; justify-content: center }
.ai-body { padding: 4px 16px 16px 50px; display: grid; gap: 10px; background: var(--bg) }
.ai-body[hidden] { display: none }
.ai-body .note { margin: 6px 0 0; color: var(--ink2); font-size: 13px }
.ai-body .fld { display: grid; gap: 4px } .ai-body .fld > span { font-size: 13px; font-weight: 600; color: var(--ink2) }
.ai-body .two { display: grid; grid-template-columns: minmax(0, 1fr) 180px; gap: 12px }
.ai-body input[type=text], .ai-body input[type=password], .ai-body select { width: 100%; font-size: 15px }
.ai-body .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
.ai-body .row input { flex: 1 1 220px; min-width: 0 }
.ai-body .hint { font-size: 13px; color: var(--mute) }
.ai-out { min-height: 1.2em; font-size: 13px } .ai-out .ok, .ai-card .ok { color: var(--ok) }
@media (max-width: 640px) { .ai-body { padding-left: 16px } .ai-body .two { grid-template-columns: 1fr }
  .ai-row { flex-wrap: wrap; row-gap: 6px; padding-bottom: 10px } .ai-row .grow { flex: 1 0 100%; height: 0 } .ai-row [data-mv="-1"] { margin-left: 28px } .ai-row [data-open] { margin-left: auto } }`;
function css() {
  const old = document.getElementById('ai-css'); if (old && old.textContent === CSS) return;
  if (old) old.remove();
  const el = document.createElement('style'); el.id = 'ai-css'; el.textContent = CSS; document.head.append(el);
}
/** the providers whose settings are open (kept across a redraw) */
const OPEN = new Set();

/** Draw the section into #st-ai. */
export async function drawAi(scroll = false) {
  const box = $('#st-ai'); if (!box) return;
  css();
  let s;
  try { s = await call('/api/admin/state'); } catch (e) {
    setHTML(box, `<h2>${esc(t('h'))}</h2><p class="st-desc">${esc(e.status === 403 ? t('local') : e.message)}</p>`);
    return;
  }
  const st = Object.fromEntries((s.providers || []).map(p => [p.name, p]));
  const first = (s.providers || []).find(p => p.ok);
  const order = s.order || [];
  const all = [...order, ...(s.all_providers || []).filter(n => !order.includes(n))];
  const cfg = s.provider_cfg || {};
  const models = s.provider_models || {};
  if (!first && !OPEN.size) { const k = all.find(n => KEYED.includes(n) && n !== 'openai_compat'); if (k) OPEN.add(k); }   // nothing answers: show where a key goes
  const status = n => { const p = st[n]; return p && p.ok ? `<span class="ai-st ok">${esc(t('ready'))}</span>` : `<span class="ai-st">${esc(p && p.why ? whyOf(p.why) : t('notReady'))}</span>`; };
  const effortSel = n => `<label class="fld"><span>${esc(t('effort'))}</span><select id="ai-effort-${n}" data-effort="${n}">${['low', 'medium', 'high'].map(v => `<option value="${v}" ${(cfg[n] || {}).effort === v || (!(cfg[n] || {}).effort && v === 'medium') ? 'selected' : ''}>${esc(t(v))}</option>`).join('')}</select></label>`;
  const body = n => {
    if (n === 'claude_cli') return `<p class="note">${esc(t('cli'))}</p>`;
    const c = cfg[n] || {};
    const mask = (s.keys || {})[n];
    const note = n === 'openai_compat' ? t('compat') : n === 'gemini' ? `${t('paid')} ${t('free')}` : t('paid');
    const list = models[n] || [];
    const keyRow = `<div class="fld"><span>${esc(t('key'))}</span>
      <div class="row"><input type="password" id="ai-key-${n}" data-key="${n}" autocomplete="off" spellcheck="false" placeholder="${esc(n === 'openai_compat' ? t('pasteOpt') : t('paste'))}">
      <button class="btn primary" data-savekey="${n}">${esc(t('save'))}</button>${mask ? `<button class="btn" data-delkey="${n}">${esc(t('del'))}</button>` : ''}</div>
      <div class="hint">${mask ? esc(t('keyNow', { m: mask })) : esc(t('noKey'))}${KEY_URL[n] ? ` · <a href="${KEY_URL[n]}" target="_blank" rel="noopener noreferrer">${esc(t('getKey'))} ↗</a>` : ''}</div></div>`;
    const modelRow = n === 'openai_compat'
      ? `<div class="two"><label class="fld"><span>${esc(t('baseUrl'))}</span><input type="text" id="ai-url-${n}" data-url="${n}" spellcheck="false" value="${esc(c.base_url || '')}" placeholder="http://127.0.0.1:1234/v1"></label>
         <label class="fld"><span>${esc(t('modelId'))}</span><input type="text" id="ai-model-${n}" data-model="${n}" spellcheck="false" value="${esc(c.model || '')}" placeholder="openai/gpt-oss-20b"></label></div>`
      : `<div class="two"><label class="fld"><span>${esc(t('model'))}</span><input type="text" id="ai-model-${n}" data-model="${n}" list="ai-models-${n}" spellcheck="false" value="${esc(c.model || list[0] || '')}">
         <datalist id="ai-models-${n}">${list.map(m => `<option value="${esc(m)}">`).join('')}</datalist></label>${effortSel(n)}</div>`;
    return `<p class="note">${esc(note)}</p>${keyRow}${modelRow}
      <div class="row"><button class="btn" data-savecfg="${n}">${esc(t('saveCfg'))}</button><button class="btn" data-test="${n}">${esc(t('test'))}</button></div>
      <div class="ai-out" id="ai-out-${n}" role="status" aria-live="polite"></div>`;
  };
  const row = (n, i) => {
    const used = order.includes(n), open = OPEN.has(n);
    return `<li class="ai-card${used ? ' used' : ''}" data-p="${n}" data-n="${n}">
    <div class="ai-row"><span class="ai-rank">${used ? order.indexOf(n) + 1 : ''}</span>
      <label class="ai-use"><input type="checkbox" data-use="${n}" ${used ? 'checked' : ''}><span>${esc(NAMES[n] || n)}</span></label>${status(n)}
      <span class="grow"></span>
      <button class="btn ai-mv" data-mv="-1" aria-label="${esc(t('up'))}" title="${esc(t('up'))}" ${i === 0 ? 'disabled' : ''}>↑</button><button class="btn ai-mv" data-mv="1" aria-label="${esc(t('down'))}" title="${esc(t('down'))}" ${i === all.length - 1 ? 'disabled' : ''}>↓</button>
      <button class="btn sm" data-open="${n}" aria-expanded="${open}" aria-controls="ai-body-${n}">${esc(open ? t('close') : (st[n] && st[n].ok) || (s.keys || {})[n] ? t('edit') : t('setup'))}</button></div>
    <div class="ai-body" id="ai-body-${n}" ${open ? '' : 'hidden'}>${body(n)}</div></li>`;
  };
  setHTML(box, `<div class="st-ai-head"><h2>${esc(t('h'))}</h2>
      <span class="ai-now ${first ? 'ok' : 'warn'}" id="ai-active">${first ? '● ' + esc(t('active', { p: NAMES[first.name] || first.name })) : esc(t('none'))}</span></div>
    <p class="st-desc">${esc(t('intro'))}</p>
    <ol class="ai-list" id="ai-order" aria-label="${esc(t('order'))}">${all.map(row).join('')}</ol>
    <p class="st-foot">${esc(t('storage', { ks: s.keystore || '' }))}</p>`);
  wire(box);
  if (scroll) box.scrollIntoView({ block: 'start' });
}

/** the providers ticked, in the list's order (saved at once: no Save button) */
async function saveOrder(box) {
  const o = [...box.querySelectorAll('#ai-order li')].filter(li => /** @type {HTMLInputElement} */ (li.querySelector('[data-use]')).checked).map(li => /** @type {HTMLElement} */ (li).dataset.n);
  if (!o.length) { drawAi(); return; }
  await call('/api/admin/config', { order: o }); toast(t('orderSaved')); drawAi();
}

function wire(box) {
  const out = n => $('#ai-out-' + n);
  box.onclick = async ev => {
    const b = /** @type {HTMLElement} */ (ev.target).closest('button'); if (!b) return;
    const d = b.dataset;
    try {
      if (d.mv) {
        const li = b.closest('li'); const sib = d.mv === '-1' ? li.previousElementSibling : li.nextElementSibling;
        if (sib) { if (d.mv === '-1') sib.before(li); else sib.after(li); await saveOrder(box); }
      } else if (d.open) {
        const n = d.open, on = !OPEN.has(n);
        if (on) OPEN.add(n); else OPEN.delete(n);
        const bd = $('#ai-body-' + n); if (bd) bd.hidden = !on;
        b.setAttribute('aria-expanded', String(on));
        b.textContent = on ? t('close') : t('edit');
        if (on) { const k = $('#ai-key-' + n); if (k) k.focus(); }
      } else if (d.savekey) {
        const n = d.savekey; const inp = /** @type {HTMLInputElement} */ ($('#ai-key-' + n)); const v = inp.value.trim(); if (!v) { inp.focus(); return; }
        b.disabled = true;
        try { await call('/api/admin/key', { provider: n, key: v }); } finally { inp.value = ''; b.disabled = false; }
        toast(t('keySaved')); await drawAi(); runTest(n);
      } else if (d.delkey) {
        if (!confirm(t('confirmDel', { p: NAMES[d.delkey] }))) return;
        await call('/api/admin/key/delete', { provider: d.delkey }); toast(t('keyDeleted')); drawAi();
      } else if (d.savecfg) {
        const n = d.savecfg; const pc = /** @type {Record<string, string>} */ ({ provider: n });
        const m = /** @type {HTMLInputElement} */ ($('#ai-model-' + n)); if (m) pc.model = m.value.trim();
        const e = /** @type {HTMLSelectElement} */ (document.getElementById("ai-effort-" + n)); if (e) pc.effort = e.value;
        const u = /** @type {HTMLInputElement} */ ($('#ai-url-' + n)); if (u) pc.base_url = u.value.trim();
        await call('/api/admin/config', { provider_cfg: pc }); toast(t('cfgSaved')); drawAi();
      } else if (d.test) runTest(d.test);
    } catch (e) { const n = d.savekey || d.delkey || d.savecfg || d.test; if (n && out(n)) setHTML(out(n), `<span class="err">${esc(e.message)}</span>`); else toast(e.message); }
  };
  box.onchange = ev => { const el = /** @type {HTMLInputElement} */ (ev.target); if (el.dataset.use) saveOrder(box).catch(e => toast(e.message)); };
  box.onkeydown = ev => {
    const el = /** @type {HTMLInputElement} */ (ev.target);
    if (ev.key === 'Enter' && el.dataset.key) { ev.preventDefault(); /** @type {HTMLElement} */ (box.querySelector(`[data-savekey="${el.dataset.key}"]`)).click(); }
  };
}

async function runTest(n) {
  const o = $('#ai-out-' + n); if (!o) return;
  setHTML(o, `<span class="spinner"></span>${esc(t('testing'))}`);
  try { setHTML(o, testLine(await call('/api/admin/test', { provider: n }))); }
  catch (e) { setHTML(o, `<span class="err">${esc(e.message)}</span>`); }
}

export { KEYED };
