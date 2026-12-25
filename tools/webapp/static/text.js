/* ---------- text helpers ---------- */
import { esc, toast } from './dom.js';
import { tr } from './i18n.js';

export const COMB = /\p{M}/gu;                       // accents, breathings, Vietnamese tones, Hebrew points
/* the letters the server's fold (semsearch.fts_fold) also takes as one: đ and d, ς and σ … */
const SAME = /** @type {Record<string, string>} */ ({ đ: 'd', ς: 'σ', ø: 'o', ł: 'l', ß: 'ss', æ: 'ae', œ: 'oe' });
export function foldChar(c) { const x = c.normalize('NFD').replace(COMB, '').toLowerCase(); return SAME[x] ?? x; }
export function fold(s) { return [...String(s)].map(foldChar).join(''); }
export const STOP = new Set('the and for that with from this which what are was were has have not but his her its their they them into della delle degli dello nella nelle sono come anche alla alle per non che una uno del dei les des une dans pour qui que est sur par avec las los del por con una que gì nói về của và những các trong một được cho'.split(' '));
export function terms(q) {
  const ws = String(q).normalize('NFC').toLowerCase().split(/[^\p{L}\p{N}\p{M}]+/u).filter(w => !STOP.has(w) && !STOP.has(fold(w)));
  return [...new Set(ws.map(fold).filter(w => w.length >= 3 && !/^\d+$/.test(w)))];
}
/* highlight query terms in text, accent-insensitive, keeping the original characters */
export function highlight(text, q) {
  const src = [...String(text ?? '')];
  const ts = terms(q || '');
  if (!ts.length) return esc(src.join(''));
  let f = '', map = [];
  src.forEach((c, i) => { const x = foldChar(c); for (let j = 0; j < x.length; j++) map.push(i); f += x; });
  const on = new Array(src.length).fill(false);
  for (const t of ts) {
    let i = 0;
    while ((i = f.indexOf(t, i)) >= 0) {
      const pre = i > 0 ? f[i - 1] : ' ';
      if (!/[\p{L}\p{N}]/u.test(pre)) {
        let j = map[i]; const z = map[i + t.length - 1];
        while (j <= z || (j < src.length && /^\p{M}$/u.test(src[j]))) on[j++] = true;      // with the accents written as characters of their own
      }
      i += t.length;
    }
  }
  let out = '', open = false;
  src.forEach((c, i) => {
    if (on[i] && !open) { out += '<mark>'; open = true; }
    if (!on[i] && open) { out += '</mark>'; open = false; }
    out += esc(c);
  });
  return open ? out + '</mark>' : out;
}
export function words(s) { return fold(s).split(/[^\p{L}\p{N}]+/u).filter(w => w.length > 2); }
/* set cosine between a block's words and the wanted words: long and short blocks compete fairly */
export function overlap(a, setB) { const A = new Set(a); if (!A.size || !setB.size) return 0; let n = 0; for (const w of A) if (setB.has(w)) n++; return n / Math.sqrt(A.size * setB.size); }

export const BOOKNAME = { Matt: 'Matt', Mark: 'Mark', Luke: 'Luke', John: 'John', Acts: 'Acts', Rom: 'Rom', Gen: 'Gen', Exod: 'Exod', Lev: 'Lev', Num: 'Num', Deut: 'Deut', Isa: 'Isa', Jer: 'Jer', Ezek: 'Ezek', Dan: 'Dan', Ps: 'Ps', Joel: 'Joel', Zech: 'Zech', Mal: 'Mal', Hos: 'Hos', Mic: 'Mic' };
/* UBKT 2025 book abbreviations (data/names/ubkt-books.tsv, P8.6): the Vietnamese UI prints
   references as the Vietnamese Bible does, "Mc 4,26-29"; the English UI keeps "Mark 4:26–29". */
