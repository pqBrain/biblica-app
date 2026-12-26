/* Verse workspace, Visuals, Genealogy: the families of the people the passage names, their
   ancestors in the father's line, Matthew 1 beside Luke 3, and where the sources differ
   (tools/viz_genealogy.py; data: Theographic, CC BY-SA 4.0, data/viz/). */
import { esc } from './dom.js';
import { setHTML } from './html.js';
import { readLinks } from './pick.js';
import { UILANG, tr } from './i18n.js';
import { GOSPEL_VI, osisLabel } from './text.js';

const href = (/** @type {string} */ osis) => '#/verse?ref=' + encodeURIComponent(osis);
/** verses "A;B" as links @param {string} refs */
const links = refs => refs.split(';').filter(Boolean).map(r => `<a href="${href(r)}">${esc(osisLabel(r))}</a>`).join(', ');
const family = (/** @type {string} */ id) => '#/visual?' + new URLSearchParams({ view: 'gen', item: id });
const SHORT_LINE = 16;   // an ancestor line longer than this starts folded

/** @param {Element} el @param {any} d the /api/visual answer; d.genealogy is viz_genealogy.genealogy() */
export function drawGenealogy(el, d) {
  const g = d.genealogy;
  const P = g.people;
  const name = (/** @type {string} */ id) => (UILANG === 'vi' && P[id].vi) || P[id].en;
  /* a tap on a name shows that person's family: the reader stays among the pictures */
  const person = (/** @type {string} */ id) => `<a href="${family(id)}">${esc(name(id))}</a>`;
  const box = (/** @type {string} */ id, /** @type {string} */ refs = '', /** @type {boolean} */ me = false) => {
    const p = P[id];
    const cls = `viz-gen-p${p.g === 'F' ? ' f' : ''}${me ? ' me' : ''}`;
    const inner = `<b>${esc(name(id))}</b>${p.ref ? `<small>${esc(osisLabel(p.ref))}</small>` : ''}`;
    return `<li class="viz-gen-box">${me ? `<span class="${cls}">${inner}</span>` : `<a class="${cls}" href="${family(id)}"${p.ref ? ` data-ref="${esc(p.ref)}"` : ''}>${inner}</a>`}${refs ? `<span class="viz-gen-src">${links(refs)}</span>` : ''}</li>`;
  };
  const group = (/** @type {string} */ label, /** @type {string[]} */ boxes) =>
    boxes.length ? `<div class="viz-gen-group"><span class="viz-gen-label">${label}</span><ul class="viz-gen-row">${boxes.join('')}</ul></div>` : '';

  /* the ancestors of one person: the father's line, until it ends or the sources part */
  const ancestors = (/** @type {string} */ id) => {
    /** @type {string[]} */
    const line = [];
    const seen = new Set([id]);
    let at = id, fork = '';
    for (;;) {
      const p = P[at];
      if (p.stop) { fork = at; break; }
      const up = p.up;
      if (!up || !P[up] || seen.has(up)) break;
      seen.add(up);
      line.push(`<li>${person(up)}${(p.alt || []).filter((/** @type {any} */ a) => a[0] !== up).map((/** @type {[string, string]} */ [q, refs]) => ` <span class="viz-gen-or">${tr('or')} ${person(q)} (${links(refs)})</span>`).join('')}</li>`);
      at = up;
    }
    const two = fork ? `<p class="viz-gen-fork">${tr('Two accounts for the father of {name}: {list}. The line is not continued here.', {
      name: esc(name(fork)),
      list: [...(P[fork].up ? [[P[fork].up, P[fork].main]] : []), ...(P[fork].alt || [])].map((/** @type {[string, string]} */ [q, refs]) => `${person(q)} (${links(refs)})`).join(', '),
    })}</p>` : '';
    if (!line.length) return two;
    const list = `<ol class="viz-gen-up">${line.join('')}</ol>`;
    const title = tr('Ancestors, the father’s line ({n})', { n: line.length });
    return `<details class="viz-gen-anc"${line.length <= SHORT_LINE ? ' open' : ''}><summary>${title}</summary>${list}</details>${two}`;
  };

  const tree = (/** @type {string} */ id) => {
    const p = P[id];
    const parents = [...(p.fa || []).map((/** @type {[string, string]} */ [q, refs]) => box(q, refs)), ...(p.mo || []).map((/** @type {[string, string]} */ [q]) => box(q))];
    const spouses = (p.sp || []).map((/** @type {string} */ q) => box(q));
    const children = (p.ch || []).map((/** @type {[string, string]} */ [q, refs]) => box(q, refs));
    const bro = (p.bro || []).map((/** @type {string} */ q) => box(q));
    const stem = '<span class="viz-gen-stem" aria-hidden="true"></span>';
    return `<div class="viz-gen-tree">
      ${parents.length ? group(tr('Parents'), parents) + stem : ''}
      <div class="viz-gen-couple">${group(tr('Person'), [box(id, '', true)])}${group(tr('Spouse'), spouses)}</div>
      ${p.ref ? `<p class="viz-gen-read">${esc(name(id))}, ${esc(osisLabel(p.ref))}: ${readLinks(p.ref)}</p>` : ''}
      ${children.length ? stem + group(tr('Children ({n})', { n: children.length }), children) : ''}
      ${bro.length ? group(id === 'jesus_905' ? tr('Called his brothers') : tr('Called a brother of'), bro) : ''}
    </div>${ancestors(id)}`;
  };

  const gospel = (/** @type {string} */ b, /** @type {string} */ en) => esc(UILANG === 'vi' ? GOSPEL_VI[b] : en);
  const cell = (/** @type {string} */ id, /** @type {string} */ ref, /** @type {string} */ mother = '') => id && P[id]
    ? `${person(id)} <small>${links(ref)}</small>${mother && P[mother] ? `<small class="viz-gen-mo">${tr('mother: {name}', { name: person(mother) })}</small>` : ''}` : '';
  const comparison = () => {
    if (!g.lines) return '';
    /** @type {string[][]} */
    const rows = g.lines.rows;
    const before = rows.filter(r => r[0] === 'before').map(r => `<li>${cell(r[4], r[5])}</li>`).join('');
    const body = rows.filter(r => r[0] !== 'before').map(([kind, a, ar, mother, b, br]) => kind === 'same'
      ? `<tr class="same"><td colspan="2">${person(a)} <small>${links(ar)} · ${links(br)}</small>${mother ? `<small class="viz-gen-mo">${tr('mother: {name}', { name: person(mother) })} (${gospel('Matt', 'Matthew')})</small>` : ''}</td></tr>`
      : `<tr class="${kind}"><td>${cell(a, ar, mother)}</td><td>${cell(b, br)}</td></tr>`).join('');
    return `<details class="viz-gen-lines"${g.lines.open ? ' open' : ''}><summary>${tr('Two genealogies of Jesus: Matthew 1 and Luke 3')}</summary>
      <p class="viz-gen-key">${tr('A full row: one person in both. Dashed: the same name, perhaps not the same person. Two columns: the lines differ.')}</p>
      ${before ? `<details class="viz-gen-anc"><summary>${tr('Before Abraham, in Luke only')}</summary><ol class="viz-gen-up down">${before}</ol></details>` : ''}
      <table class="viz-gen-cmp"><thead><tr><th>${gospel('Matt', 'Matthew')} 1</th><th>${gospel('Luke', 'Luke')} 3</th></tr></thead><tbody>${body}</tbody></table></details>`;
  };

  const notes = () => g.notes.length ? `<div class="viz-gen-notes"><h4>${tr('Where the sources differ')}</h4><ul>${g.notes.map((/** @type {any} */ n) => `<li>${esc(tr(n.text))} <span class="viz-gen-src">${links(n.refs.join(';'))}</span></li>`).join('')}</ul></div>` : '';

  const empty = !g.named.length && !g.alone.length;
  const foot = `<div class="viz-foot">${d.deutero && !empty ? tr('The genealogy data does not cover the deuterocanonical books.') + ' ' : ''}${tr('People and family links:')} <a href="https://github.com/robertrouse/theographic-bible-metadata" target="_blank" rel="noopener">Theographic Bible Metadata</a> (Robert Rouse, <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noopener">CC BY-SA 4.0</a>), ${tr('with changes by Biblica. The list of differences is not complete.')}</div>`;

  if (empty) {
    setHTML(el, `<div class="viz-pad mute">${d.deutero ? tr('The genealogy data does not cover the deuterocanonical books.') : tr('No person is named in this passage.')}</div>${foot}`);
    return;
  }
  const chips = g.named.length > 1 ? `<div class="viz-gen-chips" role="group" aria-label="${tr('People of this passage')}">${g.named.map((/** @type {string} */ id, /** @type {number} */ i) => `<button type="button" data-gen="${esc(id)}" aria-pressed="${!i}">${esc(name(id))}</button>`).join('')}</div>` : '';
  const alone = g.alone.length ? `<p class="viz-gen-alone">${tr('Named here, no family recorded:')} ${g.alone.map((/** @type {string} */ id) => person(id)).join(', ')}</p>` : '';
  setHTML(el, `<div class="viz-gen">${chips}
    ${g.total > g.named.length ? `<p class="viz-gen-key">${tr('The first {n} of {t} people are shown.', { n: g.named.length, t: g.total })}</p>` : ''}
    <div class="viz-gen-view">${g.named.length ? tree(g.named[0]) : ''}</div>
    ${alone}${comparison()}${notes()}</div>${foot}`);
  const view = /** @type {Element} */ (el.querySelector('.viz-gen-view'));
  el.querySelectorAll('[data-gen]').forEach(b => b.addEventListener('click', () => {
    el.querySelectorAll('[data-gen]').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    setHTML(view, tree(/** @type {HTMLElement} */ (b).dataset.gen || g.named[0]));
  }));
}
