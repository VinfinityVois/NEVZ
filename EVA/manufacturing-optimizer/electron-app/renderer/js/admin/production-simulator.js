const API = 'http://127.0.0.1:8000/ai/live-simulation';
const $ = (id) => document.getElementById(id);
let pollTimer = null;
let lastState = null;
let busy = false;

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
  const response = await fetch(API + path, {
    method,
    headers: authHeaders(),
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || data.message || ('HTTP ' + response.status));
  return data;
}
function setStatus(text, type = 'info') {
  const el = $('simulationStatus');
  if (!el) return;
  el.textContent = text;
  el.dataset.state = type;
}
function renderResources(state) {
  const posts = $('simulationPosts');
  const brigades = $('simulationBrigades');
  if (posts) posts.innerHTML = (state.posts || []).map((item) => {
    const status = item.status === 'maintenance' ? 'Простой' : item.status === 'busy' ? 'Занят' : 'Свободен';
    return '<article class="sim-resource-card is-' + escapeText(item.status) + '">' +
      '<div class="sim-resource-top"><strong>' + escapeText(item.name) + '</strong><span>' + status + '</span></div>' +
      '<div class="sim-resource-value">' + item.active_operations + ' активных</div>' +
      '<small>Назначено операций: ' + item.operations_total + '</small></article>';
  }).join('') || '<p class="sim-muted">Нет данных по постам.</p>';
  const shifts = $('simulationShifts');
  if (shifts) shifts.innerHTML = (state.shifts || []).map((item) => {
    const active = Number(item.active_operations) || 0;
    const total = Number(item.operations_total) || 0;
    const completed = Number(item.completed_operations) || 0;
    const load = Math.min(100, Number(item.load_percent) || 0);
    return '<article class="sim-shift-card"><div class="sim-resource-top"><strong>' + escapeText(item.name) + '</strong><span>' + active + ' активно</span></div>' +
      '<div class="sim-shift-track"><i style="width:' + load + '%"></i></div><small>Операций: ' + total + ' · Завершено: ' + completed + '</small></article>';
  }).join('') || '<p class="sim-muted">Нет данных по сменам.</p>';
  if (brigades) brigades.innerHTML = (state.brigades || []).map((item) => {
    const status = item.status === 'unavailable' ? 'Недоступна' : item.status === 'busy' ? 'Работает' : 'Свободна';
    return '<article class="sim-resource-card is-' + escapeText(item.status) + '">' +
      '<div class="sim-resource-top"><strong>' + escapeText(item.name) + '</strong><span>' + status + '</span></div>' +
      '<div class="sim-resource-value">' + item.active_operations + ' активных</div>' +
      '<small>Назначено операций: ' + item.operations_total + '</small></article>';
  }).join('') || '<p class="sim-muted">Нет данных по бригадам.</p>';
}
function renderTasks(state) {
  const box = $('simulationTasks');
  if (!box) return;
  box.innerHTML = (state.tasks || []).map((task) => {
    const status = task.status === 'completed' ? 'Завершена' : task.status === 'in_progress' ? 'В работе' : 'Ожидает';
    const width = Math.max(0, Math.min(100, Number(task.progress) || 0));
    return '<div class="sim-task-row">' +
      '<div class="sim-task-main"><strong>#' + escapeText(task.op_number) + ' · ' + escapeText(task.name) + '</strong>' +
      '<span>' + escapeText(status) + ' · Пост ' + escapeText(task.post ?? '—') + ' · Бригада ' + escapeText(task.brigade_id ?? '—') + '</span>' +
      (task.waiting_reason ? '<small>' + escapeText(task.waiting_reason) + '</small>' : '') + '</div>' +
      '<div class="sim-task-progress"><div><i style="width:' + width + '%"></i></div><b>' + width.toFixed(0) + '%</b></div></div>';
  }).join('') || '<p class="sim-muted">Запустите симуляцию, чтобы увидеть операции.</p>';
  if (Number(state.tasks_total) > Number(state.tasks_visible)) {
    box.insertAdjacentHTML('beforeend', '<p class="sim-muted">Показаны ' + state.tasks_visible + ' из ' + state.tasks_total + ' операций. Счётчики и загрузка ресурсов учитывают весь выбранный горизонт.</p>');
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
  const items = type === 'post_failure'
    ? (state.posts || []).map((item) => [item.id, item.name])
    : type === 'brigade_unavailable'
      ? (state.brigades || []).map((item) => [item.id, item.name])
      : (state.tasks || []).map((item) => [item.id, '#' + item.op_number + ' · ' + item.name]);
  select.innerHTML = items.map(([value, label]) => '<option value="' + escapeText(value) + '">' + escapeText(label) + '</option>').join('');
}
function render(state) {
  if (!state) return;
  lastState = state;
  const counts = state.counts || {};
  const mapping = [
    ['simulationClock', state.virtual_time ? new Date(state.virtual_time).toLocaleString('ru-RU') : '—'],
    ['simulationCompleted', counts.completed || 0],
    ['simulationActive', counts.in_progress || 0],
    ['simulationWaiting', counts.pending || 0],
    ['simulationTotal', counts.total || 0],
    ['simulationProgressText', (state.progress_percent || 0).toFixed(1) + '%']
  ];
  mapping.forEach(([id, value]) => { if ($(id)) $(id).textContent = value; });
  if ($('simulationProgress')) $('simulationProgress').style.width = (state.progress_percent || 0) + '%';
  const running = state.state === 'running';
  const paused = state.state === 'paused';
  if ($('simulationStart')) $('simulationStart').disabled = running || paused;
  if ($('simulationPause')) $('simulationPause').disabled = !running;
  if ($('simulationResume')) $('simulationResume').disabled = !paused;
  if ($('simulationStep')) $('simulationStep').disabled = !paused;
  if ($('simulationStop')) $('simulationStop').disabled = state.state === 'stopped';
  if ($('simulationState')) $('simulationState').textContent =
    state.state === 'running' ? 'Производство выполняется' :
    state.state === 'paused' ? 'На паузе' :
    state.state === 'completed' ? 'Все операции завершены' : 'Остановлено';
  if ($('simulationCalendarNote')) $('simulationCalendarNote').textContent = state.calendar_note || '';
  if (state.last_error) setStatus('Ошибка симуляции: ' + state.last_error, 'error');
  else setStatus('Обновлено · скорость ' + state.speed + '× · состояние изолировано от основной БД', 'success');
  renderResources(state);
  renderTasks(state);
  renderEvents(state);
  updateEventTargets(state);
}
async function refresh() {
  if (busy) return;
  busy = true;
  try { const state = await request('/status'); render(state); }
  catch (error) { setStatus(error.message, 'error'); }
  finally { busy = false; }
}
async function action(path, body) {
  try {
    const state = await request(path, 'POST', body);
    render(state);
    return state;
  } catch (error) { setStatus(error.message, 'error'); return null; }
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
document.addEventListener('DOMContentLoaded', init);
