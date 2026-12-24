/* Colorize report deltas + normalize cell alignment under headers */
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
      if (/^[+]/.test(t.replace(/\s/g, ''))) return 'up';
    }
    return null;
  }
  function paintCell(el) {
    if (!el || el.children.length > 3) return;
    var text = (el.textContent || '').trim();
    if (!text || text.length > 28) return;
    if (!/[+\-−–—%]|^[\d]/.test(text) && text !== '—') return;
    var kind = classify(text);
    if (!kind) return;
    el.classList.remove('is-up', 'is-down', 'is-flat', 'delta-pos', 'delta-neg', 'delta-zero');
    if (kind === 'up') el.classList.add('is-up', 'delta-pos');
    if (kind === 'down') el.classList.add('is-down', 'delta-neg');
    if (kind === 'flat') el.classList.add('is-flat', 'delta-zero');
  }
  function normalizeTables(root) {
    if (!root) return;
    root.querySelectorAll('table').forEach(function (table) {
      table.style.tableLayout = 'fixed';
      table.style.width = '100%';
      table.querySelectorAll('td').forEach(function (td) {
        if (td.children.length >= 2 && !td.querySelector('.cell-stack')) {
          var wrap = document.createElement('span');
          wrap.className = 'cell-stack';
          while (td.firstChild) wrap.appendChild(td.firstChild);
          td.appendChild(wrap);
        }
        if (td.children.length === 0) paintCell(td);
        else {
          Array.prototype.forEach.call(td.querySelectorAll('span, strong'), paintCell);
          if (td.children.length === 1 && td.children[0].children.length === 0) paintCell(td.children[0]);
        }
      });
    });
  }
  function run() {
    normalizeTables(document.getElementById('reportPeriodTable'));
    normalizeTables(document.getElementById('reportOptimizeTable'));
    normalizeTables(document.getElementById('reports-compare'));
    normalizeTables(document.getElementById('reports-tab'));
  }
  function boot() {
    run();
    var tab = document.getElementById('reports-tab');
    if (tab) new MutationObserver(run).observe(tab, { childList: true, subtree: true, characterData: true });
    setInterval(run, 2500);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
