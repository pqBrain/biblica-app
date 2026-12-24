/* Admin > Servers (P8.48): the machine that serves Biblica (the cloud server), its restart button, and the
   machines that process books. The app and the admin area run on the server alone; a processing machine only
   reports to it, so when one is off the page says so and everything else keeps working.
   - The server itself: GET /api/admin/machine (version, data, start, the last delivery of each processing machine).
   - Heartbeats and restart: the always-on Worker's /admin/api/heartbeat and /admin/api/restart (only on the site,
     ocrtree.js workerApi). Every machine that reports and is not the active server is a processing machine, so a new
     kind (a Colab notebook) shows here by reporting, without a change of this page.
   Every value goes through esc(). */
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { UILANG } from './i18n.js';
import { workerApi } from './ocrtree.js';

const L = {
  vi: {
    server: 'Máy chủ Biblica', serverHelp: 'Trang web, tìm kiếm, trợ lý AI và trang quản trị đều chạy trên máy chủ này, không phụ thuộc máy Mac.',
    on: 'Đang chạy', silent: 'Không báo về', version: 'Phiên bản', data: 'Dữ liệu', since: 'Chạy từ', restart: 'Khởi động lại Biblica',
    restartHelp: 'Chỉ khởi động lại Biblica, không ảnh hưởng dịch vụ khác trên máy chủ. Trang tạm dừng khoảng 1 phút.',
    ask: 'Khởi động lại Biblica?\n\nTrang web sẽ tạm dừng khoảng 1 phút.', asked: 'Đã gửi lệnh khởi động lại.', pending: 'Máy đang có một lệnh khởi động lại chưa xong.',
    queued: 'Đã gửi lệnh lúc {t}; máy chủ nhận trong vòng 1 phút.', running: 'Đang khởi động lại, thường mất khoảng 1 phút…', done: 'Khởi động lại xong lúc {t}.', failed: 'Khởi động lại không thành công lúc {t}.', expired: 'Lệnh trước hết hạn: máy chủ không nhận trong 30 phút.',
    noWorker: 'Nút khởi động lại và tình trạng các máy chỉ có khi mở trang này trên site.', noStatus: 'Chưa lấy được tình trạng các máy: {e}',
    proc: 'Máy xử lý sách', procHelp: 'Các máy này đọc sách mới (OCR, ghép sách) rồi gửi dữ liệu lên máy chủ. Khi máy tắt, trang web và trang quản trị vẫn chạy bình thường.',
    online: 'Online', offline: 'Không online', seen: 'thấy lần cuối {t}', sent: 'Gửi dữ liệu lần cuối', never: 'chưa có ghi nhận', none: 'Chưa có máy xử lý sách nào báo về.',
    books: 'sách và chỉ mục', small: 'danh sách sách, tiến độ OCR',
    now: 'vừa xong', min: '{n} phút trước', hour: '{n} giờ trước', day: '{n} ngày trước',
  },
  en: {
    server: 'Biblica server', serverHelp: 'The site, search, the AI assistant and this admin area all run on this server; none of it depends on the Mac.',
    on: 'Running', silent: 'Not reporting', version: 'Version', data: 'Data', since: 'Running since', restart: 'Restart Biblica',
    restartHelp: 'Restarts Biblica only; other services on the server are not touched. The site pauses for about a minute.',
    ask: 'Restart Biblica?\n\nThe site will pause for about a minute.', asked: 'Restart sent.', pending: 'A restart is already waiting or running.',
    queued: 'Sent at {t}; the server takes it within a minute.', running: 'Restarting, usually about a minute…', done: 'Restarted at {t}.', failed: 'The restart at {t} failed.', expired: 'The last restart expired: the server did not take it within 30 minutes.',
    noWorker: 'The restart button and the state of the machines are available only when this page is opened on the site.', noStatus: 'Could not get the state of the machines: {e}',
    proc: 'Book processing machines', procHelp: 'These machines read new books (OCR, assembly) and send the data to the server. When one is off, the site and the admin area keep working.',
    online: 'Online', offline: 'Not online', seen: 'last seen {t}', sent: 'Last data sent', never: 'nothing recorded yet', none: 'No processing machine has reported yet.',
    books: 'books and index', small: 'book list, OCR progress',
    now: 'just now', min: '{n} min ago', hour: '{n} h ago', day: '{n} days ago',
  },
};
/** @param {keyof typeof L.vi} k @param {Record<string, any>} [o] */
const t = (k, o = {}) => (L[UILANG] || L.vi)[k].replace(/\{(\w+)\}/g, (_, x) => String(o[x] ?? ''));

/** machine names people know; any other machine shows under its own name */
const NAME = /** @type {Record<string, string>} */ ({ 'mac-server': 'Mac', mac: 'Mac', vps: 'VPS' });
/** the name the pushes of a machine are recorded under @param {string} n */
const deliveryKey = n => (n === 'mac-server' ? 'mac' : n);
const at = (/** @type {number} */ s) => new Date(s * 1000).toLocaleString(UILANG === 'vi' ? 'vi-VN' : 'en-GB', { dateStyle: 'short', timeStyle: 'short' });
/** the data's name, or its date when it is an index built without a data release @param {any} me */
function dataName(me) {
  const m = /^index-(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z/.exec(me.data_version || '');
  return me.data_release || (m ? at(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]) / 1000) : me.data_version) || '—';
}
/** @param {number} s seconds */
export function ago(s) {
  if (s < 90) return t('now');
  if (s < 5400) return t('min', { n: Math.round(s / 60) });
  if (s < 129600) return t('hour', { n: Math.round(s / 3600) });
  return t('day', { n: Math.round(s / 86400) });
}
const pill = (/** @type {string} */ kind, /** @type {string} */ text) => `<span class="pill ${kind}">${esc(text)}</span>`;

