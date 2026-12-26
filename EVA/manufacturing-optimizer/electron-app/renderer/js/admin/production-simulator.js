
// ES-модули здесь могут выполниться уже ПОСЛЕ события DOMContentLoaded,
// поэтому одной подписки на него недостаточно: обработчик может не вызваться никогда.
function onDomReady(fn) {
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', fn, { once: true });
    } else {
        setTimeout(fn, 0); // после того как модуль выполнится целиком
    }
}

const API = 'http://127.0.0.1:8000/ai/live-simulation';
const $ = (id) => document.getElementById(id);
let pollTimer = null;
let lastState = null;
let busy = false;
let eventTargetSignature = '';
let actionBusy = false;
let lastPublishedSignature = 'inactive';

function escapeText(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
}
function authHeaders() {
  const auth = window.electronAPI?.storage?.get('auth') || null;
  if (!auth?.token) throw new Error('Нет активной сессии администратора. Перезайдите в приложение.');
  return { Authorization: 'Bearer ' + auth.token, 'Content-Type': 'application/json' };
}
async function request(path, method = 'GET', body) {
  const normalizedMethod = String(method || 'GET').toUpperCase();
  const timeoutMs = normalizedMethod === 'GET'
    ? 8000
    : path.endsWith('/start') ? 45000 : 15000;
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(API + path, {
      method: normalizedMethod,
      headers: authHeaders(),
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || data.message || ('HTTP ' + response.status));
    return data;
  } catch (error) {
    if (error?.name === 'AbortError') {
      throw new Error('Симулятор не ответил за ' + Math.round(timeoutMs / 1000) +
        ' сек. Запрос отменён, чтобы интерфейс не зависал.');
    }
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}
function setStatus(text, type = 'info') {
  const el = $('simulationStatus');
  if (!el) return;
  el.textContent = text;
  el.dataset.state = type;
}

function formatCount(value) {
  const number = Number(value);
  return Number.isFinite(number)
    ? Math.max(0, number).toLocaleString('ru-RU', { maximumFractionDigits: 0 })
    : '—';
}

function clampPercent(value) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.min(100, Math.max(0, number)) : 0;
}

