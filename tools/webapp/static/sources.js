/* ---------- Library sources (P5.11) ----------
   The owner's OneDrive library as a folder tree: size, file count and a bar of file statuses per
   folder; drill down to the files with their status; filter by status. Read only. The data is
   build/sources/onedrive_map.json in the data release (tools/corpus/onedrive_map.py). */
import { api } from './api.js';
import { esc, view } from './dom.js';
import { tr } from './i18n.js';
import { mountSummary } from './pipeline.js';
import { STATE } from './state.js';

import { setHTML } from './html.js';
export const STATUSES = ['done', 'in_progress', 'skipped', 'triage', 'candidate', 'not_started'];
/** @type {Record<string, string>} */
const LABEL = { done: 'In the library', in_progress: 'In progress', skipped: 'Skipped (other copy)',
  triage: 'Triaged', candidate: 'Candidate', not_started: 'Not started' };

/** @param {number} n */
export function size(n) {
  if (n >= 1e9) return (n / 1e9).toFixed(1) + ' GB';
  if (n >= 1e6) return (n / 1e6).toFixed(1) + ' MB';
  return Math.max(1, Math.round(n / 1e3)) + ' KB';
}

/** @param {string} path @param {string} status */
function href(path, status) {
  const q = new URLSearchParams();
  if (path) q.set('path', path);
  if (status) q.set('status', status);
  const s = q.toString();
  return '#/sources' + (s ? '?' + s : '');
}

/** a stacked bar of status counts @param {Record<string, number>} st @param {number} total */
export function bar(st, total) {
  const segs = STATUSES.filter(k => st[k]).map(k =>
    `<span class="sb-seg sb-${k}" style="flex-grow:${st[k]}" title="${esc(tr(LABEL[k]))}: ${st[k]}"></span>`).join('');
  return `<span class="sb" role="img" aria-label="${esc(STATUSES.filter(k => st[k]).map(k => `${tr(LABEL[k])} ${st[k]}`).join(', '))}" data-total="${total}">${segs}</span>`;
}

/** @param {{path?: string, status?: string}} params */
export async function Sources(params = {}) {
  const path = params.path || '';
  const status = params.status || '';
  setHTML(view, `<div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div>`);
  let d;
  try { d = await api('/api/sources', { path, status }); } catch (e) { setHTML(view, `<div class="card empty err">${esc(e.message)}</div>`); return; }
  if (!d.available) { setHTML(view, `<h1 class="page-h">${tr('Library sources')}</h1><div id="pl-sum" class="pl-sum-w"></div><div class="card empty">${tr('This data release has no library map yet.')}</div>`); mountSummary(/** @type {HTMLElement} */ (view.querySelector('#pl-sum'))); return; }
  const parts = path ? path.split('/') : [];
  const crumbs = d.crumbs.map((c, i) => i === d.crumbs.length - 1 ? `<span>${esc(c)}</span>`
    : `<a href="${esc(href(parts.slice(0, i).join('/'), status))}">${esc(c)}</a>`).join(' <span class="mute">/</span> ');
  const n = d.node;
  const legend = STATUSES.map(k => {
    const c = n.status[k] || 0;
    const on = status === k;
    return `<a class="src-f${on ? ' on' : ''}" href="${esc(href(path, on ? '' : k))}" aria-pressed="${on}" data-st="${k}"><span class="sb-dot sb-${k}"></span>${esc(tr(LABEL[k]))} <span class="tab mute">${c}</span></a>`;
  }).join('');
  const dirs = d.dirs.map(c => `<tr class="src-dir"><td><a href="${esc(href(parts.concat(c.name).join('/'), status))}">📁 ${esc(c.name)}</a></td>
    <td class="tab num">${size(c.size)}</td><td class="tab num">${c.count}</td><td class="src-barc">${bar(c.status, c.count)}</td></tr>`).join('');
  const files = d.files.map(f => `<tr class="src-file"><td><span class="src-fn">${esc(f.name)}</span>${f.cloud ? ` <span class="chip" title="${esc(tr('Not downloaded on the Mac (cloud only)'))}">☁</span>` : ''}</td>
    <td class="tab num">${size(f.size)}</td><td class="tab num mute">${esc(f.mtime)}</td><td><span class="chip src-st sb-t-${esc(f.status)}">${esc(tr(LABEL[f.status] || f.status))}</span></td></tr>`).join('');
  setHTML(view, `
  <h1 class="page-h">${tr('Library sources')}</h1>
  <p class="mute small">${STATE.status && STATE.status.books ? `<b>${tr('{n} books in the library', { n: STATE.status.books })}</b> · ` : ''}${tr('The OneDrive library, surveyed {d} without downloading anything. Status: whether each file is in Biblica yet.', { d: esc(d.survey_date || '') })}</p>
  <div id="pl-sum" class="pl-sum-w"></div>
  <section class="card src">
    <div class="src-crumbs">${crumbs}</div>
    <div class="src-head"><b>${size(n.size)}</b> · ${tr('{n} files', { n: n.count })} · ${tr('{n} folders', { n: n.dirs })}</div>
    <div class="src-bar">${bar(n.status, n.count)}</div>
    <div class="src-legend" role="group" aria-label="${esc(tr('Filter by status'))}">${legend}</div>
    <table class="src-t">
      <thead><tr><th>${tr('Name')}</th><th class="num">${tr('Size')}</th><th class="num">${tr('Files · date')}</th><th>${tr('Status')}</th></tr></thead>
      <tbody>${dirs}${files}</tbody>
    </table>
    ${!dirs && !files ? `<div class="empty mute">${tr('Nothing here with this status.')}</div>` : ''}
    ${d.files_truncated ? `<div class="small mute">${tr('Showing {a} of {b} files.', { a: d.files.length, b: d.files_total })}</div>` : ''}
  </section>`);
  mountSummary(/** @type {HTMLElement} */ (view.querySelector('#pl-sum')));   // P4.40 live pipeline status, drawn when it arrives
}
