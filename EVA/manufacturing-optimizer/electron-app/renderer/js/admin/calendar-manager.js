const API = 'http://127.0.0.1:8000';
const DAYS = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];

function node(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}
function input(type, value, field, placeholder = '') {
  const item = document.createElement('input');
  item.type = type;
  item.value = value ?? '';
  item.dataset.field = field;
  if (placeholder) item.placeholder = placeholder;
  if (type === 'time') item.step = '60';
  return item;
}
function button(text, className, action) {
  const item = node('button', className, text);
  item.type = 'button';
  item.addEventListener('click', action);
  return item;
}
function emptyProfile(timezone = 'Europe/Moscow') {
  return { timezone, shifts_by_weekday: {}, exceptions: {} };
}
function datePartsInZone(value, timezone) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone || 'Europe/Moscow',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
  }).formatToParts(value || new Date());
  return Object.fromEntries(parts.filter(part => part.type !== 'literal').map(part => [part.type, part.value]));
}
function localDateTime(value, timezone = 'Europe/Moscow') {
  const parts = datePartsInZone(value || new Date(), timezone);
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}
function addDaysIso(days, timezone = 'Europe/Moscow') {
  const parts = datePartsInZone(new Date(), timezone);
  const date = new Date(Date.UTC(Number(parts.year), Number(parts.month)-1, Number(parts.day) + Number(days || 90)));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth()+1).padStart(2,'0')}-${String(date.getUTCDate()).padStart(2,'0')}`;
}
function clockMinutes(value) {
  const match = /^(\d{2}):(\d{2})$/.exec(value || '');
  if (!match) throw new Error('Время смены должно быть указано в формате ЧЧ:ММ');
  const hours = Number(match[1]), minutes = Number(match[2]);
  if (hours > 23 || minutes > 59) throw new Error('Некорректное время смены');
  return hours * 60 + minutes;
}
function offsetFromShift(clock, shiftStart, duration) {
  let offset = (clockMinutes(clock) - shiftStart + 1440) % 1440;
  if (offset > duration) throw new Error('Перерыв находится за пределами смены');
  return offset;
}
function clockFromOffset(shiftStart, offset) {
  const value = (clockMinutes(shiftStart) + Number(offset || 0)) % 1440;
  return `${String(Math.floor(value / 60)).padStart(2,'0')}:${String(value % 60).padStart(2,'0')}`;
}

export class ProductionCalendarManager {
  constructor() {
    this.config = this.emptyConfig();
    this.selectedKey = 'plant';
    this.loaded = false;
    this.lastSchedule = null;
    this.lastPlan = null;
    this.initialized = false;
    this.calendarBusy = false;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => this.init(), { once: true });
    } else {
      this.init();
    }
  }

  emptyConfig() {
    return {
      plant_calendar: emptyProfile(),
      post_calendars: {},
      brigade_calendars: {},
      equipment_calendars: {},
      maintenance: [],
      hours_per_day: null,
      planning_horizon_days: 90,
      inherit_plant_calendar_for_brigades: true,
      allow_brigade_reassignment: false,
      operation_policies: {}
    };
  }

  normalizeLegacyPolicies() {
    const policies = this.config.operation_policies || {};
    let migrated = 0;
    for (const rule of Object.values(policies)) {
      if (!rule || typeof rule !== 'object') continue;
      // Previous UI versions persisted their implicit default as "continuous".
      // A deliberately chosen continuous policy is now stored with explicit=true.
      if (rule.interruption_policy === 'continuous' && rule.explicit !== true) {
        rule.interruption_policy = 'interruptible';
        rule.legacy_default_migrated = true;
        migrated += 1;
      }
    }
    if (migrated) {
      console.info('[Calendar] Migrated legacy implicit continuous policies:', migrated);
    }
    return migrated;
  }

  init() {
    if (this.initialized) return;
    this.initialized = true;
    document.getElementById('calendarProfileSelect')?.addEventListener('change', e => {
      try {
        this.readCurrentProfile();
        this.selectedKey = e.target.value;
        this.render();
      } catch (error) {
        this.showStatus(error.message, 'error');
        e.target.value = this.selectedKey;
      }
    });
    document.getElementById('calendarAddProfileBtn')?.addEventListener('click', () => this.addProfile());
    document.getElementById('calendarRemoveProfileBtn')?.addEventListener('click', () => this.removeProfile());
    document.getElementById('calendarCreateAllPostsBtn')?.addEventListener('click', () => this.createAllPostProfiles());
    document.getElementById('calendarSaveBtn')?.addEventListener('click', () => this.save());
    document.getElementById('calendarPreviewBtn')?.addEventListener('click', () => this.preview());
    document.getElementById('calendarSavePlanBtn')?.addEventListener('click', () => this.savePlan());
    document.getElementById('calendarPlanHistoryBtn')?.addEventListener('click', () => this.loadPlanHistory());
    document.getElementById('calendarAddExceptionBtn')?.addEventListener('click', () => this.addException());
    document.getElementById('calendarAddMaintenanceBtn')?.addEventListener('click', () => this.addMaintenance());
    document.getElementById('calendarTimezone')?.addEventListener('change', e => {
      try {
        this.readCurrentProfile();
        this.setAllTimezones(e.target.value);
      } catch (error) {
        this.showStatus(error.message, 'error');
      }
    });
    document.getElementById('calendarHorizonDays')?.addEventListener('change', e => {
      this.config.planning_horizon_days = Math.min(730, Math.max(1, Number(e.target.value) || 90));
    });
    this.setCalendarBusy(false);
    this.load().catch(error => this.showStatus(error.message, 'error'));
  }

  async request(method, path, body) {
    let auth = null;
    try { auth = window.electronAPI?.storage?.get('auth') || null; } catch (_) {}
    if (!auth?.token) {
      throw new Error('Нет действующей сессии администратора. Перезайдите в приложение.');
    }

    const timeoutMs = path === '/ai/calendar/interval-schedule'
      ? 300000
      : String(method).toUpperCase() === 'GET' ? 10000 : 20000;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(API + path, {
        method,
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${auth.token}`
        },
        ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
        signal: controller.signal
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = payload.detail || payload.message || `HTTP ${response.status}`;
        throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
      }
      return payload;
    } catch (error) {
      if (error?.name === 'AbortError') {
        throw new Error(path === '/ai/calendar/interval-schedule'
          ? 'Построение расписания не завершилось за 300 секунд. Проверьте ошибки backend и не запускайте повторный расчёт, пока предыдущий запрос не завершился.'
          : `Запрос к календарю не ответил за ${Math.round(timeoutMs / 1000)} сек. Повторите после проверки backend.`);
      }
      throw error;
    } finally {
      window.clearTimeout(timer);
    }
  }

  setCalendarBusy(busy, action = '') {
    this.calendarBusy = Boolean(busy);
    const saveButton = document.getElementById('calendarSaveBtn');
    const previewButton = document.getElementById('calendarPreviewBtn');
    if (saveButton) {
      saveButton.disabled = !this.loaded || this.calendarBusy;
      saveButton.textContent = this.calendarBusy && action === 'save' ? 'Сохранение…' : 'Сохранить календарь';
    }
    if (previewButton) {
      previewButton.disabled = !this.loaded || this.calendarBusy;
      previewButton.textContent = this.calendarBusy && action === 'preview'
        ? 'Построение расписания…' : 'Сохранить и построить план';
    }
  }

  async load() {
    const response = await this.request('GET', '/ai/calendar/config');
    this.config = response.config || this.emptyConfig();
    this.config.post_calendars ||= {};
    this.config.brigade_calendars ||= {};
    this.config.equipment_calendars ||= {};
    this.config.operation_policies ||= {};
    this.config.maintenance ||= [];
    this.normalizeLegacyPolicies();
    this.config.planning_horizon_days ||= 90;
    this.config.inherit_plant_calendar_for_brigades ??= true;
    this.config.allow_brigade_reassignment ??= false;
    this.config.plant_calendar ||= emptyProfile();
    this.selectedKey = this.profileKeys()[0] || 'plant';
    this.loaded = true;
    this.setCalendarBusy(this.calendarBusy);
    this.render();
    this.showStatus(response.configured ? 'Загружена сохранённая конфигурация календарей.' : 'Календарь ещё не настроен. Добавьте смены предприятия и ресурсы.', 'info');
    try {
      await this.loadLatestPlan();
    } catch (error) {
      console.warn('Не удалось загрузить последнюю версию календарного плана:', error);
    }
    return this.config;
  }

  profileKeys() {
    return [
      'plant',
      ...Object.keys(this.config.post_calendars || {}).map(id => `post:${id}`),
      ...Object.keys(this.config.brigade_calendars || {}).map(id => `brigade:${id}`),
      ...Object.keys(this.config.equipment_calendars || {}).map(id => `equipment:${id}`)
    ];
  }

  profileLabel(key) {
    if (key === 'plant') return 'Предприятие';
    const [kind, id] = key.split(':');
    if (kind === 'post') return `Пост №${id}`;
    if (kind === 'brigade') return `Бригада ${id}`;
    return `Оборудование ${id}`;
  }

  getProfile(key = this.selectedKey) {
    if (key === 'plant') return this.config.plant_calendar;
    const [kind, id] = key.split(':');
    const map = kind === 'post' ? this.config.post_calendars
      : kind === 'brigade' ? this.config.brigade_calendars : this.config.equipment_calendars;
    return map[id];
  }

  setProfile(key, profile) {
    if (key === 'plant') {
      this.config.plant_calendar = profile;
      return;
    }
    const [kind, id] = key.split(':');
    const map = kind === 'post' ? this.config.post_calendars
      : kind === 'brigade' ? this.config.brigade_calendars : this.config.equipment_calendars;
    map[id] = profile;
  }

  setAllTimezones(timezone) {
    for (const key of this.profileKeys()) {
      const profile = this.getProfile(key);
      if (profile) profile.timezone = timezone;
    }
    this.render();
  }

  addProfile() {
    try { this.readCurrentProfile(); }
    catch (error) { return this.showStatus(error.message, 'error'); }
    const kind = document.getElementById('calendarNewProfileType')?.value || 'post';
    const id = String(document.getElementById('calendarNewProfileId')?.value || '').trim();
    if (!id) return this.showStatus('Укажите ID нового ресурса.', 'error');
    if (kind === 'post' && (!/^\d+$/.test(id) || Number(id) < 1 || Number(id) > 6)) {
      return this.showStatus('Номер поста должен быть от 1 до 6.', 'error');
    }
    const normalizedId = kind === 'post' ? String(Number(id)) : id;
    const key = `${kind}:${normalizedId}`;
    if (this.profileKeys().includes(key)) return this.showStatus('Такой календарь уже существует.', 'error');
    const map = kind === 'post' ? this.config.post_calendars
      : kind === 'brigade' ? this.config.brigade_calendars : this.config.equipment_calendars;
    map[normalizedId] = emptyProfile(document.getElementById('calendarTimezone')?.value || 'Europe/Moscow');
    this.selectedKey = key;
    document.getElementById('calendarNewProfileId').value = '';
    this.render();
    this.showStatus(`Добавлен календарь: ${this.profileLabel(key)}. Настройте смены и сохраните.`, 'info');
  }

  removeProfile() {
    if (this.selectedKey === 'plant') return this.showStatus('Календарь предприятия обязателен и не удаляется.', 'error');
    const [kind, id] = this.selectedKey.split(':');
    const map = kind === 'post' ? this.config.post_calendars
      : kind === 'brigade' ? this.config.brigade_calendars : this.config.equipment_calendars;
    delete map[id];
    this.config.maintenance = (this.config.maintenance || []).filter(item => item.resource_key !== this.selectedKey);
    this.selectedKey = 'plant';
    this.render();
    this.showStatus('Профиль удалён из черновика. Нажмите «Сохранить календарь», чтобы применить изменение.', 'info');
  }

  createAllPostProfiles() {
    try { this.readCurrentProfile(); }
    catch (error) { return this.showStatus(error.message, 'error'); }
    const source = JSON.parse(JSON.stringify(this.config.plant_calendar || emptyProfile()));
    let created = 0;
    for (let id = 1; id <= 6; id++) {
      if (this.config.post_calendars[String(id)]) continue;
      this.config.post_calendars[String(id)] = JSON.parse(JSON.stringify(source));
      created += 1;
    }
    this.selectedKey = this.config.post_calendars['1'] ? 'post:1' : 'plant';
    this.render();
    this.showStatus(
      created
        ? `Создано профилей: ${created}. Они скопировали текущий график предприятия; настройте отличия по каждому посту.`
        : 'Профили всех шести постов уже существуют.',
      'info'
    );
  }

  render() {
    const selector = document.getElementById('calendarProfileSelect');
    if (!selector) return;
    const keys = this.profileKeys();
    selector.replaceChildren();
    for (const key of keys) {
      const option = node('option', '', this.profileLabel(key));
      option.value = key;
      selector.appendChild(option);
    }
    if (!keys.includes(this.selectedKey)) this.selectedKey = keys[0] || 'plant';
    selector.value = this.selectedKey;
    const removeButton = document.getElementById('calendarRemoveProfileBtn');
    if (removeButton) removeButton.disabled = this.selectedKey === 'plant';
    const profile = this.getProfile() || emptyProfile();
    const timezone = document.getElementById('calendarTimezone');
    if (timezone) timezone.value = profile.timezone || 'Europe/Moscow';
    const horizon = document.getElementById('calendarHorizonDays');
    if (horizon) horizon.value = this.config.planning_horizon_days || 90;
    const inherit = document.getElementById('calendarInheritBrigade');
    if (inherit) inherit.checked = this.config.inherit_plant_calendar_for_brigades !== false;
    const autoBalance = document.getElementById('calendarAutoBalanceBrigades');
    if (autoBalance) autoBalance.checked = this.config.allow_brigade_reassignment === true;
    this.renderWeek(profile);
    this.renderExceptions(profile);
    this.renderMaintenance();
    this.renderPolicies();
  }

  renderWeek(profile) {
    const root = document.getElementById('calendarWeekEditor');
    if (!root) return;
    root.replaceChildren();
    const tools = node('div', 'nv-week-tools');
    tools.appendChild(button('Пятидневка: Сб и Вс выходные', 'btn btn-outline btn-sm', () => this.makeWeekendsOff()));
    tools.appendChild(button('Развернуть все смены', 'btn btn-ghost btn-sm', () => root.querySelectorAll('details.nv-shift').forEach(d => { d.open = true; })));
    tools.appendChild(button('Свернуть все', 'btn btn-ghost btn-sm', () => root.querySelectorAll('details.nv-shift').forEach(d => { d.open = false; })));
    root.appendChild(tools);
    for (let day = 0; day < 7; day++) {
      const card = node('section', 'calendar-day-card');
      card.dataset.weekday = String(day);
      const header = node('div', 'calendar-day-heading');
      header.appendChild(node('strong', '', DAYS[day]));
      header.appendChild(button('+ Смена', 'btn btn-outline btn-sm', () => {
        this.readCurrentProfile();
        const current = this.getProfile();
        const shifts = current.shifts_by_weekday[String(day)] || [];
        shifts.push({
          id: `d${day}-s${shifts.length + 1}`,
          name: shifts.length ? `Смена ${shifts.length + 1}` : 'Смена',
          start: '', end: '', breaks: []
        });
        current.shifts_by_weekday[String(day)] = shifts;
        this.renderWeek(current);
      }));
      card.appendChild(header);
      const shiftsRoot = node('div', 'calendar-day-shifts');
      const shifts = profile.shifts_by_weekday?.[String(day)] || [];
      shifts.forEach((shift, index) => shiftsRoot.appendChild(this.createShiftCard(day, index, shift)));
      if (!shifts.length) shiftsRoot.appendChild(node('div', 'calendar-day-empty', 'Выходной: смены не заданы.'));
      card.appendChild(shiftsRoot);
      root.appendChild(card);
    }
  }

  // Убирает субботние и воскресные смены во всех графиках (дни 5 и 6).
  makeWeekendsOff() {
    this.readCurrentProfile();
    const strip = (value) => {
      if (!value || typeof value !== 'object') return;
      if (value.shifts_by_weekday) {
        delete value.shifts_by_weekday['5'];
        delete value.shifts_by_weekday['6'];
      }
      Object.values(value).forEach(strip);
    };
    strip(this.config);
    this.renderWeek(this.getProfile());
    this.showStatus('Суббота и воскресенье стали выходными. Нажмите «Сохранить и построить план».', 'success');
  }

  createShiftCard(day, index, shift) {
    const card = node('div', 'calendar-shift-card');
    card.dataset.day = String(day);
    card.dataset.shiftIndex = String(index);
    // Карточка сворачивается: в заголовке название и часы, внутри блоки с данными.
    const key = `${day}-${index}`;
    this.openShifts = this.openShifts || new Set();
    const details = node('details', 'nv-shift');
    details.open = this.openShifts.has(key) || !shift.start;
    details.addEventListener('toggle', () => this.openShifts[details.open ? 'add' : 'delete'](key));
    const summary = node('summary', 'nv-shift-summary');
    const title = node('strong', '', shift.name || 'Смена');
    const hours = node('span', 'nv-shift-range');
    const count = node('small', '', `перерывов: ${(shift.breaks || []).length}`);
    summary.append(title, hours, count);
    details.appendChild(summary);

    const block = (label) => {
      const box = node('div', 'nv-shift-block');
      box.appendChild(node('h5', '', label));
      details.appendChild(box);
      return box;
    };
    const field = (box, label, control) => {
      const wrap = node('label', 'nv-shift-field');
      wrap.append(node('span', '', label), control);
      box.appendChild(wrap);
    };
    const id = input('text', shift.id || `d${day}-s${index+1}`, 'id');
    id.readOnly = true;
    id.type = 'hidden';
    details.appendChild(id);
    const name = input('text', shift.name || '', 'name', 'Название смены');
    const start = input('time', shift.start || '', 'start');
    const end = input('time', shift.end || '', 'end');
    const refresh = () => {
      title.textContent = name.value || 'Смена';
      hours.textContent = start.value && end.value ? `${start.value} – ${end.value}` : 'время не задано';
    };
    [name, start, end].forEach(el => el.addEventListener('input', refresh));
    refresh();
    field(block('Название'), 'Смена', name);
    const time = block('Время');
    time.classList.add('is-row');
    field(time, 'Начало', start);
    field(time, 'Окончание', end);
    const breaksRoot = node('div', 'calendar-breaks');
    (shift.breaks || []).forEach(pause => {
      const row = node('div', 'calendar-break-row');
      row.appendChild(node('span', 'calendar-break-label', 'Перерыв'));
      row.appendChild(input('time', pause.start_clock || clockFromOffset(shift.start || '00:00', pause.start_minute), 'break-start'));
      row.appendChild(input('time', pause.end_clock || clockFromOffset(shift.start || '00:00', pause.end_minute), 'break-end'));
      row.appendChild(button('×', 'btn btn-ghost btn-xs', () => row.remove()));
      breaksRoot.appendChild(row);
    });
    const pauses = block('Перерывы');
    pauses.appendChild(breaksRoot);
    pauses.appendChild(button('+ Перерыв', 'btn btn-ghost btn-sm calendar-add-break', () => {
      const startClock = card.querySelector('[data-field="start"]')?.value || shift.start || '';
      const endClock = card.querySelector('[data-field="end"]')?.value || shift.end || '';
      if (!startClock || !endClock) {
        this.showStatus('Сначала укажите начало и окончание смены, затем добавляйте перерывы.', 'error');
        return;
      }
      const startMinute = clockMinutes(startClock);
      const endMinute = clockMinutes(endClock);
      const shiftDuration = (endMinute - startMinute + 1440) % 1440;
      if (shiftDuration <= 30) {
        this.showStatus('Смена должна быть длиннее 30 минут, чтобы добавить стандартный перерыв.', 'error');
        return;
      }
      const pauseOffset = Math.min(240, Math.max(0, shiftDuration - 30));
      const row = node('div', 'calendar-break-row');
      row.appendChild(node('span', 'calendar-break-label', 'Перерыв'));
      row.appendChild(input('time', clockFromOffset(startClock, pauseOffset), 'break-start'));
      row.appendChild(input('time', clockFromOffset(startClock, pauseOffset + 30), 'break-end'));
      row.appendChild(button('×', 'btn btn-ghost btn-xs', () => row.remove()));
      breaksRoot.appendChild(row);
    }));
    details.appendChild(button('Удалить смену', 'btn btn-ghost btn-sm', () => {
      this.readCurrentProfile();
      const profile = this.getProfile();
      profile.shifts_by_weekday[String(day)].splice(index, 1);
      if (!profile.shifts_by_weekday[String(day)].length) delete profile.shifts_by_weekday[String(day)];
      this.renderWeek(profile);
    }));
    card.appendChild(details);
    return card;
  }

  readCurrentProfile() {
    const profile = this.getProfile();
    const root = document.getElementById('calendarWeekEditor');
    if (!profile || !root) return;
    const schedule = {};
    root.querySelectorAll('.calendar-shift-card').forEach(card => {
      const day = card.dataset.day;
      const read = field => card.querySelector(`[data-field="${field}"]`)?.value || '';
      const start = read('start'), end = read('end');
      const startMin = clockMinutes(start);
      const endMin = clockMinutes(end);
      const duration = (endMin - startMin + 1440) % 1440;
      if (!duration) throw new Error('Смена не может длиться 0 или 24 часа.');
      const breaks = [];
      card.querySelectorAll('.calendar-break-row').forEach(row => {
        const bStart = row.querySelector('[data-field="break-start"]')?.value;
        const bEnd = row.querySelector('[data-field="break-end"]')?.value;
        if (!bStart && !bEnd) return;
        const from = offsetFromShift(bStart, startMin, duration);
        let to = offsetFromShift(bEnd, startMin, duration);
        if (to <= from) to += 1440;
        if (to > duration || to <= from) throw new Error('Перерыв выходит за пределы смены или имеет неверную длительность.');
        breaks.push({ start_minute: from, end_minute: to });
      });
      (schedule[day] ||= []).push({
        id: read('id'), name: read('name'), start, end, breaks
      });
    });
    profile.shifts_by_weekday = schedule;
    profile.timezone = document.getElementById('calendarTimezone')?.value || profile.timezone;
  }

  renderExceptions(profile) {
    const root = document.getElementById('calendarExceptionsList');
    if (!root) return;
    root.replaceChildren();
    const exceptions = profile.exceptions || {};
    for (const [date, shifts] of Object.entries(exceptions)) {
      const row = node('div', 'calendar-exception-row');
      const description = shifts === null ? 'Выходной' : (shifts || []).map(s => `${s.name}: ${s.start}–${s.end}`).join(', ');
      row.appendChild(node('span', '', `${date} · ${description}`));
      row.appendChild(button('Удалить', 'btn btn-ghost btn-sm', () => {
        this.readCurrentProfile();
        const current = this.getProfile();
        delete current.exceptions[date];
        this.renderExceptions(current);
      }));
      root.appendChild(row);
    }
    if (!Object.keys(exceptions).length) root.appendChild(node('div', 'calendar-day-empty', 'Исключений пока нет.'));
  }

  addException() {
    try {
      this.readCurrentProfile();
      const profile = this.getProfile();
      const date = document.getElementById('calendarExceptionDate')?.value;
      if (!date) throw new Error('Выберите дату исключения.');
      const closed = document.getElementById('calendarExceptionClosed')?.checked;
      profile.exceptions ||= {};
      if (closed) {
        profile.exceptions[date] = null;
      } else {
        const start = document.getElementById('calendarExceptionStart')?.value || '';
        const end = document.getElementById('calendarExceptionEnd')?.value || '';
        const startMin = clockMinutes(start), endMin = clockMinutes(end);
        const duration = (endMin - startMin + 1440) % 1440;
        if (!duration) throw new Error('Для рабочего исключения укажите корректную смену.');
        const bStart = document.getElementById('calendarExceptionBreakStart')?.value || '';
        const bEnd = document.getElementById('calendarExceptionBreakEnd')?.value || '';
        const breaks = [];
        if (bStart || bEnd) {
          const from = offsetFromShift(bStart, startMin, duration);
          let to = offsetFromShift(bEnd, startMin, duration);
          if (to <= from) to += 1440;
          if (to > duration) throw new Error('Перерыв исключения выходит за пределы смены.');
          breaks.push({ start_minute: from, end_minute: to });
        }
        const existing = profile.exceptions[date];
        const shifts = Array.isArray(existing) ? existing : [];
        shifts.push({
          id: `exception-${date}-${shifts.length + 1}`,
          name: document.getElementById('calendarExceptionName')?.value || `Особая смена ${shifts.length + 1}`,
          start, end, breaks
        });
        profile.exceptions[date] = shifts;
      }
      this.renderExceptions(profile);
      this.showStatus(`Исключение на ${date} добавлено в черновик. Не забудьте сохранить календарь.`, 'info');
    } catch (error) { this.showStatus(error.message, 'error'); }
  }

  renderMaintenance() {
    const list = document.getElementById('calendarMaintenanceList');
    const select = document.getElementById('calendarMaintenanceResource');
    if (!list || !select) return;
    const keys = this.profileKeys().filter(key => key !== 'plant');
    select.replaceChildren();
    keys.forEach(key => {
      const option = node('option', '', this.profileLabel(key));
      option.value = key;
      select.appendChild(option);
    });
    list.replaceChildren();
    (this.config.maintenance || []).forEach((item, index) => {
      const row = node('div', 'calendar-exception-row');
      row.appendChild(node('span', '', `${this.profileLabel(item.resource_key)} · ${item.start} — ${item.end}`));
      row.appendChild(button('Удалить', 'btn btn-ghost btn-sm', () => {
        this.config.maintenance.splice(index, 1);
        this.renderMaintenance();
      }));
      list.appendChild(row);
    });
    if (!this.config.maintenance?.length) list.appendChild(node('div', 'calendar-day-empty', 'Окна обслуживания не заданы.'));
  }

  addMaintenance() {
    const resource_key = document.getElementById('calendarMaintenanceResource')?.value;
    const start = document.getElementById('calendarMaintenanceStart')?.value;
    const end = document.getElementById('calendarMaintenanceEnd')?.value;
    if (!resource_key || !start || !end) return this.showStatus('Выберите ресурс и укажите начало и окончание обслуживания.', 'error');
    if (new Date(end) <= new Date(start)) return this.showStatus('Окончание обслуживания должно быть позже начала.', 'error');
    this.config.maintenance.push({ resource_key, start, end });
    this.renderMaintenance();
  }

  renderPolicies() {
    const root = document.getElementById('calendarPolicies');
    if (!root) return;
    root.replaceChildren();
    const operations = window.allOperationsCache || [];
    if (!operations.length) {
      root.appendChild(node('div', 'calendar-day-empty', 'Операции появятся здесь после загрузки данных.'));
      return;
    }
    operations.forEach(op => {
      const id = String(op.op_number ?? op.id);
      if (!id) return;
      const rule = this.config.operation_policies[id] || {};
      const row = node('div', 'calendar-policy-row');
      const title = node('div', 'calendar-policy-operation');
      title.appendChild(node('strong', '', `№${id}`));
      title.appendChild(node('span', '', op.name || 'Без названия'));
      const duration = Number(op.duration ?? op.duration_hours);
      if (Number.isFinite(duration) && duration > 0) {
        title.appendChild(node('small', 'calendar-policy-duration', `Плановая длительность: ${duration} ч`));
      }
      row.appendChild(title);
      const select = document.createElement('select');
      select.dataset.policyId = id;
      [['continuous','Непрерывная'],['interruptible','Прерываемая'],['phase_boundary','По этапам']].forEach(([value,label]) => {
        const option = node('option', '', label); option.value = value; select.appendChild(option);
      });
      select.value = rule.explicit === true
        ? (rule.interruption_policy || 'interruptible')
        : (rule.interruption_policy === 'continuous' ? 'interruptible' : (rule.interruption_policy || 'interruptible'));
      select.dataset.explicit = rule.explicit === true ? 'true' : 'false';
      row.appendChild(select);
      const phases = input('text', (rule.phases_hours || []).join(', '), 'phases');
      phases.dataset.phasesId = id;
      phases.placeholder = 'Этапы, ч; для начатой операции — оставшиеся: 2, 3, 1.5';
      phases.hidden = select.value !== 'phase_boundary';
      select.addEventListener('change', () => {
        phases.hidden = select.value !== 'phase_boundary';
        select.dataset.explicit = 'true';
      });
      row.appendChild(phases);
      root.appendChild(row);
    });
  }

  readPolicies() {
    const selectors = document.querySelectorAll('[data-policy-id]');
    if (!selectors.length) return;
    const rules = {};
    selectors.forEach(select => {
      const id = select.dataset.policyId;
      const policy = select.value;
      const rule = {
        interruption_policy: policy,
        explicit: select.dataset.explicit === 'true'
      };
      if (policy === 'phase_boundary') {
        const raw = document.querySelector(`[data-phases-id="${CSS.escape(id)}"]`)?.value || '';
        const tokens = raw.split(',').map(value => value.trim());
        const values = tokens.map(value => Number(value));
        if (!tokens.length || tokens.some(value => !value) ||
            values.some(value => !Number.isFinite(value) || value <= 0)) {
          throw new Error(`Для операции №${id} укажите только положительные числа этапов через запятую, без пустых или текстовых значений.`);
        }
        rule.phases_hours = values;
      }
      rules[id] = rule;
    });
    this.config.operation_policies = rules;
  }

  async save() {
    if (this.calendarBusy) return;
    this.setCalendarBusy(true, 'save');
    this.showStatus('Сохраняем конфигурацию смен и ресурсов…', 'info');
    try {
      this.readCurrentProfile();
      this.readPolicies();
      this.config.planning_horizon_days = Math.min(730, Math.max(1,
        Number(document.getElementById('calendarHorizonDays')?.value || 90)));
      this.config.inherit_plant_calendar_for_brigades = document.getElementById('calendarInheritBrigade')?.checked !== false;
      this.config.allow_brigade_reassignment = document.getElementById('calendarAutoBalanceBrigades')?.checked === true;
      const timezone = document.getElementById('calendarTimezone')?.value || 'Europe/Moscow';
      for (const key of this.profileKeys()) {
        const profile = this.getProfile(key);
        if (profile) profile.timezone = timezone;
      }
      const result = await this.request('PUT', '/ai/calendar/config', this.config);
      this.showStatus('Конфигурация сохранена. Обновляем подтверждённое состояние…', 'info');
      await this.load();
      this.showStatus(`Календарь сохранён. Часовой пояс: ${result.timezone}. Постов: ${result.post_calendars}, бригад: ${result.brigade_calendars}.`, 'success');
      return result;
    } catch (error) {
      this.showStatus(error.message, 'error');
      return null;
    } finally {
      this.setCalendarBusy(false);
    }
  }

  buildTasks(operations, plan, brigades = this.lastBrigades || []) {
    const normalizeOperationId = value => String(value ?? '').trim().replace(/^T(?=\d)/i, '');
    const source = (operations || []).filter(op =>
      op.status !== 'completed' && op.op_number != null && op.op_number !== ''
    );
    const activeIds = new Set(source.map(op => normalizeOperationId(op.op_number)));
    const planned = new Map();
    for (const task of plan?.tasks || []) {
      for (const candidate of [task.op_number, task.operation_id, task.id]) {
        const key = normalizeOperationId(candidate);
        if (key) planned.set(key, task);
      }
    }
    const missingDurations = [];
    const tasks = source.map(op => {
      const id = normalizeOperationId(op.op_number);
      const plannedTask = planned.get(id) || {};
      const laborHours = Number(op.labor_hours);
      const peopleCount = Number(op.people_count);
      const candidates = [
        ['duration', op.duration],
        ['duration_hours', op.duration_hours],
        ['labor_hours/people_count',
          laborHours > 0 && peopleCount > 0 ? laborHours / peopleCount : null],
        ['planned_hours', op.planned_hours]
      ];
      let durationSource = null;
      for (const candidate of candidates) {
        const [label, value] = candidate;
        if (value === null || value === undefined || value === '') continue;
        const numeric = Number(value);
        if (!Number.isFinite(numeric) || numeric < 0) {
          throw new Error(`Операция №${id}: поле длительности «${label}» содержит некорректное значение. Исправьте исходные данные.`);
        }
        if (numeric > 0) {
          durationSource = [label, numeric];
          break;
        }
      }
      if (!durationSource) {
        missingDurations.push(id);
        return null;
      }

      const rawHours = Number(durationSource[1]);
      const rule = this.config.operation_policies?.[id] || {};
      const policy = rule.interruption_policy || op.interruption_policy || 'interruptible';
      const rawProgress = Number(op.progress ?? 0);
      if (!Number.isFinite(rawProgress) || rawProgress < 0 || rawProgress > 100) {
        throw new Error(`Операция №${id}: прогресс должен быть в диапазоне от 0 до 100%.`);
      }
      const progressRatio = rawProgress > 1 ? rawProgress / 100 : rawProgress;
      let remainingHours = rawHours;
      if (policy === 'phase_boundary') {
        const phases = Array.isArray(rule.phases_hours) ? rule.phases_hours : [];
        const phaseHours = phases.reduce((sum, value) => sum + Number(value), 0);
        if (!phases.length || phases.some(value => !Number.isFinite(Number(value)) || Number(value) <= 0)) {
          throw new Error(`Операция №${id}: для режима «По этапам» укажите положительные длительности всех оставшихся этапов.`);
        }
        if (progressRatio >= 1) {
          throw new Error(`Операция №${id}: прогресс равен 100%, но статус не отмечен как «Завершена». Исправьте статус или прогресс.`);
        }
        if (progressRatio === 0 && Math.abs(phaseHours - rawHours) > 0.01) {
          throw new Error(`Операция №${id}: сумма этапов (${phaseHours.toFixed(2)} ч) должна совпадать с длительностью операции (${rawHours.toFixed(2)} ч).`);
        }
        // Для уже начатой поэтапной операции список фаз трактуется как
        // оставшиеся фазы: общий процент не позволяет определить завершённый этап.
        remainingHours = phaseHours;
      } else {
        remainingHours = rawHours * (1 - progressRatio);
      }
      if (!Number.isFinite(remainingHours) || remainingHours <= 0) {
        throw new Error(`Операция №${id}: оставшаяся длительность должна быть больше нуля. Проверьте статус и прогресс операции.`);
      }

      const rawDependencies = op.prev_ops || [];
      let dependencies;
      if (Array.isArray(rawDependencies)) {
        dependencies = rawDependencies.map(normalizeOperationId);
      } else if (typeof rawDependencies === 'string') {
        try {
          const parsed = JSON.parse(rawDependencies);
          dependencies = Array.isArray(parsed)
            ? parsed.map(normalizeOperationId)
            : rawDependencies.split(',').map(value => normalizeOperationId(value)).filter(Boolean);
        } catch (_) {
          dependencies = rawDependencies.split(',').map(value => normalizeOperationId(value)).filter(Boolean);
        }
      } else {
        throw new Error(`Операция №${id}: некорректный список предшествующих операций.`);
      }

      const resourceIds = plannedTask.resource_ids ?? op.resource_ids ?? [];
      if (!Array.isArray(resourceIds)) {
        throw new Error(`Операция №${id}: список оборудования должен быть массивом ID.`);
      }
      const brigadeCandidates = [];
      if (this.config.allow_brigade_reassignment === true) {
        for (const brigade of brigades || []) {
          const brigadeId = String(brigade.id);
          const hasOwnProfile = Object.prototype.hasOwnProperty.call(
            this.config.brigade_calendars || {}, brigadeId
          );
          if (hasOwnProfile || this.config.inherit_plant_calendar_for_brigades !== false) {
            brigadeCandidates.push(brigadeId);
          }
        }
        const assignedBrigade = plannedTask.brigade_id ?? op.brigade_id;
        if (assignedBrigade != null) {
          const assignedId = String(assignedBrigade);
          const hasOwnProfile = Object.prototype.hasOwnProperty.call(
            this.config.brigade_calendars || {}, assignedId
          );
          if ((hasOwnProfile || this.config.inherit_plant_calendar_for_brigades !== false) &&
              !brigadeCandidates.includes(assignedId)) {
            brigadeCandidates.unshift(assignedId);
          }
        }
      }
      const priorityRaw = op.priority ?? plannedTask.priority ?? 3;
      const priorityNames = { critical: 1, high: 2, medium: 3, normal: 3, low: 4 };
      const priority = typeof priorityRaw === 'string' && priorityNames[priorityRaw.toLowerCase()]
        ? priorityNames[priorityRaw.toLowerCase()]
        : Number(priorityRaw);
      if (!Number.isInteger(priority) || priority <= 0) {
        throw new Error(`Операция №${id}: приоритет должен быть положительным целым числом или уровнем low/medium/high/critical.`);
      }

      return {
        id,
        op_number: id,
        name: op.name || plannedTask.name || `Операция №${id}`,
        duration_hours: Number(remainingHours.toFixed(6)),
        dependencies: dependencies.filter(dep => activeIds.has(dep)),
        post: plannedTask.post ?? op.post ?? null,
        brigade_id: plannedTask.brigade_id ?? op.brigade_id ?? null,
        ...(this.config.allow_brigade_reassignment === true
          ? { brigade_candidates: brigadeCandidates } : {}),
        people_count: Number(op.people_count) > 0 ? Number(op.people_count) : null,
        resource_ids: resourceIds.map(String),
        ...(op.actual_hours != null && Number.isFinite(Number(op.actual_hours))
          ? { actual_hours: Number(op.actual_hours) } : {}),
        priority,
        interruption_policy: policy,
        ...(policy === 'phase_boundary' ? { phases_hours: rule.phases_hours } : {}),
        duration_source: durationSource[0]
      };
    }).filter(Boolean);

    if (missingDurations.length) {
      throw new Error(
        `Нельзя построить производственный график: не задана достоверная длительность операций №${missingDurations.join(', №')}. Заполните «Длительность», «Плановые часы» либо трудоёмкость и количество исполнителей. Условные значения не подставляются.`
      );
    }
    return tasks;
  }

  averageHoursPerDay(profile) {
    if (!profile?.shifts_by_weekday) return null;
    let totalMinutes = 0;
    for (const shifts of Object.values(profile.shifts_by_weekday)) {
      for (const shift of shifts || []) {
        const start = clockMinutes(shift.start);
        const end = clockMinutes(shift.end);
        const duration = (end - start + 1440) % 1440;
        const breaks = (shift.breaks || []).reduce((sum, item) => sum + (Number(item.end_minute) - Number(item.start_minute)), 0);
        totalMinutes += Math.max(0, duration - breaks);
      }
    }
    return totalMinutes > 0 ? totalMinutes / 60 / 7 : null;
  }

  async getOptimizationOptions(brigades = []) {
    try {
      const loaded = await this.request('GET', '/ai/calendar/config');
      if (!loaded.configured || !loaded.config) return {};
      this.config = loaded.config;
      this.config.operation_policies ||= {};
      this.normalizeLegacyPolicies();
      this.lastBrigades = brigades || [];
      const plantHours = this.averageHoursPerDay(this.config.plant_calendar);
      if (!(plantHours > 0)) {
        throw new Error('В календаре предприятия нет рабочих смен. Сначала задайте фактические смены и перерывы.');
      }
      const brigadeHours = {};
      const inheritBrigadeCalendar = this.config.inherit_plant_calendar_for_brigades !== false;
      for (const brigade of brigades || []) {
        const id = String(brigade.id);
        const hasOwnProfile = Object.prototype.hasOwnProperty.call(
          this.config.brigade_calendars || {}, id
        );
        const profile = this.config.brigade_calendars?.[id];
        if (hasOwnProfile) {
          brigadeHours[id] = this.averageHoursPerDay(profile) ?? 0;
        } else {
          brigadeHours[id] = inheritBrigadeCalendar ? plantHours : 0;
        }
      }
      return {
        hoursPerDay: plantHours,
        brigadeHours,
        calendarAwareScheduling: true
      };
    } catch (error) {
      console.warn('Не удалось получить календарные параметры для AI:', error);
      throw error;
    }
  }

  async schedulePlan(plan, operations, brigades = this.lastBrigades || [], options = {}) {
    const loaded = options.configAlreadySaved
      ? { configured: true, config: this.config }
      : await this.request('GET', '/ai/calendar/config');
    if (!loaded.configured || !loaded.config?.plant_calendar) return null;
    this.config = loaded.config;
    this.config.operation_policies ||= {};
    this.normalizeLegacyPolicies();
    this.lastBrigades = brigades || [];
    const tasks = this.buildTasks(operations, plan, this.lastBrigades);
    if (!tasks.length) return null;
    const plantTimezone = this.config.plant_calendar.timezone || 'Europe/Moscow';
    const startAt = localDateTime(new Date(), plantTimezone);
    const payload = {
      ...this.config,
      start_at: startAt,
      end_date: addDaysIso(this.config.planning_horizon_days || 90, plantTimezone),
      tasks,
      include_load_analytics: true
    };
    const response = await this.request('POST', '/ai/calendar/interval-schedule', payload);
    const updatedPlan = {
      ...(plan || {}),
      ...response.plan,
      calendar_aware: true,
      calendar_timezone: response.timezone,
      load_analytics: response.load_analytics || null,
      start_date: response.plan.start,
      end_date: response.plan.end
    };
    const scheduleResult = { ...response, plan: updatedPlan };
    scheduleResult.persisted = false;
    this.lastSchedule = scheduleResult;
    this.lastPlan = updatedPlan;
    if (window.aiPanel) window.aiPanel.lastPlan = updatedPlan;

    // An AI optimization is the current working plan, so persist it to the
    // versioned JSON sidecar. SQLite and production operation rows are untouched.
    if (options.persist === true) {
      try {
        const saved = await this.request('POST', '/ai/calendar/plan/save', {
          plan: updatedPlan,
          metadata: {
            timezone: updatedPlan.calendar_timezone || plantTimezone,
            planning_horizon_days: this.config.planning_horizon_days || 90,
            source: options.source || 'ai-optimization',
            automatically_saved: true
          }
        });
        scheduleResult.persisted = true;
        scheduleResult.snapshot = saved.snapshot || null;
        updatedPlan.persisted_snapshot_id = saved.snapshot?.id || null;
        this.showStatus(
          `Календарное расписание рассчитано и сохранено: ${updatedPlan.tasks.length} операций. SQLite и исходные операции не изменены.`,
          'success'
        );
      } catch (saveError) {
        scheduleResult.persisted = false;
        scheduleResult.persistence_error = saveError.message || String(saveError);
        this.showStatus(
          'Расписание рассчитано, но не удалось сохранить последнюю версию: ' + scheduleResult.persistence_error,
          'warning'
        );
      }
    }

    this.lastSchedule = scheduleResult;
    this.lastPlan = updatedPlan;
    if (window.aiPanel) window.aiPanel.lastPlan = updatedPlan;
    this.renderResult(scheduleResult);
    window.dispatchEvent(new CustomEvent('nevz:calendar-plan-updated', { detail: scheduleResult }));
    return updatedPlan;
  }

  async preview() {
    if (this.calendarBusy) return null;
    this.setCalendarBusy(true, 'preview');
    try {
      this.showStatus('Проверяем графики смен и правила операций…', 'info');
      this.readCurrentProfile();
      this.readPolicies();
      const operations = Array.isArray(window.allOperationsCache) && window.allOperationsCache.length
        ? window.allOperationsCache
        : Array.isArray(window.__BOOTSTRAP__?.operations)
          ? window.__BOOTSTRAP__.operations
          : [];
      if (!operations.length) throw new Error('Нет загруженных операций. Сначала дождитесь загрузки производственных данных.');
      this.config.planning_horizon_days = Math.min(730, Math.max(1,
        Number(document.getElementById('calendarHorizonDays')?.value || 90)));
      this.config.inherit_plant_calendar_for_brigades = document.getElementById('calendarInheritBrigade')?.checked !== false;
      this.config.allow_brigade_reassignment = document.getElementById('calendarAutoBalanceBrigades')?.checked === true;
      const timezone = document.getElementById('calendarTimezone')?.value || 'Europe/Moscow';
      for (const key of this.profileKeys()) {
        const profile = this.getProfile(key);
        if (profile) profile.timezone = timezone;
      }
      this.showStatus('Сохраняем настройки календаря…', 'info');
      await this.request('PUT', '/ai/calendar/config', this.config);

      const activeOperations = operations.filter(operation =>
        operation.status !== 'completed' && operation.op_number != null && operation.op_number !== ''
      );
      this.showStatus(`Подготовка ${activeOperations.length.toLocaleString('ru-RU')} операций к календарному планированию…`, 'info');
      const plan = window.aiPanel?.lastPlan || this.lastPlan || null;
      const bootstrapBrigades = window.__BOOTSTRAP__?.brigades;
      const cachedBrigades = window.allBrigadesCache;
      const brigades = Array.isArray(bootstrapBrigades) && bootstrapBrigades.length
        ? bootstrapBrigades
        : Array.isArray(cachedBrigades) && cachedBrigades.length
          ? cachedBrigades
          : (this.lastBrigades || []);
      const scheduled = await this.schedulePlan(plan, activeOperations, brigades, {
        configAlreadySaved: true
      });
      if (!scheduled) throw new Error('Планировщик не вернул расписание. Проверьте календарь предприятия, длительности операций и состав бригад.');
      this.showStatus(
        `Расписание рассчитано: ${scheduled.tasks.length.toLocaleString('ru-RU')} операций, ${scheduled.start} — ${scheduled.end}.`,
        'success'
      );
      return scheduled;
    } catch (error) {
      console.error('[Calendar] Не удалось сохранить календарь и построить план:', error);
      this.showStatus(error.message || String(error), 'error');
      return null;
    } finally {
      this.setCalendarBusy(false);
    }
  }

  renderTimeline(plan) {
    const root = document.getElementById('calendarTimeline');
    if (!root) return;
    root.replaceChildren();

    const tasks = Array.isArray(plan?.tasks) ? plan.tasks : [];
    const startMs = Date.parse(plan?.start || '');
    const endMs = Date.parse(plan?.end || '');
    if (!tasks.length || !Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) {
      root.appendChild(node('div', 'calendar-timeline-empty', 'Почасовая диаграмма появится после успешного расчёта расписания.'));
      return;
    }

    const maxVisibleMs = 7 * 24 * 60 * 60 * 1000;
    const visibleEndMs = Math.min(endMs, startMs + maxVisibleMs);
    const totalHours = (visibleEndMs - startMs) / 3600000;
    const pixelsPerHour = 14;
    const trackWidth = Math.max(1, totalHours * pixelsPerHour);
    const timezone = this.config?.plant_calendar?.timezone || 'Europe/Moscow';
    const formatter = new Intl.DateTimeFormat('ru-RU', {
      timeZone: timezone,
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23'
    });

    const heading = node('div', 'calendar-timeline-heading');
    heading.appendChild(node('strong', '', 'Почасовая диаграмма загрузки ресурсов'));
    heading.appendChild(node('span', '', endMs - startMs > maxVisibleMs
      ? 'Показаны первые 7 суток. Полный график и все интервалы — в таблице ниже.'
      : 'Показан весь рассчитанный интервал. Пустые участки соответствуют нерабочему времени и перерывам.'));
    root.appendChild(heading);

    const axisRow = node('div', 'calendar-timeline-axis-row');
    const axisLabel = node('div', 'calendar-timeline-resource-label', 'Ресурс');
    axisRow.appendChild(axisLabel);
    const axis = node('div', 'calendar-timeline-axis');
    axis.style.width = `${trackWidth}px`;
    for (let hour = 0; hour < totalHours; hour += 6) {
      const tick = node('span', 'calendar-timeline-tick');
      tick.style.width = `${Math.min(6, totalHours - hour) * pixelsPerHour}px`;
      tick.textContent = formatter.format(new Date(startMs + hour * 3600000));
      axis.appendChild(tick);
    }
    axisRow.appendChild(axis);
    root.appendChild(axisRow);

    const lanes = new Map();
    for (const task of tasks) {
      let keys = Array.isArray(task.resource_keys) ? task.resource_keys.map(String) : [];
      if (!keys.length) {
        if (task.post != null) keys.push(`post:${task.post}`);
        if (task.brigade_id != null) keys.push(`brigade:${task.brigade_id}`);
        for (const id of task.resource_ids || []) keys.push(`equipment:${id}`);
      }
      if (!keys.length) keys = ['unassigned'];
      for (const key of new Set(keys)) {
        if (!lanes.has(key)) lanes.set(key, []);
        lanes.get(key).push(task);
      }
    }

    const sortedLanes = [...lanes.entries()].sort(([left], [right]) => {
      const order = key => key === 'unassigned' ? 9 : key.startsWith('post:') ? 0 : key.startsWith('brigade:') ? 1 : 2;
      return order(left) - order(right) || left.localeCompare(right, 'ru');
    });

    for (const [resourceKey, laneTasks] of sortedLanes) {
      const row = node('div', 'calendar-timeline-row');
      const label = node('div', 'calendar-timeline-resource-label');
      label.textContent = resourceKey === 'unassigned' ? 'Без ресурса' : this.profileLabel(resourceKey);
      row.appendChild(label);

      const track = node('div', 'calendar-timeline-track');
      track.style.width = `${trackWidth}px`;
      const kind = resourceKey.split(':')[0];
      track.dataset.resourceKind = kind;
      for (let hour = 0; hour < totalHours; hour += 6) {
        const gridline = node('span', 'calendar-timeline-gridline');
        gridline.style.left = `${hour * pixelsPerHour}px`;
        track.appendChild(gridline);
      }

      let barCount = 0;
      for (const task of laneTasks) {
        if (barCount >= 200) break;
        const segments = Array.isArray(task.segments) && task.segments.length
          ? task.segments
          : [{ start: task.start, end: task.end }];
        segments.forEach((segment, index) => {
          const segmentStart = Date.parse(segment.start || '');
          const segmentEnd = Date.parse(segment.end || '');
          if (!Number.isFinite(segmentStart) || !Number.isFinite(segmentEnd) ||
              segmentEnd <= startMs || segmentStart >= visibleEndMs) return;
          const clippedStart = Math.max(startMs, segmentStart);
          const clippedEnd = Math.min(visibleEndMs, segmentEnd);
          const left = (clippedStart - startMs) / 3600000 * pixelsPerHour;
          const width = Math.max(3, (clippedEnd - clippedStart) / 3600000 * pixelsPerHour);
          const operationNumber = task.op_number ?? task.id;
          const bar = node('div', 'calendar-timeline-bar');
          bar.style.left = `${left}px`;
          bar.style.width = `${width}px`;
          bar.textContent = width >= 54 ? `№${operationNumber}` : '';
          bar.title = `Операция №${operationNumber} · ${task.name || ''}\n${formatter.format(new Date(segmentStart))} — ${formatter.format(new Date(segmentEnd))}\nСегмент ${index + 1}/${segments.length}`;
          track.appendChild(bar);
          barCount += 1;
        });
      }
      row.appendChild(track);
      root.appendChild(row);
    }
  }

  renderResult(response) {
    const summary = document.getElementById('calendarResultSummary');
    const table = document.getElementById('calendarLoadTable');
    if (!summary || !table) return;
    const plan = response.plan || {};
    summary.textContent = `Операций: ${plan.task_count || 0} · Рабочее время: ${plan.total_work_hours || 0} ч · Календарный интервал: ${plan.total_elapsed_hours || 0} ч · Период: ${plan.start || '—'} — ${plan.end || '—'}`;
    const savePlanButton = document.getElementById('calendarSavePlanBtn');
    if (savePlanButton) savePlanButton.disabled = plan.calendar_aware !== true;
    this.lastPlan = plan.calendar_aware === true ? plan : this.lastPlan;
    this.renderTimeline(plan);
    table.replaceChildren();
    const scheduledTasks = plan.tasks || [];
    if (scheduledTasks.length) {
      table.appendChild(node('h4', 'calendar-result-heading', 'Рабочие интервалы операций'));
      const scheduleWrap = node('div', 'calendar-bucket-table-wrap');
      const scheduleTable = node('table', 'calendar-bucket-table');
      const scheduleHead = node('thead');
      const scheduleHeadRow = node('tr');
      ['Операция', 'Сегмент', 'Начало', 'Окончание', 'Часы', 'Пост', 'Бригада', 'Правило'].forEach(label => {
        scheduleHeadRow.appendChild(node('th', '', label));
      });
      scheduleHead.appendChild(scheduleHeadRow);
      scheduleTable.appendChild(scheduleHead);
      const scheduleBody = node('tbody');
      // Тысячи строк вешают окно, поэтому на экран выводим только начало списка.
      let shownRows = 0;
      let totalRows = 0;
      scheduledTasks.forEach(task => {
        const segments = task.segments?.length ? task.segments : [{ start: task.start, end: task.end }];
        segments.forEach((segment, index) => {
          totalRows += 1;
          if (shownRows >= 200) return;
          shownRows += 1;
          const duration = (new Date(segment.end) - new Date(segment.start)) / 3600000;
          const row = node('tr');
          row.appendChild(node('td', '', `№${task.op_number ?? task.id} · ${task.name || ''}`));
          row.appendChild(node('td', '', `${index + 1}/${segments.length}`));
          row.appendChild(node('td', '', segment.start || '—'));
          row.appendChild(node('td', '', segment.end || '—'));
          row.appendChild(node('td', '', `${duration.toFixed(2)} ч`));
          row.appendChild(node('td', '', task.post == null ? '—' : `№${task.post}`));
          row.appendChild(node('td', '', task.brigade_id ?? '—'));
          row.appendChild(node('td', '', task.interruption_policy || 'continuous'));
          scheduleBody.appendChild(row);
        });
      });
      scheduleTable.appendChild(scheduleBody);
      scheduleWrap.appendChild(scheduleTable);
      table.appendChild(scheduleWrap);
      if (totalRows > shownRows) {
        table.appendChild(node('div', 'calendar-day-empty', `Показаны первые ${shownRows} из ${totalRows} интервалов.`));
      }
    }

    const rows = response.load_analytics?.resources || [];
    if (!rows.length) {
      table.appendChild(node('div', 'calendar-day-empty', 'Нет назначенных постов, бригад или оборудования для расчёта загрузки.'));
      return;
    }
    const heading = node('h4', 'calendar-result-heading', 'Сводная загрузка ресурсов');
    table.appendChild(heading);
    const grid = node('div', 'calendar-load-grid');
    ['Ресурс', 'План', 'Доступно', 'Загрузка', 'Факт', 'Отклонение'].forEach(label => grid.appendChild(node('strong', '', label)));
    rows.forEach(item => {
      grid.appendChild(node('span', '', this.profileLabel(item.resource)));
      grid.appendChild(node('span', '', `${item.booked_hours} ч`));
      grid.appendChild(node('span', '', `${item.available_hours} ч`));
      grid.appendChild(node('span', item.overloaded ? 'is-overloaded' : '', item.utilization_percent == null ? '—' : `${item.utilization_percent}%`));
      grid.appendChild(node('span', '', item.actual_hours == null ? '—' : `${item.actual_hours} ч`));
      grid.appendChild(node('span', item.variance_hours != null && item.variance_hours > 0 ? 'is-overloaded' : '', item.variance_hours == null ? '—' : `${item.variance_hours > 0 ? '+' : ''}${item.variance_hours} ч`));
    });
    table.appendChild(grid);

    const buckets = response.load_analytics?.buckets || [];
    if (buckets.length) {
      table.appendChild(node('h4', 'calendar-result-heading', 'Загрузка по временным интервалам'));
      const detail = node('div', 'calendar-bucket-table-wrap');
      const detailTable = node('table', 'calendar-bucket-table');
      const head = node('thead');
      const headRow = node('tr');
      ['Ресурс', 'Смена', 'Интервал', 'Занято', 'Доступно', 'Загрузка'].forEach(label => headRow.appendChild(node('th', '', label)));
      head.appendChild(headRow);
      detailTable.appendChild(head);
      const body = node('tbody');
      buckets.slice(0, 200).forEach(item => {
        const utilization = Number(item.utilization_percent);
        const heatClass = item.overloaded ? 'is-overloaded'
          : utilization >= 80 ? 'is-high'
          : utilization >= 50 ? 'is-medium' : 'is-low';
        const row = node('tr', heatClass);
        row.appendChild(node('td', '', this.profileLabel(item.resource)));
        row.appendChild(node('td', '', item.bucket_label || '—'));
        row.appendChild(node('td', '', `${item.bucket_start} — ${item.bucket_end}`));
        row.appendChild(node('td', '', `${item.booked_hours} ч`));
        row.appendChild(node('td', '', `${item.available_hours} ч`));
        row.appendChild(node('td', '', item.utilization_percent == null ? '—' : `${item.utilization_percent}%`));
        body.appendChild(row);
      });
      detailTable.appendChild(body);
      detail.appendChild(detailTable);
      table.appendChild(detail);
      if (buckets.length > 200) {
        table.appendChild(node('div', 'calendar-day-empty', `Показаны первые 200 из ${buckets.length} строк загрузки.`));
      }
    }
  }

  async loadLatestPlan() {
    const response = await this.request('GET', '/ai/calendar/plan/latest');
    const snapshot = response.snapshot;
    if (!snapshot?.plan) return null;
    this.lastPlan = snapshot.plan;
    this.lastSchedule = {
      success: true,
      plan: snapshot.plan,
      load_analytics: snapshot.plan.load_analytics || null,
      timezone: snapshot.plan.calendar_timezone || this.config.plant_calendar?.timezone || 'Europe/Moscow',
      persisted: true
    };
    if (window.aiPanel) window.aiPanel.lastPlan = snapshot.plan;
    this.renderResult(this.lastSchedule);
    window.dispatchEvent(new CustomEvent('nevz:calendar-plan-updated', { detail: this.lastSchedule }));
    return snapshot;
  }

  async savePlan() {
    try {
      const plan = this.lastPlan || window.aiPanel?.lastPlan;
      if (!plan || plan.calendar_aware !== true) {
        throw new Error('Сначала постройте календарный план.');
      }
      const result = await this.request('POST', '/ai/calendar/plan/save', {
        plan,
        metadata: {
          timezone: plan.calendar_timezone || this.config.plant_calendar?.timezone || 'Europe/Moscow',
          planning_horizon_days: this.config.planning_horizon_days || 90,
          source: 'admin-calendar-preview'
        }
      });
      const version = result.snapshot || {};
      this.showStatus(
        `Версия плана сохранена: ${version.id || '—'} · операций: ${version.task_count || plan.tasks?.length || 0}. Исходные операции и БД не изменены.`,
        'success'
      );
      await this.loadPlanHistory();
    } catch (error) {
      this.showStatus(error.message, 'error');
    }
  }

  async loadPlanHistory() {
    try {
      const response = await this.request('GET', '/ai/calendar/plan/history');
      this.renderPlanHistory(response.snapshots || []);
      return response.snapshots || [];
    } catch (error) {
      this.showStatus(error.message, 'error');
      return [];
    }
  }

  renderPlanHistory(snapshots) {
    const root = document.getElementById('calendarPlanHistory');
    if (!root) return;
    root.replaceChildren();
    root.hidden = false;
    root.appendChild(node('h4', 'calendar-result-heading', 'Сохранённые версии календарного плана'));
    if (!snapshots.length) {
      root.appendChild(node('div', 'calendar-day-empty', 'Сохранённых версий пока нет.'));
      return;
    }
    const list = node('div', 'calendar-plan-history-list');
    snapshots.forEach(item => {
      const row = node('div', 'calendar-plan-history-row');
      const details = node('div', 'calendar-plan-history-details');
      const created = item.created_at ? new Date(item.created_at).toLocaleString('ru-RU') : 'Дата не указана';
      details.appendChild(node('strong', '', created));
      details.appendChild(node('span', '', `${item.task_count || 0} операций · ${item.start || '—'} — ${item.end || '—'}`));
      details.appendChild(node('small', '', `ID: ${item.id || '—'}`));
      row.appendChild(details);
      row.appendChild(button('Открыть', 'btn btn-outline btn-sm', () => this.loadPlanVersion(item.id)));
      list.appendChild(row);
    });
    root.appendChild(list);
  }

  async loadPlanVersion(snapshotId) {
    if (!snapshotId) return;
    try {
      const response = await this.request('GET', `/ai/calendar/plan/${encodeURIComponent(snapshotId)}`);
      const snapshot = response.snapshot;
      if (!snapshot?.plan) throw new Error('В сохранённой версии отсутствует план.');
      this.lastPlan = snapshot.plan;
      this.lastSchedule = {
        success: true,
        plan: snapshot.plan,
        load_analytics: snapshot.plan.load_analytics || null,
        timezone: snapshot.plan.calendar_timezone || this.config.plant_calendar?.timezone || 'Europe/Moscow',
        persisted: true
      };
      if (window.aiPanel) window.aiPanel.lastPlan = snapshot.plan;
      this.renderResult(this.lastSchedule);
      window.dispatchEvent(new CustomEvent('nevz:calendar-plan-updated', { detail: this.lastSchedule }));
      this.showStatus(`Загружена версия плана ${snapshot.id}. Исходные операции не изменены.`, 'success');
    } catch (error) {
      this.showStatus(error.message, 'error');
    }
  }

  showStatus(message, kind = 'info') {
    const root = document.getElementById('calendarStatus');
    if (!root) return;
    root.textContent = message;
    root.className = `calendar-status is-${kind}`;
  }
}