function syncControls(state = lastState) {
  const currentState = state?.state || 'stopped';
  const running = currentState === 'running';
  const paused = currentState === 'paused';
  const controls = {
    simulationStart: !actionBusy && !running && !paused,
    simulationPause: !actionBusy && running,
    simulationResume: !actionBusy && paused,
    simulationStep: !actionBusy && paused,
    simulationStop: !actionBusy && !['stopped', 'completed'].includes(currentState),
    simulationInjectEvent: !actionBusy
  };
  Object.entries(controls).forEach(([id, enabled]) => {
    const element = $(id);
    if (element) element.disabled = !enabled;
  });
}
function renderResources(state) {
  const posts = $('simulationPosts');
  const brigades = $('simulationBrigades');
  const statusLabel = (item, unavailableLabel) => {
    if (item.status === 'maintenance' || item.status === 'unavailable') return unavailableLabel;
    if (item.status === 'busy') return 'Работает';
    if (item.status === 'blocked') return 'Есть блок';
    return 'Свободен';
  };
  const progressTrack = (label, value) => {
    const load = clampPercent(value);
    return '<div class="sim-shift-track" role="progressbar" aria-label="' + escapeText(label) +
      '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + load.toFixed(1) +
      '"><i style="width:' + load.toFixed(1) + '%"></i></div>';
  };

  if (posts) posts.innerHTML = (state.posts || []).map((item) => {
    const status = statusLabel(item, 'Техобслуживание');
    return '<article class="sim-resource-card is-' + escapeText(item.status) + '">' +
      '<div class="sim-resource-top"><strong>' + escapeText(item.name) + '</strong><span>' + status + '</span></div>' +
      '<div class="sim-resource-value">' + formatCount(item.active_operations) + ' активных</div>' +
      progressTrack('Загрузка ' + item.name, item.load_percent) +
      '<small>Назначено: ' + formatCount(item.operations_total) +
      ' · Блок: ' + formatCount(item.blocked_operations) +
      ' · Завершено: ' + formatCount(item.completed_operations) + '</small></article>';
  }).join('') || '<p class="sim-muted">Нет данных по постам.</p>';

  const shifts = $('simulationShifts');
  if (shifts) shifts.innerHTML = (state.shifts || []).map((item) => {
    const active = Number(item.active_operations) || 0;
    const total = Number(item.operations_total) || 0;
    const completed = Number(item.completed_operations) || 0;
    const blocked = Number(item.blocked_operations) || 0;
    const load = clampPercent(item.load_percent);
    return '<article class="sim-shift-card"><div class="sim-resource-top"><strong>' + escapeText(item.name) +
      '</strong><span>' + formatCount(active) + ' активно</span></div>' +
      progressTrack('Текущая загрузка ' + item.name, load) +
      '<small>Всего: ' + formatCount(total) + ' · Завершено: ' + formatCount(completed) +
      ' · Блок: ' + formatCount(blocked) + '</small></article>';
  }).join('') || '<p class="sim-muted">Нет данных по сменам.</p>';

  if (brigades) brigades.innerHTML = (state.brigades || []).map((item) => {
    const status = statusLabel(item, 'Недоступна');
    return '<article class="sim-resource-card is-' + escapeText(item.status) + '">' +
      '<div class="sim-resource-top"><strong>' + escapeText(item.name) + '</strong><span>' + status + '</span></div>' +
      '<div class="sim-resource-value">' + formatCount(item.active_operations) + ' активных</div>' +
      progressTrack('Загрузка ' + item.name, item.load_percent) +
      '<small>Назначено: ' + formatCount(item.operations_total) +
      ' · Блок: ' + formatCount(item.blocked_operations) +
      ' · Завершено: ' + formatCount(item.completed_operations) + '</small></article>';
  }).join('') || '<p class="sim-muted">Нет данных по бригадам.</p>';
}
function renderTasks(state) {
  const box = $('simulationTasks');
  if (!box) return;
  box.innerHTML = (state.tasks || []).map((task) => {
    const status = task.status === 'completed' ? 'Завершена'
      : task.status === 'in_progress' ? 'В работе'
      : task.status === 'blocked' ? 'Заблокирована' : 'Ожидает';
    const width = Math.max(0, Math.min(100, Number(task.progress) || 0));
    return '<div class="sim-task-row is-' + escapeText(task.status) + '">' +
      '<div class="sim-task-main"><strong>#' + escapeText(task.op_number) + ' · ' + escapeText(task.name) + '</strong>' +
      '<span>' + escapeText(status) + ' · Пост ' + escapeText(task.post ?? '—') + ' · Бригада ' + escapeText(task.brigade_id ?? '—') + '</span>' +
      (task.waiting_reason ? '<small>' + escapeText(task.waiting_reason) + '</small>' : '') + '</div>' +
      '<div class="sim-task-progress"><div><i style="width:' + width + '%"></i></div><b>' + width.toFixed(0) + '%</b></div></div>';
  }).join('') || '<p class="sim-muted">Запустите симуляцию, чтобы увидеть операции.</p>';
  if (Number(state.tasks_total) > Number(state.tasks_visible)) {
    box.insertAdjacentHTML('beforeend', '<p class="sim-muted">Показаны ' + formatCount(state.tasks_visible) + ' из ' + formatCount(state.tasks_total) + ' операций. Счётчики и загрузка ресурсов учитывают весь выбранный горизонт.</p>');
  }
}
function renderEvents(state) {
  const box = $('simulationEvents');
  if (!box) return;
  box.innerHTML = (state.events || []).slice(0, 18).map((event) =>
    '<div class="sim-event-row"><time>' + escapeText((event.at || '').replace('T', ' ').slice(0, 19)) +
    '</time><span>' + escapeText(event.message) + '</span></div>'
  ).join('') || '<p class="sim-muted">Событий пока нет.</p>';
}
function updateEventTargets(state) {
  const type = $('simulationEventType')?.value || 'post_failure';
  const select = $('simulationEventTarget');
  if (!select) return;
  const tasks = Array.isArray(state.task_states) && state.task_states.length
    ? state.task_states : (state.tasks || []);
  const items = type === 'post_failure'
    ? (state.posts || []).map((item) => [item.id, item.name])
    : type === 'brigade_unavailable'
      ? (state.brigades || []).map((item) => [item.id, item.name])
      : tasks.map((item) => [item.id, '#' + item.op_number + ' · ' + item.name]);
  const signature = type + ':' + items.length + ':' +
    (items[0]?.[0] ?? '') + ':' + (items[items.length - 1]?.[0] ?? '');
  if (signature === eventTargetSignature && select.options.length === items.length) return;
  const previous = select.value;
  select.innerHTML = items.map(([value, label]) => '<option value="' + escapeText(value) + '">' + escapeText(label) + '</option>').join('');
  if (items.some(([value]) => String(value) === previous)) select.value = previous;
  eventTargetSignature = signature;
}

