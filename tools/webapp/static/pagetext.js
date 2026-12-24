/* A page's markdown (book JSON / library) as HTML blocks, for the Text drawer and text readers. */

/* markdown of one page -> HTML blocks; the block that best matches `hl` gets class hl */
import { esc } from './dom.js';
import { tr } from './i18n.js';
import { STATE } from './state.js';
import { highlight, overlap, words } from './text.js';

export function renderPage(md, hl, r) {
  const lines = String(md || '').split('\n');
  const blocks = []; let cur = null, kind = null, tagText = '';
  const flush = () => { if (cur && cur.length) blocks.push({ kind: kind || 'body', text: cur.join('\n'), tag: tagText }); cur = null; kind = null; tagText = ''; };
  for (const line of lines) {
    const mk = line.match(/^<!-- ([a-z_]+)(?: "(.*)")?.*-->$/);
    if (mk && !line.startsWith('<!-- p.')) { flush(); kind = mk[1]; tagText = mk[2] || ''; if (kind === 'running_header' && tagText) { blocks.push({ kind, text: tagText.replace(/\\u002d/g, '-') }); kind = null; tagText = ''; } continue; }
    if (line.startsWith('<!--')) continue;
    if (!line.trim()) { flush(); continue; }
    if (!cur) cur = [];
    cur.push(line);
  }
  flush();
  if (!blocks.length) return `<p class="mute">${tr('This page has no text (blank page, image, or not read yet).')}</p>`;
  const want = new Set(words(hl || ''));
  let best = -1, bestSc = 0;
  if (want.size) blocks.forEach((b, i) => { const sc = overlap(words(b.text), want); if (sc > bestSc) { bestSc = sc; best = i; } });
  if (bestSc < 0.2) best = -1;
  const q = STATE.search?.r?.text_query || '';
  // a whole passage (an MCP link): every block that is part of it (server.py inside())
  const part = b => { const s = new Set(words(b.text)); return want.size >= 30 && s.size >= 6 && [...s].filter(w => want.has(w)).length >= 0.8 * s.size; };
  return blocks.map((b, i) => blockHtml(b, i === best || part(b), q)).join('');
}

export function inline(s, q) {
  let h = highlight(s, q);
  h = h.replace(/\[\^([^\]\s]+)\]/g, (_, id) => `<sup class="fc">${esc(id.replace(/^p\d+-/, ''))}</sup>`)
       .replace(/(^|\s)\[(\d{1,3})\](?=\s|$)/g, '$1<sup class="v">$2</sup>')
       .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/(^|[\s(])\*([^*\s][^*]*?)\*(?=[\s).,;:]|$)/g, '$1<i>$2</i>');
  return h;
}
export const TAG = { scripture_quote: 'Quoted scripture', footnote: 'Footnote', pericope_heading: 'Pericope', bibliography: 'Bibliography', index: 'Index', toc: 'Contents', caption: 'Caption', table: 'Table' };
export function blockHtml(b, isHl, q) {
  const cls = `blk ${b.kind}${isHl ? ' hl' : ''}`;
  let t = b.text;
  const hm = t.match(/^(#{1,6})\s+(.*)$/s);
  if (hm) return `<h3 class="${cls} heading">${inline(hm[2], q)}</h3>`;
  if (b.kind === 'running_header') return `<div class="${cls}">${esc(t)}</div>`;
  const fn = t.match(/^\[\^([^\]]+)\]:\s*(.*)$/s);
  if (fn) return `<div class="${cls} fn"><sup class="fc">${esc(fn[1].replace(/^p\d+-/, ''))}</sup> ${inline(fn[2], q).replace(/\n/g, ' ')}</div>`;
  const tag = TAG[b.kind] && b.kind !== 'pericope_heading' ? `<span class="tag">${tr(TAG[b.kind])}</span>` : '';
  if (b.kind === 'pericope_heading') return `<h3 class="${cls} heading">${inline(t.replace(/^#+\s*/, ''), q)}</h3>`;
  if (b.kind === 'table') return `<div class="${cls}">${tag}${inline(t, q)}</div>`;
  return `<div class="${cls}">${tag}${inline(t, q).replace(/\n/g, ' ')}</div>`;
}
