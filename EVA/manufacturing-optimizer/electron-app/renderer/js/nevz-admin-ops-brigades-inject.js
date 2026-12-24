/* Ensure design assets + ops summary + schedule scaffold + messages tabs */
(function () {
  var css = [
    'css/nevz-admin-operations-light.css',
    'css/nevz-admin-brigades-light.css',
    'css/nevz-admin-workers-light.css',
    'css/nevz-admin-reports-light.css',
    'css/nevz-admin-settings-light.css',
    'css/nevz-admin-schedule-light.css',
    'css/nevz-admin-messages-light.css',
    'css/nevz-admin-sidebar-light-fix.css'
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
  loadScript('js/nevz-admin-reports-enhance.js');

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
            '<button type="button" class="btn btn-outline btn-sm" id="workerSchedNext">›</button></div></div></div>' +
          '<div class="nv-sched-table-wrap"><table class="nv-sched-table"><thead><tr>' +
            '<th>Сотрудник</th><th>Бригада</th><th>Пн</th><th>Вт</th><th>Ср</th><th>Чт</th><th>Пт</th><th>Сб</th><th>Вс</th><th>Итого</th>' +
          '</tr></thead><tbody id="workerScheduleBody"></tbody></table></div>' +
          '<div class="nv-sched-footer"><span id="workerSchedMeta">—</span><div id="workerSchedPager"></div></div></div>';
    }
    var board = document.getElementById('brigadeScheduleBoard');
    if (board && !document.getElementById('brigadeScheduleBody')) {
      board.className = 'nevz-brigade-schedule-board nv-sched-card';
      board.innerHTML =
        '<div class="nv-sched-toolbar"><div class="nv-sched-toolbar-left">' +
          '<select class="input"><option>Профиль: Бригада</option></select>' +
          '<select class="input"><option>Период</option></select></div>' +
          '<button type="button" class="btn btn-primary btn-sm" data-ui-go-tab="calendar">Открыть календарь</button></div>' +
        '<div class="nv-sched-table-wrap"><table class="nv-sched-table"><thead id="brigadeScheduleHead"></thead><tbody id="brigadeScheduleBody"></tbody></table></div>' +
        '<div class="nv-sched-footer"><span id="brigadeSchedMeta">—</span><div id="brigadeSchedPager"></div></div>';
    }
  }

  function ensureMessagesTabs() {
    var group = document.querySelector('[data-nv-tab-group="messages-workspace"]');
    if (!group) return;
    var buttons = group.querySelectorAll('[data-nv-tab-target]');
    buttons.forEach(function (btn) {
      if (btn._nevzMsgBound) return;
      btn._nevzMsgBound = true;
      btn.addEventListener('click', function () {
        var target = btn.getAttribute('data-nv-tab-target');
        buttons.forEach(function (b) {
          var on = b === btn;
          b.classList.toggle('is-active', on);
          b.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        document.querySelectorAll('#messages-tab .nv-subtab-panel').forEach(function (p) {
          var on = p.id === target || p.getAttribute('data-nv-tab-panel') === target;
          p.classList.toggle('is-active', on);
          if (on) p.removeAttribute('hidden');
          else p.setAttribute('hidden', '');
        });
      });
    });
  }

  function boot() {
    ensureOpsSummary();
    ensureScheduleScaffold();
    ensureMessagesTabs();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
