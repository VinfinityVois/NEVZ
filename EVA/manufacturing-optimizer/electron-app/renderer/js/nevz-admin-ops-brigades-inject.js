/* Ensure ops/brigades design assets are loaded */
(function () {
  var css = [
    'css/nevz-admin-operations-light.css',
    'css/nevz-admin-brigades-light.css'
  ];
  css.forEach(function (href) {
    if (document.querySelector('link[href="' + href + '"]')) return;
    var l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = href;
    document.head.appendChild(l);
  });
  if (!document.querySelector('script[src="js/nevz-admin-operations-enhance.js"]')) {
    var s = document.createElement('script');
    s.src = 'js/nevz-admin-operations-enhance.js';
    document.body ? document.body.appendChild(s) : document.head.appendChild(s);
  }
  function ensureOpsSummary() {
    var tab = document.getElementById('operations-tab');
    if (!tab || document.getElementById('nevzOpsSummary')) return;
    var bar = document.createElement('div');
    bar.className = 'nevz-ops-summary';
    bar.id = 'nevzOpsSummary';
    bar.setAttribute('aria-label', 'Сводка операций');
    bar.innerHTML =
      '<span class="nevz-ops-chip is-total">Всего: <strong id="opsChipTotal">—</strong></span>' +
      '<span class="nevz-ops-chip is-done"><span class="dot"></span>Завершено: <strong id="opsChipDone">—</strong></span>' +
      '<span class="nevz-ops-chip is-active"><span class="dot"></span>В работе: <strong id="opsChipActive">—</strong></span>' +
      '<span class="nevz-ops-chip is-pending"><span class="dot"></span>Ожидают: <strong id="opsChipPending">—</strong></span>' +
      '<span class="nevz-ops-chip is-blocked"><span class="dot"></span>Блок: <strong id="opsChipBlocked">—</strong></span>';
    tab.insertBefore(bar, tab.firstChild);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ensureOpsSummary);
  else ensureOpsSummary();
})();
