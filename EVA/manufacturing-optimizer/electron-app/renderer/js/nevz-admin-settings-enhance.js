/* Dynamic password validation for settings security */
(function () {
  'use strict';

  function strength(pw) {
    if (!pw) return 0;
    var s = 0;
    if (pw.length >= 6) s += 1;
    if (pw.length >= 10) s += 1;
    if (/[A-ZА-Я]/.test(pw) && /[a-zа-я]/.test(pw)) s += 1;
    if (/\d/.test(pw) || /[^A-Za-zА-Яа-я0-9]/.test(pw)) s += 1;
    return Math.min(4, s);
  }

  function ensureOldPasswordField() {
    if (document.getElementById('oldAdminPassword')) return;
    var form = document.querySelector('.settings-password-form');
    if (!form) return;
    var first = form.querySelector('.settings-password-field');
    if (!first) return;
    var wrap = document.createElement('div');
    wrap.className = 'settings-password-field';
    wrap.innerHTML =
      '<label for="oldAdminPassword">Текущий пароль</label>' +
      '<input type="password" id="oldAdminPassword" class="input" autocomplete="current-password" placeholder="Введите текущий пароль">' +
      '<small>Нужен для подтверждения смены.</small>';
    form.insertBefore(wrap, first);

    var newEl = document.getElementById('newAdminPassword');
    if (newEl && !document.getElementById('pwdStrength')) {
      var field = newEl.closest('.settings-password-field') || newEl.parentElement;
      var bar = document.createElement('div');
      bar.className = 'pwd-strength';
      bar.id = 'pwdStrength';
      bar.setAttribute('aria-hidden', 'true');
      bar.innerHTML = '<span data-i="0"></span><span data-i="1"></span><span data-i="2"></span><span data-i="3"></span>';
      field.appendChild(bar);
    }
    var conf = document.getElementById('confirmAdminPassword');
    if (conf && !document.getElementById('confirmAdminPasswordHint')) {
      conf.insertAdjacentHTML('afterend', '<small id="confirmAdminPasswordHint" class="pwd-match-hint">Повторный ввод для проверки совпадения.</small>');
    }
    if (newEl && !document.getElementById('newAdminPasswordHint')) {
      newEl.insertAdjacentHTML('afterend', '<small id="newAdminPasswordHint">Минимум 6 символов. Ввод скрыт.</small>');
    }
  }

  function validate() {
    var oldEl = document.getElementById('oldAdminPassword');
    var newEl = document.getElementById('newAdminPassword');
    var confEl = document.getElementById('confirmAdminPassword');
    var hint = document.getElementById('confirmAdminPasswordHint');
    var newHint = document.getElementById('newAdminPasswordHint');
    var bar = document.getElementById('pwdStrength');
    var status = document.getElementById('adminPasswordFormStatus');
    var genBtn = document.getElementById('generateAdminPasswordHash');

    if (!newEl || !confEl) return;

    var oldPw = oldEl ? oldEl.value : '';
    var np = newEl.value || '';
    var cp = confEl.value || '';

    if (bar) {
      var lv = strength(np);
      bar.setAttribute('data-level', String(lv));
      bar.setAttribute('aria-hidden', np ? 'false' : 'true');
    }

    newEl.classList.remove('is-valid', 'is-invalid');
    if (np.length === 0) {
      if (newHint) {
        newHint.textContent = 'Минимум 6 символов. Ввод скрыт.';
        newHint.className = '';
      }
    } else if (np.length < 6) {
      newEl.classList.add('is-invalid');
      if (newHint) {
        newHint.textContent = 'Слишком короткий — минимум 6 символов';
        newHint.className = 'pwd-bad';
      }
    } else {
      newEl.classList.add('is-valid');
      if (newHint) {
        newHint.textContent = 'Длина подходит';
        newHint.className = 'pwd-ok';
      }
    }

    confEl.classList.remove('is-valid', 'is-invalid');
    var match = false;
    if (cp.length === 0) {
      if (hint) {
        hint.textContent = 'Повторный ввод для проверки совпадения.';
        hint.className = 'pwd-match-hint';
      }
    } else if (np !== cp) {
      confEl.classList.add('is-invalid');
      if (hint) {
        hint.textContent = 'Пароли не совпадают';
        hint.className = 'pwd-bad';
      }
    } else if (np.length < 6) {
      confEl.classList.add('is-invalid');
      if (hint) {
        hint.textContent = 'Совпадают, но пароль слишком короткий';
        hint.className = 'pwd-bad';
      }
    } else {
      confEl.classList.add('is-valid');
      match = true;
      if (hint) {
        hint.textContent = 'Пароли совпадают';
        hint.className = 'pwd-ok';
      }
    }

    var oldOk = !oldEl || oldPw.length > 0;
    var ready = match && np.length >= 6 && oldOk;

    if (genBtn) {
      genBtn.disabled = !ready;
      genBtn.style.opacity = ready ? '1' : '0.55';
    }

    if (status && !status.dataset.locked) {
      status.classList.remove('is-ok', 'is-bad');
      if (!np && !cp) {
        status.textContent = '';
      } else if (!oldOk) {
        status.textContent = 'Введите текущий пароль';
        status.classList.add('is-bad');
      } else if (match && np.length >= 6) {
        status.textContent = 'Можно сформировать хеш';
        status.classList.add('is-ok');
      } else if (cp && np !== cp) {
        status.textContent = 'Проверьте повтор пароля';
        status.classList.add('is-bad');
      } else {
        status.textContent = '';
      }
    }
  }

  function boot() {
    ensureOldPasswordField();
    ['oldAdminPassword', 'newAdminPassword', 'confirmAdminPassword'].forEach(function (id) {
      var el = document.getElementById(id);
      if (!el) return;
      el.addEventListener('input', validate);
      el.addEventListener('blur', validate);
    });
    var clearBtn = document.getElementById('clearAdminPasswordFields');
    if (clearBtn) {
      clearBtn.addEventListener('click', function () {
        setTimeout(validate, 0);
      });
    }
    validate();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
