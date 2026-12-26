/* Visual timeline bars + week axis for calendar (design only) */
(function () {
  'use strict';

  function toMin(v) {
    if (!v || !String(v).includes(':')) return null;
    const [h, m] = String(v).split(':').map(Number);
    if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
    return h * 60 + m;
  }

  // Загрузка постов: доля каждого часа, когда пост занят по сохранённому плану.
  let loadDay = '';
  let shownPlan = null;

  function hourLoad(plan) {
    const timeZone = plan.calendar_timezone || 'Europe/Moscow';
    const clock = new Intl.DateTimeFormat('en-CA', {
      timeZone, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
    });
    const busy = new Map(); // пост -> "дата|час" -> интервалы минут внутри часа
    let first = null;
    let last = null;
    (plan.tasks || []).forEach((task) => {
      if (task.post == null) return;
      const segments = task.segments?.length ? task.segments : [{ start: task.start, end: task.end }];
      segments.forEach((segment) => {
        let from = Date.parse(segment.start);
        const to = Date.parse(segment.end);
        if (!Number.isFinite(from) || !Number.isFinite(to)) return;
        while (from < to) {
          const p = Object.fromEntries(clock.formatToParts(from).map((x) => [x.type, x.value]));
          const date = p.year + '-' + p.month + '-' + p.day;
          const minute = Number(p.minute);
          const length = Math.min(60 - minute, (to - from) / 60000);
          if (!busy.has(task.post)) busy.set(task.post, new Map());
          const key = date + '|' + Number(p.hour);
          const cells = busy.get(task.post);
          if (!cells.has(key)) cells.set(key, []);
          cells.get(key).push([minute, minute + length]);
          if (!first || date < first) first = date;
          if (!last || date > last) last = date;
          from += length * 60000;
        }
      });
    });
    return { busy, first, last };
  }

  // Параллельные операции на посту не должны давать больше 100 %.
  function covered(intervals) {
    let total = 0;
    let end = 0;
    intervals.sort((a, b) => a[0] - b[0]).forEach(([a, b]) => {
      total += Math.max(0, b - Math.max(a, end));
      end = Math.max(end, b);
    });
    return total;
  }

  // Выбранный день показывается и в редакторе смен (0 в редакторе это понедельник).
  function filterDayCards() {
    const selected = loadDay === '' ? null : String((Number(loadDay) + 6) % 7);
    document.querySelectorAll('#calendarWeekEditor .calendar-day-card').forEach((card) => {
      const hide = selected !== null && card.dataset.weekday !== selected;
      if (card.style.display !== (hide ? 'none' : '')) card.style.display = hide ? 'none' : '';
    });
  }

  function renderLoad() {
    const box = document.getElementById('nvPostLoad');
    if (!box) return;
    const plan = window.productionCalendarManager?.lastPlan || null;
    shownPlan = plan;
    const data = plan ? hourLoad(plan) : null;
    if (!data || !data.busy.size) {
      box.innerHTML = '<div class="nv-load-empty">Загрузка постов появится после расчёта календарного плана.</div>';
      return;
    }
    // Все даты плана, подходящие под выбранный день недели.
    const dates = [];
    for (let t = Date.parse(data.first); t <= Date.parse(data.last); t += 86400000) {
      const weekday = String(new Date(t).getUTCDay());
      const date = new Date(t).toISOString().slice(0, 10);
      const idle = (weekday === '0' || weekday === '6') &&
        ![...data.busy.values()].some((cells) => [...cells.keys()].some((k) => k.startsWith(date)));
      if (loadDay === '' ? !idle : weekday === loadDay) dates.push(date);
    }
    const ru = (d) => d.split('-').reverse().join('.');
    const days = [['', 'Все дни'], ['1', 'Пн'], ['2', 'Вт'], ['3', 'Ср'], ['4', 'Чт'], ['5', 'Пт'], ['6', 'Сб'], ['0', 'Вс']];
    const rows = [...data.busy.keys()].sort((a, b) => Number(a) - Number(b)).map((post) => {
      const cells = data.busy.get(post);
      let sum = 0;
      let html = '';
      for (let hour = 0; hour < 24; hour++) {
        const minutes = dates.reduce((n, d) => n + covered(cells.get(d + '|' + hour) || []), 0);
        const share = dates.length ? minutes / (dates.length * 60) : 0;
        sum += share;
        const percent = Math.round(share * 100);
        const color = share >= 0.85 ? '#ef4444' : share >= 0.6 ? '#f59e0b' : 'rgba(37,99,235,' + (share ? 0.2 + share : 0) + ')';
        html += '<i class="nv-load-cell"' + (share ? ' style="background:' + color + '"' : '') +
          ' title="Пост ' + Number(post) + ', ' + hour + ':00–' + (hour + 1) + ':00: занят ' + percent + ' %"></i>';
      }
      return '<div class="nv-load-row"><span>Пост ' + Number(post) + '</span>' + html +
        '<b>' + Math.round((sum / 24) * 100) + ' %</b></div>';
    }).join('');
    let axis = '';
    for (let hour = 0; hour < 24; hour += 4) axis += '<em>' + String(hour).padStart(2, '0') + ':00</em>';
    box.innerHTML =
      '<div class="nv-load-head"><strong>Загрузка постов по часам</strong>' +
      '<div class="nv-day-switch" role="group" aria-label="День недели">' + days.map(([v, label]) =>
        '<button type="button" data-day="' + v + '" aria-pressed="' + (v === loadDay) + '">' + label + '</button>').join('') + '</div>' +
      '<span>В среднем за ' + ru(data.first) + ' – ' + ru(data.last) + '</span></div>' +
      '<div class="nv-load-row nv-load-axis"><span></span>' + axis + '<b>сутки</b></div>' + rows +
      '<div class="nv-load-legend"><i style="background:rgba(37,99,235,.5)"></i>до 60 %' +
      '<i style="background:#f59e0b"></i>60–84 %<i style="background:#ef4444"></i>85 % и выше</div>';
    box.querySelectorAll('[data-day]').forEach((b) => b.addEventListener('click', () => {
      loadDay = b.dataset.day;
      renderLoad();
    }));
    filterDayCards();
  }

  function ensureWeekChrome(root) {
    const panel = root.closest('.calendar-week-panel') || root.parentElement;
    if (!panel) return;
    const body = panel.querySelector('.calendar-panel-body') || panel;
    if (body.querySelector('.nv-cal-week-toolbar')) return;

    const toolbar = document.createElement('div');
    toolbar.className = 'nv-cal-week-toolbar';
    toolbar.innerHTML =
      '<div class="nv-cal-week-tabs">' +
        '<button type="button" class="nv-cal-week-tab is-active" data-nv-cal-tab="shifts">Смены</button>' +
        '<button type="button" class="nv-cal-week-tab" data-nv-cal-tab="breaks">Правила прерывания</button>' +
      '</div>' +
      '<div class="nv-post-load" id="nvPostLoad"></div>';

    body.insertBefore(toolbar, root);

    toolbar.querySelectorAll('.nv-cal-week-tab').forEach((btn) => {
      btn.addEventListener('click', () => {
        toolbar.querySelectorAll('.nv-cal-week-tab').forEach((b) => b.classList.remove('is-active'));
        btn.classList.add('is-active');
        const rules = btn.dataset.nvCalTab === 'breaks';
        const panel = document.querySelector('#calendar-tab .calendar-policies-panel');
        const body = toolbar.parentElement;
        if (panel && panel.parentElement !== body) body.appendChild(panel);
        if (panel) panel.style.setProperty('display', rules ? 'block' : 'none', 'important');
        ['nvPostLoad', 'calendarWeekEditor'].forEach((id) => {
          const el = document.getElementById(id);
          if (el) el.style.setProperty('display', rules ? 'none' : '', rules ? 'important' : '');
        });
      });
    });
  }

  function enhance() {
    const root = document.getElementById('calendarWeekEditor');
    if (!root) return;
    ensureWeekChrome(root);
    filterDayCards();
    if (shownPlan !== (window.productionCalendarManager?.lastPlan || null) ||
        !document.getElementById('nvPostLoad')?.childElementCount) renderLoad();

    root.querySelectorAll('.calendar-shift-card').forEach((card) => {
      const old = card.querySelector('.nv-cal-tl');
      if (old) old.remove();

      const start = card.querySelector('[data-field="start"]')?.value
        || card.querySelector('input[type="time"]')?.value;
      let end = card.querySelector('[data-field="end"]')?.value;
      const endInputs = card.querySelectorAll('[data-field="end"], input[type="time"]');
      if (!end && endInputs.length > 1) end = endInputs[1].value;

      let s = toMin(start);
      let e = toMin(end);
      if (s == null || e == null) {
        const txt = card.textContent || '';
        const m = txt.match(/(\d{1,2}:\d{2})\s*[–\-—]\s*(\d{1,2}:\d{2})/);
        if (m) { s = toMin(m[1]); e = toMin(m[2]); }
      }
      if (s == null || e == null) return;
      if (e <= s) e += 24 * 60;
      const day = 24 * 60;
      const tl = document.createElement('div');
      tl.className = 'nv-cal-tl';
      const fill = document.createElement('div');
      fill.className = 'nv-cal-tl-fill';
      fill.style.left = (s / day) * 100 + '%';
      fill.style.width = Math.max(((e - s) / day) * 100, 0.5) + '%';
      tl.appendChild(fill);

      card.querySelectorAll('.calendar-break-row').forEach((row) => {
        const bs = toMin(row.querySelector('[data-field="break-start"]')?.value);
        const be = toMin(row.querySelector('[data-field="break-end"]')?.value);
        if (bs == null || be == null) return;
        const b = document.createElement('div');
        b.className = 'nv-cal-tl-break';
        let be2 = be;
        if (be2 < bs) be2 += day;
        b.style.left = (bs / day) * 100 + '%';
        b.style.width = Math.max(((be2 - bs) / day) * 100, 0.3) + '%';
        tl.appendChild(b);
      });

      card.appendChild(tl);
    });
  }

  function boot() {
    const root = document.getElementById('calendarWeekEditor');
    if (!root) { setTimeout(boot, 400); return; }

    // enhance() mutates descendants of root. Disconnect while it runs so
    // its own insert/remove operations cannot recursively trigger the observer.
    const options = { childList: true, subtree: true };
    const obs = new MutationObserver(() => run());

    function run() {
      obs.disconnect();
      try {
        enhance();
      } finally {
        obs.observe(root, options);
      }
    }

    root.addEventListener('change', run, true);
    root.addEventListener('input', run, true);
    window.addEventListener('nevz:calendar-plan-updated', renderLoad);
    window.addEventListener('nevz:subtabchange', renderLoad);
    document.querySelector('.nav-item[data-tab="calendar"]')?.addEventListener('click', () => setTimeout(renderLoad, 300));
    run();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
