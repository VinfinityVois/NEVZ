/*! NEVZ admin light shell bootstrap — forces light theme until HTML head is fully switched */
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
  } catch (e) { /* no-op */ }
})();
