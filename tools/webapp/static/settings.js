/* ---------- Settings (P8.3b) ---------- */
import { api, apiPost } from './api.js';
import { $, esc, toast, view } from './dom.js';
import { tr } from './i18n.js';
import { ME, STATE } from './state.js';
import { mb } from './text.js';
import { drawAi } from './settings_ai.js';
import { LS_NOSAVE, S as CHAT, save } from './chat/store.js';

import { setHTML } from './html.js';
export async function Settings(params = {}) {
  setHTML(view, `<div class="card empty"><span class="spinner"></span>${tr('Loading settings…')}</div>`);
  if (STATE.status && STATE.status.public && !(ME.enforce && ME.role === 'admin')) { setHTML(view, `<h1 class="page-h">${tr('Settings')}</h1>${historyCard()}<div class="card empty">${tr('The other settings are available only to an administrator.')}</div>`); wireHistory(); return; }
  let s;
  const at = location.hash;
  try { s = await api('/api/settings'); } catch (e) { if (location.hash !== at) return; setHTML(view, `<div class="card empty err">${esc(e.message)}</div>`); return; }
  if (location.hash !== at) return;                          // another page is on screen by now: do not draw over it
  const c = s.cache;
  setHTML(view, `
  <h1 class="page-h">${tr('Settings')}</h1>
  <section class="card settings" id="st-ai"><h2>${tr('AI')}</h2><div class="small mute"><span class="spinner"></span>${tr('Loading…')}</div></section>
  <section class="card settings">
    <h2>${tr('PDF source')}</h2>
    <p class="st-desc">${tr("The Reader shows the original PDF page. It reads the PDF from the local book folders when they are on this server{found}{off}, otherwise from <b>one shared OneDrive or SharePoint folder</b>. Paste the folder's link, shared as <i>Anyone with the link can view</i>. A book is fetched only when you open it.", { found: s.local_folders.length ? ` (${tr('found:')} ${s.local_folders.map(esc).join(', ')})` : ` (${tr('none found')})`, off: s.local_disabled ? `, <b>${tr('switched off by BIBLICA_NO_LOCAL_PDFS')}</b>` : '' })}</p>
    <label class="label" for="st-link">${tr('Folder link')}</label>
    <div class="row"><input type="text" id="st-link" autocomplete="off" spellcheck="false" placeholder="${s.link_set ? tr('Saved: {l} (paste a new link to replace it)', { l: esc(s.link_masked) }) : 'https://<tenant>-my.sharepoint.com/:f:/g/personal/…'}">
      <button class="btn" id="st-test">${tr('Test')}</button><button class="btn primary" id="st-save">${tr('Save')}</button>${s.link_set ? `<button class="btn" id="st-clear">${tr('Remove link')}</button>` : ''}</div>
    <div class="st-foot">${tr('The link gives access to the folder: it is kept only in {f} on this server, never in the repo or the logs.', { f: esc(s.config) })}</div>
    <label class="label" for="st-mode">${tr('Use')}</label>
    <select id="st-mode">
      <option value="auto" ${s.mode === 'auto' ? 'selected' : ''}>${tr('Local book folders first, then the shared folder')}</option>
      <option value="remote" ${s.mode === 'remote' ? 'selected' : ''}>${tr('The shared folder only (test)')}</option>
      <option value="local" ${s.mode === 'local' ? 'selected' : ''}>${tr('Local book folders only')}</option>
    </select>
    <div id="st-out">${s.folder && s.folder.files != null ? folderSummary(s.folder) : ''}${s.last_error ? `<div class="err small">${tr('Last error:')} ${esc(s.last_error)}</div>` : ''}</div>
  </section>
  <section class="card settings">
    <h2>${tr('PDF cache')}</h2>
    <p class="st-desc">${tr('Books below {n} MB are downloaded whole once; bigger books are read in parts (HTTP Range) as you turn the pages. The least recently used books are removed above the cap.', { n: esc(s.whole_max_mb) })}</p>
    <dl class="meta-list"><dt>${tr('Folder')}</dt><dd class="small">${esc(c.dir)}</dd><dt>${tr('Used')}</dt><dd>${tr('{a} of {b} GB', { a: mb(c.bytes), b: (c.cap_bytes / 1e9).toFixed(1) })} · ${tr('{n} books', { n: esc(c.books) })}</dd></dl>
    <label class="label" for="st-cap">${tr('Cap (GB)')}</label>
    <div class="row"><input type="number" id="st-cap" min="0.5" max="500" step="0.5" value="${(c.cap_bytes / 1e9).toFixed(1)}"><button class="btn" id="st-capsave">${tr('Save cap')}</button></div>
  </section>
  ${historyCard()}
  <section class="card settings" id="st-update"><h2>${tr('Updates')}</h2><div class="small mute"><span class="spinner"></span>${tr('Loading…')}</div></section>`);
  wireHistory();
  drawUpdates();
  drawAi(params.s === 'ai');                 // P8.3p: #/settings?s=ai opens on this section
  const out = $('#st-out');
  const busy = (b, msg) => { for (const id of ['st-test', 'st-save']) $('#' + id).disabled = b; if (msg) setHTML(out, msg); };
  $('#st-test').onclick = async () => {
    busy(true, '<div class="small"><span class="spinner"></span>' + tr('Opening the link and listing the folder…') + '</div>');
    try { const j = await apiPost('/api/settings/test', { link: $('#st-link').value.trim() }); setHTML(out, folderSummary(j)); }
    catch (e) { setHTML(out, `<div class="err small">${esc(e.message)}</div>`); }
    busy(false);
  };
  $('#st-save').onclick = async () => {
    const body = { mode: $('#st-mode').value }; const v = $('#st-link').value.trim(); if (v) body.link = v;
    busy(true);
    try { await apiPost('/api/settings', body); toast(tr('Settings saved')); Settings(); }
    catch (e) { setHTML(out, `<div class="err small">${esc(e.message)}</div>`); busy(false); }
  };
  $('#st-mode').onchange = () => $('#st-save').click();
  if ($('#st-clear')) $('#st-clear').onclick = async () => { await apiPost('/api/settings', { link: '' }); toast(tr('Link removed')); Settings(); };
  $('#st-capsave').onclick = async () => {
    try { await apiPost('/api/settings', { cache_gb: parseFloat($('#st-cap').value) }); toast(tr('Cap saved')); Settings(); }
    catch (e) { toast(e.message); }
  };
}
/* P8.3s: Biblica AI's history: the note and the opt-out live here, not under the question box */
function historyCard() {
  return `<section class="card settings" id="st-hist"><h2>${tr('Biblica AI history')}</h2>
    <p class="st-desc" id="st-hist-note">${tr(CHAT.nosave ? 'History is off in this browser: new questions are not saved and cannot get feedback.' : 'Conversations are saved on the Biblica server to improve the app.')}</p>
    <label class="ck st-nosave"><input type="checkbox" id="st-nosave"${CHAT.nosave ? ' checked' : ''}> ${tr('Do not save my history')}</label></section>`;
}
function wireHistory() {
  const c = /** @type {HTMLInputElement | null} */ ($('#st-nosave')); if (!c) return;
  c.onchange = () => {
    CHAT.nosave = c.checked; save(LS_NOSAVE, CHAT.nosave);
    $('#st-hist-note').textContent = tr(CHAT.nosave ? 'History is off in this browser: new questions are not saved and cannot get feedback.' : 'Conversations are saved on the Biblica server to improve the app.');
  };
}
export function folderSummary(f) {
  const ok = f.matched > 0;
  return `<div class="st-sum ${ok ? 'ok' : 'warn'}">
    <div><b>${ok ? tr('The link works.') : tr('The link opened, but no PDF matches a library book.')}</b> ${f.link_masked ? esc(f.link_masked) + ' · ' : ''}${tr('listed in {s} s', { s: esc(f.list_s) })}${f.listed_at ? ' (' + esc(f.listed_at) + ')' : ''}</div>
    <table class="st-tab"><tr><td>${tr('Files')}</td><td>${tr('{n} ({p} PDFs) in {f} subfolders', { n: esc(f.files), p: esc(f.pdfs), f: esc(f.folders) })}</td></tr>
    <tr><td>${tr('Matched to library books')}</td><td>${esc(f.matched)}${f.by_name ? ` (${tr('{n} by file name only', { n: esc(f.by_name) })})` : ''}</td></tr>
    <tr><td>${tr('Library books not in the folder')}</td><td>${esc(f.missing)}</td></tr>
    <tr><td>${tr('PDFs not in the library')}</td><td>${esc(f.unmatched)}${f.complete === false ? ' ' + tr('so far') : ''}</td></tr>
    <tr><td>${tr('Same name, different size')}</td><td>${esc(f.size_mismatch)}</td></tr></table>
    ${f.complete === false ? `<div class="small mute">${tr('Listing stopped once every library book was found ({n} folders listed, commentary folders first); the rest of the folder was not read.', { n: esc(f.listed) })}</div>` : ''}
    ${(f.unmatched_sample || []).length ? `<details><summary class="small">${tr('PDFs not in the library')}</summary><ul class="small">${f.unmatched_sample.map(x => `<li>${esc(x)}</li>`).join('')}</ul></details>` : ''}
  </div>`;
}

