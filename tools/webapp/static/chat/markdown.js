/* Biblica AI panel: the answer's markdown, drawn safely (everything is escaped first). */
import { t } from './strings.js';
import { $$, esc, toast } from '../dom.js';

import { readHTML, setHTML } from '../html.js';
/* ---------- markdown (safe: everything is escaped first) ---------- */
export const CITE = /\[((?:[^\[\]\n]|\[[^\[\]\n]{0,40}\]){1,200})\]\(biblica:([^\s@()"]+)@(line=)?(\d+)(?:\s+&quot;(.*?)&quot;)?\)/g;
export function inline(s) {
  let out = esc(s);
  const chips = [];
  out = out.replace(CITE, (_, label, book, isLine, n, quote) => {
    chips.push(`<a href="#" class="cite-chip" data-book="${book}" data-${isLine ? 'line' : 'pdf'}="${n}" data-hl="${quote || ''}" title="${quote ? '“' + quote + '”' : ''}">${label}</a>`);
    return `\u0000${chips.length - 1}\u0000`;
  });
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*((?:[^*]|\*[^*\n]+\*)+?)\*\*/g, '<strong>$1</strong>')   // may hold *italics*
    .replace(/~~([^~\n]+)~~/g, '<del>$1</del>')
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, '$1<em>$2</em>')
    .replace(/(^|[^_\w])_([^_\n]+)_(?!\w)/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    // P8.9: a file Biblica AI made: a download button
    .replace(/\[([^\]]+)\]\(\/api\/chat\/file\?id=([A-Za-z0-9_-]{22})\)/g, '<a class="file-chip" href="/api/chat/file?id=$2" download><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3.5v9m0 0-3.5-3.5M10 12.5l3.5-3.5M4 15.5h12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>$1</a>');
  return out.replace(/\u0000(\d+)\u0000/g, (_, i) => chips[+i]);
}
const TSEP = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
/** the cells of a table row: the outer pipes dropped, split on the pipes not escaped */
function cells(/** @type {string} */ row) {
  return row.trim().replace(/^\|/, '').replace(/\|$/, '').split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, '|'));
}
export function md(src) {
  const lines = String(src || '').replace(/\r/g, '').split('\n');
  let html = '', para = [], list = null, quote = [], code = null, tbl = [];
  const flushPara = () => { if (para.length) { html += `<p>${para.map(inline).join('<br>')}</p>`; para = []; } };
  const flushList = () => { if (list) { html += `<${list.tag}>${list.items.map(i => `<li>${inline(i)}</li>`).join('')}</${list.tag}>`; list = null; } };
  const flushQuote = () => { if (quote.length) { html += `<blockquote>${md(quote.join('\n'))}</blockquote>`; quote = []; } };
  // P8.3s: GitHub tables (| a | b |, then |---|:--:|), scrolled sideways when too wide
  const flushTable = () => {
    if (!tbl.length) return;
    const rows = tbl; tbl = [];
    if (rows.length < 2 || !TSEP.test(rows[1])) { para.push(...rows); flushPara(); return; }
    const al = cells(rows[1]).map(c => /^:-+:$/.test(c) ? 'center' : /-:$/.test(c) ? 'right' : '');
    const td = (tag, c, i) => `<${tag}${al[i] ? ` style="text-align:${al[i]}"` : ''}>${inline(c)}</${tag}>`;
    html += `<div class="md-tbl"><table><thead><tr>${cells(rows[0]).map((c, i) => td('th', c, i)).join('')}</tr></thead><tbody>${rows.slice(2).map(r => `<tr>${cells(r).map((c, i) => td('td', c, i)).join('')}</tr>`).join('')}</tbody></table></div>`;
  };
  const flush = () => { flushPara(); flushList(); flushQuote(); flushTable(); };
  for (const ln of lines) {
    if (code !== null) {
      if (/^```/.test(ln)) { html += `<pre><code>${esc(code.join('\n'))}</code></pre>`; code = null; } else code.push(ln);
      continue;
    }
    if (/^```/.test(ln)) { flush(); code = []; continue; }
    if (/^\s*\|.*\|\s*$/.test(ln)) { flushPara(); flushList(); flushQuote(); tbl.push(ln); continue; }
    flushTable();
    let m;
    if ((m = ln.match(/^>\s?(.*)$/))) { flushPara(); flushList(); quote.push(m[1]); continue; }
    flushQuote();
    if ((m = ln.match(/^(#{1,6})\s+(.*)$/))) { flush(); const n = Math.min(5, m[1].length + 1); html += `<h${n}>${inline(m[2])}</h${n}>`; continue; }
    if (/^\s*([-*_])\s*\1\s*\1[\s\-*_]*$/.test(ln)) { flush(); html += '<hr>'; continue; }
    if ((m = ln.match(/^\s*[-*•]\s+(.*)$/))) { flushPara(); if (!list || list.tag !== 'ul') { flushList(); list = { tag: 'ul', items: [] }; } list.items.push(m[1]); continue; }
    if ((m = ln.match(/^\s*\d+[.)]\s+(.*)$/))) { flushPara(); if (!list || list.tag !== 'ol') { flushList(); list = { tag: 'ol', items: [] }; } list.items.push(m[1]); continue; }
    if (!ln.trim()) { flush(); continue; }
    if (list && /^\s{2,}\S/.test(ln)) { list.items[list.items.length - 1] += ' ' + ln.trim(); continue; }
    flushList(); para.push(ln);
  }
  if (code !== null) html += `<pre><code>${esc(code.join('\n'))}</code></pre>`;
  flush();
  return html;
}
/** P8.8: the follow-up questions the model puts at the end (lines starting with `?> `), apart
    from the answer; a line still being typed (`?` or `?>` alone) is hidden too */
export function splitUps(/** @type {string} */ src) {
  const ups = [], body = [];
  for (const ln of String(src || '').split('\n')) {
    const m = ln.match(/^\s*\?>\s*(.*)$/);
    if (m) { if (m[1].trim()) ups.push(m[1].trim().slice(0, 300)); } else body.push(ln);
  }
  while (body.length && /^\s*\??\s*$/.test(body[body.length - 1])) body.pop();
  return { body: body.join('\n'), ups: ups.slice(0, 4) };
}
export const plain = s => String(s || '').replace(/\[((?:[^\[\]\n]|\[[^\[\]\n]{0,40}\])+)\]\(biblica:[^)]*\)/g, '[$1]');
/* P8.3h: copy an answer with its formatting (headings, bold, lists, quotes) for Word or Docs,
   not as markdown; citation chips become plain text; the plain-text copy has no markdown marks */
export async function copyAnswer(src) {
  const box = document.createElement('div');
  setHTML(box, md(splitUps(src).body));
  $$('.cite-chip', box).forEach(c => c.replaceWith(document.createTextNode(c.textContent)));
  $$('[class]', box).forEach(e => e.removeAttribute('class'));
  const html = readHTML(box);
  box.style.cssText = 'position:fixed;left:-9999px;top:0;white-space:normal';
  document.body.appendChild(box);
  const text = box.innerText.replace(/\n{3,}/g, '\n\n').trim();
  try {
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      await navigator.clipboard.write([new ClipboardItem({ 'text/html': new Blob([html], { type: 'text/html' }), 'text/plain': new Blob([text], { type: 'text/plain' }) })]);
    } else {
      const sel = window.getSelection(), r = document.createRange();
      r.selectNodeContents(box); sel.removeAllRanges(); sel.addRange(r);
      document.execCommand('copy'); sel.removeAllRanges();
    }
    toast(t('copied'));
  } catch { toast('Copy failed'); }
  finally { box.remove(); }
}
