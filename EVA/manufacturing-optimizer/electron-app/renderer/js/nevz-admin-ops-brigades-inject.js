/* Ensure design assets are loaded */
(function () {
  var css = [
    'css/nevz-admin-operations-light.css',
    'css/nevz-admin-brigades-light.css',
    'css/nevz-admin-workers-light.css',
    'css/nevz-admin-reports-light.css',
    'css/nevz-admin-settings-light.css'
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
  if (!document.querySelector('script[src="js/nevz-admin-settings-enhance.js"]')) {
    var s2 = document.createElement('script');
    s2.src = 'js/nevz-admin-settings-enhance.js';
    document.body ? document.body.appendChild(s2) : document.head.appendChild(s2);
  }
  function ensureOpsSummary() {
    var tab = document.getElementById('operations-tab');
    if (!tab) return;
    var existingPag = document.getElementById('operationsPagination');
    if (!document.getElementById('nevzOpsSummary')) {
      var bar = document.createElement('div');
      bar.className = 'nevz-ops-summary';
      bar.id = 'nevzOpsSummary';
      bar.setAttribute('aria-label', 'Сводка операций');
      bar.innerHTML =
        '<div class="nevz-ops-chips">' +
          '<span class="nevz-ops-chip is-total">Всего: <strong id="opsChipTotal">—</strong></span>' +
          '<span class="nevz-ops-chip is-done"><span class="dot"></span>Завершено: <strong id="opsChipDone">—</strong></span>' +
          '<span class="nevz-ops-chip is-active"><span class="dot"></span>В работе: <strong id="opsChipActive">—</strong></span>' +
          '<span class="nevz-ops-chip is-pending"><span class="dot"></span>Ожидают: <strong id="opsChipPending">—</strong></span>' +
          '<span class="nevz-ops-chip is-blocked"><span class="dot"></span>Блок: <strong id="opsChipBlocked">—</strong></span>' +
        '</div>';
      tab.insertBefore(bar, tab.firstChild);
    }
    var summary = document.getElementById('nevzOpsSummary');
    if (summary && existingPag && !summary.contains(existingPag)) {
      existingPag.classList.add('nevz-ops-pagination');
      summary.appendChild(existingPag);
    } else if (summary && !document.getElementById('operationsPagination')) {
      var pag = document.createElement('div');
      pag.className = 'pagination nevz-ops-pagination';
      pag.id = 'operationsPagination';
      pag.innerHTML =
        '<button class="page-btn" id="prevPage" disabled type="button">← Назад</button>' +
        '<span class="page-info" id="pageInfo">1</span>' +
        '<button class="page-btn" id="nextPage" disabled type="button">Вперёд →</button>';
      summary.appendChild(pag);
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ensureOpsSummary);
  else ensureOpsSummary();
})();
