/* Calls to the server (tools/webapp/server.py): api(), apiPost(), and the per-tab answer cache
   (P8.3e: Back, Forward and reload answer from memory or sessionStorage instead of asking again). */
import { tr } from './i18n.js';
import { SS } from './state.js';

export const CACHE_MAX = 40;                         // API answers kept per tab
export const MEMCACHE = new Map();
export function cacheKey(path, params) {
  return path + '?' + Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '').sort(([a], [b]) => a < b ? -1 : 1).map(([k, v]) => k + '=' + v).join('&');
}
/* api() with the tab cache: the same call in this tab answers from memory or sessionStorage */
export async function apiCached(path, params = {}) {
  const k = cacheKey(path, params);
  if (MEMCACHE.has(k)) return MEMCACHE.get(k);
  const hit = SS.get('c:' + k);
  if (hit) { MEMCACHE.set(k, hit); return hit; }
  return cachePut(path, params, await api(path, params));
}
/* keep an answer for the tab (also used to keep the pages a "load more" added to a search) */
export function cachePut(path, params, j) {
  const k = cacheKey(path, params);
  MEMCACHE.delete(k); MEMCACHE.set(k, j);
  if (MEMCACHE.size > CACHE_MAX) MEMCACHE.delete(MEMCACHE.keys().next().value);
  const idx = (SS.get('c:idx') || []).filter(x => x !== k); idx.push(k);
  while (idx.length > CACHE_MAX) SS.del('c:' + idx.shift());
  // a full sessionStorage drops the oldest answers until it fits
  while (!SS.set('c:' + k, j) && idx.length > 1) SS.del('c:' + idx.shift());
  SS.set('c:idx', idx);
  return j;
}
/* the answers kept belong to one release of the library and the app: another one drops them (else
   a book just added stays "not found" in a tab that asked before) */
export function cacheRelease(/** @type {string} */ v) {
  if (SS.get('c:ver') === v) return;
  for (const k of SS.get('c:idx') || []) SS.del('c:' + k);
  SS.del('c:idx'); MEMCACHE.clear();
  SS.set('c:ver', v);
}
export function cachedNow(path, params = {}) {
  const k = cacheKey(path, params);
  return MEMCACHE.get(k) || SS.get('c:' + k);
}

/* no answer from Biblica itself: the network is down, the server restarts (a proxy's page), or the
   sign-in expired (the redirect to the login is refused to a script) */
function unreachable(/** @type {number | undefined} */ status) {
  return Object.assign(new Error(tr('The server could not be reached. Check the network and try again; if it still fails, reload the page.')), { status, data: null });
}
export async function api(path, params = {}) {
  const u = new URL(path, location.origin);
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') u.searchParams.set(k, v);
  let r, j;
  try { r = await fetch(u, { headers: { Accept: 'application/json' } }); } catch { throw unreachable(undefined); }
  try { j = await r.json(); } catch { throw unreachable(r.status); }
  if (!r.ok && j && j.error) { throw Object.assign(new Error(j.error), { data: j, status: r.status }); }
  return j;
}

export async function apiPost(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
