/* ---------- error report (feature 12) ---------- */
import { apiPost } from './api.js';
import { $, $$, esc, toast } from './dom.js';
import { tr } from './i18n.js';
import { toggleChat } from './layout.js';
import { showDrawer } from './reader.js';
import { overlap, words } from './text.js';

export const REPORT_KINDS = [['wrong_word', 'Wrong word or accent'], ['missing_verse_number', 'Verse number missing'], ['wrong_order', 'Wrong reading order'], ['wrong_type', 'Wrong type (footnote, heading, quote…)'], ['other', 'Other']];
export const REPORT = { ctx: null, target: { selected: '', block_id: null }, chatText: '' };
export function reportCard() {
  return `<div class="card report" id="report">
    <div class="label" style="color:var(--err)">${tr('Report a text error')}</div>
    <p class="small mute" id="rp-hint">${tr('Select words in the Text view, or tick “Show the blocks” in Book details and click one on the page, then report. Or report the whole page.')}</p>
    <form id="rp-form" hidden>
      <label class="small mute" for="rp-sel">${tr('Selected text')}</label>
      <div id="rp-sel" class="rp-sel serif"></div>
      <label class="small mute" for="rp-kind">${tr('What is wrong')}</label>
      <select id="rp-kind">${REPORT_KINDS.map(([k, l]) => `<option value="${k}">${esc(tr(l))}</option>`).join('')}</select>
      <label class="small mute" for="rp-corr">${tr('Correction (optional)')}</label>
      <input id="rp-corr" type="text" maxlength="500" placeholder="${tr('What the PDF says')}" class="serif">
      <label class="small mute" for="rp-note">${tr('Note (optional)')}</label>
      <textarea id="rp-note" rows="2" maxlength="500"></textarea>
      <div class="row"><button class="btn danger" type="submit" id="rp-send">${tr('Send report')}</button><button class="btn" type="button" id="rp-cancel">${tr('Cancel')}</button></div>
      <p class="small mute" style="margin:0">${tr('Saved on the server in {f}, with at most 200 characters of the selected text.', { f: '<code>feedback/user-reports.jsonl</code>' })}</p>
    </form>
    <button class="btn" type="button" id="rp-open">${tr('Report an error on this page')}</button>
  </div>`;
}
/* another page is on screen: the next report is about it (`r`: its read answer, when known) */
export function reportPage(/** @type {any} */ r, /** @type {number} */ pdf, /** @type {string | null | undefined} */ printed) {
  REPORT.r = r || null;
  Object.assign(REPORT.ctx, { pdf_page: pdf, printed_page: printed || null, route: r && r.geometry ? r.geometry.route : null });
  REPORT.target = { selected: '', block_id: null };
  if ($('#rp-open')) $('#rp-open').textContent = tr('Report an error on {pg}', { pg: printed ? tr('p.') + ' ' + printed : 'pdf ' + pdf });
}
/* the button by the words selected in the page's text (`gap` px under them) */
function offerAsk(gap = 6) {
  const fl = $('#rp-float'), text = $('#text'); if (!fl) return;
  const sel = window.getSelection(), t = (sel.toString() || '').replace(/\s+/g, ' ').trim();
  if (!t || !text || !sel.rangeCount || !text.contains(sel.anchorNode)) { fl.hidden = true; return; }
  REPORT.target = { selected: t.slice(0, 200), block_id: blockIdFor(sel.anchorNode) };
  REPORT.chatText = t.slice(0, 1500);
  if ($('#rp-form') && !$('#rp-form').hidden) REPORT.take();   // the open report takes the words
  const rc = sel.getRangeAt(0).getBoundingClientRect();
  fl.style.left = Math.max(8, Math.min(window.innerWidth - 170, rc.left)) + 'px';
  fl.style.top = Math.min(window.innerHeight - 40, rc.bottom + gap) + 'px';
  fl.hidden = false;
}
/* a long press on a touch screen selects words without any mouseup: there the selection itself
   is followed. The wait also lets a tap on the button arrive before it is hidden; the gap keeps
   it under the selection's drag handles. */
