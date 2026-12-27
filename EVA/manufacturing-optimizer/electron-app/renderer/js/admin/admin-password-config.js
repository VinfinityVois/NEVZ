/* Admin password hash helper.
 * Passwords are processed locally with WebCrypto; only the derived hash is shown.
 * The file does not write .env, send credentials to an API, or persist the raw password.
 */
(function () {
  'use strict';
  const ITERATIONS = 600000;
  const SALT_BYTES = 16;
  const DERIVED_BITS = 256;
  const $ = (id) => document.getElementById(id);

  function toHex(buffer) {
    return Array.from(new Uint8Array(buffer), (byte) => byte.toString(16).padStart(2, '0')).join('');
  }

  async function createHash(password) {
    if (!window.crypto?.subtle || !window.crypto.getRandomValues) {
      throw new Error('В текущем окружении недоступен WebCrypto. Откройте настройки в поддерживаемом Electron.');
    }
    const salt = new Uint8Array(SALT_BYTES);
    window.crypto.getRandomValues(salt);
    const key = await window.crypto.subtle.importKey(
      'raw',
      new TextEncoder().encode(password),
      'PBKDF2',
      false,
      ['deriveBits']
    );
    const bits = await window.crypto.subtle.deriveBits({
      name: 'PBKDF2',
      salt,
      iterations: ITERATIONS,
      hash: 'SHA-256'
    }, key, DERIVED_BITS);

    return 'pbkdf2_sha256$' + ITERATIONS + '$' + toHex(salt) + '$' + toHex(bits);
  }

  function setStatus(message, kind) {
    const state = kind || 'info';
    const visibleStatus = $('adminPasswordFormStatus');
    const resultStatus = $('adminPasswordHashStatus');
    [visibleStatus, resultStatus].filter(Boolean).forEach((status) => {
      status.textContent = message;
      status.dataset.state = state;
    });
  }

  function clearResult() {
    const result = $('adminPasswordHashResult');
    const hash = $('adminPasswordHash');
    if (result) result.hidden = true;
    if (hash) hash.value = '';
    setStatus('', 'info');
  }

  async function generate() {
    const password = $('newAdminPassword')?.value ?? '';
    const confirmation = $('confirmAdminPassword')?.value ?? '';
    const button = $('generateAdminPasswordHash');
    if (!password || !confirmation) {
      setStatus('Заполните оба поля. Пустой пароль не допускается.', 'error');
      return;
    }
    if (password !== confirmation) {
      setStatus('Пароли не совпадают. Проверьте повторный ввод.', 'error');
      $('confirmAdminPassword')?.focus();
      return;
    }
    if (button) {
      button.disabled = true;
      button.dataset.originalText = button.textContent;
      button.textContent = 'Формируем хеш…';
    }
    try {
      const hashValue = await createHash(password);
      const parts = hashValue.split('$');
      if (parts.length !== 4 || parts[0] !== 'pbkdf2_sha256' ||
          parts[1] !== String(ITERATIONS) || parts[2].length !== 32 || parts[3].length !== 64) {
        throw new Error('Проверка формата сформированного хеша не пройдена.');
      }
      const result = $('adminPasswordHashResult');
      const hash = $('adminPasswordHash');
      if (hash) hash.value = hashValue;
      if (result) result.hidden = false;
      $('newAdminPassword').value = '';
      $('confirmAdminPassword').value = '';
      setStatus('Хеш сформирован локально. Скопируйте его в защищённую конфигурацию backend.', 'success');
    } catch (error) {
      setStatus(error.message || 'Не удалось сформировать хеш.', 'error');
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = button.dataset.originalText || 'Сформировать защищённый хеш';
        delete button.dataset.originalText;
      }
    }
  }

  async function copyHash() {
    const hash = $('adminPasswordHash')?.value || '';
    if (!hash) return setStatus('Сначала сформируйте хеш.', 'warning');
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(hash);
      else {
        const input = $('adminPasswordHash');
        input.focus();
        input.select();
        if (!document.execCommand('copy')) throw new Error('Браузер не разрешил копирование.');
      }
      setStatus('Хеш скопирован. Не отправляйте его в чаты и не добавляйте в Git.', 'success');
    } catch (error) {
      setStatus(error.message || 'Не удалось скопировать хеш.', 'error');
    }
  }

  function clearFields() {
    if ($('newAdminPassword')) $('newAdminPassword').value = '';
    if ($('confirmAdminPassword')) $('confirmAdminPassword').value = '';
    clearResult();
    $('newAdminPassword')?.focus();
  }

  function init() {
    if (!$('generateAdminPasswordHash')) return;
    $('generateAdminPasswordHash').addEventListener('click', generate);
    $('copyAdminPasswordHash')?.addEventListener('click', copyHash);
    $('clearAdminPasswordFields')?.addEventListener('click', clearFields);
    ['newAdminPassword', 'confirmAdminPassword'].forEach((id) => {
      $(id)?.addEventListener('input', clearResult);
      $(id)?.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          generate();
        }
      });
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();