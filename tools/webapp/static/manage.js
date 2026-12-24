/* The admin area of the app (P8.48; before that a page of its own, P8.3l): Servers, Library sources, AI
   (providers, keys, limits), Logs (questions, events, the access log, usage, history and feedback), Settings and Users.
   Routes #/admin/<tab>[/<sub>] of the one page, in the same tab as the reader. The strip under the top bar
   (#adm-bar) holds "Back to the app" and the tabs; the tabs draw in #view.
   Loaded by router.js only for an administrator. That is not the protection: the server checks the role on every
   /api/admin/* request (access.py) and the Worker on every /admin/api/* request, also for a page already open.
   The files are not called admin.*: on the site every path that starts with /admin belongs to the Worker.
   A key is sent once on Save and never shown again: only its mask. */
import { escapeHtml as esc, setHTML } from './html.js';
import { view } from './dom.js';
import { UILANG } from './i18n.js';
import { drawServers } from './servers.js';
import { Settings } from './settings.js';
import { Sources } from './sources.js';
import { ME, SS } from './state.js';

const L = {
  vi: {
    back: 'Trở về app', nav: 'Quản trị', gone: 'Bạn không còn quyền quản trị. Đang trở về app…',
    tabs: { servers: 'Máy chủ', sources: 'Nguồn sách', ai: 'AI', logs: 'Nhật ký', settings: 'Cài đặt', users: 'Người dùng' },
    subs: { chat: 'Câu hỏi', events: 'Sự kiện', access: 'Truy cập', usage: 'Sử dụng', hist: 'Lịch sử và góp ý' },
    users: 'Người dùng và vai trò', usersHelp: 'Ai đăng nhập được do chính sách Cloudflare Access quyết định. Ở đây chỉ đặt ai là quản trị viên; mọi email hợp lệ khác là người đọc.',
    enforceOff: 'Công tắc phân quyền đang TẮT (access.enforce trong web.json): trang vẫn mở như trước, vai trò chưa có hiệu lực.', enforceOn: 'Phân quyền đang BẬT.',
    email: 'Email', role: 'Vai trò', source: 'Nguồn', addedAt: 'Thêm lúc', addedBy: 'Bởi', admin: 'Quản trị viên', reader: 'Người đọc', add: 'Thêm', remove: 'Xóa',
    fromFile: 'đặt trong admin.json', confirmRm: 'Xóa {e} khỏi danh sách?', history: 'Lịch sử thay đổi', who: 'Ai', what: 'Thay đổi', noHist: 'Chưa có thay đổi nào.',
    hAdd: 'thêm {e} ({r})', hRole: 'đổi vai trò {e}: {f} sang {r}', hRemove: 'xóa {e} ({r})',
    accessLog: 'Nhật ký truy cập', accessLogHelp: 'Email, đường dẫn và giờ của mỗi yêu cầu khi phân quyền bật (không ghi nội dung tìm kiếm). Giữ 30 ngày.', method: 'Phương thức', path: 'Đường dẫn', result: 'Kết quả', allowed: 'cho phép', denied: 'từ chối',
    providers: 'Nhà cung cấp và thứ tự', orderHelp: 'Câu hỏi được trả lời bởi nhà cung cấp sẵn sàng đầu tiên; nếu lỗi trước khi có chữ, hoặc hết hạn mức ngày, thì chuyển sang nhà cung cấp kế tiếp.',
    up: 'Lên', down: 'Xuống', use: 'Dùng', off: 'Không dùng', ready: 'sẵn sàng', notReady: 'chưa sẵn sàng', saveOrder: 'Lưu thứ tự',
    keys: 'Khóa API', keyHelp: 'Dán khóa rồi bấm Lưu. Khóa chỉ được lưu trên máy chủ này ({ks}); không bao giờ hiện lại, chỉ hiện dạng che.',
    moreAi: 'Mô hình của OpenAI, Gemini và máy chủ tương thích OpenAI: Cài đặt > AI', paste: 'Dán khóa API', save: 'Lưu', test: 'Thử', del: 'Xóa', none: 'chưa có khóa', notImpl: 'chưa hỗ trợ',
    confirmDel: 'Xóa khóa {p}? Câu hỏi sẽ chuyển sang nhà cung cấp kế tiếp.', model: 'Mô hình', effort: 'Mức suy nghĩ',
    limits: 'Giới hạn', cap: 'Hạn mức chi tiêu mỗi ngày (USD)', ipLimit: 'Số câu hỏi mỗi giờ cho một địa chỉ IP',
    spent: 'Đã chi hôm nay', saveLimits: 'Lưu giới hạn', saved: 'Đã lưu', testing: 'Đang thử…',
    testOk: 'Thử thành công: {s} giây (chữ đầu {f} giây), chi phí {c} USD, mô hình {m}', testFail: 'Thử không được: {e}',
    access: 'Cloudflare Access', accessHelp: 'Nhóm, AUD và email quản trị nằm trong admin.json trên máy chủ (không ở GitHub).',
    team: 'nhóm', aud: 'AUD', emails: 'email', set: 'đã đặt', unset: 'chưa đặt',
    export: 'Xuất ra OneDrive mỗi ngày (cuộc trò chuyện có góp ý)', prices: 'Bảng giá (USD / triệu token, ngày {d})',
    today: 'Hôm nay', days30: '30 ngày', turns: 'câu hỏi', cost: 'chi phí', errors: 'lỗi', day: 'Ngày', provider: 'Nhà cung cấp',
    tokIn: 'token vào', tokOut: 'token ra', cacheR: 'cache đọc', cacheW: 'cache ghi',
    kind: 'Loại', chat: 'Câu hỏi', events: 'Sự kiện và lỗi máy chủ', daysN: 'Số ngày', onlyErr: 'Chỉ lỗi', search: 'Tìm', refresh: 'Làm mới',
    time: 'Giờ', lat: 'Thời gian', ttft: 'Chữ đầu', tools: 'Công cụ', err: 'Lỗi', lang: 'Ngôn ngữ',
    allRatings: 'Mọi góp ý', upOnly: 'Chỉ 👍', downOnly: 'Chỉ 👎', anyRating: 'Có góp ý', exportBtn: 'Tải JSONL (có góp ý)', exportAll: 'Tải JSONL (tất cả)',
    first: 'Câu hỏi đầu', last: 'Lần cuối', view: 'Xem', list: '‹ Danh sách', histOff: 'Lịch sử đang tắt trên máy chủ này.',
    convs: 'cuộc trò chuyện', comment: 'Góp ý', q: 'Hỏi', a: 'Đáp', cited: 'Trích dẫn', noRows: 'Không có dòng nào.', more: 'Thêm',
  },
  en: {
    back: 'Back to the app', nav: 'Admin', gone: 'You are no longer an administrator. Going back to the app…',
    tabs: { servers: 'Servers', sources: 'Library sources', ai: 'AI', logs: 'Logs', settings: 'Settings', users: 'Users' },
    subs: { chat: 'Questions', events: 'Events', access: 'Access', usage: 'Usage', hist: 'History and feedback' },
    users: 'Users and roles', usersHelp: 'Who can sign in is decided by the Cloudflare Access policy. Here you only choose who is an administrator; any other valid email is a reader.',
    enforceOff: 'The roles switch is OFF (access.enforce in web.json): the site is open as before and roles have no effect yet.', enforceOn: 'Roles are ON.',
    email: 'Email', role: 'Role', source: 'Source', addedAt: 'Added', addedBy: 'By', admin: 'Administrator', reader: 'Reader', add: 'Add', remove: 'Remove',
    fromFile: 'set in admin.json', confirmRm: 'Remove {e} from the list?', history: 'Change history', who: 'Who', what: 'Change', noHist: 'No change yet.',
    hAdd: 'added {e} ({r})', hRole: 'changed the role of {e}: {f} to {r}', hRemove: 'removed {e} ({r})',
    accessLog: 'Access log', accessLogHelp: 'Email, path and time of each request while the roles are on (no search text). Kept 30 days.', method: 'Method', path: 'Path', result: 'Result', allowed: 'allowed', denied: 'denied',
    providers: 'Providers and order', orderHelp: 'A question is answered by the first ready provider; when it fails before any text, or the daily cap is reached, the next one answers.',
    up: 'Up', down: 'Down', use: 'Use', off: 'Off', ready: 'ready', notReady: 'not ready', saveOrder: 'Save order',
    keys: 'API keys', keyHelp: 'Paste a key and press Save. Keys are stored on this server only ({ks}); never shown again, only masked.',
    moreAi: 'Models of OpenAI, Gemini and an OpenAI-compatible server: Settings > AI', paste: 'Paste the API key', save: 'Save', test: 'Test', del: 'Delete', none: 'no key', notImpl: 'not supported yet',
    confirmDel: 'Delete the {p} key? Questions will go to the next provider.', model: 'Model', effort: 'Thinking effort',
    limits: 'Limits', cap: 'Daily spend cap (USD)', ipLimit: 'Questions per hour per IP address',
    spent: 'Spent today', saveLimits: 'Save limits', saved: 'Saved', testing: 'Testing…',
    testOk: 'Test passed: {s} s (first token {f} s), cost {c} USD, model {m}', testFail: 'Test failed: {e}',
    access: 'Cloudflare Access', accessHelp: 'Team, AUD and admin emails live in admin.json on the server (not on GitHub).',
    team: 'team', aud: 'AUD', emails: 'emails', set: 'set', unset: 'not set',
    export: 'Export to OneDrive daily (conversations with feedback)', prices: 'Prices (USD per million tokens, as of {d})',
    today: 'Today', days30: '30 days', turns: 'questions', cost: 'cost', errors: 'errors', day: 'Day', provider: 'Provider',
    tokIn: 'tokens in', tokOut: 'tokens out', cacheR: 'cache read', cacheW: 'cache write',
    kind: 'Kind', chat: 'Questions', events: 'Events and server errors', daysN: 'Days', onlyErr: 'Errors only', search: 'Search', refresh: 'Refresh',
    time: 'Time', lat: 'Latency', ttft: 'First token', tools: 'Tools', err: 'Error', lang: 'Language',
    allRatings: 'All feedback', upOnly: '👍 only', downOnly: '👎 only', anyRating: 'With feedback', exportBtn: 'Download JSONL (with feedback)', exportAll: 'Download JSONL (all)',
    first: 'First question', last: 'Last', view: 'View', list: '‹ List', histOff: 'History is off on this server.',
    convs: 'conversations', comment: 'Comment', q: 'Q', a: 'A', cited: 'Cited', noRows: 'No rows.', more: 'More',
  },
};
const t = k => (L[UILANG] || L.vi)[k] ?? k;
const fmt = (s, o) => String(s).replace(/\{(\w+)\}/g, (_, k) => o[k] ?? '');
const $ = (s, r = document) => /** @type {HTMLElement} */ (r.querySelector(s));
/** the box the native tabs draw in (Library sources and Settings draw in #view themselves) */
let main = /** @type {HTMLElement} */ (view);
export const TABS = ['servers', 'sources', 'ai', 'logs', 'settings', 'users'];
const SUBS = ['chat', 'events', 'access', 'usage', 'hist'];
/** `admin/logs/usage` -> [tab, sub]; an unknown tab is the first one @param {string} name */
function parse(name) {
  const [, a = '', b = ''] = name.split('/');
  const tab = TABS.includes(a) ? a : TABS[0];
  return { tab, sub: tab === 'logs' && SUBS.includes(b) ? b : 'chat' };
}
let TAB = TABS[0], SUB = 'chat';
/** @type {Record<string, any>} */
let PARAMS = {};
/** one number per drawing: an answer that arrives after the reader moved on is dropped */
let GEN = 0;
/** where the native tabs and sub-tabs draw (the main area, or the body under the Logs sub-tabs) */
let OUT = main;
/** @type {any} */
let ST = null;

