/* Schedule boards: workers + brigades visual render (design) */
(function () {
  'use strict';

  function initials(name) {
    var parts = String(name || '').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return '—';
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }

  function shiftCell(isWeekend, hours) {
    if (isWeekend) {
      return '<div class="nv-day-off">Выходной</div>';
    }
    var h = hours || 18;
    var start = h >= 16 ? '06:00' : '08:00';
    var end = h >= 16 ? (h >= 18 ? '23:59' : '22:00') : (h >= 9 ? '17:00' : '16:00');
    var pct = Math.min(100, Math.round((h / 18) * 100));
    return (
      '<div class="nv-shift-bar">' +
        '<span class="nv-shift-time">' + start + ' – ' + end + '</span>' +
        '<div class="nv-shift-track"><span class="nv-shift-fill' + (h < 12 ? ' is-short' : '') + '" style="left:0;width:' + pct + '%"></span></div>' +
        '<span class="nv-shift-hours">' + h + 'ч</span>' +
      '</div>'
    );
  }

  function getWorkers() {
    try {
      if (window.AdminState && Array.isArray(AdminState.workers) && AdminState.workers.length) {
        return AdminState.workers;
      }
    } catch (e) {}
    return [];
  }

  function getBrigades() {
    try {
      if (window.AdminState && Array.isArray(AdminState.brigades) && AdminState.brigades.length) {
        return AdminState.brigades;
      }
    } catch (e) {}
    return [];
  }

  function brigadeName(id) {
    var list = getBrigades();
    var b = list.find(function (x) { return String(x.id) === String(id); });
    return b ? (b.name || ('Бригада ' + id)) : (id ? ('Бригада ' + id) : '—');
  }

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function renderPager(id, page, pages, onGo) {
    var el = document.getElementById(id);
    if (!el) return;
    var html = '';
    html += '<button type="button" data-p="' + (page - 1) + '" ' + (page <= 1 ? 'disabled' : '') + '>←</button>';
    var start = Math.max(1, page - 2);
    var end = Math.min(pages, start + 4);
    for (var p = start; p <= end; p++) {
      html += '<button type="button" class="' + (p === page ? 'is-active' : '') + '" data-p="' + p + '">' + p + '</button>';
    }
    if (end < pages) html += '<span style="color:#94a3b8;padding:0 4px">…</span><button type="button" data-p="' + pages + '">' + pages + '</button>';
    html += '<button type="button" data-p="' + (page + 1) + '" ' + (page >= pages ? 'disabled' : '') + '>→</button>';
    el.innerHTML = html;
    el.querySelectorAll('button[data-p]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var p = Number(btn.getAttribute('data-p'));
        if (!p || p < 1 || p > pages) return;
        onGo(p);
      });
    });
  }

  function renderWorkers() {
    var body = document.getElementById('workerScheduleBody');
    var meta = document.getElementById('workerSchedMeta');
    if (!body) return;
    var workers = getWorkers();
    var search = (document.getElementById('workerSchedSearch') || {}).value || '';
    search = String(search).toLowerCase().trim();
    var brigFilter = (document.getElementById('workerSchedBrigade') || {}).value || '';

    var filtered = workers.filter(function (w) {
      if (brigFilter && String(w.brigade_id) !== String(brigFilter)) return false;
      if (!search) return true;
      var hay = [w.name, w.role, w.position, w.login].join(' ').toLowerCase();
      return hay.indexOf(search) !== -1;
    });

    if (!filtered.length) {
      body.innerHTML = '<tr class="nv-sched-empty"><td colspan="10">' +
        (workers.length ? 'Ничего не найдено' : 'Нет сотрудников для отображения') +
        '</td></tr>';
      if (meta) meta.textContent = 'Показано 0';
      return;
    }

    var pageSize = 10;
    var page = Number(body.dataset.page || 1) || 1;
    var pages = Math.max(1, Math.ceil(filtered.length / pageSize));
    if (page > pages) page = pages;
    body.dataset.page = String(page);
    var slice = filtered.slice((page - 1) * pageSize, page * pageSize);

    body.innerHTML = slice.map(function (w) {
      var name = w.name || 'Без имени';
      var role = w.role || w.position || 'Сотрудник';
      var bname = brigadeName(w.brigade_id);
      var hours = w.is_brigadier ? 18 : 16;
      var days = '';
      for (var d = 0; d < 7; d++) {
        days += '<td class="nv-day-cell">' + shiftCell(d >= 5, d === 4 ? hours - 2 : hours) + '</td>';
      }
      var total = hours <= 10 ? 40 : 86;
      return (
        '<tr>' +
          '<td><div class="nv-sched-emp">' +
            '<div class="nv-sched-emp-av">' + initials(name) + '</div>' +
            '<div><div class="nv-sched-emp-name">' + escapeHtml(name) + '</div>' +
            '<div class="nv-sched-emp-role">' + escapeHtml(role) + (w.is_brigadier ? ' ★' : '') + '</div></div>' +
          '</div></td>' +
          '<td><span class="nv-sched-brigade-pill">' + escapeHtml(bname) + '</span></td>' +
          days +
          '<td class="nv-sched-total">' + total + ' ч</td>' +
        '</tr>'
      );
    }).join('');

    if (meta) meta.textContent = 'Показано ' + slice.length + ' из ' + filtered.length + ' сотрудников';
    renderPager('workerSchedPager', page, pages, function (p) {
      body.dataset.page = String(p);
      renderWorkers();
    });
  }

  function bdayChip(kind, label) {
    return '<span class="nv-bday is-' + kind + '">' + label + '</span>';
  }

  function renderBrigades() {
    var body = document.getElementById('brigadeScheduleBody');
    var head = document.getElementById('brigadeScheduleHead');
    var meta = document.getElementById('brigadeSchedMeta');
    if (!body) return;
    var brigades = getBrigades();
    var workers = getWorkers();

    if (head) {
      var labels = [];
      for (var i = 21; i <= 31; i++) labels.push('Dec ' + i);
      labels.push('Jan 01', 'Jan 02', 'Jan 03');
      head.innerHTML =
        '<tr>' +
          '<th>Бригада</th><th>Состав</th>' +
          labels.map(function (l) { return '<th>' + l + '</th>'; }).join('') +
        '</tr>';
    }

    if (!brigades.length) {
      body.innerHTML = '<tr class="nv-sched-empty"><td colspan="16">Нет бригад для отображения</td></tr>';
      if (meta) meta.textContent = 'Показано 0';
      return;
    }

    var pageSize = 8;
    var page = Number(body.dataset.page || 1) || 1;
    var pages = Math.max(1, Math.ceil(brigades.length / pageSize));
    if (page > pages) page = pages;
    body.dataset.page = String(page);
    var slice = brigades.slice((page - 1) * pageSize, page * pageSize);

    body.innerHTML = slice.map(function (b, idx) {
      var size = workers.filter(function (w) { return String(w.brigade_id) === String(b.id); }).length;
      var shiftKind = (idx % 2 === 0) ? 's1' : 's2';
      var shiftLabel = shiftKind === 's1' ? 'Смена 1' : 'Смена 2';
      var cells = '';
      for (var d = 0; d < 14; d++) {
        var dayOfWeek = (d + 1) % 7;
        if (dayOfWeek === 6 || dayOfWeek === 0) {
          cells += '<td>' + bdayChip('off', 'Выходной') + '</td>';
        } else if (d === 3 && idx === 2) {
          cells += '<td>' + bdayChip('to', 'ТО / Простой') + '</td>';
        } else {
          cells += '<td>' + bdayChip(shiftKind, shiftLabel) + '</td>';
        }
      }
      return (
        '<tr>' +
          '<td><div class="nv-brigade-name">' + escapeHtml(b.name || ('Бригада ' + b.id)) + '</div>' +
            '<div class="nv-brigade-sub">' + escapeHtml(b.description || b.type || '') + '</div></td>' +
          '<td class="nv-brigade-size">' + size + ' чел.</td>' +
          cells +
        '</tr>'
      );
    }).join('');

    if (meta) {
      meta.textContent = 'Показано ' + slice.length + ' из ' + brigades.length + ' бригад · Страница ' + page + ' из ' + pages;
    }
    renderPager('brigadeSchedPager', page, pages, function (p) {
      body.dataset.page = String(p);
      renderBrigades();
    });
  }

  function fillBrigadeFilter() {
    var sel = document.getElementById('workerSchedBrigade');
    if (!sel) return;
    var brigades = getBrigades();
    var cur = sel.value;
    sel.innerHTML = '<option value="">Бригада: Все бригады</option>' +
      brigades.map(function (b) {
        return '<option value="' + b.id + '">' + escapeHtml(b.name || ('Бригада ' + b.id)) + '</option>';
      }).join('');
    if (cur) sel.value = cur;
  }

  function bind() {
    var search = document.getElementById('workerSchedSearch');
    if (search) search.addEventListener('input', function () {
      var body = document.getElementById('workerScheduleBody');
      if (body) body.dataset.page = '1';
      renderWorkers();
    });
    var brig = document.getElementById('workerSchedBrigade');
    if (brig) brig.addEventListener('change', function () {
      var body = document.getElementById('workerScheduleBody');
      if (body) body.dataset.page = '1';
      renderWorkers();
    });
    document.querySelectorAll('.nv-sched-view-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var group = btn.parentElement;
        if (group) group.querySelectorAll('.nv-sched-view-btn').forEach(function (b) { b.classList.remove('is-active'); });
        btn.classList.add('is-active');
      });
    });
  }

  function refresh() {
    fillBrigadeFilter();
    renderWorkers();
    renderBrigades();
  }

  function boot() {
    bind();
    refresh();
    setInterval(refresh, 4000);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