function publishSimulationState(state) {
  const active = Boolean(state && state.state && state.state !== 'stopped');
  const taskStates = Array.isArray(state?.task_states) ? state.task_states : (state?.tasks || []);
  const taskByReference = new Map();
  taskStates.forEach((task) => {
    if (task.id != null) taskByReference.set(String(task.id), task);
    if (task.op_number != null) taskByReference.set(String(task.op_number), task);
  });

  window.nevzSimulationState = state || null;
  window.nevzGetEffectiveOperations = (baseOperations) => {
    const base = Array.isArray(baseOperations) ? baseOperations : [];
    if (!active) return base;
    return base.map((operation) => {
      const task = taskByReference.get(String(operation.op_number ?? '')) ||
        taskByReference.get(String(operation.id ?? ''));
      if (!task) return operation;
      return {
        ...operation,
        status: task.status,
        progress: task.progress,
        actual_start: task.actual_start,
        actual_end: task.actual_end,
        simulation_waiting_reason: task.waiting_reason,
        simulation_remaining_minutes: task.remaining_minutes
      };
    });
  };
  window.nevzGetEffectiveBrigades = (baseBrigades) => {
    const base = Array.isArray(baseBrigades) ? baseBrigades : [];
    if (!active) return base;
    const simulated = new Map((state.brigades || []).map((brigade) => [String(brigade.id), brigade]));
    return base.map((brigade) => {
      const current = simulated.get(String(brigade.id));
      return current ? {
        ...brigade,
        current_load: current.load_percent,
        load_percent: current.load_percent,
        simulation_status: current.status,
        simulation_active_operations: current.active_operations,
        simulation_blocked_operations: current.blocked_operations
      } : brigade;
    });
  };
  // Опрос идёт раз в секунду. Без реальных изменений не уведомляем интерфейс,
  // иначе таблицы и графики перерисовываются постоянно и «дёргаются».
  const signature = active
    ? JSON.stringify([state.state, taskStates, state.brigades, state.events?.[0]])
    : 'inactive';
  if (signature === lastPublishedSignature) return;
  lastPublishedSignature = signature;
  window.dispatchEvent(new CustomEvent('nevz:simulation-state', {
    detail: { state, active, taskCount: taskStates.length }
  }));
}
function render(state) {
  if (!state) return;
  lastState = state;
  const counts = state.counts || {};
  const progress = clampPercent(state.progress_percent);
  const virtualTime = state.virtual_time ? new Date(state.virtual_time) : null;
  const clockLabel = virtualTime && !Number.isNaN(virtualTime.getTime())
    ? virtualTime.toLocaleString('ru-RU') : '—';
  const mapping = [
    ['simulationClock', clockLabel],
    ['simulationCompleted', formatCount(counts.completed)],
    ['simulationActive', formatCount(counts.in_progress)],
    ['simulationWaiting', formatCount(counts.pending)],
    ['simulationBlocked', formatCount(counts.blocked)],
    ['simulationTotal', formatCount(counts.total)],
    ['simulationProgressText', progress.toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + '%']
  ];
  mapping.forEach(([id, value]) => { if ($(id)) $(id).textContent = value; });
  const calendarNote = $('simulationCalendarNote');
  if (calendarNote) {
    calendarNote.textContent = state.calendar_note ||
      (state.database_is_untouched === true
        ? 'Симуляция изолирована от рабочей БД.'
        : 'Проверьте режим изоляции симуляции и календарные ограничения.');
  }
  const progressBar = $('simulationProgressBar');
  const progressFill = $('simulationProgress');
  if (progressFill) progressFill.style.width = progress.toFixed(1) + '%';
  if (progressBar) {
    progressBar.setAttribute('aria-valuenow', progress.toFixed(1));
    progressBar.setAttribute('aria-valuetext', progress.toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + ' процентов');
  }

  const stateLabels = {
    running: 'Производство выполняется',
    paused: 'На паузе',
    completed: 'Все операции завершены',
    stopped: 'Остановлено'
  };
  const safeState = Object.prototype.hasOwnProperty.call(stateLabels, state.state)
    ? state.state : 'stopped';
  const stateElement = $('simulationState');
  if (stateElement) {
    stateElement.textContent = stateLabels[safeState];
    stateElement.dataset.state = safeState;
  }
  if ($('simulationCalendarNote')) $('simulationCalendarNote').textContent = state.calendar_note || '';
  if (state.last_error) setStatus('Ошибка симуляции: ' + state.last_error, 'error');
  else setStatus('Обновлено · скорость ' + formatCount(state.speed) + '× · состояние изолировано от основной БД', 'success');

  syncControls(state);
  renderResources(state);
  renderTasks(state);
  renderEvents(state);
  updateEventTargets(state);
  publishSimulationState(state);
}
async function refresh() {
  if (busy || actionBusy) return;
  busy = true;
  try { const state = await request('/status'); render(state); }
  catch (error) { setStatus(error.message, 'error'); }
  finally { busy = false; }
}
async function action(path, body) {
  if (actionBusy) return null;
  actionBusy = true;
  syncControls(lastState);
  setStatus('Выполняется команда симулятору…', 'info');
  try {
    const state = await request(path, 'POST', body);
    render(state);
    return state;
  } catch (error) {
    setStatus(error.message, 'error');
    return null;
  } finally {
    actionBusy = false;
    syncControls(lastState);
  }
}
function init() {
  if (!$('simulationStart')) return;
  $('simulationStart').addEventListener('click', async () => {
    const speed = Number($('simulationSpeed').value || 60);
    const horizon_days = Number($('simulationHorizon')?.value || 30);
    const auto_events = Boolean($('simulationAutoEvents')?.checked);
    await action('/start', { speed, horizon_days, auto_events });
  });
  $('simulationPause').addEventListener('click', () => action('/pause', {}));
  $('simulationResume').addEventListener('click', () => action('/resume', {}));
  $('simulationStop').addEventListener('click', () => action('/stop', {}));
  $('simulationStep').addEventListener('click', () => action('/step', { minutes: Number($('simulationStepMinutes').value || 60) }));
  $('simulationSpeed').addEventListener('change', () => action('/speed', { speed: Number($('simulationSpeed').value) }));
  $('simulationEventType').addEventListener('change', () => updateEventTargets(lastState || { posts: [], brigades: [], tasks: [] }));
  $('simulationInjectEvent').addEventListener('click', async () => {
    const type = $('simulationEventType').value;
    const target_id = $('simulationEventTarget').value;
    const duration_minutes = Number($('simulationEventDuration').value || 120);
    await action('/event', { event_type: type, target_id, duration_minutes });
  });
  refresh();
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(() => {
    if (document.visibilityState === 'visible') refresh();
  }, 1000);
}
onDomReady(init);
