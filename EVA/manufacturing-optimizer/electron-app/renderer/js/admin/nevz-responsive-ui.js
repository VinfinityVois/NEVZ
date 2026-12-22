/* NEVZ responsive shell and progressive disclosure helpers. */
(function () {
  'use strict';

  function isMobile() {
    return !!(window.matchMedia && window.matchMedia('(max-width: 760px)').matches);
  }

  function setupAdminMobileNavigation() {
    var sidebar = document.getElementById('sidebar');
    var headerLeft = document.querySelector('.admin-layout .content-header .header-left');
    var layout = document.querySelector('.admin-layout');
    if (!sidebar || !headerLeft || !layout) return;

    var toggle = document.getElementById('nevzMobileMenuToggle');
    if (!toggle) {
      toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.id = 'nevzMobileMenuToggle';
      toggle.className = 'nevz-mobile-menu-button';
      toggle.setAttribute('aria-label', 'Открыть меню');
      toggle.setAttribute('aria-expanded', 'false');
      toggle.textContent = '☰';
      headerLeft.insertBefore(toggle, headerLeft.firstChild);
    }

    var backdrop = document.querySelector('.nevz-sidebar-backdrop');
    if (!backdrop) {
      backdrop = document.createElement('div');
      backdrop.className = 'nevz-sidebar-backdrop';
      backdrop.setAttribute('aria-hidden', 'true');
      document.body.appendChild(backdrop);
    }

    function closeMenu() {
      sidebar.classList.remove('mobile-open');
      backdrop.classList.remove('is-visible');
      toggle.setAttribute('aria-expanded', 'false');
      toggle.setAttribute('aria-label', 'Открыть меню');
    }
    function openMenu() {
      sidebar.classList.remove('collapsed');
      sidebar.classList.add('mobile-open');
      backdrop.classList.add('is-visible');
      toggle.setAttribute('aria-expanded', 'true');
      toggle.setAttribute('aria-label', 'Закрыть меню');
    }

    toggle.addEventListener('click', function () {
      if (sidebar.classList.contains('mobile-open')) closeMenu();
      else openMenu();
    });
    backdrop.addEventListener('click', closeMenu);
    sidebar.querySelectorAll('.nav-item').forEach(function (item) {
      item.addEventListener('click', function () {
        if (isMobile()) closeMenu();
      });
    });
    window.addEventListener('resize', function () {
      if (!isMobile()) closeMenu();
    });
    if (!isMobile()) closeMenu();
  }

  function setupHubMobileNavigation() {
    var sidebar = document.getElementById('hubSidebar');
    var topLeft = document.querySelector('.hub-topbar .hub-top-left');
    if (!sidebar || !topLeft) return;

    var toggle = document.getElementById('sidebarToggleMobile');
    if (!toggle) {
      toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.id = 'sidebarToggleMobile';
      toggle.className = 'btn-icon mobile-only';
      toggle.title = 'Меню';
      toggle.textContent = '☰';
      topLeft.insertBefore(toggle, topLeft.firstChild);
      toggle.addEventListener('click', function () {
        sidebar.classList.toggle('mobile-hidden');
        sync();
      });
    }

    var backdrop = document.querySelector('.nevz-hub-backdrop');
    if (!backdrop) {
      backdrop = document.createElement('div');
      backdrop.className = 'nevz-hub-backdrop';
      backdrop.setAttribute('aria-hidden', 'true');
      document.body.appendChild(backdrop);
    }

    function sync() {
      var open = isMobile() && !sidebar.classList.contains('mobile-hidden');
      backdrop.classList.toggle('is-visible', open);
      document.body.classList.toggle('nevz-hub-menu-open', open);
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    if (isMobile()) sidebar.classList.add('mobile-hidden');
    else sidebar.classList.remove('mobile-hidden');

    /* worker-main.js already toggles this button; this listener only syncs the overlay. */
    toggle.addEventListener('click', function () {
      window.setTimeout(sync, 0);
    });
    backdrop.addEventListener('click', function () {
      sidebar.classList.add('mobile-hidden');
      sync();
    });
    sidebar.querySelectorAll('.hub-nav-item').forEach(function (item) {
      item.addEventListener('click', function () {
        if (isMobile()) {
          sidebar.classList.add('mobile-hidden');
          sync();
        }
      });
    });
    window.addEventListener('resize', function () {
      if (!isMobile()) sidebar.classList.remove('mobile-hidden');
      else if (!document.body.classList.contains('nevz-hub-menu-open')) sidebar.classList.add('mobile-hidden');
      sync();
    });
    sync();
  }

  function setupCollapsiblePanels() {
    var panels = document.querySelectorAll('.simulation-panel, .card, .chart-card, .info-card, .qwen-assistant-panel');
    panels.forEach(function (panel, index) {
      if (panel.dataset.nevzCollapseReady === '1') return;
      if (panel.closest('.modal, .modal-overlay, .chat-new-overlay')) return;

      var heading = panel.querySelector(':scope > .simulation-section-heading, :scope > .card-header, :scope > .chart-header, :scope > .qwen-assistant-header');
      if (!heading) return;
      var contents = Array.from(panel.children).filter(function (child) { return child !== heading; });
      if (!contents.length) return;

      panel.dataset.nevzCollapseReady = '1';
      panel.classList.add('nevz-collapsible');
      contents.forEach(function (child) { child.classList.add('nevz-collapse-content'); });

      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'nevz-collapse-toggle';
      button.textContent = '−';
      button.title = 'Свернуть блок';
      button.setAttribute('aria-label', 'Свернуть блок');
      button.setAttribute('aria-expanded', 'true');
      heading.classList.add('nevz-collapsible-heading');
      heading.appendChild(button);

      var storageKey = panel.id ? 'nevz_panel_collapsed_' + panel.id : null;
      if (storageKey) {
        try {
          if (localStorage.getItem(storageKey) === '1') {
            panel.classList.add('nevz-is-collapsed');
            button.textContent = '+';
            button.title = 'Развернуть блок';
            button.setAttribute('aria-label', 'Развернуть блок');
            button.setAttribute('aria-expanded', 'false');
          }
        } catch (_) {}
      }

      button.addEventListener('click', function (event) {
        event.preventDefault();
        event.stopPropagation();
        var collapsed = panel.classList.toggle('nevz-is-collapsed');
        button.textContent = collapsed ? '+' : '−';
        button.title = collapsed ? 'Развернуть блок' : 'Свернуть блок';
        button.setAttribute('aria-label', button.title);
        button.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        if (storageKey) {
          try { localStorage.setItem(storageKey, collapsed ? '1' : '0'); } catch (_) {}
        }
      });
    });
  }

  function applyChartPalette() {
    if (!window.Chart || !window.Chart.defaults) return;
    window.Chart.defaults.color = '#a9bbcc';
    window.Chart.defaults.borderColor = 'rgba(151, 178, 205, .18)';
    window.Chart.defaults.font = window.Chart.defaults.font || {};
    window.Chart.defaults.font.family = 'Inter, Segoe UI, sans-serif';
  }

  function init() {
    setupAdminMobileNavigation();
    setupHubMobileNavigation();
    setupCollapsiblePanels();
    applyChartPalette();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
