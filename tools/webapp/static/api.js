/* Calls to the server (tools/webapp/server.py): api(), apiPost(), and the per-tab answer cache
   (P8.3e: Back, Forward and reload answer from memory or sessionStorage instead of asking again). */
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
export function cachedNow(path, params = {}) {
  const k = cacheKey(path, params);
  return MEMCACHE.get(k) || SS.get('c:' + k);
}

export async function api(path, params = {}) {
  const u = new URL(path, location.origin);
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') u.searchParams.set(k, v);
  const r = await fetch(u, { headers: { Accept: 'application/json' } });
  let j;
  try { j = await r.json(); } catch { throw new Error(`${r.status} ${r.statusText}`); }
  if (!r.ok && j && j.error) { throw Object.assign(new Error(j.error), { data: j, status: r.status }); }
  return j;
}

export async function apiPost(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
