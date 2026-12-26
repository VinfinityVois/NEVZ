/* Ensure light theme early + load ops/brigades design inject */
(function () {
  try {
    document.documentElement.setAttribute('data-theme', 'light');
  } catch (e) {}
  function loadInject() {
    if (document.querySelector('script[src="js/nevz-admin-ops-brigades-inject.js"]')) return;
    var s = document.createElement('script');
    s.src = 'js/nevz-admin-ops-brigades-inject.js';
    (document.body || document.head).appendChild(s);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', loadInject);
  else loadInject();
})();