async function api(path, body) {
  const gen = GEN;
  const r = await fetch(path, body === undefined ? { cache: 'no-store' }
    : { method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (body === undefined && gen !== GEN) return new Promise(() => {});      // another tab, or the reader, is on screen now
  if (r.status === 401 || r.status === 403) lostRole();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
/** the server refused: an administrator whose role was taken away while the tab was open goes back to the app */
async function lostRole() {
  try {
    const me = await (await fetch('/api/me', { cache: 'no-store' })).json();
    if (!me.enforce || me.role === 'admin') return;
    Object.assign(ME, me);
  } catch { return; }
  document.querySelector('#nav-admin')?.remove();
  toast(t('gone'));
  location.replace(appHash());
}
function toast(msg) {
  const el = $('#toast'); el.textContent = msg; el.classList.add('on');
  clearTimeout(/** @type {any} */ (toast).id); /** @type {any} */ (toast).id = setTimeout(() => { el.classList.remove('on'); }, 3500);
}
const usd = v => (v == null ? '–' : Number(v).toFixed(v < 1 ? 4 : 2));
const when = s => { const d = typeof s === 'number' ? new Date(s * 1000) : new Date(s); return isNaN(+d) ? String(s || '') : d.toLocaleString(UILANG === 'vi' ? 'vi-VN' : 'en-GB'); };

/** where "Back to the app" and the logo go: the page of the app the administrator came from */
export const appHash = () => SS.get('appHash') || '#/search';

/** the strip under the top bar; built once, kept while the admin area is open */
function bar() {
  let el = document.getElementById('adm-bar');
  if (!el) {
    el = document.createElement('div'); el.id = 'adm-bar';
    /** @type {HTMLElement} */ (view).before(el);
  }
  setHTML(el, `<a class="adm-back" id="adm-back" href="${esc(appHash())}"><span aria-hidden="true">‹</span> ${esc(t('back'))}</a>
    <nav class="adm-tabs" id="tabs" aria-label="${esc(t('nav'))}">${TABS.map(k => `<a data-tab="${k}" href="#/admin/${k}" aria-selected="${k === TAB}"${k === TAB ? ' aria-current="page"' : ''}>${esc(t('tabs')[k])}</a>`).join('')}</nav>
    <span class="adm-who small mute" id="who">${esc(ME.email || (ST && ST.user) || '')}</span>`);
}

/** Draw `#/admin/...`. @param {string} name the route without its leading slash @param {Record<string, any>} params */
export async function Admin(name, params) {
  GEN++;
  ({ tab: TAB, sub: SUB } = parse(name)); PARAMS = params;
  bar();
  if (TAB === 'sources') return Sources(PARAMS);
  if (TAB === 'settings') return Settings(PARAMS);
  return render();
}
/** the admin area is left: its strip goes, late answers are dropped */
export function leaveAdmin() { GEN++; document.getElementById('adm-bar')?.remove(); }

async function render() {
  if (!main.isConnected || main.id !== 'main') {
    setHTML(view, '<div id="main" class="adm" aria-live="polite"></div>');
    main = $('#main');
  }
  setHTML(main, '<p class="mute">…</p>');
  try {
    if (TAB === 'servers') return await drawServers(main, api, toast);
    ST = await api('/api/admin/state');
    $('#who').textContent = ST.user;
    OUT = main;
    if (TAB === 'logs') return await renderLogsTab();
    if (TAB === 'users') return await renderUsers();
    return renderAi();
  } catch (e) { setHTML(main, `<section class="card"><p class="pill err">${esc(e.message)}</p></section>`); }
}

/* ---------- AI and keys ---------- */
function renderAi() {
  const st = Object.fromEntries((ST.providers || []).map(p => [p.name, p]));
  const order = ST.order.slice();
  const others = ST.all_providers.filter(p => !order.includes(p));
  const li = (p, on) => {
    const s = st[p], pill = !on ? '' : s && s.ok ? `<span class="pill ok">${esc(t('ready'))}</span>` : `<span class="pill warn">${esc(t('notReady'))}${s && s.why ? ': ' + esc(s.why) : ''}</span>`;
    return `<li data-p="${p}"><b>${esc(p)}</b>${pill}<span class="acts">${on ? `<button type="button" class="btn sm" data-mv="-1">${esc(t('up'))}</button><button type="button" class="btn sm" data-mv="1">${esc(t('down'))}</button><button type="button" class="btn sm" data-off>${esc(t('off'))}</button>` : `<button type="button" class="btn sm" data-on>${esc(t('use'))}</button>`}</span></li>`;
  };
  const keyRow = p => {
    const impl = true;                                    // P8.3p: every keyed provider works
    return `<div class="row" data-kp="${p}"><b class="kname">${esc(p)}</b>
      ${ST.keys[p] ? `<code>${esc(ST.keys[p])}</code>` : `<span class="mute">${esc(t('none'))}</span>`}
      ${impl ? `<input class="key" type="password" autocomplete="off" spellcheck="false" placeholder="${esc(t('paste'))}" aria-label="${esc(t('paste'))}">
      <button type="button" class="btn primary" data-ksave>${esc(t('save'))}</button>
      <button type="button" class="btn" data-ktest${ST.keys[p] ? '' : ' disabled'}>${esc(t('test'))}</button>
      <button type="button" class="btn danger" data-kdel${ST.keys[p] ? '' : ' disabled'}>${esc(t('del'))}</button>` : `<span class="pill">${esc(t('notImpl'))}</span>`}
      <div class="result small" data-kres hidden></div></div>`;
  };
  const a = ST.anthropic || {};
  const prices = ST.prices || { models: {} };
  const acc = ST.access || {};
  setHTML(main, `
  <section class="card"><h2>${esc(t('providers'))}</h2><p class="small mute">${esc(t('orderHelp'))}</p>
    <ol class="order" id="order">${order.map(p => li(p, true)).join('')}${others.map(p => li(p, false)).join('')}</ol>
    <div class="row"><button type="button" class="btn primary" id="save-order">${esc(t('saveOrder'))}</button></div></section>
  <section class="card"><h2>${esc(t('keys'))}</h2><p class="small mute">${esc(fmt(t('keyHelp'), { ks: ST.keystore }))}</p>
    ${['anthropic', 'openai', 'gemini', 'openai_compat'].map(keyRow).join('')}
    <p class="small mute"><a href="#/admin/settings">${esc(t('moreAi'))}</a></p>
    <div class="row"><label class="f">${esc(t('model'))}<select id="model">${ST.models.map(m => `<option${m === a.model ? ' selected' : ''}>${esc(m)}</option>`).join('')}</select></label>
    <label class="f">${esc(t('effort'))}<select id="effort">${['low', 'medium', 'high'].map(m => `<option${m === (a.effort || 'medium') ? ' selected' : ''}>${m}</option>`).join('')}</select></label>
    <button type="button" class="btn end" id="save-model">${esc(t('save'))}</button></div></section>
  <section class="card"><h2>${esc(t('limits'))}</h2>
    <div class="row"><label class="f">${esc(t('cap'))}<input id="cap" type="number" min="0" max="1000" step="0.5" value="${esc(ST.cap_usd_day)}"></label>
    <label class="f">${esc(t('ipLimit'))}<input id="iph" type="number" min="0" max="10000" step="1" value="${esc(ST.ip_per_hour)}"></label>
    <button type="button" class="btn primary end" id="save-limits">${esc(t('saveLimits'))}</button></div>
    <p class="small">${esc(t('spent'))}: <b>${usd(ST.spent_today)} USD</b> / ${esc(ST.cap_usd_day)} USD</p>
    <label class="row small"><input type="checkbox" id="exp"${ST.export_onedrive ? ' checked' : ''}> ${esc(t('export'))}</label></section>
  <section class="card"><h2>${esc(t('access'))}</h2><p class="small mute">${esc(t('accessHelp'))}</p>
    <p class="small">${esc(t('team'))}: ${pill(acc.team)} · ${esc(t('aud'))}: ${pill(acc.aud)} · ${esc(t('emails'))}: ${acc.emails ? `<span class="pill ok">${acc.emails}</span>` : pill(false)}</p></section>
  <section class="card"><h2>${esc(fmt(t('prices'), { d: prices.date }))}</h2><div class="scroll"><table class="cards">
    <tr class="h"><th>model</th><th class="num">input</th><th class="num">output</th><th class="num">${esc(t('cacheR'))}</th><th class="num">${esc(t('cacheW'))}</th></tr>
    ${Object.entries(prices.models).map(([m, p]) => `<tr><td><b>${esc(m)}</b></td><td class="num" data-l="input">${p.input}</td><td class="num" data-l="output">${p.output}</td><td class="num" data-l="${esc(t('cacheR'))}">${p.cache_read}</td><td class="num" data-l="${esc(t('cacheW'))}">${p.cache_write}</td></tr>`).join('')}
  </table></div></section>`);
  const ol = $('#order');
  ol.addEventListener('click', e => {
    const b = /** @type {HTMLElement} */ (e.target).closest('button'); if (!b) return;
    const row = /** @type {HTMLElement} */ (b.closest('li')), p = row.dataset.p;
    if (b.dataset.mv) { const i = order.indexOf(p), j = i + +b.dataset.mv; if (j >= 0 && j < order.length) { order.splice(i, 1); order.splice(j, 0, p); } }
    else if (b.hasAttribute('data-off')) { if (order.length > 1) order.splice(order.indexOf(p), 1); }
    else if (b.hasAttribute('data-on')) order.push(p);
    ST.order = order; renderAi();
  });
  $('#save-order').onclick = () => api('/api/admin/config', { order }).then(s => { ST = { ...ST, ...s }; toast(t('saved')); render(); }).catch(e => toast(e.message));
  $('#save-model').onclick = () => api('/api/admin/config', { model: /** @type {HTMLSelectElement} */ ($('#model')).value, effort: /** @type {HTMLSelectElement} */ ($('#effort')).value }).then(() => toast(t('saved'))).catch(e => toast(e.message));
  $('#save-limits').onclick = () => api('/api/admin/config', { cap_usd_day: +/** @type {HTMLInputElement} */ ($('#cap')).value, ip_per_hour: +/** @type {HTMLInputElement} */ ($('#iph')).value }).then(() => { toast(t('saved')); render(); }).catch(e => toast(e.message));
  /** @type {HTMLInputElement} */ ($('#exp')).onchange = e => api('/api/admin/config', { export_onedrive: /** @type {HTMLInputElement} */ (e.target).checked }).then(() => toast(t('saved'))).catch(er => toast(er.message));
  main.querySelectorAll('[data-kp]').forEach(row => row.addEventListener('click', e => onKey(e, /** @type {HTMLElement} */ (row))));
}
const pill = v => v ? `<span class="pill ok">${esc(t('set'))}</span>` : `<span class="pill warn">${esc(t('unset'))}</span>`;

async function onKey(e, row) {
  const b = /** @type {HTMLElement} */ (e.target).closest('button'); if (!b) return;
  const p = row.dataset.kp, res = /** @type {HTMLElement} */ (row.querySelector('[data-kres]'));
  const inp = /** @type {HTMLInputElement} */ (row.querySelector('input.key'));
  try {
    if (b.hasAttribute('data-ksave')) {
      const key = inp.value.trim(); if (!key) return;
      inp.value = '';                                     // never kept in the page
      await api('/api/admin/key', { provider: p, key }); toast(t('saved')); render();
    } else if (b.hasAttribute('data-kdel')) {
      if (!confirm(fmt(t('confirmDel'), { p }))) return;
      await api('/api/admin/key/delete', { provider: p }); toast(t('saved')); render();
    } else if (b.hasAttribute('data-ktest')) {
      res.hidden = false; res.textContent = t('testing');
      const r = await api('/api/admin/test', { provider: p });
      setHTML(res, r.ok ? `<span class="pill ok">OK</span> ${esc(fmt(t('testOk'), { s: r.latency_s, f: r.first_token_s ?? '–', c: usd(r.cost_usd), m: r.model }))}<br><span class="mute">${esc(r.reply || '')}</span>`
        : `<span class="pill err">${esc(fmt(t('testFail'), { e: r.error }))}</span>`);
    }
  } catch (er) { toast(er.message); }
}

/* ---------- logs: sub-tabs ---------- */
async function renderLogsTab() {
  setHTML(OUT, `<nav class="subtabs" role="tablist" aria-label="${esc(t('tabs').logs)}">${SUBS.map(k => `<button type="button" role="tab" data-sub="${k}" aria-selected="${k === SUB}">${esc(t('subs')[k])}</button>`).join('')}</nav><div id="subbody"></div>`);
  OUT = $('#subbody');
  if (SUB === 'usage') return renderUsage();
  if (SUB === 'hist') return renderHist();
  return renderLogs();
}
view.addEventListener('click', e => { const b = /** @type {HTMLElement} */ (e.target).closest('#main [data-sub]'); if (b) location.hash = '#/admin/logs/' + /** @type {HTMLElement} */ (b).dataset.sub; });

/* ---------- usage ---------- */
async function renderUsage() {
  const u = await api('/api/admin/usage?days=30');
  const days = Object.entries(u.days).reverse();
  const max = Math.max(0.0001, ...days.map(([, ps]) => Object.values(ps).reduce((s, x) => s + x.cost_usd, 0)));
  const rows = days.flatMap(([d, ps]) => Object.entries(ps).map(([p, x], k) => `<tr><td><b>${esc(d)}</b></td><td data-l="${esc(t('provider'))}">${esc(p)}</td>
    <td class="num" data-l="${esc(t('turns'))}">${x.turns}</td><td class="num" data-l="${esc(t('errors'))}">${x.errors}</td><td class="num" data-l="${esc(t('tokIn'))}">${x.input}</td><td class="num" data-l="${esc(t('tokOut'))}">${x.output}</td><td class="num" data-l="${esc(t('cacheR'))}">${x.cache_read}</td><td class="num" data-l="${esc(t('cacheW'))}">${x.cache_write}</td>
    <td class="num" data-l="USD">${usd(x.cost_usd)}</td><td class="barcell"><div class="bar" style="width:${Math.round(100 * x.cost_usd / max)}%"></div></td></tr>`)).join('');
  setHTML(OUT, `<section class="card"><div class="stats">
    <div class="stat"><span class="small mute">${esc(t('today'))}</span><b>${u.today.turns}</b><span class="small">${esc(t('turns'))}</span></div>
    <div class="stat"><span class="small mute">${esc(t('today'))}</span><b>${usd(u.today.cost_usd)}</b><span class="small">USD / ${esc(ST.cap_usd_day)}</span></div>
    <div class="stat"><span class="small mute">${esc(t('days30'))}</span><b>${u.total.turns}</b><span class="small">${esc(t('turns'))}</span></div>
    <div class="stat"><span class="small mute">${esc(t('days30'))}</span><b>${usd(u.total.cost_usd)}</b><span class="small">USD</span></div></div></section>
  <section class="card scroll"><table class="cards"><tr class="h"><th>${esc(t('day'))}</th><th>${esc(t('provider'))}</th><th class="num">${esc(t('turns'))}</th><th class="num">${esc(t('errors'))}</th>
    <th class="num">${esc(t('tokIn'))}</th><th class="num">${esc(t('tokOut'))}</th><th class="num">${esc(t('cacheR'))}</th><th class="num">${esc(t('cacheW'))}</th><th class="num">USD</th><th></th></tr>
    ${rows || `<tr><td colspan="10" class="mute">${esc(t('noRows'))}</td></tr>`}</table>
    <p class="small mute">claude_cli: subscription (not billed); its tokens are shown for comparison.</p></section>`);
}

/* ---------- logs ---------- */
const LF = { kind: 'chat', days: 1, provider: '', error: '', q: '' };
async function renderLogs() {
  const chatKind = SUB === 'chat';
  setHTML(OUT, `<section class="card">${SUB === 'access' ? `<h2>${esc(t('accessLog'))}</h2><p class="small mute">${esc(t('accessLogHelp'))}</p>` : ''}<div class="row">
    <label class="f">${esc(t('daysN'))}<input id="ld" type="number" min="1" max="90" value="${LF.days}"></label>
    ${chatKind ? `<label class="f">${esc(t('provider'))}<select id="lp"><option value="">*</option>${ST.all_providers.map(p => `<option>${esc(p)}</option>`).join('')}</select></label>
    <label class="row small"><input type="checkbox" id="le"${LF.error ? ' checked' : ''}> ${esc(t('onlyErr'))}</label>` : ''}
    <label class="f">${esc(t('search'))}<input id="lq" value="${esc(LF.q)}"></label>
    <button type="button" class="btn end" id="lgo">${esc(t('refresh'))}</button></div><div class="scroll" id="lrows"></div></section>`);
  if (chatKind) /** @type {HTMLSelectElement} */ ($('#lp')).value = LF.provider;
  const go = async () => {
    Object.assign(LF, { kind: SUB, days: +/** @type {HTMLInputElement} */ ($('#ld')).value || 1,
      provider: chatKind ? /** @type {HTMLSelectElement} */ ($('#lp')).value : '', error: chatKind && /** @type {HTMLInputElement} */ ($('#le')).checked ? 'only' : '', q: /** @type {HTMLInputElement} */ ($('#lq')).value });
    const r = await api('/api/admin/logs?' + new URLSearchParams({ ...LF, days: String(LF.days), limit: '500' }));
    const rows = r.rows;
    setHTML($('#lrows'), !rows.length ? `<p class="mute">${esc(t('noRows'))}</p>` : LF.kind === 'access'
      ? `<table class="cards"><tr class="h"><th>${esc(t('time'))}</th><th>${esc(t('email'))}</th><th>${esc(t('role'))}</th><th>${esc(t('method'))}</th><th>${esc(t('path'))}</th><th>${esc(t('result'))}</th><th>ip</th></tr>
        ${rows.map(x => `<tr><td><b>${esc(when(x.t))}</b></td><td data-l="${esc(t('email'))}">${esc(x.email || '')}</td><td data-l="${esc(t('role'))}">${esc(x.role || '')}</td><td data-l="${esc(t('method'))}">${esc(x.method || '')}</td><td data-l="${esc(t('path'))}"><code>${esc(x.path || '')}</code></td>
          <td data-l="${esc(t('result'))}">${x.ok ? `<span class="pill ok">${esc(t('allowed'))}</span>` : `<span class="pill err">${esc(t('denied'))}${x.why ? ': ' + esc(x.why) : ''}</span>`}</td><td data-l="ip"><code>${esc((x.ip_hash || '').slice(0, 8))}</code></td></tr>`).join('')}</table>`
      : LF.kind === 'chat'
      ? `<table class="cards"><tr class="h"><th>${esc(t('time'))}</th><th>${esc(t('provider'))}</th><th>model</th><th class="num">${esc(t('lat'))}</th><th class="num">${esc(t('ttft'))}</th><th>${esc(t('tools'))}</th><th class="num">tok</th><th class="num">USD</th><th>${esc(t('err'))}</th><th>${esc(t('lang'))}</th><th>ip</th></tr>
        ${rows.map(x => `<tr><td><b>${esc(when(x.t))}</b></td><td data-l="${esc(t('provider'))}">${esc(x.provider || '')}${x.test ? ' (test)' : ''}</td><td data-l="model">${esc(x.model_id || x.model || '')}</td><td class="num" data-l="${esc(t('lat'))}">${x.s ?? ''}</td><td class="num" data-l="${esc(t('ttft'))}">${x.ttft_s ?? ''}</td>
          <td data-l="${esc(t('tools'))}">${esc((x.tool_log || []).map(z => `${z.name} ${z.ms ?? '?'}ms`).join(', ') || (x.tools || []).join(', '))}</td>
          <td class="num" data-l="tok">${x.tokens ? `${x.tokens.input || 0}/${x.tokens.output || 0}` : ''}</td><td class="num" data-l="USD">${x.billed ? usd(x.cost_usd) : ''}</td>
          <td data-l="${esc(t('err'))}">${x.error ? `<span class="pill err">${esc(x.error)}</span>` : ''}</td><td data-l="${esc(t('lang'))}">${esc(x.lang || '')}</td><td data-l="ip"><code>${esc((x.ip_hash || '').slice(0, 8))}</code></td></tr>`).join('')}</table>`
      : `<table class="cards"><tr class="h"><th>${esc(t('time'))}</th><th>${esc(t('kind'))}</th><th>detail</th></tr>${rows.map(x => { const { t: tt, kind, ...rest } = x; return `<tr><td><b>${esc(when(tt))}</b></td><td data-l="${esc(t('kind'))}">${esc(kind)}</td><td><code>${esc(JSON.stringify(rest))}</code></td></tr>`; }).join('')}</table>`);
  };
  $('#lgo').onclick = () => go().catch(e => toast(e.message));
  await go();
}

/* ---------- history and feedback ---------- */
const HF = { q: '', rating: '', days: 30 };
async function renderHist(conv) {
  if (!ST.history) { setHTML(OUT, `<section class="card"><p class="mute">${esc(t('histOff'))}</p></section>`); return; }
  if (conv) {
    const r = await api('/api/admin/conversation?id=' + encodeURIComponent(conv));
    setHTML(OUT, `<section class="card"><div class="row"><button type="button" class="btn" id="hback">${esc(t('list'))}</button><code>${esc(conv)}</code></div>
      ${r.turns.map(x => `<div class="conv q"><b>${esc(t('q'))}</b> <span class="small mute">${esc(when(x.t))} · ${esc(x.provider || '')} ${esc(x.model || '')} · ${x.latency_s ?? ''} s${x.cost_usd ? ' · ' + usd(x.cost_usd) + ' USD' : ''}</span>\n${esc(x.question)}</div>
        <div class="conv"><b>${esc(t('a'))}</b>${x.error ? ` <span class="pill err">${esc(x.error)}</span>` : ''}\n${esc(x.answer)}</div>
        <p class="small">${x.rating ? (x.rating > 0 ? '👍' : '👎') : ''} ${x.comment ? `<b>${esc(t('comment'))}:</b> ${esc(x.comment)}` : ''} ${x.cited && x.cited.length ? `<span class="mute">${esc(t('cited'))}: ${esc(x.cited.join(', '))}</span>` : ''}</p>`).join('')}</section>`);
    $('#hback').onclick = () => renderHist();
    return;
  }
  setHTML(OUT, `<section class="card"><div class="row">
    <label class="f">${esc(t('search'))}<input id="hq" value="${esc(HF.q)}"></label>
    <label class="f">&nbsp;<select id="hr"><option value="">${esc(t('allRatings'))}</option><option value="any">${esc(t('anyRating'))}</option><option value="up">${esc(t('upOnly'))}</option><option value="down">${esc(t('downOnly'))}</option></select></label>
    <label class="f">${esc(t('daysN'))}<input id="hd" type="number" min="1" max="3650" value="${HF.days}"></label>
    <button type="button" class="btn end" id="hgo">${esc(t('refresh'))}</button>
    <span class="grow"></span><a class="btn" href="/api/admin/export">${esc(t('exportBtn'))}</a><a class="btn" href="/api/admin/export?all=1">${esc(t('exportAll'))}</a></div>
    <p class="small mute" id="hstats"></p><div class="scroll" id="hrows"></div></section>`);
  /** @type {HTMLSelectElement} */ ($('#hr')).value = HF.rating;
  const go = async () => {
    Object.assign(HF, { q: /** @type {HTMLInputElement} */ ($('#hq')).value, rating: /** @type {HTMLSelectElement} */ ($('#hr')).value, days: +/** @type {HTMLInputElement} */ ($('#hd')).value || 30 });
    const r = await api('/api/admin/history?' + new URLSearchParams({ q: HF.q, rating: HF.rating, days: String(HF.days) }));
    const s = r.stats || {};
    $('#hstats').textContent = `${s.conversations ?? 0} ${t('convs')} · ${s.turns ?? 0} ${t('turns')} · 👍 ${s.up ?? 0} · 👎 ${s.down ?? 0}`;
    setHTML($('#hrows'), !r.rows.length ? `<p class="mute">${esc(t('noRows'))}</p>` : `<table class="cards"><tr class="h"><th>${esc(t('last'))}</th><th>${esc(t('first'))}</th><th class="num">${esc(t('turns'))}</th><th>👍/👎</th><th>${esc(t('provider'))}</th><th></th></tr>
      ${r.rows.map(x => `<tr><td><b>${esc(when(x.last))}</b></td><td>${esc(String(x.question || '').slice(0, 160))}</td><td class="num" data-l="${esc(t('turns'))}">${x.turns}</td><td data-l="👍/👎">${x.up || 0}/${x.down || 0}</td><td data-l="${esc(t('provider'))}">${esc(x.providers || '')}</td>
        <td><button type="button" class="btn sm" data-conv="${esc(x.conv)}">${esc(t('view'))}</button></td></tr>`).join('')}</table>`);
  };
  $('#hgo').onclick = () => go().catch(e => toast(e.message));
  $('#hrows').addEventListener('click', e => { const b = /** @type {HTMLElement} */ (e.target).closest('[data-conv]'); if (b) renderHist(/** @type {HTMLElement} */ (b).dataset.conv).catch(er => toast(er.message)); });
  await go();
}

/* ---------- users (P8.16) ---------- */
function histLine(h) {
  const r = h.role === 'admin' ? t('admin') : t('reader');
  if (h.action === 'add') return fmt(t('hAdd'), { e: h.email, r });
  if (h.action === 'remove') return fmt(t('hRemove'), { e: h.email, r });
  return fmt(t('hRole'), { e: h.email, f: h.from === 'admin' ? t('admin') : t('reader'), r });
}
async function renderUsers() {
  const U = await api('/api/admin/users');
  const roleSel = (id, v) => `<select id="${id}"><option value="reader"${v === 'reader' ? ' selected' : ''}>${esc(t('reader'))}</option><option value="admin"${v === 'admin' ? ' selected' : ''}>${esc(t('admin'))}</option></select>`;
  setHTML(main, `
  <section class="card"><h2>${esc(t('users'))}</h2><p class="small mute">${esc(t('usersHelp'))}</p>
    <p class="small"><span class="pill ${U.enforce ? 'ok' : 'warn'}">${esc(U.enforce ? t('enforceOn') : t('enforceOff'))}</span></p>
    <div class="row"><label class="f">${esc(t('email'))}<input id="u-email" type="email" autocomplete="off" spellcheck="false" placeholder="name@example.org"></label>
    <label class="f">${esc(t('role'))}${roleSel('u-role', 'reader')}</label><button type="button" class="btn primary end" id="u-add">${esc(t('add'))}</button></div>
    <div class="scroll"><table class="cards" id="u-rows"><tr class="h"><th>${esc(t('email'))}</th><th>${esc(t('role'))}</th><th>${esc(t('source'))}</th><th>${esc(t('addedAt'))}</th><th>${esc(t('addedBy'))}</th><th></th></tr>
    ${U.users.map(u => `<tr data-email="${esc(u.email)}"><td><b>${esc(u.email)}</b></td>
      <td data-l="${esc(t('role'))}">${u.source === 'users' && u.email !== U.me ? roleSel('', u.role).replace('<select id=""', '<select data-role') : `<span class="pill ${u.role === 'admin' ? 'ok' : ''}">${esc(u.role === 'admin' ? t('admin') : t('reader'))}</span>`}</td>
      <td data-l="${esc(t('source'))}">${u.source === 'admin.json' ? esc(t('fromFile')) : 'users.json'}</td><td data-l="${esc(t('addedAt'))}">${u.added ? esc(when(u.added)) : ''}</td><td data-l="${esc(t('addedBy'))}">${esc(u.by || '')}</td>
      <td>${u.source === 'users' && u.email !== U.me ? `<button type="button" class="btn sm danger" data-rm>${esc(t('remove'))}</button>` : ''}</td></tr>`).join('') || `<tr><td colspan="6" class="mute">${esc(t('noRows'))}</td></tr>`}</table></div></section>
  <section class="card"><h2>${esc(t('history'))}</h2><div class="scroll" id="u-hist">${U.history.length ? `<table class="cards"><tr class="h"><th>${esc(t('time'))}</th><th>${esc(t('who'))}</th><th>${esc(t('what'))}</th></tr>
    ${U.history.map(h => `<tr><td><b>${esc(when(h.t))}</b></td><td data-l="${esc(t('who'))}">${esc(h.by || '')}</td><td data-l="${esc(t('what'))}">${esc(histLine(h))}</td></tr>`).join('')}</table>` : `<p class="mute">${esc(t('noHist'))}</p>`}</div></section>`);
  const call = body => api('/api/admin/users', body).then(() => { toast(t('saved')); render(); }).catch(e => toast(e.message));
  $('#u-add').onclick = () => { const email = /** @type {HTMLInputElement} */ ($('#u-email')).value.trim(); if (email) call({ action: 'add', email, role: /** @type {HTMLSelectElement} */ ($('#u-role')).value }); };
  $('#u-rows').addEventListener('change', e => { const s = /** @type {HTMLSelectElement} */ (e.target); const tr = s.closest('[data-email]'); if (tr && s.matches('[data-role]')) call({ action: 'role', email: /** @type {HTMLElement} */ (tr).dataset.email, role: s.value }); });
  $('#u-rows').addEventListener('click', e => { const b = /** @type {HTMLElement} */ (e.target).closest('[data-rm]'); const tr = b && b.closest('[data-email]'); if (tr && confirm(fmt(t('confirmRm'), { e: /** @type {HTMLElement} */ (tr).dataset.email }))) call({ action: 'remove', email: /** @type {HTMLElement} */ (tr).dataset.email }); });
}

/* a focused field stays above the on-screen keyboard (visualViewport shrinks when it opens) */
if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', () => {
    const el = document.activeElement, vv = window.visualViewport;
    if (!el || !el.matches('input, textarea, select')) return;
    const r = el.getBoundingClientRect(), bottom = vv.offsetTop + vv.height - 12;
    if (r.bottom > bottom) window.scrollBy(0, r.bottom - bottom);
    else if (r.top < vv.offsetTop + 60) window.scrollBy(0, r.top - vv.offsetTop - 60);
  });
}
