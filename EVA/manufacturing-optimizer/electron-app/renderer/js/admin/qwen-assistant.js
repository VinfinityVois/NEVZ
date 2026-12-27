
// ES-модули здесь могут выполниться уже ПОСЛЕ события DOMContentLoaded,
// поэтому одной подписки на него недостаточно: обработчик может не вызваться никогда.
function onDomReady(fn) {
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', fn, { once: true });
    } else {
        setTimeout(fn, 0); // после того как модуль выполнится целиком
    }
}

const API = 'http://127.0.0.1:8000/ai/qwen';
const $ = (id) => document.getElementById(id);
const history = [];
function escapeText(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
}
function headers() {
  const auth = window.electronAPI?.storage?.get('auth') || null;
  if (!auth?.token) throw new Error('Нет активной сессии администратора.');
  return { Authorization: 'Bearer ' + auth.token, 'Content-Type': 'application/json' };
}
async function call(path, body) {
  const response = await fetch(API + path, {
    method: body ? 'POST' : 'GET', headers: headers(),
    body: body ? JSON.stringify(body) : undefined
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || 'Ошибка Qwen: HTTP ' + response.status);
  return data;
}
function setQwenStatus(message, kind = 'info') {
  const el = $('qwenStatus');
  if (!el) return;
  el.textContent = message;
  el.dataset.state = kind;
}
function addMessage(role, content) {
  const box = $('qwenMessages');
  if (!box) return;
  const row = document.createElement('article');
  row.className = 'qwen-message qwen-' + role;
  const title = document.createElement('strong');
  title.textContent = role === 'user' ? 'Вы' : (role === 'error' ? 'Qwen · ошибка' : 'Qwen · NEVZ');
  const body = document.createElement('div');
  body.textContent = content;
  row.append(title, body);
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
}
async function checkStatus() {
  const refresh = $('qwenRefresh');
  if (refresh) refresh.disabled = true;
  setQwenStatus('Проверяю доступность Qwen и наличие модели…', 'info');
  try {
    const state = await call('/status');
    const detail = state.error || state.connection_error || '';
    const provider = state.provider || 'Qwen';
    const model = state.model || 'модель не указана';

    if (!state.configured) {
      setQwenStatus('Qwen не настроен · укажите провайдера и параметры подключения.', 'warning');
    } else if (!state.reachable) {
      setQwenStatus('Qwen недоступен · сервер не отвечает. ' + (detail || 'Проверьте, запущен ли Ollama или доступен ли облачный API.'), 'error');
    } else if (state.model_available === false) {
      const localHint = provider === 'ollama'
        ? 'Установите модель командой: ollama pull ' + model
        : 'Проверьте имя модели и права доступа API.';
      setQwenStatus('Модель не установлена или недоступна · ' + model + '. ' + (detail || localHint), 'warning');
    } else if (state.model_available === true) {
      setQwenStatus('Qwen доступен · ' + provider + ' · ' + model, 'success');
    } else {
      setQwenStatus('Сервис доступен · ' + provider + ' · наличие модели будет подтверждено первым запросом.', 'warning');
    }

    if ($('qwenSetupHint')) {
      $('qwenSetupHint').textContent = state.setup_hint || (
        state.configured && state.reachable && state.model_available === false
          ? (detail || 'Модель не найдена на сервере.')
          : 'Статус подключения проверяется через backend.'
      );
    }
  } catch (error) {
    setQwenStatus('Не удалось проверить Qwen · ' + error.message, 'error');
  } finally {
    if (refresh) refresh.disabled = false;
  }
}

function createThinkingMessage() {
  const box = $('qwenMessages');
  if (!box) return null;
  const row = document.createElement('article');
  row.className = 'qwen-message qwen-assistant qwen-thinking';
  row.setAttribute('role', 'status');
  row.setAttribute('aria-live', 'polite');

  const title = document.createElement('strong');
  title.textContent = 'Qwen · NEVZ';
  const body = document.createElement('div');
  body.className = 'qwen-thinking-content';
  const indicator = document.createElement('span');
  indicator.className = 'qwen-thinking-indicator';
  indicator.setAttribute('aria-hidden', 'true');
  const label = document.createElement('span');
  label.textContent = 'Получил запрос · начинаю обработку…';
  body.append(indicator, label);
  row.append(title, body);
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
  return { row, label };
}

async function send() {
  const input = $('qwenPrompt');
  const message = (input?.value || '').trim();
  if (!message || send.inProgress) return;

  const button = $('qwenSend');
  send.inProgress = true;
  if (button) {
    button.disabled = true;
    button.dataset.originalText = button.textContent;
    button.textContent = 'Обрабатываю…';
  }
  input.value = '';
  addMessage('user', message);
  history.push({ role: 'user', content: message });
  setQwenStatus('Запрос передан Qwen · ожидаю ответ модели…', 'info');

  const thinking = createThinkingMessage();
  const phases = [
    'Анализирую запрос и его контекст…',
    'Сопоставляю вопрос с производственными данными…',
    'Формирую ответ…'
  ];
  let phaseIndex = 0;
  const phaseTimer = thinking ? setInterval(() => {
    phaseIndex = (phaseIndex + 1) % phases.length;
    thinking.label.textContent = phases[phaseIndex];
  }, 2400) : null;

  try {
    const result = await call('/chat', { message, history: history.slice(-10) });
    if (phaseTimer) clearInterval(phaseTimer);
    thinking?.row.remove();
    addMessage('assistant', result.answer);
    history.push({ role: 'assistant', content: result.answer });
    setQwenStatus('Ответ получен · модель ' + (result.model || 'Qwen'), 'success');
  } catch (error) {
    if (phaseTimer) clearInterval(phaseTimer);
    thinking?.row.remove();
    addMessage('error', 'Не удалось получить ответ: ' + error.message);
    setQwenStatus('Ошибка запроса к Qwen · ' + error.message, 'error');
  } finally {
    send.inProgress = false;
    if (button) {
      button.disabled = false;
      button.textContent = button.dataset.originalText || 'Отправить';
      delete button.dataset.originalText;
    }
  }
}
function init() {
  if (!$('qwenSend')) return;
  $('qwenSend').addEventListener('click', send);
  $('qwenPrompt').addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); send(); }
  });
  $('qwenRefresh').addEventListener('click', checkStatus);

  // Prompt templates only fill the composer; they never send automatically.
  $('qwenPromptTemplates')?.addEventListener('click', (event) => {
    const button = event.target.closest('[data-qwen-template]');
    if (!button) return;
    const prompt = $('qwenPrompt');
    if (!prompt) return;
    prompt.value = button.dataset.qwenTemplate || '';
    prompt.focus();
    prompt.setSelectionRange(prompt.value.length, prompt.value.length);
    setQwenStatus('Шаблон добавлен в поле запроса. Проверьте текст и нажмите «Отправить».', 'info');
  });

  // Keep the newest response visible while the chat pane grows.
  if ($('qwenMessages') && window.MutationObserver) {
    const observer = new MutationObserver(() => {
      const messages = $('qwenMessages');
      if (messages) messages.scrollTop = messages.scrollHeight;
    });
    observer.observe($('qwenMessages'), { childList: true, subtree: true });
  }
  checkStatus();
}
onDomReady(init);
