/* Biblica AI as a study companion (P8.8): the user's reading journey in this browser.
   The Reader, Search and Verse views note what is open, read and searched; the chat sends a
   short summary with each question (the `context` of POST /api/chat), so "this page" and
   "this book" mean something, and the panel suggests what to ask next (summarise, compare,
   explore further). Kept in localStorage on this device only; the user can turn it off. */
import { LS } from '../state.js';

const STORE_NAME = 'biblica.journey.v1', MAXB = 6, MAXS = 8, MAXV = 6;
/** @type {{ reading: any, doc?: any, books: any[], searches: string[], verses: string[], on: boolean }} (P8.8b: always on; the user can clear it) */
export const J = Object.assign({ reading: null, books: [], searches: [], verses: [] }, LS.get(STORE_NAME) || {}, { on: true });
let timer = 0;
const changed = () => {
  LS.set(STORE_NAME, J);
  clearTimeout(timer);
  timer = setTimeout(() => document.dispatchEvent(new Event('biblica:journey')), 120);
};
/** the book ids in the URL: a book is "open" only while the URL names it */
export function openBookId() {
  const q = new URLSearchParams(String(location.hash || '').split('?')[1] || '');
  return q.get('book') || '';
}
/** a book opened in the Reader (meta from /api/read), at a pdf page or a line */
export function noteBook(/** @type {any} */ m, /** @type {any} */ book, /** @type {any} */ pdf, /** @type {any} */ printed, /** @type {any} */ line) {
  if (!m || !book) return;
  const b = { book: String(book), author: m.author || '', title: m.title || m.short_title || '', year: m.year || '',
    pdf: pdf || null, printed: printed || null, line: line || null, t: Date.now() };
  J.reading = b;
  J.books = [b, ...J.books.filter(x => x.book !== b.book)].slice(0, MAXB);
  changed();
}
/** the page on screen changed (scrolling in the Reader) */
export function notePage(/** @type {any} */ book, /** @type {any} */ pdf, /** @type {any} */ printed) {
  const r = J.reading; if (!r || r.book !== String(book) || r.pdf === pdf) return;
  r.pdf = pdf; r.printed = printed || null;
  const b = J.books.find(x => x.book === r.book); if (b) { b.pdf = pdf; b.printed = r.printed; }
  changed();
}
export function noteSearch(/** @type {any} */ q) {
  q = String(q || '').trim().slice(0, 160); if (!q || J.searches[0] === q) return;
  J.searches = [q, ...J.searches.filter(x => x !== q)].slice(0, MAXS);
  changed();
}
export function noteVerse(/** @type {any} */ ref) {
  ref = String(ref || '').trim().slice(0, 40); if (!ref || J.verses[0] === ref) return;
  J.verses = [ref, ...J.verses.filter(x => x !== ref)].slice(0, MAXV);
  changed();
}
export function clearJourney() { Object.assign(J, { reading: null, doc: null, books: [], searches: [], verses: [] }); changed(); }
/** the book open now (the URL names it), or null */
export function reading() { const id = openBookId(); return J.reading && id && J.reading.book === id ? J.reading : null; }
/** P8.9b: a file Biblica AI made, opened in the Reader (meta from /api/chat/file?view=1) */
export function noteDoc(/** @type {any} */ m) {
  if (!m || !m.file_id) return;
  J.doc = { file: m.file_id, title: String(m.title || m.name || '').slice(0, 140), format: m.format || '', version: m.version || 1 };
  changed();
}
/** the file open in the Reader now (the URL names it), or null */
export function docNow() {
  const q = new URLSearchParams(String(location.hash || '').split('?')[1] || '');
  const id = q.get('file') || '';
  return J.doc && id && J.doc.file === id ? J.doc : null;
}
/** the passage open in the Verse view now, or '' */
export function verseNow() {
  const [path, qs] = String(location.hash || '').split('?');
  const q = new URLSearchParams(qs || '');
  if (path === '#/bible') return `${q.get('book') || 'Mark'}.${q.get('ch') || '1'}`;   // P8.36: the chapter being read
  return path === '#/verse' ? (q.get('ref') || '') : '';
}
/** what the chat sends with a question (null when the user turned it off or there is nothing) */
export function journeyContext() {
  const r = reading(), v = verseNow(), d = docNow();
  const ctx = { reading: r, doc: d, books: J.books.slice(0, 5), searches: J.searches.slice(0, 6), verses: J.verses.slice(0, 6), verse: v || null };
  return ctx.reading || ctx.doc || ctx.books.length || ctx.searches.length || ctx.verses.length || ctx.verse ? ctx : null;
}
/** "Marcus, Mark 1–8, p. 179" for the suggestion prompts */
export function bookLabel(/** @type {any} */ b, /** @type {string} */ p = 'p.') {
  if (!b) return '';
  const who = [b.author, b.title].filter(Boolean).join(', ');
  return who + (b.printed ? `, ${p} ${b.printed}` : b.pdf ? `, pdf ${b.pdf}` : '');
}
