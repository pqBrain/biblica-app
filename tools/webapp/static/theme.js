/* Biblica web UI theme (P8.3i). Light for everyone by default (owner preference), whatever the
   phone or computer is set to; dark, or "follow the device", only when chosen with the sidebar
   button. The choice is kept per browser (localStorage biblica.theme). Loaded in <head> before
   the page draws, so there is no flash of the other theme. */
(function () {
  'use strict';
  var K = 'biblica.theme', ORDER = ['light', 'dark', 'system'];
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function pref() {
    try { var v = localStorage.getItem(K); return v === 'dark' || v === 'system' ? v : 'light'; } catch (e) { return 'light'; }
  }
  function apply() {
    var p = pref(), dark = p === 'dark' || (p === 'system' && !!(mq && mq.matches));
    var r = document.documentElement;
    r.setAttribute('data-theme', dark ? 'dark' : 'light');
    r.setAttribute('data-theme-pref', p);
    var m = document.querySelector('meta[name="theme-color"]');
    if (m) m.setAttribute('content', dark ? '#16181C' : '#FAFAF8');
  }
  apply();
  if (mq) { if (mq.addEventListener) mq.addEventListener('change', apply); else if (mq.addListener) mq.addListener(apply); }
  window.BiblicaTheme = {
    get: pref,
    set: function (v) {
      if (ORDER.indexOf(v) < 0) return;
      try { if (v === 'light') localStorage.removeItem(K); else localStorage.setItem(K, v); } catch (e) { /* private mode */ }
      apply();
      try { document.dispatchEvent(new Event('biblica-theme')); } catch (e) { /* old browser */ }
    },
    next: function () { return ORDER[(ORDER.indexOf(pref()) + 1) % ORDER.length]; },
  };
})();