/** the processing machines: every machine that reports and is not the active server, and every machine that
 * delivered data without reporting @param {any[]} machines @param {any[]} deliveries */
export function processing(machines, deliveries) {
  const out = machines.filter(m => m.role !== 'active').map(m => ({ key: deliveryKey(m.name), name: NAME[m.name] || m.name, on: !!m.on, age: m.age_s }));
  for (const d of deliveries) if (!out.some(m => m.key === d.machine)) out.push({ key: d.machine, name: NAME[d.machine] || d.machine, on: null, age: null });
  return out.map(m => ({ ...m, sent: deliveries.filter(d => d.machine === m.key) }));
}

/** @param {any} c the latest restart of the server */
function restartLine(c) {
  if (!c) return '';
  const kind = c.state === 'done' ? 'ok' : c.state === 'failed' || c.state === 'expired' ? 'err' : 'warn';
  const text = t(c.state, { t: at(c.finished_at || c.created_at) }) + (c.detail && c.state !== 'done' ? ' ' + c.detail : '');
  return `<p class="small" id="srv-cmd"><span class="pill ${kind}">${esc(text)}</span></p>`;
}

/**
 * @param {HTMLElement} box @param {(path: string, body?: any) => Promise<any>} api @param {(msg: string) => void} toast
 */
export async function drawServers(box, api, toast) {
  let me = null, hb = null, err = '';
  const load = async () => {
    const [a, b] = await Promise.allSettled([api('/api/admin/machine'), workerApi() ? api('/admin/api/heartbeat') : Promise.resolve(null)]);
    if (a.status === 'fulfilled') me = a.value; else if (!me) throw a.reason;
    if (b.status === 'fulfilled') { hb = b.value; err = ''; } else err = b.reason.message;
  };
  const draw = () => {
    const machines = (hb && hb.machines) || [], active = machines.find(m => m.role === 'active');
    const c = active && active.command, busy = !!c && (c.state === 'queued' || c.state === 'running');
    const now = Date.now() / 1000, rows = processing(machines, me.deliveries || []);
    setHTML(box, `<section class="card" id="srv"><h2>${esc(t('server'))} ${pill(!active || active.on ? 'ok' : 'warn', !active || active.on ? t('on') : t('silent'))}</h2>
      <p class="small mute">${esc(t('serverHelp'))}</p>
      <dl class="srv-dl"><dt>${esc(t('version'))}</dt><dd>${esc(me.app_version)}</dd><dt>${esc(t('data'))}</dt><dd>${esc(dataName(me))}</dd>
        <dt>${esc(t('since'))}</dt><dd>${esc(me.started ? at(me.started) : '—')}</dd></dl>
      ${active ? `<div class="row"><button type="button" class="btn" id="srv-restart"${busy ? ' disabled' : ''}>${esc(t('restart'))}</button></div><p class="small mute">${esc(t('restartHelp'))}</p>${restartLine(c)}`
        : `<p class="small mute">${esc(err ? t('noStatus', { e: err }) : t('noWorker'))}</p>`}</section>
      <section class="card" id="proc"><h2>${esc(t('proc'))}</h2><p class="small mute">${esc(t('procHelp'))}</p>
      ${rows.map(m => `<div class="proc" data-m="${esc(m.key)}"><p><b>${esc(m.name)}</b> ${m.on === null ? '' : m.on ? pill('ok', t('online')) : pill('', t('offline'))}
        ${m.on === false && m.age != null ? `<span class="small mute">${esc(t('seen', { t: ago(m.age) }))}</span>` : ''}</p>
        <p class="small">${esc(t('sent'))}: ${m.sent.length ? m.sent.map(d => `<b>${esc(ago(now - d.at))}</b> <span class="mute">(${esc(d.what === 'books' ? t('books') : t('small'))}, ${esc(at(d.at))})</span>`).join('; ') : `<span class="mute">${esc(t('never'))}</span>`}</p></div>`).join('')
        || `<p class="mute">${esc(t('none'))}</p>`}</section>`);
    const b = /** @type {HTMLButtonElement | null} */ (box.querySelector('#srv-restart'));
    if (b && active) b.onclick = async () => {
      if (!confirm(t('ask'))) return;
      b.disabled = true;
      try { await api('/admin/api/restart', { machine: active.name }); toast(t('asked')); }
      catch (e) { toast(!e.message || e.message === 'Conflict' ? t('pending') : e.message); }
      refresh();
    };
    return busy;
  };
  /** while the page is on screen: every 30 s, every 8 s while a restart runs (the site does not answer then: keep the last view) */
  const refresh = async () => {
    if (!box.isConnected || !box.querySelector('#srv')) return;
    let busy = false;
    try { await load(); } catch { busy = true; }
    if (!box.isConnected || !box.querySelector('#srv')) return;
    busy = draw() || busy;
    clearTimeout(T); T = setTimeout(refresh, busy ? 8000 : 30000);
  };
  await load();
  const busy = draw();
  clearTimeout(T); T = setTimeout(refresh, busy ? 8000 : 30000);
}
let T = /** @type {any} */ (0);
