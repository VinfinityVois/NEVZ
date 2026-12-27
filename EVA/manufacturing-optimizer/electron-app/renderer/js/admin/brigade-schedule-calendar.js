/* NEVZ Brigade Schedule Calendar
 * Drag-and-drop editor for existing saved plan snapshots.
 * Changes never write to source operations or their database records.
 */
(function () {
  'use strict';
  var API_BASE = 'http://127.0.0.1:8000';
  var state = {
    host: null, plan: null, weekStart: null, brigades: [], workers: [], groups: [],
    operations: [], collapsed: false, selectedBrigade: '', drag: null, dialog: null, loading: false
  };
  var $ = function (selector, root) { return (root || document).querySelector(selector); };
  var esc = function (value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' })[c];
    });
  };
  function authHeaders() {
    var auth = window.electronAPI && window.electronAPI.storage ? window.electronAPI.storage.get('auth') : null;
    if (!auth || !auth.token) throw new Error('Нет активной сессии администратора.');
    return { Authorization: 'Bearer ' + auth.token, 'Content-Type': 'application/json' };
  }
  async function getJson(path) {
    var response = await fetch(API_BASE + path, { headers: authHeaders() });
    var data = await response.json().catch(function () { return {}; });
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    return data;
  }
  function manager() { return window.productionCalendarManager || null; }
  function tasks() { return Array.isArray(state.plan && state.plan.tasks) ? state.plan.tasks : []; }
  function idOf(task) { return String(task && (task.op_number != null ? task.op_number : task.id) || ''); }
  function startOf(task) { return task && (task.start || (task.segments && task.segments[0] && task.segments[0].start)) || ''; }
  function endOf(task) {
    var segments = task && task.segments;
    return task && (task.end || (segments && segments.length && segments[segments.length - 1].end)) || '';
  }
  function brigadeOf(task) { return task && task.brigade_id != null ? String(task.brigade_id) : ''; }
  function timeZone() {
    return state.plan && state.plan.calendar_timezone || manager() && manager().config &&
      manager().config.plant_calendar && manager().config.plant_calendar.timezone || 'Europe/Moscow';
  }
  function zoneParts(value) {
    var parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: timeZone(), year:'numeric', month:'2-digit', day:'2-digit',
      hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'
    }).formatToParts(new Date(value));
    return Object.fromEntries(parts.filter(function (p) { return p.type !== 'literal'; })
      .map(function (p) { return [p.type, p.value]; }));
  }
  function dateKey(date) {
    return date.getUTCFullYear() + '-' + String(date.getUTCMonth() + 1).padStart(2, '0') +
      '-' + String(date.getUTCDate()).padStart(2, '0');
  }
  function dateFromKey(key) {
    var p = String(key).split('-').map(Number);
    return new Date(Date.UTC(p[0], p[1] - 1, p[2]));
  }
  function addDays(key, count) {
    var date = dateFromKey(key); date.setUTCDate(date.getUTCDate() + count); return dateKey(date);
  }
  function mondayOf(value) {
    var p = zoneParts(value);
    var date = new Date(Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day)));
    var day = date.getUTCDay() || 7;
    date.setUTCDate(date.getUTCDate() - day + 1);
    return dateKey(date);
  }
  function zonedIso(day, clock) {
    var p = day.split('-').map(Number), t = clock.split(':').map(Number);
    var target = Date.UTC(p[0], p[1] - 1, p[2], t[0], t[1], 0);
    var guess = target;
    for (var i = 0; i < 4; i++) {
      var z = zoneParts(guess);
      var represented = Date.UTC(Number(z.year), Number(z.month) - 1, Number(z.day),
        Number(z.hour), Number(z.minute), Number(z.second));
      guess += target - represented;
    }
    return new Date(guess).toISOString();
  }
  function dateTimeInput(value) {
    if (!value) return { date: state.weekStart || dateKey(new Date()), time: '09:00' };
    var p = zoneParts(value);
    return { date: p.year + '-' + p.month + '-' + p.day, time: p.hour + ':' + p.minute };
  }
  function formatDay(key) {
    return new Intl.DateTimeFormat('ru-RU', { weekday:'short', day:'2-digit', month:'short', timeZone:'UTC' })
      .format(dateFromKey(key));
  }
  function formatTime(value) {
    if (!value) return '—';
    return new Intl.DateTimeFormat('ru-RU', { timeZone:timeZone(), hour:'2-digit', minute:'2-digit', hourCycle:'h23' })
      .format(new Date(value));
  }
  function statusMeta(status) {
    var map = {
      completed:['Завершено','done'], in_progress:['В работе','work'],
      pending:['Доступна','ready'], blocked:['Заблокирована','blocked'], cancelled:['Отменено','muted']
    };
    return map[status] || ['В плане','planned'];
  }
  function showMessage(message, type) {
    var el = $('#brigadeScheduleStatus', state.host);
    if (!el) return;
    el.textContent = message;
    el.className = 'nevz-schedule-status is-' + (type || 'info');
  }
  function sourceOperations() { return window.allOperationsCache || window.__BOOTSTRAP__ && window.__BOOTSTRAP__.operations || []; }
  function sourceBrigades() { return window.allBrigadesCache || window.__BOOTSTRAP__ && window.__BOOTSTRAP__.brigades || []; }
  function sourceWorkers() { return window.allWorkersCache || window.__BOOTSTRAP__ && window.__BOOTSTRAP__.workers || []; }
  async function loadGroups() {
    var cached = window.__BOOTSTRAP__ && (window.__BOOTSTRAP__.brigade_groups || window.__BOOTSTRAP__.brigadeGroups);
    var groups = Array.isArray(cached) ? cached : [];
    if (!groups.length) {
      try {
        var result = await getJson('/brigade-groups');
        groups = Array.isArray(result) ? result : result.groups || [];
      } catch (error) {
        console.warn('[BrigadeSchedule] Не удалось загрузить группы:', error);
        return [];
      }
    }
    return Promise.all(groups.map(async function (group) {
      if (Array.isArray(group.brigades) && group.brigades.length) return group;
      try {
        var members = await getJson('/brigade-groups/' + encodeURIComponent(group.id) + '/brigades');
        return Object.assign({}, group, { brigades: Array.isArray(members) ? members : members.brigades || [] });
      } catch (error) {
        console.warn('[BrigadeSchedule] Не удалось загрузить состав группы ' + group.id + ':', error);
        return Object.assign({}, group, { brigades: [] });
      }
    }));
  }
  async function loadPlan() {
    var mgr = manager();
    if (mgr && mgr.lastPlan && mgr.lastPlan.calendar_aware === true && Array.isArray(mgr.lastPlan.tasks)) {
      state.plan = JSON.parse(JSON.stringify(mgr.lastPlan)); return state.plan;
    }
    if (mgr && mgr.loadLatestPlan) {
      var latest = await mgr.loadLatestPlan();
      if (latest && latest.plan) { state.plan = JSON.parse(JSON.stringify(latest.plan)); return state.plan; }
      if (mgr.lastPlan && mgr.lastPlan.calendar_aware === true) {
        state.plan = JSON.parse(JSON.stringify(mgr.lastPlan)); return state.plan;
      }
    }
    var response = await getJson('/ai/calendar/plan/latest');
    state.plan = response.snapshot && response.snapshot.plan ? JSON.parse(JSON.stringify(response.snapshot.plan)) : null;
    if (state.plan && mgr) {
      mgr.lastPlan = state.plan;
      mgr.lastSchedule = { success:true, plan:state.plan, persisted:true };
    }
    return state.plan;
  }
  function ensureWeek() {
    if (state.weekStart) return;
    var first = tasks().find(function (t) { return startOf(t); });
    state.weekStart = mondayOf(first ? startOf(first) : new Date());
  }
  function forBrigade(id) { return tasks().filter(function (t) { return brigadeOf(t) === String(id); }); }
  function isBusyNow(task) {
    var start = Date.parse(startOf(task)), end = Date.parse(endOf(task));
    return Number.isFinite(start) && Number.isFinite(end) && start <= Date.now() && end > Date.now();
  }
  function brigadeStatus(brigade) {
    var simulation = window.nevzSimulationState;
    if (simulation && simulation.state !== 'stopped') {
      var simulated = (simulation.brigades || []).find(function (item) {
        return String(item.id) === String(brigade.id);
      });
      if (simulated) {
        if (simulated.status === 'unavailable') return ['Недоступна в симуляции','unavailable'];
        if (simulated.status === 'busy') return ['Работает в симуляции','busy'];
        if (simulated.status === 'blocked') return ['Ожидает в симуляции','blocked'];
        return ['Свободна в симуляции','free'];
      }
    }
    var assigned = forBrigade(brigade.id);
    if (assigned.some(isBusyNow)) return ['Занята сейчас','busy'];
    var from = Date.parse(state.weekStart + 'T00:00:00Z'), to = from + 7 * 86400000;
    if (assigned.some(function (t) {
      var start = Date.parse(startOf(t)), end = Date.parse(endOf(t));
      return Number.isFinite(start) && Number.isFinite(end) && start < to && end > from;
    })) return ['Есть план','planned'];
    return ['Свободна','free'];
  }
  function operationFor(task) {
    var id = idOf(task);
    return state.operations.find(function (op) { return String(op.op_number) === id || String(op.id) === id; }) || null;
  }
  function unplannedOperations() {
    var inPlan = new Set(tasks().map(idOf));
    return state.operations.filter(function (op) {
      var status = String(op.status || '').toLowerCase();
      return status !== 'completed' && status !== 'cancelled' &&
        op.op_number != null && !inPlan.has(String(op.op_number));
    });
  }
  function weekKeys() { return Array.from({ length:7 }, function (_, i) { return addDays(state.weekStart, i); }); }
  function cellTasks(brigadeId, day) {
    return tasks().filter(function (task) {
      return startOf(task) && dateTimeInput(startOf(task)).date === day && brigadeOf(task) === String(brigadeId);
    }).sort(function (a, b) { return Date.parse(startOf(a)) - Date.parse(startOf(b)); });
  }
  function eventCard(task) {
    var id = idOf(task), op = operationFor(task), status = statusMeta(op && op.status || task.status);
    var card = document.createElement('article');
    card.className = 'nevz-schedule-event is-' + status[1];
    card.draggable = true; card.dataset.scheduleTask = id; card.tabIndex = 0;
    card.setAttribute('role','button');
    card.setAttribute('aria-label','Операция №' + id + ', открыть редактирование');
    var head = document.createElement('div'); head.className = 'nevz-schedule-event-heading';
    var number = document.createElement('strong'); number.textContent = '№' + id;
    var time = document.createElement('span'); time.textContent = formatTime(startOf(task));
    head.append(number,time);
    var title = document.createElement('div'); title.className = 'nevz-schedule-event-title';
    title.textContent = task.name || op && op.name || 'Без названия';
    var foot = document.createElement('div'); foot.className = 'nevz-schedule-event-footer';
    var badge = document.createElement('span'); badge.className = 'nevz-schedule-status-chip is-' + status[1]; badge.textContent = status[0];
    var duration = document.createElement('span');
    var hours = Number(task.duration_hours || op && op.duration || 0);
    duration.textContent = Number.isFinite(hours) && hours ? hours.toLocaleString('ru-RU') + ' ч' : formatTime(endOf(task));
    foot.append(badge,duration); card.append(head,title,foot);
    card.title = 'Перетащите для переноса по дате или бригаде. Нажмите для редактирования.';
    return card;
  }
  function renderResources() {
    var groupsRoot = $('#nevzResourceGroups',state.host);
    var brigadesRoot = $('#nevzResourceBrigades',state.host);
    var workersRoot = $('#nevzResourceWorkers',state.host);
    var poolRoot = $('#nevzResourceOperations',state.host);
    if (!groupsRoot || !brigadesRoot || !workersRoot || !poolRoot) return;
    groupsRoot.replaceChildren();
    if (!state.groups.length) groupsRoot.innerHTML = '<div class="nevz-resource-empty">Группы бригад не найдены.</div>';
    state.groups.forEach(function (group) {
      var raw = Array.isArray(group.brigades) ? group.brigades.map(function (b) { return String(b.id != null ? b.id : b); }) :
        Array.isArray(group.brigade_ids) ? group.brigade_ids.map(String) : [];
      var linked = raw.map(function (id) { return state.brigades.find(function (b) { return String(b.id) === id; }); }).filter(Boolean);
      var statuses = linked.map(function (brigade) { return brigadeStatus(brigade)[1]; });
      var busy = statuses.filter(function (value) { return value === 'busy'; }).length;
      var planned = statuses.filter(function (value) { return value === 'planned'; }).length;
      var free = statuses.filter(function (value) { return value === 'free'; }).length;
      var summaryTone = busy ? 'is-busy' : planned ? 'is-planned' : 'is-free';
      var summaryText = [busy ? busy + ' занято' : '', planned ? planned + ' по плану' : '', free ? free + ' свободно' : '']
        .filter(Boolean).join(' · ') || 'Нет ресурсов';
      var details = document.createElement('details'); details.className = 'nevz-resource-group';
      var summary = document.createElement('summary');
      summary.innerHTML = '<span class="nevz-resource-icon">▦</span><strong>' + esc(group.name || ('Группа ' + group.id)) +
        '</strong><span class="nevz-resource-count">' + linked.length + ' бригад</span><span class="nevz-resource-state ' +
        summaryTone + '">' + esc(summaryText) + '</span>';
      var content = document.createElement('div'); content.className = 'nevz-resource-group-content';
      linked.forEach(function (brigade) {
        var line = document.createElement('button'); line.type = 'button'; line.className = 'nevz-resource-mini';
        line.dataset.selectBrigade = brigade.id;
        line.dataset.dropBrigade = brigade.id;
        line.textContent = brigade.name + ' · ' + brigadeStatus(brigade)[0]; content.appendChild(line);
      });
      details.append(summary,content); groupsRoot.appendChild(details);
    });
    brigadesRoot.replaceChildren();
    if (!state.brigades.length) brigadesRoot.innerHTML = '<div class="nevz-resource-empty">Бригады не загружены.</div>';
    state.brigades.forEach(function (brigade) {
      var status = brigadeStatus(brigade), row = document.createElement('button');
      row.type = 'button';
      row.className = 'nevz-resource-card' + (state.selectedBrigade === String(brigade.id) ? ' is-selected' : '');
      row.dataset.selectBrigade = brigade.id;
      row.dataset.dropBrigade = brigade.id;
      row.innerHTML = '<span class="nevz-resource-avatar">' + esc(String(brigade.name || 'Б').slice(0,1)) + '</span>' +
        '<span class="nevz-resource-card-copy"><strong>' + esc(brigade.name || ('Бригада ' + brigade.id)) +
        '</strong><small>' + forBrigade(brigade.id).length + ' операций в плане</small></span>' +
        '<span class="nevz-resource-state is-' + status[1] + '">' + status[0] + '</span>';
      brigadesRoot.appendChild(row);
    });
    workersRoot.replaceChildren();
    if (!state.workers.length) workersRoot.innerHTML = '<div class="nevz-resource-empty">Сотрудники не загружены.</div>';
    state.workers.forEach(function (worker) {
      var brigade = state.brigades.find(function (b) { return String(b.id) === String(worker.brigade_id); });
      var status = brigade ? brigadeStatus(brigade) : ['Не распределён','muted'];
      var row = document.createElement('div'); row.className = 'nevz-resource-worker';
      var name = [worker.last_name,worker.first_name,worker.middle_name].filter(Boolean).join(' ') ||
        worker.full_name || worker.name || ('Сотрудник #' + worker.id);
      row.innerHTML = '<span class="nevz-resource-avatar is-worker">' + esc(String(name).trim().slice(0,1)) +
        '</span><span class="nevz-resource-card-copy"><strong>' + esc(name) +
        '</strong><small>' + esc(brigade && brigade.name || 'Без бригады') + '</small></span>' +
        '<span class="nevz-resource-state is-' + status[1] + '">' + status[0] + '</span>';
      workersRoot.appendChild(row);
    });
    poolRoot.replaceChildren();
    var freeOps = unplannedOperations();
    if (!freeOps.length) poolRoot.innerHTML = '<div class="nevz-resource-empty">Нет свободных операций для добавления.</div>';
    freeOps.slice(0,120).forEach(function (op) {
      var item = document.createElement('article'); item.className = 'nevz-pool-operation';
      item.draggable = true; item.dataset.poolOperation = op.op_number;
      var hours = Number(op.duration || op.duration_hours ||
        (Number(op.labor_hours) > 0 && Number(op.people_count) > 0 ? Number(op.labor_hours) / Number(op.people_count) : 0));
      item.innerHTML = '<div><strong>№' + esc(op.op_number) + ' · ' + esc(op.name || 'Операция') +
        '</strong><small>' + (hours > 0 ? hours.toLocaleString('ru-RU') + ' ч' : 'Длительность не задана') +
        ' · ' + esc(op.status || 'pending') + '</small></div><span class="nevz-pool-add">+</span>';
      poolRoot.appendChild(item);
    });
    if (freeOps.length > 120) {
      var note = document.createElement('div'); note.className = 'nevz-resource-empty';
      note.textContent = 'Показаны первые 120 из ' + freeOps.length + ' свободных операций.'; poolRoot.appendChild(note);
    }
  }
  function renderCalendar() {
    var root = $('#nevzCalendarGrid',state.host), weekLabel = $('#nevzCalendarWeekLabel',state.host);
    if (!root || !state.plan) return;
    if (!state.weekStart) state.weekStart = mondayOf(tasks().find(function (t) { return startOf(t); }) ?
      startOf(tasks().find(function (t) { return startOf(t); })) : new Date());
    var keys = weekKeys();
    if (weekLabel) weekLabel.textContent = formatDay(keys[0]) + ' — ' + formatDay(keys[6]) + ' · ' + timeZone();
    root.replaceChildren();
    var header = document.createElement('div'); header.className = 'nevz-calendar-grid-header';
    var resourceHead = document.createElement('div'); resourceHead.className = 'nevz-calendar-resource-head';
    resourceHead.textContent = 'Бригада / день'; header.appendChild(resourceHead);
    keys.forEach(function (key,index) {
      var day = document.createElement('div');
      day.className = 'nevz-calendar-day-head' + (key === dateKey(new Date()) ? ' is-today' : '');
      day.innerHTML = '<strong>' + ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'][index] + '</strong><span>' +
        esc(formatDay(key).replace(/^[^,]+,?\\s*/,'')) + '</span>';
      header.appendChild(day);
    });
    root.appendChild(header);
    var resources = state.brigades.length ? state.brigades : [{ id:'unassigned', name:'Без назначения' }];
    resources.forEach(function (brigade) {
      var lane = document.createElement('div'); lane.className = 'nevz-calendar-resource-row';
      var label = document.createElement('div'); label.className = 'nevz-calendar-resource-label';
      var status = brigade.id === 'unassigned' ? ['Без назначения','muted'] : brigadeStatus(brigade);
      label.innerHTML = '<strong>' + esc(brigade.name || ('Бригада ' + brigade.id)) + '</strong><span class="nevz-resource-state is-' +
        status[1] + '">' + status[0] + '</span><small>' + (brigade.id === 'unassigned' ? 'План без бригады' : forBrigade(brigade.id).length + ' операций') + '</small>';
      lane.appendChild(label);
      keys.forEach(function (key) {
        var cell = document.createElement('div'); cell.className = 'nevz-calendar-cell' + (key === dateKey(new Date()) ? ' is-today' : '');
        cell.dataset.calendarDay = key; cell.dataset.calendarBrigade = brigade.id;
        cellTasks(brigade.id,key).forEach(function (task) { cell.appendChild(eventCard(task)); });
        var add = document.createElement('button'); add.type = 'button'; add.className = 'nevz-calendar-add';
        add.dataset.addToCell = '1'; add.textContent = '+ Добавить'; cell.appendChild(add);
        lane.appendChild(cell);
      });
      root.appendChild(lane);
    });
  }
  function cellTasks(brigadeId, day) {
    return tasks().filter(function (t) {
      return startOf(t) && dateTimeInput(startOf(t)).date === day && brigadeOf(t) === String(brigadeId);
    }).sort(function (a,b) { return Date.parse(startOf(a)) - Date.parse(startOf(b)); });
  }
  function updateCounts() {
    if (!state.plan) return;
    state.plan.task_count = tasks().length;
    state.plan.total_work_hours = Number(tasks().reduce(function (sum,t) { return sum + Number(t.duration_hours || 0); },0).toFixed(2));
  }
  function render() {
    if (!state.host) return;
    var empty = $('#nevzScheduleEmpty',state.host), body = $('#nevzScheduleBody',state.host);
    var ready = state.plan && state.plan.calendar_aware === true;
    if (empty) empty.hidden = !!ready;
    if (body) body.hidden = !ready;
    if (!ready) return;
    updateCounts(); renderCalendar(); renderResources();
    var count = $('#nevzScheduledCount',state.host);
    if (count) count.textContent = tasks().length + ' операций в версии плана';
    var save = $('#nevzSaveSchedule',state.host);
    if (save) save.disabled = !!state.saving;
  }
  function closeEditor() {
    if (!state.dialog) return;
    try { state.dialog.close(); } catch (_) {}
    state.dialog.remove(); state.dialog = null;
  }
  function openEditor(task, defaults) {
    closeEditor();
    var isNew = !task, source = task ? JSON.parse(JSON.stringify(task)) : null;
    var id = source ? idOf(source) : String(defaults && defaults.operation && defaults.operation.op_number || '');
    var op = source ? operationFor(source) : defaults && defaults.operation;
    var start = source ? dateTimeInput(startOf(source)) : { date: defaults && defaults.day || state.weekStart, time:'09:00' };
    var end = source ? dateTimeInput(endOf(source)) : { date:start.date, time:'10:00' };
    var dialog = document.createElement('dialog'); dialog.className = 'nevz-schedule-editor';
    var brigadeOptions = state.brigades.map(function (b) {
      var selected = String(source && source.brigade_id != null ? source.brigade_id :
        defaults && defaults.brigadeId != null ? defaults.brigadeId : op && op.brigade_id || '') === String(b.id);
      return '<option value="' + esc(b.id) + '"' + (selected ? ' selected' : '') + '>' + esc(b.name || ('Бригада ' + b.id)) + '</option>';
    }).join('');
    dialog.innerHTML = '<form method="dialog" class="nevz-schedule-editor-form"><div class="nevz-schedule-editor-head"><div><span>КАЛЕНДАРЬ БРИГАД</span><h2>' +
      (isNew ? 'Добавить операцию в план' : 'Операция №' + esc(id)) +
      '</h2></div><button type="button" class="nevz-schedule-dialog-close" data-editor-close aria-label="Закрыть">×</button></div>' +
      '<div class="nevz-schedule-editor-operation"><strong>' + esc(source && source.name || op && op.name || ('Операция №' + id)) +
      '</strong><span>' + (isNew ? 'Добавление существующей операции в черновик' : 'Редактирование версии плана') + '</span>' +
      '<div class="nevz-schedule-editor-details">' +
      '<span><small>Статус</small><b>' + esc(op && op.status || source && source.status || 'В плане') + '</b></span>' +
      '<span><small>Пост</small><b>' + esc(op && op.post != null ? '№' + op.post : source && source.post != null ? '№' + source.post : '—') + '</b></span>' +
      '<span><small>Длительность</small><b>' + esc(op && (op.duration || op.duration_hours) || source && source.duration_hours || '—') + ' ч</b></span>' +
      '<span><small>Исполнители</small><b>' + esc(op && op.people_count || source && source.people_count || '—') + '</b></span>' +
      (op && op.drawing ? '<span class="is-wide"><small>Чертёж</small><b>' + esc(op.drawing) + '</b></span>' : '') +
      (op && op.description ? '<span class="is-wide"><small>Описание</small><b>' + esc(op.description) + '</b></span>' : '') +
      '</div></div>' +
      '<div class="nevz-schedule-editor-grid"><label>Дата<input type="date" name="date" required value="' + esc(start.date) + '"></label>' +
      '<label>Начало<input type="time" name="start" required value="' + esc(start.time) + '"></label>' +
      '<label>Окончание<input type="time" name="end" required value="' + esc(end.time) + '"></label>' +
      '<label>Бригада<select name="brigade">' + brigadeOptions + '<option value="">Без назначения</option></select></label></div>' +
      '<div class="nevz-schedule-editor-note">Изменения применяются к черновику календарной версии. Исходная операция и её статус в БД не изменяются.</div>' +
      '<div class="nevz-schedule-editor-actions">' + (isNew ? '' : '<button type="button" class="btn btn-danger btn-outline" data-editor-delete>Удалить из версии</button>') +
      '<span></span><button type="button" class="btn btn-outline" data-editor-close>Отмена</button><button type="submit" class="btn btn-primary">' +
      (isNew ? 'Добавить в план' : 'Сохранить изменения') + '</button></div></form>';
    document.body.appendChild(dialog); state.dialog = dialog;
    dialog.querySelectorAll('[data-editor-close]').forEach(function (b) { b.addEventListener('click',closeEditor); });
    dialog.addEventListener('click',function (e) { if (e.target === dialog) closeEditor(); });
    if (!isNew) dialog.querySelector('[data-editor-delete]').addEventListener('click',function () {
      if (!window.confirm('Удалить операцию №' + id + ' из текущей версии календарного плана? Исходная операция в БД останется без изменений.')) return;
      state.plan.tasks = tasks().filter(function (item) { return idOf(item) !== id; });
      closeEditor(); render(); showMessage('Операция удалена из черновика версии плана.','success');
    });
    dialog.querySelector('form').addEventListener('submit',function (event) {
      event.preventDefault();
      try {
        var form = event.currentTarget, day = form.elements.date.value;
        var startClock = form.elements.start.value, endClock = form.elements.end.value;
        if (!day || !startClock || !endClock) throw new Error('Укажите дату и время начала и окончания.');
        var endDay = endClock <= startClock ? addDays(day,1) : day;
        var startIso = zonedIso(day,startClock), endIso = zonedIso(endDay,endClock);
        if (Date.parse(endIso) <= Date.parse(startIso)) throw new Error('Окончание должно быть позже начала.');
        var brigadeId = String(form.elements.brigade.value || ''), next = source;
        if (isNew) {
          next = buildOperationTask(op);
          next.id = id; next.op_number = id;
        }
        next.start = startIso; next.end = endIso;
        next.duration_hours = Number(((Date.parse(endIso) - Date.parse(startIso))/3600000).toFixed(4));
        next.segments = [{ start:startIso, end:endIso }];
        next.brigade_id = brigadeId || null;
        next.resource_keys = brigadeId ? ['brigade:' + brigadeId] : [];
        if (isNew) state.plan.tasks.push(next);
        closeEditor(); render(); showMessage(isNew ? 'Операция добавлена в черновик календарного плана.' : 'Изменения внесены в черновик календарного плана.','success');
      } catch (error) { showMessage(error.message,'error'); }
    });
    dialog.showModal();
  }
  function moveTask(task, day, brigadeId) {
    var oldStart = Date.parse(startOf(task)), oldEnd = Date.parse(endOf(task));
    if (!Number.isFinite(oldStart) || !Number.isFinite(oldEnd) || oldEnd <= oldStart) {
      showMessage('У операции нет корректного временного интервала. Откройте карточку и задайте время.','warning');
      openEditor(task); return;
    }
    var desired = zonedIso(day,dateTimeInput(startOf(task)).time), delta = Date.parse(desired) - oldStart;
    var shift = function (value) { return new Date(Date.parse(value) + delta).toISOString(); };
    if (Array.isArray(task.segments) && task.segments.length) {
      task.segments = task.segments.map(function (segment) { return Object.assign({},segment,{start:shift(segment.start),end:shift(segment.end)}); });
      task.start = task.segments[0].start; task.end = task.segments[task.segments.length - 1].end;
    } else { task.start = shift(task.start); task.end = shift(task.end); }
    task.brigade_id = brigadeId === 'unassigned' ? null : brigadeId || null;
    task.resource_keys = task.brigade_id ? ['brigade:' + task.brigade_id] : [];
    render(); showMessage('Операция перенесена. Сохраните новую версию плана, чтобы зафиксировать изменения.','success');
  }
  function operationDependencies(operation) {
    var raw = operation && operation.prev_ops || [];
    if (Array.isArray(raw)) return raw.map(String);
    if (typeof raw !== 'string' || !raw.trim()) return [];
    try {
      var parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed.map(String) : raw.split(',').map(function (v) { return v.trim(); }).filter(Boolean);
    } catch (_) {
      return raw.split(',').map(function (v) { return v.trim(); }).filter(Boolean);
    }
  }
  function buildOperationTask(operation) {
    var mgr = manager();
    if (!mgr || !mgr.buildTasks) throw new Error('Календарный модуль ещё не готов.');
    var built = mgr.buildTasks([operation], state.plan, state.brigades);
    if (!built.length) throw new Error('Операция не подходит для календарного плана.');
    var task = built[0];
    var dependencyIds = operationDependencies(operation);
    var plannedIds = new Set(tasks().map(idOf));
    var unresolved = dependencyIds.filter(function (dependencyId) {
      if (plannedIds.has(dependencyId)) return false;
      var source = state.operations.find(function (item) { return String(item.op_number) === dependencyId; });
      return !source || source.status !== 'completed';
    });
    if (unresolved.length) {
      throw new Error('Сначала добавьте в план незавершённые предшествующие операции: №' + unresolved.join(', №') + '.');
    }
    task.dependencies = dependencyIds.filter(function (dependencyId) { return plannedIds.has(dependencyId); });
    return task;
  }
  function updatePlanBounds() {
    var starts = [], ends = [];
    tasks().forEach(function (task) {
      if (Array.isArray(task.segments) && task.segments.length) {
        task.segments.forEach(function (segment) {
          if (segment.start && Number.isFinite(Date.parse(segment.start))) starts.push(Date.parse(segment.start));
          if (segment.end && Number.isFinite(Date.parse(segment.end))) ends.push(Date.parse(segment.end));
        });
      } else {
        if (startOf(task) && Number.isFinite(Date.parse(startOf(task)))) starts.push(Date.parse(startOf(task)));
        if (endOf(task) && Number.isFinite(Date.parse(endOf(task)))) ends.push(Date.parse(endOf(task)));
      }
    });
    if (starts.length) state.plan.start = new Date(Math.min.apply(Math, starts)).toISOString();
    if (ends.length) state.plan.end = new Date(Math.max.apply(Math, ends)).toISOString();
    state.plan.task_count = tasks().length;
    state.plan.total_work_hours = Number(tasks().reduce(function (sum, task) {
      return sum + Number(task.duration_hours || 0);
    }, 0).toFixed(2));
  }
  function addOperationToCell(opNumber, day, brigadeId) {
    var op = state.operations.find(function (item) { return String(item.op_number) === String(opNumber); });
    if (!op) return showMessage('Операция не найдена в исходных данных.','error');
    try {
      var task = buildOperationTask(op), id = idOf(task);
      if (tasks().some(function (item) { return idOf(item) === id; })) return showMessage('Операция уже присутствует в плане.','warning');
      task.start = zonedIso(day,'09:00');
      var hours = Number(task.duration_hours || 1);
      task.end = new Date(Date.parse(task.start) + hours * 3600000).toISOString();
      task.segments = [{start:task.start,end:task.end}];
      task.brigade_id = brigadeId === 'unassigned' ? null : brigadeId || null;
      task.resource_keys = task.brigade_id ? ['brigade:' + task.brigade_id] : [];
      state.plan.tasks.push(task); render();
      showMessage('Операция добавлена в календарь на 09:00. При необходимости откройте карточку и уточните время.','success');
    } catch (error) { showMessage(error.message,'error'); }
  }
  async function saveVersion() {
    if (!state.plan || state.plan.calendar_aware !== true) {
      return showMessage('Сначала рассчитайте календарный план.','warning');
    }
    state.saving = true; render(); updatePlanBounds();
    showMessage('Сохраняем новую версию календарного плана…','info');
    try {
      var mgr = manager();
      var metadata = {
        timezone: state.plan.calendar_timezone || timeZone(),
        planning_horizon_days: mgr && mgr.config && mgr.config.planning_horizon_days || 90,
        source: 'admin-brigade-schedule-editor'
      };
      var response = await fetch(API_BASE + '/ai/calendar/plan/save', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ plan: state.plan, metadata: metadata })
      });
      var result = await response.json().catch(function () { return {}; });
      if (!response.ok) throw new Error(result.detail || ('HTTP ' + response.status));
      var latest = await getJson('/ai/calendar/plan/latest');
      if (latest.snapshot && latest.snapshot.plan) state.plan = JSON.parse(JSON.stringify(latest.snapshot.plan));
      if (mgr) {
        mgr.lastPlan = state.plan;
        mgr.lastSchedule = { success:true, plan:state.plan, persisted:true };
      }
      showMessage('Новая версия календарного плана сохранена. Исходные операции и БД не изменялись.','success');
      window.dispatchEvent(new CustomEvent('nevz:calendar-plan-updated', { detail: { success:true, plan:state.plan, persisted:true } }));
    } catch (error) { showMessage(error.message,'error'); }
    finally { state.saving = false; render(); }
  }
  function renderHost() {
    state.host.innerHTML =
      '<div class="nevz-brigade-calendar-topbar"><div class="nevz-brigade-calendar-title"><span class="nevz-calendar-eyebrow">ПРОИЗВОДСТВЕННЫЙ ПЛАН</span><h2>Календарь бригад</h2><p>Просмотр, распределение и перенос операций между днями и бригадами.</p></div>' +
      '<div class="nevz-brigade-calendar-tools"><div class="nevz-week-navigation"><button type="button" class="btn btn-outline" data-week-prev aria-label="Предыдущая неделя">‹</button><button type="button" class="btn btn-outline" data-week-today>Сегодня</button><button type="button" class="btn btn-outline" data-week-next aria-label="Следующая неделя">›</button></div><button type="button" class="btn btn-primary" id="nevzSaveSchedule">Сохранить версию</button></div></div>' +
      '<div class="nevz-schedule-status is-info" id="brigadeScheduleStatus">Изменения будут сохранены отдельной версией плана.</div>' +
      '<div class="nevz-schedule-disclaimer"><strong>Режим черновика.</strong> Перетаскивание, добавление и удаление меняют только календарную версию. Исходные операции, статусы и БД не переписываются.</div>' +
      '<div class="nevz-schedule-empty" id="nevzScheduleEmpty" hidden><div class="nevz-schedule-empty-icon">◷</div><h3>План ещё не рассчитан</h3><p>Сначала постройте календарный план. После расчёта здесь появятся операции, временные интервалы и бригады.</p><div class="nevz-schedule-empty-actions"><button type="button" class="btn btn-primary" data-build-plan>Рассчитать календарь</button><button type="button" class="btn btn-outline" data-ui-go-tab="calendar">Открыть календарь производства</button></div></div>' +
      '<div class="nevz-schedule-workspace" id="nevzScheduleBody" hidden><main class="nevz-schedule-calendar-main"><div class="nevz-schedule-calendar-caption"><strong>Недельный обзор</strong><span id="nevzCalendarWeekLabel"></span><span class="nevz-schedule-count" id="nevzScheduledCount"></span></div><div class="nevz-calendar-scroll"><div class="nevz-calendar-grid" id="nevzCalendarGrid"></div></div></main>' +
      '<aside class="nevz-schedule-resources" id="nevzScheduleResources"><div class="nevz-resources-header"><div><span class="nevz-calendar-eyebrow">ДИСПЕТЧЕРСКАЯ</span><h3>Ресурсы и операции</h3></div><button type="button" class="nevz-resources-collapse" data-resources-collapse aria-label="Свернуть панель">‹</button></div>' +
      '<section class="nevz-resource-section"><div class="nevz-resource-section-heading"><strong>Группы бригад</strong><span>Состав и занятость</span></div><div id="nevzResourceGroups" class="nevz-resource-list"></div></section>' +
      '<section class="nevz-resource-section"><div class="nevz-resource-section-heading"><strong>Бригады</strong><span>Переносите задачи в строку нужной бригады</span></div><div id="nevzResourceBrigades" class="nevz-resource-list"></div></section>' +
      '<section class="nevz-resource-section"><div class="nevz-resource-section-heading"><strong>Сотрудники</strong><span>Статус по назначенной бригаде</span></div><div id="nevzResourceWorkers" class="nevz-resource-list"></div></section>' +
      '<section class="nevz-resource-section nevz-resource-pool"><div class="nevz-resource-section-heading"><strong>Свободные операции</strong><span>Перетащите карточку на календарь</span></div><div id="nevzResourceOperations" class="nevz-resource-list"></div></section></aside></div>';
    bindEvents();
  }
  function bindEvents() {
    var host = state.host;
    host.querySelector('[data-week-prev]').addEventListener('click',function () { state.weekStart = addDays(state.weekStart,-7); render(); });
    host.querySelector('[data-week-next]').addEventListener('click',function () { state.weekStart = addDays(state.weekStart,7); render(); });
    host.querySelector('[data-week-today]').addEventListener('click',function () { state.weekStart = mondayOf(new Date()); render(); });
    host.querySelector('#nevzSaveSchedule').addEventListener('click',saveVersion);
    host.querySelector('[data-resources-collapse]').addEventListener('click',function () {
      state.collapsed = !state.collapsed;
      host.querySelector('.nevz-schedule-workspace').classList.toggle('is-resources-collapsed',state.collapsed);
      this.textContent = state.collapsed ? '›' : '‹';
      this.setAttribute('aria-label',state.collapsed ? 'Развернуть панель' : 'Свернуть панель');
    });
    host.addEventListener('click',function (event) {
      var card = event.target.closest('[data-schedule-task]');
      if (card) { var task = tasks().find(function (item) { return idOf(item) === card.dataset.scheduleTask; }); if (task) openEditor(task); return; }
      var add = event.target.closest('[data-add-to-cell]');
      if (add) {
        var cell = add.closest('[data-calendar-day]'), available = unplannedOperations();
        if (!available.length) return showMessage('Нет свободных операций для добавления.','info');
        openEditor(null,{day:cell.dataset.calendarDay,brigadeId:cell.dataset.calendarBrigade,operation:available[0]}); return;
      }
      var resource = event.target.closest('[data-select-brigade]');
      if (resource) { state.selectedBrigade = String(resource.dataset.selectBrigade); renderResources(); }
      var pool = event.target.closest('[data-pool-operation]');
      if (pool) {
        var op = state.operations.find(function (item) { return String(item.op_number) === pool.dataset.poolOperation; });
        if (op) openEditor(null,{day:dateKey(new Date()),brigadeId:state.selectedBrigade,operation:op});
      }
    });
    host.addEventListener('dragstart',function (event) {
      var task = event.target.closest('[data-schedule-task]'), op = event.target.closest('[data-pool-operation]');
      if (task) state.drag = {type:'task',id:task.dataset.scheduleTask};
      else if (op) state.drag = {type:'operation',id:op.dataset.poolOperation};
      else return;
      if (event.dataTransfer) {
        event.dataTransfer.setData('text/plain',JSON.stringify(state.drag));
        event.dataTransfer.effectAllowed = state.drag.type === 'operation' ? 'copy' : 'move';
      }
    });
    host.addEventListener('dragover',function (event) {
      var cell = event.target.closest('[data-calendar-day]');
      var brigade = event.target.closest('[data-drop-brigade]');
      var target = cell || brigade;
      if (!target) return;
      event.preventDefault(); target.classList.add('is-drop-target');
      if (event.dataTransfer) event.dataTransfer.dropEffect = state.drag && state.drag.type === 'operation' ? 'copy' : 'move';
    });
    host.addEventListener('dragleave',function (event) {
      var target = event.target.closest('[data-calendar-day], [data-drop-brigade]');
      if (target && !target.contains(event.relatedTarget)) target.classList.remove('is-drop-target');
    });
    host.addEventListener('drop',function (event) {
      var cell = event.target.closest('[data-calendar-day]');
      var brigadeTarget = event.target.closest('[data-drop-brigade]');
      if ((!cell && !brigadeTarget) || !state.drag) return;
      event.preventDefault();
      (cell || brigadeTarget).classList.remove('is-drop-target');
      var targetBrigade = cell ? cell.dataset.calendarBrigade : brigadeTarget.dataset.dropBrigade;
      var targetDay = cell ? cell.dataset.calendarDay : null;
      if (state.drag.type === 'task') {
        var task = tasks().find(function (item) { return idOf(item) === state.drag.id; });
        if (task) moveTask(task,targetDay || dateTimeInput(startOf(task)).date,targetBrigade);
      } else {
        addOperationToCell(state.drag.id,targetDay || state.weekStart,targetBrigade);
      }
      state.drag = null;
    });
    host.addEventListener('dragend',function () {
      state.drag = null; host.querySelectorAll('.is-drop-target').forEach(function (el) { el.classList.remove('is-drop-target'); });
    });
    host.querySelector('[data-build-plan]').addEventListener('click',async function (event) {
      var button = event.currentTarget;
      var mgr = manager();
      if (!mgr || typeof mgr.preview !== 'function') {
        showMessage('Модуль календарного планирования не загружен. Перезагрузите административную панель.','error');
        return;
      }
      if (button.disabled) return;
      button.disabled = true;
      button.textContent = 'Построение…';
      showMessage('Рассчитываем расписание по календарям и правилам операций…','info');
      try {
        var result = await mgr.preview();
        if (!result || !Array.isArray(result.tasks) || !result.tasks.length) {
          showMessage('Расписание не построено. Подробная причина указана в статусе вкладки «Календарь производства».','error');
          return;
        }
        await refresh();
      } catch (error) {
        console.error('[BrigadeSchedule] Не удалось построить календарь:',error);
        showMessage(error.message || 'Не удалось построить календарь.','error');
      } finally {
        button.disabled = false;
        button.textContent = 'Рассчитать календарь';
      }
    });
  }
  async function refresh() {
    if (!state.host || state.loading) return;
    state.loading = true;
    try {
      var baseOperations = sourceOperations();
      var baseBrigades = sourceBrigades();
      state.operations = window.nevzGetEffectiveOperations
        ? window.nevzGetEffectiveOperations(baseOperations) : baseOperations;
      state.brigades = window.nevzGetEffectiveBrigades
        ? window.nevzGetEffectiveBrigades(baseBrigades) : baseBrigades;
      state.workers = sourceWorkers();
      state.groups = await loadGroups();
      await loadPlan();
      if (state.plan && state.plan.tasks && state.plan.tasks.length && !state.weekStart) {
        var firstScheduledTask = state.plan.tasks.find(function (t) { return startOf(t); });
        state.weekStart = mondayOf(firstScheduledTask ? startOf(firstScheduledTask) : new Date());
      }
      if (!state.weekStart) state.weekStart = mondayOf(new Date());
      render();
      showMessage(state.plan ? 'Загружена версия плана. Перемещайте карточки и сохраняйте отдельную версию.' :
        'Сохранённый календарный план не найден. Рассчитайте план в календаре производства.','info');
    } catch (error) { showMessage(error.message,'error'); }
    finally { state.loading = false; }
  }
  function render() {
    if (!state.host) return;
    var ready = state.plan && state.plan.calendar_aware === true;
    var empty = $('#nevzScheduleEmpty',state.host), body = $('#nevzScheduleBody',state.host);
    if (empty) empty.hidden = !!ready;
    if (body) body.hidden = !ready;
    if (!ready) return;
    if (!state.weekStart) state.weekStart = mondayOf(new Date());
    state.plan.task_count = tasks().length;
    state.plan.total_work_hours = Number(tasks().reduce(function (sum,t) { return sum + Number(t.duration_hours || 0); },0).toFixed(2));
    renderCalendar(); renderResources();
    var count = $('#nevzScheduledCount',state.host);
    if (count) count.textContent = tasks().length + ' операций в версии плана';
    var save = $('#nevzSaveSchedule',state.host);
    if (save) save.disabled = !!state.saving;
  }
  function init() {
    state.host = document.getElementById('brigadeScheduleBoard');
    if (!state.host) return;
    renderHost();
    var nav = document.querySelector('.sidebar-nav .nav-item[data-tab="brigades"]');
    if (nav) nav.addEventListener('click',function () {
      window.setTimeout(function () {
        var panel = document.getElementById('brigades-schedule');
        if (panel && !panel.hidden && panel.classList.contains('is-active')) refresh();
      },100);
    });
    window.addEventListener('nevz:subtabchange',function (event) {
      if (event.detail && event.detail.panel === 'brigades-schedule') refresh();
    });
    window.addEventListener('nevz:calendar-plan-updated',function (event) {
      var panel = document.getElementById('brigades-schedule');
      if (!panel || panel.hidden) return;
      var plan = event.detail && event.detail.plan || manager() && manager().lastPlan || state.plan;
      if (plan) state.plan = JSON.parse(JSON.stringify(plan));
      render();
    });
    window.addEventListener('nevz:simulation-state',function (event) {
      var panel = document.getElementById('brigades-schedule');
      if (!panel || panel.hidden || !state.plan) return;
      var active = Boolean(event.detail && event.detail.active);
      var baseOperations = sourceOperations();
      var baseBrigades = sourceBrigades();
      state.operations = active && window.nevzGetEffectiveOperations
        ? window.nevzGetEffectiveOperations(baseOperations) : baseOperations;
      state.brigades = active && window.nevzGetEffectiveBrigades
        ? window.nevzGetEffectiveBrigades(baseBrigades) : baseBrigades;
      render();
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',init,{once:true});
  else init();
})();