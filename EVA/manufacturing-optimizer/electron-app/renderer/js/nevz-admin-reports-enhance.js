/* Colorize report deltas: + green, - red, 0/— gray */
(function () {
  'use strict';
  function classify(text) {
    var t = String(text || '').replace(/\s+/g, ' ').trim();
    if (!t || t === '—' || t === '-' || t === '–' || /^нет/i.test(t)) return 'flat';
    if (/^[+＋]/.test(t) || /\bрост\b/i.test(t)) return 'up';
    if (/^[−–—-]|\(−|\(-/.test(t) || /\bсниж/i.test(t)) return 'down';
    var n = t.replace(/[^0-9,.\-+−]/g, '').replace(',', '.');
    if (n && !isNaN(parseFloat(n))) {
      var v = parseFloat(n);
      if (v < 0) return 'down';
      if (v === 0) return 'flat';
    }
    return null;
  }
  function paint(root) {
    if (!root) return;
    root.querySelectorAll('td, span, strong').forEach(function (el) {
      if (el.children.length > 2) return;
      var text = el.textContent || '';
      if (!/[+\-−–—%]|^\d/.test(text)) return;
      if (text.length > 24) return;
      var kind = classify(text);
      if (!kind) return;
      el.classList.remove('is-up', 'is-down', 'is-flat', 'delta-pos', 'delta-neg', 'delta-zero');
      if (kind === 'up') { el.classList.add('is-up', 'delta-pos'); }
      if (kind === 'down') { el.classList.add('is-down', 'delta-neg'); }
      if (kind === 'flat') { el.classList.add('is-flat', 'delta-zero'); }
    });
  }
  function run() {
    paint(document.getElementById('reportPeriodTable'));
    paint(document.getElementById('reportOptimizeTable'));
    paint(document.getElementById('reports-compare'));
    paint(document.getElementById('reports-tab'));
  }
  function boot() {
    run();
    var tab = document.getElementById('reports-tab');
    if (tab) new MutationObserver(run).observe(tab, { childList: true, subtree: true, characterData: true });
    setInterval(run, 3000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
