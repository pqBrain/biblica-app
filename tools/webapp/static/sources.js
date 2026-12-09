/* ---------- Library sources, "Nguồn sách" (P5.11, P8.20) ----------
   The one page for the books: the OCR status of every book as a folder tree with its priority
   (ocrtree.js, from the always-on admin), the live OCR pipeline (pipeline.js: summary card, detail
   folded at the end; the old #/pipeline page opens it), and the owner's OneDrive library as a folder
   tree: size, file count and a bar of file statuses per folder; drill down to the files with their
   status; filter by status. The map is build/sources/onedrive_map.json in the data release
   (tools/corpus/onedrive_map.py). */
import { api } from './api.js';
import { esc, view } from './dom.js';
import { tr } from './i18n.js';
import { mountOcr } from './ocrtree.js';
import { mountDetail, mountSummary } from './pipeline.js';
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

let hooked = false;
/** @param {{path?: string, status?: string, pipeline?: string}} params */
export async function Sources(params = {}) {
  const path = params.path || '';
  const status = params.status || '';
  setHTML(view, `
  <h1 class="page-h">${tr('Library sources')}</h1>
  <p class="mute small">${STATE.status && STATE.status.books ? `<b>${tr('{n} books in the library', { n: STATE.status.books })}</b> · ` : ''}${tr('Every book: its OCR status and priority by folder, the OCR pipeline, and the OneDrive library.')}</p>
  <div id="ot-sum"></div>
  <div id="pl-sum" class="pl-sum-w"></div>
  <div id="ot-tree"></div>
  <div id="src-map"><div class="card empty"><span class="spinner"></span>${tr('Loading…')}</div></div>
  <details class="card pl-det" id="pl-det"${params.pipeline ? ' open' : ''}><summary><b>${tr('OCR pipeline details')}</b> <span class="small mute">${tr('Kaggle batches, the GitHub runner, the Mac, engines, recent events')}</span></summary><div id="pl-detail"></div></details>`);
  const q = (/** @type {string} */ s) => /** @type {HTMLElement} */ (view.querySelector(s));
  const det = /** @type {HTMLDetailsElement} */ (q('#pl-det'));
  let detOn = false;
  const openDetail = () => { if (!detOn) { detOn = true; mountDetail(q('#pl-detail')); } };
  det.addEventListener('toggle', () => { if (det.open) openDetail(); });
  if (!hooked) {
    hooked = true;
    // the summary card's "Details" opens the folded detail on this page instead of changing the page
    view.addEventListener('click', e => {
      const a = /** @type {HTMLElement} */ (e.target).closest('[data-pl-open]');
      const d = /** @type {HTMLDetailsElement | null} */ (view.querySelector('#pl-det'));
      if (!a || !d) return;
      e.preventDefault(); d.open = true; d.scrollIntoView({ block: 'start' });
    });
  }
  if (params.pipeline) { openDetail(); requestAnimationFrame(() => det.scrollIntoView({ block: 'start' })); }
  mountOcr(q('#ot-sum'), q('#ot-tree'));          // P8.20 OCR status per book (the Worker's API; a note without it)
  mountSummary(q('#pl-sum'));                     // P4.40 live pipeline status, drawn when it arrives
  await drawMap(q('#src-map'), path, status);
}

/** the OneDrive library map @param {HTMLElement} el @param {string} path @param {string} status */
async function drawMap(el, path, status) {
  let d;
  try { d = await api('/api/sources', { path, status }); } catch (e) { setHTML(el, `<div class="card empty err">${esc(e.message)}</div>`); return; }
  if (!el.isConnected) return;
  if (!d.available) { setHTML(el, `<div class="card empty">${tr('This data release has no library map yet.')}</div>`); return; }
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
  setHTML(el, `
  <section class="card src">
    <div class="pl-card-h"><h2 class="pl-h2">${tr('OneDrive library')}</h2></div>
    <p class="mute small">${tr('The OneDrive library, surveyed {d} without downloading anything. Status: whether each file is in Biblica yet.', { d: esc(d.survey_date || '') })}</p>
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
}
