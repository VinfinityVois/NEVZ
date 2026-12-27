/* Reports: clean table cells; badge only real deltas in Δ columns */
(function () {
  'use strict';

  function clearBadges(root) {
    if (!root) return;
    root.querySelectorAll('.delta-badge, .is-up, .is-down, .is-flat, .delta-pos, .delta-neg, .delta-zero').forEach(function (el) {
      el.classList.remove('delta-badge', 'is-up', 'is-down', 'is-flat', 'delta-pos', 'delta-neg', 'delta-zero');
    });
    root.querySelectorAll('.cell-stack').forEach(function (wrap) {
      var parent = wrap.parentNode;
      if (!parent) return;
      while (wrap.firstChild) parent.insertBefore(wrap.firstChild, wrap);
      parent.removeChild(wrap);
    });
  }

  function parseNum(text) {
    var t = String(text || '').replace(/\s/g, '').replace(',', '.').replace(/[^\d.\-+−–—]/g, '').replace('−', '-').replace('–', '-').replace('—', '-');
    if (!t || t === '-' || t === '+') return null;
    var v = parseFloat(t);
    return isNaN(v) ? null : v;
  }

  function badgeKind(text) {
    var t = String(text || '').trim();
    if (!t || t === '—' || t === '–' || t === '-' || /^нет/i.test(t)) return null;
    var hasSign = /^[+\-−–—]/.test(t.replace(/\s/g, ''));
    var hasPct = /%/.test(t);
    var n = parseNum(t);
    if (n === null) return null;
    if (!hasSign && !hasPct) return null;
    if (n < 0) return 'down';
    if (n > 0) return 'up';
    return 'flat';
  }

  function paintTd(td) {
    if (!td || td.querySelector('canvas, svg, input, button')) return;
    var text = (td.textContent || '').replace(/\s+/g, ' ').trim();
    if (!text) return;
    if ((text.match(/—|–/g) || []).length >= 2) return;
    if (text.split(' ').filter(Boolean).length > 2 && !/^[\d+\-−–—.,%\s]+$/.test(text)) return;
    var kind = badgeKind(text);
    if (!kind) return;
    td.classList.remove('is-up', 'is-down', 'is-flat', 'delta-pos', 'delta-neg', 'delta-zero');
    td.classList.add('delta-badge');
    if (kind === 'up') td.classList.add('is-up', 'delta-pos');
    if (kind === 'down') td.classList.add('is-down', 'delta-neg');
    if (kind === 'flat') td.classList.add('is-flat', 'delta-zero');
  }

  function processOptimizeTable() {
    var root = document.getElementById('reportOptimizeTable');
    if (!root) return;
    clearBadges(root);
    root.querySelectorAll('table tbody tr').forEach(function (tr) {
      var cells = tr.querySelectorAll('td');
      if (cells.length >= 4) {
        paintTd(cells[cells.length - 2]);
        paintTd(cells[cells.length - 1]);
      }
    });
  }

  function processPeriodTable() {
    var root = document.getElementById('reportPeriodTable');
    if (!root) return;
    clearBadges(root);
    root.querySelectorAll('table tbody tr').forEach(function (tr) {
      var cells = tr.querySelectorAll('td');
      cells.forEach(function (td, idx) {
        if (idx === 0) return;
        paintTd(td);
      });
    });
  }

  function run() {
    processOptimizeTable();
    processPeriodTable();
  }

  function boot() {
    run();
    var tab = document.getElementById('reports-tab');
    if (tab) new MutationObserver(function () { run(); }).observe(tab, { childList: true, subtree: true });
    setInterval(run, 3000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
