/* График сотрудников: строится из сохранённого календарного плана.
 * Личных смен в системе нет, поэтому сотрудник видит работы своей бригады. */
(function () {
  'use strict';

  const PAGE_SIZE = 20;
  const state = { week: null, page: 1, search: '', brigade: '' };
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const panel = () => document.getElementById('workers-schedule');

  async function loadPlan() {
    const manager = window.productionCalendarManager;
    if (manager?.lastPlan?.calendar_aware === true) return manager.lastPlan;
    const auth = window.electronAPI?.storage?.get('auth');
    if (!auth?.token) throw new Error('Нет активной сессии администратора.');
    const response = await fetch('http://127.0.0.1:8000/ai/calendar/plan/latest', {
      headers: { Authorization: 'Bearer ' + auth.token }
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || 'HTTP ' + response.status);
    return data.snapshot?.plan || null;
  }

  // Календарные даты храним как UTC-полночь, время переводим в часовой пояс завода.
  function parts(value, timeZone) {
    const list = new Intl.DateTimeFormat('en-CA', {
      timeZone, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
    }).formatToParts(new Date(value));
    const p = Object.fromEntries(list.map((x) => [x.type, x.value]));
    return { day: p.year + '-' + p.month + '-' + p.day, time: p.hour + ':' + p.minute };
  }
  const addDays = (day, n) => new Date(Date.parse(day + 'T00:00:00Z') + n * 86400000).toISOString().slice(0, 10);
  const mondayOf = (day) => addDays(day, -((new Date(day + 'T00:00:00Z').getUTCDay() + 6) % 7));

  // brigade_id -> день -> интервалы
  function index(plan) {
    const timeZone = plan.calendar_timezone || 'Europe/Moscow';
    const map = new Map();
    let first = null;
    (plan.tasks || []).forEach((task) => {
      const segments = task.segments?.length ? task.segments : [{ start: task.start, end: task.end }];
      segments.forEach((segment) => {
        const from = Date.parse(segment.start), to = Date.parse(segment.end);
        if (!Number.isFinite(from) || !Number.isFinite(to)) return;
        const start = parts(from, timeZone);
        const key = task.brigade_id + '|' + start.day;
        if (!map.has(key)) map.set(key, []);
        map.get(key).push({ from, to, start: start.time, end: parts(to, timeZone).time, task: task.op_number ?? task.id });
        if (!first || start.day < first) first = start.day;
      });
    });
    return { map, first };
  }

  function cell(items) {
    if (!items?.length) return { html: '<div class="nv-day-off">Нет работ</div>', hours: 0 };
    items.sort((a, b) => a.from - b.from);
    // Параллельные операции не должны удваивать часы.
    let total = 0, end = 0;
    items.forEach((x) => { total += Math.max(0, x.to - Math.max(x.from, end)); end = Math.max(end, x.to); });
    const hours = total / 3600000;
    const last = items.reduce((a, b) => (b.to > a.to ? b : a));
    const title = items.map((x) => x.start + '–' + x.end + ' · операция №' + x.task).join('\n');
    return {
      hours,
      html: '<div class="nv-shift-bar" title="' + esc(title) + '"><span class="nv-shift-time">' + items[0].start + ' – ' + last.end +
        '</span><span class="nv-shift-hours">' + hours.toFixed(1) + ' ч · операций: ' + items.length + '</span></div>'
    };
  }

  async function render() {
    const root = panel();
    if (!root || root.hidden) return;
    const workers = window.allWorkersCache || [];
    const brigades = window.allBrigadesCache || [];
    let plan;
    try { plan = await loadPlan(); } catch (error) {
      root.innerHTML = '<div class="nv-sched-banner">Не удалось загрузить план: ' + esc(error.message) + '</div>';
      return;
    }
    if (!plan) {
      root.innerHTML = '<div class="nv-sched-banner">Сохранённого календарного плана нет. Рассчитайте его в разделе «Календарь и графики».</div>';
      return;
    }
    const { map, first } = index(plan);
    if (!state.week) state.week = mondayOf(first || new Date().toISOString().slice(0, 10));
    const days = Array.from({ length: 7 }, (_, i) => addDays(state.week, i));
    const query = state.search.trim().toLowerCase();
    const list = workers.filter((w) =>
      (!state.brigade || String(w.brigade_id) === state.brigade) &&
      (!query || [w.name, w.position, w.login].join(' ').toLowerCase().includes(query)));
    const pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
    state.page = Math.min(Math.max(1, state.page), pages);
    const name = (id) => brigades.find((b) => String(b.id) === String(id))?.name || (id == null ? '—' : 'Бригада ' + id);
    const label = (day) => new Intl.DateTimeFormat('ru-RU', { weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'UTC' })
      .format(new Date(day + 'T00:00:00Z'));

    const rows = list.slice((state.page - 1) * PAGE_SIZE, state.page * PAGE_SIZE).map((w) => {
      let total = 0;
      const cells = days.map((day) => {
        const c = cell(map.get(w.brigade_id + '|' + day));
        total += c.hours;
        return '<td class="nv-day-cell">' + c.html + '</td>';
      }).join('');
      return '<tr><td><div class="nv-sched-emp-name">' + esc(w.name || 'Без имени') + '</div><div class="nv-sched-emp-role">' +
        esc(w.position || 'Сотрудник') + '</div></td><td><span class="nv-sched-brigade-pill">' + esc(name(w.brigade_id)) +
        '</span></td>' + cells + '<td class="nv-sched-total">' + total.toFixed(1) + ' ч</td></tr>';
    }).join('');

    const focused = document.activeElement?.id === 'workerSchedSearch';
    root.innerHTML =
      '<div class="nv-sched-banner">Показаны работы бригады сотрудника по сохранённому плану. Личные смены и отпуска не учитываются.</div>' +
      '<div class="nv-sched-bar">' +
        '<input id="workerSchedSearch" class="input" placeholder="Поиск сотрудника" value="' + esc(state.search) + '">' +
        '<select id="workerSchedBrigade" class="input"><option value="">Все бригады</option>' + brigades.map((b) =>
          '<option value="' + esc(b.id) + '"' + (String(b.id) === state.brigade ? ' selected' : '') + '>' + esc(b.name) + '</option>').join('') + '</select>' +
        '<div class="nv-sched-pages">' +
          '<button type="button" class="btn btn-outline" data-page="-1" aria-label="Предыдущая страница">←</button>' +
          '<span>Страница ' + state.page + ' из ' + pages + '</span>' +
          '<button type="button" class="btn btn-outline" data-page="1" aria-label="Следующая страница">→</button>' +
        '</div>' +
      '</div>' +
      '<div class="nv-sched-bar">' +
        '<button type="button" class="btn btn-outline" data-week="-7">‹ Неделя</button>' +
        '<strong>' + label(days[0]) + ' — ' + label(days[6]) + '</strong>' +
        '<button type="button" class="btn btn-outline" data-week="7">Неделя ›</button>' +
      '</div>' +
      '<div class="nv-sched-card"><div class="nv-sched-table-wrap" style="overflow-x:auto"><table class="nv-sched-table"><thead><tr><th>Сотрудник</th><th>Бригада</th>' +
        days.map((d) => '<th>' + label(d) + '</th>').join('') + '<th>Итого</th></tr></thead><tbody>' +
        (rows || '<tr><td colspan="10">Сотрудники не найдены</td></tr>') + '</tbody></table></div></div>';

    const search = root.querySelector('#workerSchedSearch');
    search.addEventListener('input', () => { state.search = search.value; state.page = 1; render(); });
    if (focused) { search.focus(); search.setSelectionRange(search.value.length, search.value.length); }
    root.querySelector('#workerSchedBrigade').addEventListener('change', (e) => { state.brigade = e.target.value; state.page = 1; render(); });
    root.querySelectorAll('[data-week]').forEach((b) => b.addEventListener('click', () => { state.week = addDays(state.week, Number(b.dataset.week)); render(); }));
    root.querySelectorAll('[data-page]').forEach((b) => b.addEventListener('click', () => { state.page += Number(b.dataset.page); render(); }));
  }

  window.addEventListener('nevz:subtabchange', (e) => { if (e.detail?.panel === 'workers-schedule') render(); });
  window.addEventListener('nevz:calendar-plan-updated', () => { state.week = null; render(); });
  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-open-subtab="workers-schedule"], #workers-schedule-tab')) setTimeout(render, 200);
  });
})();
