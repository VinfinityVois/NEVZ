/* safe CSS.escape polyfill */
(function(){if(!window.CSS) window.CSS={}; if(typeof CSS.escape!=='function'){CSS.escape=function(s){return String(s).replace(/[^a-zA-Z0-9_-]/g,function(c){return '\\'+c;});};}})();
/* NEVZ Gantt — mockup timeline (bars, deps, avatars, now-line) */
(function () {
  'use strict';

  const MONTHS_RU = ['Янв','Фев','Мар','Апр','Май','Июн','Июл','Авг','Сен','Окт','Ноя','Дек'];
  const MONTHS_FULL = ['ДЕКАБРЬ','ЯНВАРЬ','ФЕВРАЛЬ','МАРТ','АПРЕЛЬ','МАЙ','ИЮНЬ','ИЮЛЬ','АВГУСТ','СЕНТЯБРЬ','ОКТЯБРЬ','НОЯБРЬ','ДЕКАБРЬ'];
  // index by getMonth(): 0=Янв ... so MONTHS_FULL should be standard
  const MONTHS_HEAD = ['ЯНВАРЬ','ФЕВРАЛЬ','МАРТ','АПРЕЛЬ','МАЙ','ИЮНЬ','ИЮЛЬ','АВГУСТ','СЕНТЯБРЬ','ОКТЯБРЬ','НОЯБРЬ','ДЕКАБРЬ'];

  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  function toDate(v) {
    if (!v) return null;
    const d = new Date(v);
    return Number.isFinite(d.getTime()) ? d : null;
  }
  function startOfDay(d) {
    const x = new Date(d); x.setHours(0, 0, 0, 0); return x;
  }
  function addDays(d, n) {
    const x = new Date(d); x.setDate(x.getDate() + n); return x;
  }
  function daysBetween(a, b) {
    return Math.round((startOfDay(b) - startOfDay(a)) / 86400000);
  }
  function truncate(s, n) {
    s = String(s || '');
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }
  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }
  function hashHue(str) {
    let h = 0;
    String(str || '').split('').forEach(c => { h = (h * 31 + c.charCodeAt(0)) | 0; });
    return Math.abs(h) % 360;
  }

  function statusMeta(status, isCritical) {
    if (isCritical) return { label: 'Критический путь', cls: 'is-crit', bar: 'crit' };
    const s = String(status || 'pending').toLowerCase();
    if (s === 'completed' || s === 'done') return { label: 'Завершено', cls: 'is-done', bar: 'done' };
    if (s === 'in_progress' || s === 'in-progress' || s === 'running') return { label: 'В работе', cls: 'is-work', bar: 'work' };
    if (s === 'blocked') return { label: 'Блок', cls: 'is-block', bar: 'block' };
    return { label: 'Ожидает', cls: 'is-wait', bar: 'wait' };
  }

  function isCritical(op, number) {
    if (op && op.is_critical) return true;
    const path = (window.AdminState && window.AdminState.criticalPath) || [];
    return path.some(n => String(n) === String(number));
  }

  function collectRows() {
    const baseOps = (window.allOperationsCache && window.allOperationsCache.length)
      ? window.allOperationsCache
      : ((window.AdminState && window.AdminState.operations) || []);
    const ops = window.nevzGetEffectiveOperations
      ? window.nevzGetEffectiveOperations(baseOps) : baseOps;
    const byNum = new Map(ops.map(o => [String(o.op_number), o]));

    const isValid = (v) => !!toDate(v);

    const planTasks = Array.isArray(window.aiPanel?.lastPlan?.tasks)
      ? window.aiPanel.lastPlan.tasks : [];
    const hasAi = planTasks.some(t =>
      isValid(t?.start ?? t?.start_date) && isValid(t?.end ?? t?.end_date)
    );

    let rows;
    if (hasAi) {
      rows = planTasks.map(task => {
        const raw = task.op_number ?? task.id;
        const number = String(raw ?? '').replace(/^T/i, '');
        const src = byNum.get(number) || byNum.get(String(raw)) || {};
        return {
          ...src, ...task,
          status: src.status || task.status,
          progress: src.progress ?? task.progress,
          actual_start: src.actual_start ?? task.actual_start,
          actual_end: src.actual_end ?? task.actual_end,
          op_number: number || src.op_number,
          start_date: task.start ?? task.start_date ?? src.start_date,
          end_date: task.end ?? task.end_date ?? src.end_date,
          prev_ops: task.prev_ops ?? task.dependencies ?? src.prev_ops,
          _src: src
        };
      });
    } else {
      rows = ops.map(o => ({ ...o, _src: o }));
    }

    rows = rows.filter(r => isValid(r.start_date) && isValid(r.end_date));
    return { rows, hasAi, byNum };
  }

  function groupKey(op, mode) {
    const src = op._src || op;
    if (mode === 'post') return op.post != null ? 'Пост ' + op.post : (src.workshop || src.shop || 'Без цеха');
    if (mode === 'brigade') {
      const id = op.brigade_id ?? src.brigade_id;
      if (typeof window.getBrigadeName === 'function') {
        try { return window.getBrigadeName(id) || ('Бригада ' + id); } catch (_) {}
      }
      return id != null ? 'Бригада ' + id : 'Без бригады';
    }
    if (mode === 'status') return statusMeta(src.status || op.status, false).label;
    if (mode === 'order' || mode === 'none') {
      const order = op.order_id ?? op.order_number ?? src.order_id ?? src.order_number
        ?? op.product ?? src.product ?? src.order_name ?? src.assembly;
      if (order != null && String(order) !== '') {
        const title = src.order_name || src.product_name || src.assembly_name || '';
        return title ? ('Заказ #' + order + ' — ' + title) : ('Заказ #' + order);
      }
      return mode === 'none' ? null : 'Без заказа';
    }
    return null;
  }

  function buildTimeline(rows) {
    let min = null, max = null;
    rows.forEach(r => {
      const a = startOfDay(toDate(r.start_date));
      const b = startOfDay(toDate(r.end_date));
      if (!min || a < min) min = a;
      if (!max || b > max) max = b;
    });
    if (!min || !max) {
      const now = startOfDay(new Date());
      min = addDays(now, -14);
      max = addDays(now, 28);
    }
    // Align min to Monday
    const dow = min.getDay();
    const toMon = dow === 0 ? -6 : 1 - dow;
    min = addDays(min, toMon);
    // pad end to full weeks
    max = addDays(max, 7);
    const totalDays = Math.max(daysBetween(min, max), 14);

    const weeks = [];
    for (let i = 0; i < totalDays; i += 7) {
      const a = addDays(min, i);
      const b = addDays(a, 6);
      weeks.push({
        left: (i / totalDays) * 100,
        width: (7 / totalDays) * 100,
        label: pad(a.getDate()) + (a.getMonth() === b.getMonth() ? '' : ' ' + MONTHS_RU[a.getMonth()]) +
          '–' + pad(b.getDate()) + ' ' + MONTHS_RU[b.getMonth()]
      });
    }

    const months = [];
    let mcur = new Date(min.getFullYear(), min.getMonth(), 1);
    while (mcur <= max) {
      const next = new Date(mcur.getFullYear(), mcur.getMonth() + 1, 1);
      const left = Math.max(0, (daysBetween(min, mcur) / totalDays) * 100);
      const right = Math.min(100, (daysBetween(min, next) / totalDays) * 100);
      months.push({ left, width: Math.max(0, right - left), label: MONTHS_HEAD[mcur.getMonth()] });
      mcur = next;
    }

    const now = startOfDay(new Date());
    let nowPct = (daysBetween(min, now) / totalDays) * 100;
    if (nowPct < 0) nowPct = -1;
    if (nowPct > 100) nowPct = 101;

    return { min, max, totalDays, weeks, months, nowPct };
  }

  function barPos(row, tl) {
    const a = startOfDay(toDate(row.start_date));
    const b = startOfDay(toDate(row.end_date));
    let left = (daysBetween(tl.min, a) / tl.totalDays) * 100;
    let right = (daysBetween(tl.min, b) / tl.totalDays) * 100;
    if (right < left) right = left;
    // Дата окончания включительно: однодневная работа занимает целый день.
    const day = 100 / tl.totalDays;
    let width = right - left + day;
    left = Math.max(0, Math.min(100 - day, left));
    width = Math.max(day, Math.min(100 - left, width));
    return { left, width, right: left + width };
  }

  function parseDeps(row) {
    const raw = row.prev_ops ?? row.dependencies ?? [];
    if (Array.isArray(raw)) return raw.map(x => String(x).replace(/^T/i, '').trim()).filter(Boolean);
    return String(raw).split(',').map(x => x.replace(/^T/i, '').trim()).filter(Boolean);
  }

  function avatarsHtml(row) {
    const src = row._src || row;
    const names = [];
    const brigade = row.brigade_name || src.brigade_name || row._brigade;
    if (brigade) names.push(String(brigade));
    const workers = row.workers || src.workers || row.assignees || src.assignees;
    if (Array.isArray(workers)) {
      workers.slice(0, 2).forEach(w => {
        if (typeof w === 'string') names.push(w);
        else if (w && (w.name || w.full_name)) names.push(w.name || w.full_name);
      });
    }
    if (!names.length) {
      const id = row.brigade_id ?? src.brigade_id;
      if (id != null) names.push('B' + id);
    }
    if (!names.length) names.push('•');

    return names.slice(0, 2).map((n, i) => {
      const initials = String(n).replace(/[^A-Za-zА-Яа-яЁё0-9]/g, ' ').trim().split(/\s+/)
        .map(p => p[0]).join('').slice(0, 2).toUpperCase() || '•';
      const hue = hashHue(n);
      return '<span class="nv-av" style="background:hsl(' + hue + ' 55% 42%);z-index:' + (2 - i) + '">' +
        escapeHtml(initials) + '</span>';
    }).join('');
  }

  // Ширина дня в пикселях для масштабов «День», «Неделя», «Месяц».
  const DAY_PX = { Day: 140, Week: 48, Month: 16 };
  const PAGE_SIZE = 100;
  let page = 1;
  let pageKey = '';

  function renderBoard(rows) {
    const board = document.getElementById('nvGanttBoard');
    const info = document.getElementById('ganttScheduleInfo');
    const note = document.getElementById('ganttLegendNote');
    if (!board) return;

    const groupMode = document.getElementById('ganttGroupBy')?.value || 'order';
    const showDeps = document.getElementById('ganttShowDeps')?.checked !== false;
    const q = (document.getElementById('ganttSearch')?.value || '').trim().toLowerCase();

    if (!rows.length) {
      board.innerHTML = '<div class="nv-gantt-empty"><strong>Плановые даты пока не заданы</strong><span>Запустите AI-оптимизацию или заполните даты операций.</span></div>';
      if (info) info.textContent = 'Нет операций в расписании';
      return;
    }

    const { hasAi } = collectRows();
    const tl = buildTimeline(rows);
    if (info) {
      info.textContent = (hasAi ? 'Источник: последний AI-план' : 'Источник: даты операций')
        + ' · В расписании: ' + rows.length + ' операций';
    }

    // groups
    const groups = [];
    const map = new Map();
    const mode = groupMode;
    rows.forEach(r => {
      const key = groupKey(r, mode) || 'Операции';
      if (!map.has(key)) { map.set(key, []); groups.push(key); }
      map.get(key).push(r);
    });

    const filterRow = (r) => {
      if (!q) return true;
      const src = r._src || r;
      const hay = [r.op_number, r.name, src.name, r.brigade_id, src.brigade_id, groupKey(r, 'order')]
        .join(' ').toLowerCase();
      return hay.includes(q);
    };

    // Flat visible list for dep arrows (row index)
    const flat = [];
    const posByOp = new Map();

    // Страницы: тысячи строк сразу вешают окно.
    const matched = [];
    groups.forEach(g => map.get(g).filter(filterRow).forEach(r => matched.push([g, r])));
    const key = groupMode + '|' + q;
    if (key !== pageKey) { pageKey = key; page = 1; }
    const pages = Math.max(1, Math.ceil(matched.length / PAGE_SIZE));
    page = Math.min(Math.max(1, page), pages);
    const visible = new Set(matched.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map(x => x[1]));

    const viewMode = document.getElementById('ganttViewMode')?.value || 'Week';
    const trackPx = Math.min(60000, Math.max(900, tl.totalDays * (DAY_PX[viewMode] || DAY_PX.Week)));
    const oldScroll = { left: board.scrollLeft, top: board.scrollTop, key: board.dataset.scrollKey };
    board.style.setProperty('--g-track', trackPx + 'px');

    let html = '';
    // HEAD
    html += '<div class="nv-gantt-board-head">';
    html += '<div class="nv-gantt-corner"></div>';
    html += '<div class="nv-gantt-timehead">';
    html += '<div class="nv-gantt-months">';
    tl.months.forEach(m => {
      html += '<div class="nv-gantt-month" style="left:' + m.left + '%;width:' + m.width + '%">' + escapeHtml(m.label) + '</div>';
    });
    html += '</div><div class="nv-gantt-weeks">';
    tl.weeks.forEach(w => {
      html += '<div class="nv-gantt-week" style="left:' + w.left + '%;width:' + w.width + '%">' + escapeHtml(w.label) + '</div>';
    });
    html += '</div></div></div>';

    // BODY
    html += '<div class="nv-gantt-board-body" id="nvGanttBody">';
    let critCount = 0;
    let shown = 0;

    groups.forEach(gname => {
      const list = map.get(gname).filter(r => visible.has(r));
      if (!list.length) return;

      // group header row
      html += '<div class="nv-gantt-group-row">';
      html += '<div class="nv-gantt-group-left"><span class="nv-gantt-group-toggle">▾</span> <span class="nv-gantt-group-title">' + escapeHtml(gname) + '</span></div>';
      html += '<div class="nv-gantt-group-track">';
      if (tl.nowPct >= 0 && tl.nowPct <= 100) {
        html += '<div class="nv-gantt-now" style="left:' + tl.nowPct + '%"></div>';
      }
      html += '<div class="nv-gantt-group-span"></div>';
      html += '</div></div>';

      list.forEach(r => {
        const src = r._src || r;
        const number = String(r.op_number ?? r.id);
        const crit = isCritical(r, number);
        if (crit) critCount++;
        const st = statusMeta(src.status || r.status, crit);
        let progress = Number(src.progress ?? r.progress ?? 0) || 0;
        if (st.bar === 'done') progress = 100;
        const name = truncate(r.name || src.name || 'Операция', 40);
        const brigade = (typeof window.getBrigadeName === 'function'
          ? (window.getBrigadeName(r.brigade_id ?? src.brigade_id) || '')
          : (r.brigade_name || src.brigade_name || '')) || '';
        const bp = barPos(r, tl);
        const rowIndex = flat.length;
        flat.push({ op: number, bp, st, deps: parseDeps(r), rowIndex });
        posByOp.set(number, { bp, rowIndex, st });

        const pct = Math.round(progress);
        const showDiamond = st.bar === 'wait' && pct > 0;

        html += '<div class="nv-gantt-row" data-op="' + escapeHtml(number) + '" data-row="' + rowIndex + '">';
        html += '<div class="nv-gantt-left">';
        html += '<div class="nv-gantt-op">';
        html += '<span class="nv-gantt-op-id">#' + escapeHtml(number) + '</span>';
        html += '<span class="nv-gantt-op-name" title="' + escapeHtml(r.name || src.name || '') + '">' +
          escapeHtml(name) + (brigade ? ' · ' + escapeHtml(truncate(brigade, 16)) : '') + '</span>';
        html += '</div>';
        html += '<span class="nv-gantt-status ' + st.cls + '">' + escapeHtml(st.label) + '</span>';
        html += '</div>';

        html += '<div class="nv-gantt-track">';
        // week grid lines
        tl.weeks.forEach(w => {
          html += '<div class="nv-gantt-vline" style="left:' + w.left + '%"></div>';
        });
        if (tl.nowPct >= 0 && tl.nowPct <= 100) {
          html += '<div class="nv-gantt-now" style="left:' + tl.nowPct + '%"></div>';
        }
        html += '<div class="nv-gantt-bar-wrap" style="left:' + bp.left + '%;width:' + bp.width + '%">';
        html += '<div class="nv-gantt-bar nv-gantt-bar--' + st.bar + (st.bar === 'work' ? ' is-striped' : '') + '">';
        html += '<span class="nv-gantt-bar-pct">' + pct + '%</span>';
        html += '</div>';
        if (showDiamond) html += '<span class="nv-gantt-diamond" title="веха"></span>';
        html += '<div class="nv-gantt-avs">' + avatarsHtml(r) + '</div>';
        html += '</div>';
        html += '</div></div>';
        shown++;
      });
    });

    // SVG deps layer (absolute over body)
    if (showDeps && flat.length) {
      html += '<svg class="nv-gantt-deps" id="nvGanttDeps" preserveAspectRatio="none"></svg>';
    }

    html += '</div>'; // body
    board.innerHTML = html;

    // Прокрутка: сохраняем при обновлении, на новой странице показываем первые работы.
    const scrollKey = key + '|' + page + '|' + viewMode;
    board.dataset.scrollKey = scrollKey;
    if (oldScroll.key === scrollKey) {
      board.scrollLeft = oldScroll.left;
      board.scrollTop = oldScroll.top;
    } else {
      const first = flat.length ? Math.min(...flat.map(f => f.bp.left)) : 0;
      board.scrollLeft = Math.max(0, (first / 100) * trackPx - 40);
      board.scrollTop = 0;
    }
    renderPager(board, page, pages, matched.length);

    if (note) {
      note.textContent = 'Показано ' + shown + ' из ' + rows.length + ' операций · ' + critCount + ' на критическом пути';
    }

    const chip = document.getElementById('ganttCriticalChip');
    if (chip) chip.textContent = critCount ? (critCount + ' на крит. пути') : 'На крит. пути';

    // Draw dependency curves after layout
    if (showDeps) {
      requestAnimationFrame(() => drawDeps(flat, posByOp));
      setTimeout(() => drawDeps(flat, posByOp), 50);
    }

    window.ganttChart = window.ganttChart || {};
    window.ganttChart.tasks = flat.map(f => ({
      id: 'op' + f.op,
      _op_number: f.op,
      custom_class: f.st.bar === 'crit' ? 'gantt-critical' : 'gantt-' + f.st.bar
    }));
  }

  function renderPager(board, current, pages, total) {
    let pager = document.getElementById('nvGanttPager');
    if (!pager) {
      pager = document.createElement('div');
      pager.id = 'nvGanttPager';
      pager.className = 'nv-gantt-pager';
      board.after(pager);
    }
    pager.innerHTML = '<button type="button" class="btn btn-outline btn-sm" data-step="-1">← Назад</button>' +
      '<span>Страница ' + current + ' из ' + pages + ' · операций: ' + total + '</span>' +
      '<button type="button" class="btn btn-outline btn-sm" data-step="1">Вперёд →</button>';
    pager.querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
      const next = Math.min(pages, Math.max(1, page + Number(b.dataset.step)));
      if (next !== page) { page = next; nvRenderGantt(); }
    }));
  }

  function drawDeps(flat, posByOp) {
    const body = document.getElementById('nvGanttBody');
    const svg = document.getElementById('nvGanttDeps');
    if (!body || !svg) return;

    const rows = body.querySelectorAll('.nv-gantt-row');
    if (!rows.length) return;

    const bodyRect = body.getBoundingClientRect();
    const leftCol = getComputedStyle(document.querySelector('#gantt-tab') || document.documentElement)
      .getPropertyValue('--g-left').trim() || '320px';
    // Use track of first row for width reference
    const track0 = rows[0].querySelector('.nv-gantt-track');
    if (!track0) return;
    const trackRect = track0.getBoundingClientRect();

    svg.setAttribute('width', bodyRect.width);
    svg.setAttribute('height', bodyRect.height);
    svg.style.width = bodyRect.width + 'px';
    svg.style.height = bodyRect.height + 'px';

    const paths = [];
    flat.forEach(item => {
      (item.deps || []).forEach(depOp => {
        const from = posByOp.get(String(depOp));
        const to = item;
        if (!from) return;
        const fromRow = body.querySelector('.nv-gantt-row[data-op="' + CSS.escape(String(depOp)) + '"]');
        const toRow = body.querySelector('.nv-gantt-row[data-op="' + CSS.escape(String(item.op)) + '"]');
        if (!fromRow || !toRow) return;
        const fromBar = fromRow.querySelector('.nv-gantt-bar-wrap');
        const toBar = toRow.querySelector('.nv-gantt-bar-wrap');
        if (!fromBar || !toBar) return;

        const fr = fromBar.getBoundingClientRect();
        const tr = toBar.getBoundingClientRect();
        // coordinates relative to body
        const x1 = fr.right - bodyRect.left;
        const y1 = fr.top + fr.height / 2 - bodyRect.top;
        const x2 = tr.left - bodyRect.left;
        const y2 = tr.top + tr.height / 2 - bodyRect.top;
        const dx = Math.max(24, Math.abs(x2 - x1) * 0.35);
        const c1x = x1 + dx;
        const c2x = x2 - dx;
        const color = to.st.bar === 'crit' ? '#f87171' : (to.st.bar === 'work' ? '#60a5fa' : '#94a3b8');
        paths.push(
          '<path d="M' + x1 + ' ' + y1 + ' C' + c1x + ' ' + y1 + ', ' + c2x + ' ' + y2 + ', ' + x2 + ' ' + y2 +
          '" fill="none" stroke="' + color + '" stroke-width="1.6" opacity="0.75"/>'
        );
      });
    });
    svg.innerHTML = paths.join('');
  }

  function nvRenderGantt() {
    const { rows } = collectRows();
    renderBoard(rows);
  }

  window.nvRenderGantt = nvRenderGantt;

  function install() {
    if (window.renderGantt && window.renderGantt.__nvCustom) return;
    var original = (window.renderGantt && !window.renderGantt.__nvCustom) ? window.renderGantt : null;
    window.__nvOriginalRenderGantt = original || window.__nvOriginalRenderGantt || null;

    window.renderGantt = function () {
      try {
        nvRenderGantt();
      } catch (e) {
        console.error('nvRenderGantt', e);
        if (typeof window.__nvOriginalRenderGantt === 'function') {
          try { return window.__nvOriginalRenderGantt.apply(this, arguments); } catch (e2) { console.error(e2); }
        }
      }
    };
    window.renderGantt.__nvCustom = true;

    var origChange = window.changeGanttView;
    window.changeGanttView = function (mode) {
      var sel = document.getElementById('ganttViewMode');
      if (sel && mode) sel.value = mode;
      try { window.renderGantt(); } catch (e) {
        if (typeof origChange === 'function') origChange(mode);
      }
    };
    window.filterGantt = function () { try { window.renderGantt(); } catch (_) {} };
  }

  function boot() {
    try { install(); } catch (e) { console.error('nv gantt install', e); }
    window.addEventListener('nevz:simulation-state', function () {
      const board = document.getElementById('nvGanttBoard');
      if (board && board.offsetParent !== null && typeof window.renderGantt === 'function') {
        window.renderGantt();
      }
    });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { setTimeout(boot, 0); });
  } else {
    setTimeout(boot, 0);
  }
  // late wrap after admin-main defines renderGantt
  setTimeout(function () {
    if (window.renderGantt && !window.renderGantt.__nvCustom) {
      window.renderGantt.__nvCustom = false;
    }
    // force re-wrap capturing latest original
    try {
      if (window.renderGantt && !window.renderGantt.__nvCustom) {
        window.__nvOriginalRenderGantt = window.renderGantt;
      }
      // allow reinstall once
      if (window.renderGantt) window.renderGantt.__nvCustom = false;
      install();
    } catch (e) { console.error(e); }
  }, 1500);
})();
