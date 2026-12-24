/* Ensure design assets are loaded */
(function () {
  var css = [
    'css/nevz-admin-operations-light.css',
    'css/nevz-admin-brigades-light.css',
    'css/nevz-admin-workers-light.css',
    'css/nevz-admin-reports-light.css',
    'css/nevz-admin-settings-light.css',
    'css/nevz-admin-schedule-light.css',
    'css/nevz-admin-messages-light.css',
    'css/nevz-admin-sidebar-light-fix.css'
  ];
  css.forEach(function (href) {
    if (document.querySelector('link[href="' + href + '"]')) return;
    var l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = href;
    document.head.appendChild(l);
  });
  function loadScript(src) {
    if (document.querySelector('script[src="' + src + '"]')) return;
    var s = document.createElement('script');
    s.src = src;
    (document.body || document.head).appendChild(s);
  }
  loadScript('js/nevz-admin-operations-enhance.js');
  loadScript('js/nevz-admin-settings-enhance.js');
  loadScript('js/nevz-admin-schedule-enhance.js');
  loadScript('js/nevz-admin-reports-enhance.js');

  // Prefer new SVG logo if present
  function swapLogo() {
    var img = document.querySelector('.logo-icon, .sidebar-header img, img[alt="MfgOptimizer"]');
    if (img) {
      img.src = 'assets/icons/mfgoptimizer-logo.svg';
      img.style.objectFit = 'contain';
    }
  }

  function boot() {
    swapLogo();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
