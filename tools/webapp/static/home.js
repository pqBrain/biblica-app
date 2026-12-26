/* The first page of Visuals: one picture card for each view, and one box to find a person, a place
   or an event by name. Photos come from Wikimedia Commons; without them the cards are plain colour. */
import { apiCached } from './api.js';
import { esc } from './dom.js';
import { photoOf, photos, withoutBroken } from './geo.js';
import { setHTML } from './html.js';
import { UILANG, tr } from './i18n.js';
import { osisLabel } from './text.js';

const link = (/** @type {Record<string, string>} */ q) => '#/visual?' + new URLSearchParams(q);
const fold = (/** @type {string} */ s) => s.normalize('NFD').replace(/\p{M}/gu, '').replace(/đ/gi, 'd').toLowerCase();

const ARCS = `<svg class="vh-art" viewBox="0 0 360 100" preserveAspectRatio="xMidYMax meet" aria-hidden="true"><g fill="none" stroke-width="1.6">
  <path d="M10 96A70 70 0 0 1 150 96" stroke="#2C4A8C"/><path d="M30 96A120 92 0 0 1 270 96" stroke="#7A4FB0"/><path d="M90 96A45 45 0 0 1 180 96" stroke="#1F7A6B"/><path d="M140 96A105 85 0 0 1 350 96" stroke="#B0650A"/><path d="M220 96A30 30 0 0 1 280 96" stroke="#A1352A"/><path d="M60 96A100 80 0 0 1 260 96" stroke="#2C4A8C"/></g><path d="M6 97H354" stroke="#596170"/></svg>`;

/** the little tree of the first card, with the names as the app shows them @param {any} d /api/visual?list=tree */
function treeArt(d) {
  if (!d?.spine) return '';
  const rows = [...d.spine.trunk, ...d.spine.matthew, ...d.spine.luke];
  const named = (/** @type {string} */ en) => rows.find((/** @type {any[]} */ r) => d.people[r[0]]?.[0] === en)?.[0];
  const say = (/** @type {string | undefined} */ id) => esc(id ? (UILANG === 'vi' && d.people[id][1]) || d.people[id][0] : '');
  const dot = (/** @type {number} */ x, /** @type {number} */ y, /** @type {string} */ fill, r = 6) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}"/>`;
  const text = (/** @type {number} */ x, /** @type {number} */ y, /** @type {string | undefined} */ id, end = false) => `<text x="${x}" y="${y}"${end ? ' text-anchor="end"' : ''}>${say(id)}</text>`;
  return `<svg class="vh-art" viewBox="200 0 400 390" preserveAspectRatio="xMaxYMid meet" aria-hidden="true">
    <path d="M420 20V150M420 150C420 180 350 180 350 210V330C350 355 420 350 420 372M420 150C420 180 500 180 500 210V330C500 355 420 350 420 372" fill="none" stroke="#9DB1DF" stroke-width="2"/>
    ${[20, 63, 106].map(y => dot(420, y, '#fff')).join('')}${dot(420, 150, '#FCEFB4', 9)}${[220, 265, 310].map(y => dot(350, y, '#FCEFB4') + dot(500, y, '#9DD3C4')).join('')}${dot(420, 372, '#fff', 10)}
    <g fill="#E3E8F4" font-size="14">${text(436, 25, d.spine.trunk[0][0])}${text(436, 68, named('Noah'))}${text(436, 111, named('Abraham'))}${text(438, 155, named('David'))}${text(338, 269, d.spine.matthew[0][0], true)}${text(514, 269, d.spine.luke[0][0])}${text(438, 377, d.spine.end.at(-1)[0])}</g></svg>`;
}

