/* Inject light design CSS/JS + Gantt board host if missing */
(function () {
  function addLink(href) {
    if (document.querySelector('link[href="' + href + '"]')) return;
    var l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = href;
    document.head.appendChild(l);
  }
  function addScript(src) {
    if (document.querySelector('script[src="' + src + '"]')) return;
    var s = document.createElement('script');
    s.src = src;
    s.defer = true;
    document.body.appendChild(s);
  }
  try {
    document.documentElement.setAttribute('data-theme', 'light');
    addLink('css/nevz-admin-light-shell.css');
    addLink('css/nevz-admin-ai-ml-light.css');
    addLink('css/nevz-admin-dashboard-light.css');
    addLink('css/nevz-admin-gantt-light.css');
    addLink('css/nevz-admin-calendar-light.css');

    var viewport = document.querySelector('#gantt-tab .gantt-viewport') || document.querySelector('#gantt-tab');
    if (viewport && !document.getElementById('nvGanttBoard')) {
      var board = document.createElement('div');
      board.id = 'nvGanttBoard';
      board.className = 'nv-gantt-board';
      var chart = document.getElementById('ganttChart');
      if (chart && chart.parentNode) {
        chart.parentNode.insertBefore(board, chart);
        chart.style.display = 'none';
      } else {
        viewport.appendChild(board);
      }
    }

    addScript('js/nevz-admin-gantt-render.js');
    addScript('js/nevz-admin-calendar-enhance.js');
  } catch (e) {
    console.error('nevz design inject', e);
  }
})();