let selTimer = 0;
document.addEventListener('selectionchange', () => {
  if (!window.matchMedia('(pointer: coarse)').matches) return;
  clearTimeout(selTimer); selTimer = window.setTimeout(() => offerAsk(30), 300);
});
export function setupReport(r, ctx) {
  REPORT.ctx = ctx; REPORT.r = r; REPORT.target = { selected: '', block_id: null };
  const form = /** @type {HTMLFormElement} */ (/** @type {unknown} */ ($('#rp-form'))), fl = $('#rp-float');   // fl lives in index.html, outside the views
  fl.hidden = true;
  let of = { ...ctx, ...REPORT.target };              // what the open form is about: the strip can scroll on meanwhile
  REPORT.take = () => {
    of = { ...REPORT.ctx, ...REPORT.target };
    $('#rp-sel').textContent = REPORT.target.selected ? REPORT.target.selected : tr('(no text selected: the report is for the whole page)');
  };
  const open = () => {
    REPORT.take();
    form.hidden = false; $('#rp-open').hidden = true; $('#rp-hint').hidden = true; fl.hidden = true;
    showDrawer('report', true); $('#rp-kind').focus();
  };
  const close = () => { form.hidden = true; $('#rp-open').hidden = false; $('#rp-hint').hidden = false; form.reset(); };
  REPORT.open = open;
  $('#rp-open').onclick = () => {
    const sel = window.getSelection(), t = (sel.toString() || '').replace(/\s+/g, ' ').trim();
    if (t && sel.rangeCount && $('#text').contains(sel.anchorNode)) REPORT.target = { selected: t.slice(0, 200), block_id: blockIdFor(sel.anchorNode) };
    open();                                          // else: the block clicked on the PDF, or the whole page
  };
  $('#rp-cancel').onclick = close;
  fl.onmousedown = e => e.preventDefault();          // keep the selection
  // owner, 2026-12-07: the button by selected words asks Biblica AI about them (the report
  // stays in the ⋯ menu and the top bar's menu, and takes the same selection)
  fl.onclick = () => askAbout(REPORT.chatText || REPORT.target.selected);
  $('#text').addEventListener('mouseup', () => setTimeout(offerAsk, 0));
  form.onsubmit = async e => {
    e.preventDefault();
    const body = { ...of, kind: $('#rp-kind').value,
      correction: $('#rp-corr').value, note: $('#rp-note').value };
    $('#rp-send').disabled = true;
    try { const res = await apiPost('/api/report', body); toast(tr('Report saved in ') + res.saved_to); close(); }
    catch (err) { toast(tr('Report failed: ') + err.message); }
    finally { $('#rp-send').disabled = false; }
  };
}
/* open Biblica AI with the selected words quoted in its box, the cursor after them */
export function askAbout(/** @type {string} */ t) {
  const fl = $('#rp-float'); if (fl) fl.hidden = true;
  toggleChat(true);
  setTimeout(() => {
    const ta = /** @type {HTMLTextAreaElement | null} */ (/** @type {unknown} */ ($('#chat-input'))); if (!ta) return;
    ta.value = `“${t}”\n`;
    ta.dispatchEvent(new Event('input', { bubbles: true }));
    ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
  }, 80);
}
/* the book-JSON block id of the text block a node is in (best word overlap) */
export function blockIdFor(node) {
  const el = node && (node.nodeType === 1 ? node : node.parentElement)?.closest('.blk');
  const blocks = (REPORT.r && REPORT.r.blocks) || [];
  if (!el || !blocks.length) return null;
  const want = new Set(words(el.textContent)); let best = null, sc = 0;
  for (const b of blocks) { const s2 = overlap(words(b.text), want); if (s2 > sc) { sc = s2; best = b.id; } }
  return sc > 0.3 ? best : null;
}

export function selectBlock(b, d) {
  $$('.bb.hl').forEach(x => x.classList.remove('hl')); d.classList.add('hl');
  window.getSelection().removeAllRanges();
  if ($('#rp-float')) $('#rp-float').hidden = true;
  REPORT.target = { selected: (b.text || '').replace(/\s+/g, ' ').trim().slice(0, 200), block_id: b.id };
  if ($('#rp-open')) { $('#rp-open').textContent = tr('Report an error in this block ({t})', { t: tr(b.type) }); }
  if (!$('#rp-form').hidden) REPORT.open();          // the open form is now about this block
  const want = new Set(words(b.text)); let best = null, sc = 0;
  for (const el of $$('#text .blk')) { const s = overlap(words(el.textContent), want); if (s > sc) { sc = s; best = el; } }
  $$('#text .blk.hl').forEach(x => x.classList.remove('hl'));
  if (best && sc > 0.2) { best.classList.add('hl'); best.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
}
