/* Ask Biblica panel: the answer's markdown, drawn safely (everything is escaped first). */
import { t } from './strings.js';
import { $$, esc, toast } from '../dom.js';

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
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, '$1<em>$2</em>')
    .replace(/(^|[^_\w])_([^_\n]+)_(?!\w)/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return out.replace(/\u0000(\d+)\u0000/g, (_, i) => chips[+i]);
}
export function md(src) {
  const lines = String(src || '').replace(/\r/g, '').split('\n');
  let html = '', para = [], list = null, quote = [], code = null;
  const flushPara = () => { if (para.length) { html += `<p>${para.map(inline).join('<br>')}</p>`; para = []; } };
  const flushList = () => { if (list) { html += `<${list.tag}>${list.items.map(i => `<li>${inline(i)}</li>`).join('')}</${list.tag}>`; list = null; } };
  const flushQuote = () => { if (quote.length) { html += `<blockquote>${md(quote.join('\n'))}</blockquote>`; quote = []; } };
  const flush = () => { flushPara(); flushList(); flushQuote(); };
  for (const ln of lines) {
    if (code !== null) {
      if (/^```/.test(ln)) { html += `<pre><code>${esc(code.join('\n'))}</code></pre>`; code = null; } else code.push(ln);
      continue;
    }
    if (/^```/.test(ln)) { flush(); code = []; continue; }
    let m;
    if ((m = ln.match(/^>\s?(.*)$/))) { flushPara(); flushList(); quote.push(m[1]); continue; }
    flushQuote();
    if ((m = ln.match(/^(#{1,4})\s+(.*)$/))) { flush(); const n = Math.min(4, m[1].length + 1); html += `<h${n}>${inline(m[2])}</h${n}>`; continue; }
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
export const plain = s => String(s || '').replace(/\[((?:[^\[\]\n]|\[[^\[\]\n]{0,40}\])+)\]\(biblica:[^)]*\)/g, '[$1]');
/* P8.3h: copy an answer with its formatting (headings, bold, lists, quotes) for Word or Docs,
   not as markdown; citation chips become plain text; the plain-text copy has no markdown marks */
export async function copyAnswer(src) {
  const box = document.createElement('div');
  box.innerHTML = md(src);
  $$('.cite-chip', box).forEach(c => c.replaceWith(document.createTextNode(c.textContent)));
  $$('[class]', box).forEach(e => e.removeAttribute('class'));
  const html = box.innerHTML;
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