/** P8.5e: versions, the updater's state and history, and the "Check for updates" button. */
async function drawUpdates() {
  const box = $('#st-update'); if (!box) return;
  let u;
  try { u = await api('/api/update'); } catch (e) { setHTML(box, `<h2>${tr('Updates')}</h2><div class="err small">${esc(e.message)}</div>`); return; }
  const up = u.updater || {};
  const none = !up.state || up.state === 'none';
  const hist = (up.history || []).slice(-5).reverse();
  setHTML(box, `<h2>${tr('Updates')}</h2>
    <dl class="meta-list"><dt>${tr('App version')}</dt><dd>${esc(u.app_version)}</dd><dt>${tr('Data version')}</dt><dd>${esc(u.data_version || '—')}</dd>
    <dt>${tr('Updater')}</dt><dd>${none ? tr('not installed on this machine') : esc(tr(up.state))}${up.last_check ? ` · ${tr('last check {t}', { t: esc(new Date(up.last_check).toLocaleString()) })}` : ''}</dd></dl>
    ${hist.length ? `<ul class="small update-hist">${hist.map(h => `<li class="${h.result === 'applied' ? 'ok' : h.result === 'error' || h.result === 'refused' || h.result === 'rolled_back' ? 'err' : ''}">${esc(new Date(h.at).toLocaleString())}: ${esc(h.message_vi || h.result)}</li>`).join('')}</ul>` : ''}
    <div class="row"><button class="btn primary" id="st-upcheck" ${none ? 'disabled' : ''}>${tr('Check for updates')}</button></div>
    <div class="small mute" id="st-upout">${u.check_requested_at ? tr('Last request: {t}', { t: esc(new Date(u.check_requested_at).toLocaleString()) }) : ''}</div>`);
  const b = $('#st-upcheck');
  if (b) b.onclick = async () => {
    b.disabled = true;
    try {
      const j = await apiPost('/api/update/check', {});
      $('#st-upout').textContent = j.recorded ? tr('Asked: the updater checks within a few seconds.') : (j.note || j.error || '');
      setTimeout(drawUpdates, 8000);
    } catch (e) { $('#st-upout').textContent = e.message; b.disabled = false; }
  };
}
