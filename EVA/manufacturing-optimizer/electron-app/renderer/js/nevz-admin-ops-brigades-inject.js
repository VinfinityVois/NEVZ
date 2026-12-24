/* Ensure design assets are loaded */
(function () {
  var css = [
    'css/nevz-admin-operations-light.css',
    'css/nevz-admin-brigades-light.css',
    'css/nevz-admin-workers-light.css',
    'css/nevz-admin-reports-light.css',
    'css/nevz-admin-settings-light.css',
    'css/nevz-admin-schedule-light.css'
  ];
  css.forEach(function (href) {
    if (document.querySelector('link[href="' + href + '"]')) return;
    var l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = href;
    document.head.appendChild(l);
  });
  function loadScript(src) {
    if (document.querySelector('script[src="' + src + '"]')) return;
    var s = document.createElement('script');
    s.src = src;
    (document.body || document.head).appendChild(s);
  }
  loadScript('js/nevz-admin-operations-enhance.js');
  loadScript('js/nevz-admin-settings-enhance.js');
  loadScript('js/nevz-admin-schedule-enhance.js');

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

  function ensureScheduleScaffold() {
    var ws = document.getElementById('workers-schedule');
    if (ws && !document.getElementById('workerScheduleBody')) {
      ws.className = 'nv-subtab-panel';
      ws.innerHTML =
        '<div class="nv-sched-banner" role="note"><span class="nv-sched-banner-ico">ℹ</span><span>В текущей модели график сотрудника определяется расписанием назначенной бригады.</span></div>' +
        '<div class="nv-sched-card" id="workerScheduleBoard">' +
          '<div class="nv-sched-toolbar"><div class="nv-sched-toolbar-left">' +
            '<input type="search" class="input" id="workerSchedSearch" placeholder="Поиск сотрудника...">' +
            '<select class="input" id="workerSchedBrigade"><option value="">Бригада: Все бригады</option></select>' +
            '<div class="nv-sched-week-nav"><button type="button" class="btn btn-outline btn-sm" id="workerSchedPrev">‹</button>' +
            '<span class="nv-sched-week-label" id="workerSchedWeekLabel">21 – 27 Декабря 2026</span>' +
            '<button type="button" class="btn btn-outline btn-sm" id="workerSchedNext">›</button></div>' +
            '<div class="nv-sched-view-toggle"><button type="button" class="nv-sched-view-btn is-active" data-view="week">Неделя</button>' +
            '<button type="button" class="nv-sched-view-btn" data-view="month">Месяц</button></div></div>' +
            '<div class="nv-sched-legend"><span class="nv-leg"><i class="nv-leg-dot is-shift"></i> Смена бригады</span>' +
            '<span class="nv-leg"><i class="nv-leg-dot is-off"></i> Выходной</span></div></div>' +
          '<div class="nv-sched-table-wrap"><table class="nv-sched-table" id="workerScheduleTable"><thead><tr>' +
            '<th>Сотрудник / должность</th><th>Бригада</th><th>Пн</th><th>Вт</th><th>Ср</th><th>Чт</th><th>Пт</th><th>Сб</th><th>Вс</th><th>Итого ч.</th>' +
          '</tr></thead><tbody id="workerScheduleBody"></tbody></table></div>' +
          '<div class="nv-sched-footer"><span class="nv-sched-footer-meta" id="workerSchedMeta">—</span><div class="nv-sched-pager" id="workerSchedPager"></div></div>' +
        '</div>';
    }
    var board = document.getElementById('brigadeScheduleBoard');
    if (board && !document.getElementById('brigadeScheduleBody')) {
      board.className = 'nevz-brigade-schedule-board nv-sched-card';
      board.innerHTML =
        '<div class="nv-sched-toolbar"><div class="nv-sched-toolbar-left">' +
          '<select class="input" id="brigadeSchedProfile"><option>Профиль: Бригада</option></select>' +
          '<select class="input" id="brigadeSchedPeriod"><option>Период: Декабрь 2026</option></select>' +
          '<div class="nv-sched-view-toggle"><button type="button" class="nv-sched-view-btn is-active">Неделя</button>' +
          '<button type="button" class="nv-sched-view-btn">Месяц</button></div>' +
          '<span class="nv-sched-readonly-hint">Только просмотр · График наследуется из календаря производства</span></div>' +
          '<div class="nv-sched-toolbar-right"><div class="nv-sched-legend">' +
            '<span class="nv-leg"><i class="nv-leg-chip is-s1"></i> Смена 1</span>' +
            '<span class="nv-leg"><i class="nv-leg-chip is-s2"></i> Смена 2</span>' +
            '<span class="nv-leg"><i class="nv-leg-chip is-to"></i> ТО / Простой</span>' +
            '<span class="nv-leg"><i class="nv-leg-chip is-off"></i> Выходной</span></div>' +
            '<button type="button" class="btn btn-primary btn-sm" data-ui-go-tab="calendar">Открыть календарь производства</button></div></div>' +
        '<div class="nv-sched-table-wrap"><table class="nv-sched-table nv-brigade-sched-table" id="brigadeScheduleTable">' +
          '<thead id="brigadeScheduleHead"></thead><tbody id="brigadeScheduleBody"></tbody></table></div>' +
        '<div class="nv-sched-footer"><span class="nv-sched-footer-meta" id="brigadeSchedMeta">—</span><div class="nv-sched-pager" id="brigadeSchedPager"></div></div>';
    }
  }

  function boot() {
    ensureOpsSummary();
    ensureScheduleScaffold();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