/** @param {Element} el */
export async function drawHome(el) {
  const [pics, tree] = await Promise.all([photos(), apiCached('/api/visual', { list: 'tree' }).catch(() => null)]);
  if (!el.isConnected) return;
  const credits = /** @type {string[]} */ ([]);
  const photo = (/** @type {string} */ place) => {
    const key = Object.keys(pics).find(k => k.startsWith(place + '@'));
    const p = key ? photoOf(pics, key, 'large') : null;
    if (!p) return '';
    credits.push(`${p.author} (${p.license})`);
    return `<img class="vh-photo" src="${esc(p.src)}" alt="">`;
  };
  const card = (/** @type {string} */ view, /** @type {string} */ cls, /** @type {string} */ art, /** @type {string} */ title, /** @type {string} */ text) =>
    `<a class="vh-card ${cls}" href="${link({ view })}">${art}<span><b>${tr(title)}</b><small>${tr(text)}</small></span></a>`;
  setHTML(el, `<div class="vh">
    <div class="vh-find"><input type="search" placeholder="${tr('Find a person, a place or an event…')}" aria-label="${tr('Find a person, a place or an event…')}" autocomplete="off"><ul aria-live="polite" hidden></ul></div>
    <div class="vh-top">${card('gen', 'vh-tree', treeArt(tree), 'Family tree', 'One tree from Adam to Jesus. Drag to walk through the generations.')}
      ${card('map', 'vh-pic', photo('Jerusalem'), 'Places', 'Real photos and satellite pictures')}</div>
    <div class="vh-mid">${card('way', 'vh-pic', photo('Ephesus'), 'Paul’s journeys', 'Walk them stop by stop')}
      ${card('event', 'vh-pic vh-events', photo('Sea of Galilee'), 'Events', 'See where things happen, in order')}
      ${card('xref', 'vh-plain', ARCS, 'Cross references', 'The whole Bible connected')}</div>
    <div class="vh-low">${card('par', 'vh-row', '', 'Gospel parallels', 'The same story side by side')}${card('time', 'vh-row', '', 'Timeline', 'Who lived when')}</div>
    ${credits.length ? `<p class="vh-credits">${tr('Photo')}: ${esc(credits.join('; '))}. Wikimedia Commons.</p>` : ''}</div>`);
  withoutBroken(el.firstElementChild);
  find(/** @type {Element} */ (el.querySelector('.vh-find')));
}

/** the search box: names of people, places and events, loaded when it is first used @param {Element} box */
function find(box) {
  const input = /** @type {HTMLInputElement} */ (box.querySelector('input'));
  const list = /** @type {HTMLElement} */ (box.querySelector('ul'));
  /** @type {Promise<{ text: string, href: string, name: string, kind: string, ref: string }[]> | null} */
  let all = null;
  const load = () => (all ||= Promise.all(['gen', 'map', 'event'].map(k => apiCached('/api/visual', { list: k }).catch(() => null))).then(([people, places, events]) => {
    const row = (/** @type {string} */ name, /** @type {string} */ en, /** @type {string} */ kind, /** @type {string} */ href, /** @type {string | undefined} */ ref) =>
      ({ text: fold(`${name} ${en}`), href, name, kind, ref: ref ? osisLabel(ref) : '' });
    const vi = UILANG === 'vi';
    return [
      ...(people?.people || []).map((/** @type {any[]} */ p) => row((vi && p[2]) || p[1], p[1], tr('A person'), link({ view: 'gen', item: p[0] }), p[3])),
      ...(places?.places || []).map((/** @type {any} */ p) => row((vi && p.name) || p.en, p.en, tr('A place'), link({ view: 'map', item: `${p.en}@${p.verses[0]}` }), p.verses[0])),
      ...(events?.events || []).map((/** @type {any} */ e) => row(vi ? e.vi : e.en, e.en, tr('An event'), link({ view: 'event', item: e.id }), e.refs[0])),
    ];
  }));
  const show = async () => {
    const words = fold(input.value).split(/\s+/).filter(Boolean);
    const rows = await load();
    if (!input.isConnected || fold(input.value).split(/\s+/).filter(Boolean).join() !== words.join()) return;
    const hits = words.length ? rows.filter(r => words.every(w => r.text.includes(w))) : [];
    hits.sort((a, b) => Number(!a.text.startsWith(words[0])) - Number(!b.text.startsWith(words[0])));
    list.hidden = !words.length;
    setHTML(list, hits.slice(0, 12).map(r => `<li><a href="${esc(r.href)}"><b>${esc(r.name)}</b> <small>${r.kind}${r.ref ? ` · ${esc(r.ref)}` : ''}</small></a></li>`).join('') || `<li class="mute">${tr('Nothing by that name.')}</li>`);
  };
  input.addEventListener('focus', () => { load(); }, { once: true });
  input.addEventListener('input', show);
}
