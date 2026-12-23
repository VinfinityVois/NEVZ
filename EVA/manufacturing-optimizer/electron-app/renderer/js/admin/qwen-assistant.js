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
  title.textContent = role === 'user' ? 'Вы' : 'Qwen · NEVZ';
  const body = document.createElement('div');
  body.textContent = content;
  row.append(title, body);
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
}
async function checkStatus() {
  try {
    const state = await call('/status');
    if (state.configured && state.reachable && state.model_available !== false) setQwenStatus('Подключён · ' + state.provider + ' · ' + state.model, 'success');
    else if (state.configured && state.reachable && state.model_available === false) setQwenStatus('Сервис доступен, но модель не найдена: ' + (state.connection_error || state.model), 'warning');
    else if (state.configured) setQwenStatus('Параметры заданы, но сервис недоступен: ' + (state.connection_error || 'проверьте сервер и модель'), 'warning');
    else setQwenStatus('Не настроен. Выберите локальный Ollama или облачный Model Studio и задайте переменные окружения.', 'warning');
    if ($('qwenSetupHint')) $('qwenSetupHint').textContent = state.setup_hint || '';
  } catch (error) { setQwenStatus(error.message, 'error'); }
}
async function send() {
  const input = $('qwenPrompt');
  const message = (input?.value || '').trim();
  if (!message) return;
  const button = $('qwenSend');
  button.disabled = true;
  input.value = '';
  addMessage('user', message);
  history.push({ role: 'user', content: message });
  setQwenStatus('Qwen анализирует актуальные производственные показатели…');
  try {
    const result = await call('/chat', { message, history: history.slice(-10) });
    addMessage('assistant', result.answer);
    history.push({ role: 'assistant', content: result.answer });
    setQwenStatus('Ответ получен · модель ' + result.model, 'success');
  } catch (error) {
    setQwenStatus(error.message, 'error');
  } finally { button.disabled = false; }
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
document.addEventListener('DOMContentLoaded', init);