export const BOOK_VI = { Gen: 'St', Exod: 'Xh', Lev: 'Lv', Num: 'Ds', Deut: 'Đnl', Josh: 'Gs', Judg: 'Tl', Ruth: 'R', '1Sam': '1 Sm', '2Sam': '2 Sm', '1Kgs': '1 V', '2Kgs': '2 V', '1Chr': '1 Sb', '2Chr': '2 Sb', Ezra: 'Er', Neh: 'Nkm', Tob: 'Tb', Jdt: 'Gđt', Esth: 'Et', '1Macc': '1 Mcb', '2Macc': '2 Mcb', Job: 'G', Ps: 'Tv', Prov: 'Cn', Eccl: 'Gv', Song: 'Dc', Wis: 'Kn', Sir: 'Hc', Isa: 'Is', Jer: 'Gr', Lam: 'Ac', Bar: 'Br', Ezek: 'Ed', Dan: 'Đn', Hos: 'Hs', Joel: 'Ge', Amos: 'Am', Obad: 'Ôv', Jonah: 'Gn', Mic: 'Mk', Nah: 'Nk', Hab: 'Kb', Zeph: 'Xp', Hag: 'Kg', Zech: 'Dcr', Mal: 'Ml', Matt: 'Mt', Mark: 'Mc', Luke: 'Lc', John: 'Ga', Acts: 'Cv', Rom: 'Rm', '1Cor': '1 Cr', '2Cor': '2 Cr', Gal: 'Gl', Eph: 'Ep', Phil: 'Pl', Col: 'Cl', '1Thess': '1 Tx', '2Thess': '2 Tx', '1Tim': '1 Tm', '2Tim': '2 Tm', Titus: 'Tt', Phlm: 'Plm', Heb: 'Dt', Jas: 'Gc', '1Pet': '1 Pr', '2Pet': '2 Pr', '1John': '1 Ga', '2John': '2 Ga', '3John': '3 Ga', Jude: 'Gđ', Rev: 'Kh' };
/* decision 0140 (owner): UBKT is the standard in every interface language: Mc 4,26-29, Marcô */
export function bk(b) { return BOOK_VI[b] || BOOKNAME[b] || b.replace(/^(\d)/, '$1 '); }
export const GOSPEL_VI = { Matt: 'Matthêu', Mark: 'Marcô', Luke: 'Luca', John: 'Gioan' };
/* a reference as the MCP gives it: OSIS (Mark.4.26) or already a label (Mark 4:26-29) */
export function refLabel(o) { return /^[1-4]?[A-Z][A-Za-z]+\.\d/.test(o) && !/\s/.test(o) ? osisLabel(o) : String(o).replace('-', '–'); }
/* Mark.4.26-Mark.4.29 -> Mark 4:26–29 (English UI) or Mc 4,26-29 (Vietnamese UI) */
export function osisLabel(o) {
  if (!o) return '';
  const cv = ',', dash = '-';
  const [a, z] = o.split('-');
  const p = x => { const [b, c, v] = x.split('.'); return { b, c, v }; };
  const A = p(a);
  let s = `${bk(A.b)} ${A.c}${A.v ? cv + A.v : ''}`;
  if (z) {
    const Z = p(z);
    if (Z.b !== A.b) s += `–${bk(Z.b)} ${Z.c}${Z.v ? cv + Z.v : ''}`;
    else if (Z.c !== A.c) s += `–${Z.c}${Z.v ? cv + Z.v : ''}`;
    else if (Z.v) s += `${dash}${Z.v}`;
  }
  return s;
}
export const LANG = { en: 'English', it: 'Italiano', fr: 'Français', es: 'Español', de: 'Deutsch', vi: 'Tiếng Việt', la: 'Latin', grc: 'Greek', hbo: 'Hebrew' };
export const MODE = { auto: 'Auto', hybrid: 'Hybrid (words + meaning)', rg: 'Exact words', semantic: 'Meaning only', rerank: 'Hybrid + reranker (slower)' };
/* where in the book the passage sits (the block kind); the main text is the usual case and is
   not labelled on a result card */
export const KIND = { body: 'in the main text', footnote: 'in a footnote', scripture: 'in quoted scripture', heading: 'in a heading', back: 'in the bibliography / index' };
export function genreClass(g) { return g.startsWith('patristic') ? 'g-patristic' : g.startsWith('translator') ? 'g-translator' : g === 'exegetical' ? 'g-exegetical' : ''; }
export function genreChips(gs) { return (gs || []).filter(g => g !== 'bible text').map(g => `<span class="chip ${genreClass(g)}">${esc(tr(g))}</span>`).join(''); }
export function pageLabel(printed, pdf) {
  // the printed page when the book has one, else the PDF page (owner, 2026-12-07: one of the two)
  return printed ? `<span title="pdf ${esc(pdf)}">${tr('p.')} ${esc(printed)}</span>` : `<span title="${tr('no printed page')}">pdf ${esc(pdf)}</span>`;
}
export function readHref(book, pdf, hl, line) {
  const p = new URLSearchParams({ book });
  if (pdf) p.set('pdf', pdf); else if (line) p.set('line', line);
  if (hl) p.set('hl', hl.slice(0, 300));
  return '#/read?' + p;
}
/* *italic* in citation strings (cite.py writes markdown) */
export function mdInline(s) { return esc(s).replace(/\*([^*]+)\*/g, '<i>$1</i>'); }
export function plainCite(s) { return String(s || '').replace(/\*([^*]+)\*/g, '$1'); }

export async function copyRich(md) {
  const html = mdInline(md), text = plainCite(md);
  try {
    if (window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({ 'text/html': new Blob([html], { type: 'text/html' }), 'text/plain': new Blob([text], { type: 'text/plain' }) })]);
    } else await navigator.clipboard.writeText(text);
    toast(tr('Citation copied'));
  } catch {
    const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand('copy'); ta.remove(); toast(tr('Citation copied'));
  }
}

export function osisSpan(o) {
  const [a, z] = o.split('-');
  const k = (x, end) => { const [b, c, v] = x.split('.'); return [b, (+c) * 1000 + (v ? +v : end ? 999 : 0)]; };
  const A = k(a, false), Z = z ? k(z, true) : k(a, true);
  return [A[0], A[1], Z[0] === A[0] ? Z[1] : A[1] + 999];
}
export function osisOverlap(x, y) { const a = osisSpan(x), b = osisSpan(y); return a[0] === b[0] && a[1] <= b[2] && b[1] <= a[2]; }

export function cleanSnippet(s) {
  return String(s || '').replace(/<!--.*?-->/g, ' ').replace(/(^|\s)#{1,6}\s+/g, '$1').replace(/\[\^p\d+-([^\]]+)\]/g, '[$1]').replace(/\s{2,}/g, ' ').trim();
}

export function mb(n) { return (n / 1e6).toFixed(1) + ' MB'; }

export function cleanWord(s) { return String(s).replace(/[.,·;:···;׃־⸀-⸅()\[\]⟦⟧"“”'’]/g, '').trim(); }
export function lemmaNote(h) {
  const m = h.lemma_match || [];
  return m.length ? `<div class="lemma-m small">${tr('matched {f} as lemma of {l}', { f: m.map(x => `<span class="serif">${esc(x.form)}</span>`).join(', '), l: `<span class="serif">${esc(m[0].lemma)}</span>` })}</div>` : '';
}
