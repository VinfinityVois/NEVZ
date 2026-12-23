/*! NEVZ admin light shell bootstrap — forces light theme + loads design injector */
(function () {
  try {
    var html = document.documentElement;
    if (html.getAttribute('data-theme') !== 'light') {
      html.setAttribute('data-theme', 'light');
    }
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', '#f4f7fb');
    var themeLink = document.getElementById('theme-stylesheet');
    if (themeLink) {
      var href = themeLink.getAttribute('href') || '';
      if (href.indexOf('dark.css') !== -1) {
        themeLink.setAttribute('href', 'css/themes/light.css');
      }
    }
    if (!document.querySelector('link[href*="nevz-admin-light-shell.css"]')) {
      var link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = 'css/nevz-admin-light-shell.css';
      document.head.appendChild(link);
    }
    // Load design injector after DOM is ready
    function loadInject() {
      if (document.querySelector('script[src*="nevz-admin-design-inject.js"]')) return;
      var s = document.createElement('script');
      s.src = 'js/nevz-admin-design-inject.js';
      (document.body || document.documentElement).appendChild(s);
    }
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', loadInject);
    } else {
      loadInject();
    }
  } catch (e) { /* no-op */ }
})();
