/* NEVZ admin workspace tabs and presentation-only policy filters. */
(function () {
  'use strict';

  function getGroupRoot(group) {
    return group.closest('.tab-pane') || document;
  }

  function activateSubtab(group, targetId, focusButton) {
    if (!group || !targetId) return;
    var root = getGroupRoot(group);
    var buttons = Array.prototype.slice.call(group.querySelectorAll('[data-nv-tab-target]'));
    var panels = Array.prototype.slice.call(root.querySelectorAll('[data-nv-tab-panel]'));
    var selectedPanel = panels.find(function (panel) {
      return panel.getAttribute('data-nv-tab-panel') === targetId;
    });
    if (!selectedPanel) return;

    buttons.forEach(function (button) {
      var active = button.getAttribute('data-nv-tab-target') === targetId;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-selected', active ? 'true' : 'false');
      button.tabIndex = active ? 0 : -1;
      if (active && focusButton) button.focus();
    });

    panels.forEach(function (panel) {
      var active = panel === selectedPanel;
      panel.hidden = !active;
      panel.classList.toggle('is-active', active);
      panel.setAttribute('aria-hidden', active ? 'false' : 'true');
    });

    group.setAttribute('data-active-panel', targetId);
    window.dispatchEvent(new CustomEvent('nevz:subtabchange', {
      detail: { group: group.getAttribute('data-nv-tab-group'), panel: targetId }
    }));
  }

  function initSubtabs() {
    document.querySelectorAll('[data-nv-tab-group]').forEach(function (group) {
      if (group.dataset.nvTabsBound === '1') return;
      group.dataset.nvTabsBound = '1';
      var buttons = Array.prototype.slice.call(group.querySelectorAll('[data-nv-tab-target]'));
      if (!buttons.length) return;

      buttons.forEach(function (button, index) {
        button.addEventListener('click', function () {
          activateSubtab(group, button.getAttribute('data-nv-tab-target'), false);
        });
        button.addEventListener('keydown', function (event) {
          var nextIndex = index;
          if (event.key === 'ArrowRight' || event.key === 'ArrowDown') nextIndex = (index + 1) % buttons.length;
          else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') nextIndex = (index - 1 + buttons.length) % buttons.length;
          else if (event.key === 'Home') nextIndex = 0;
          else if (event.key === 'End') nextIndex = buttons.length - 1;
          else return;
          event.preventDefault();
          activateSubtab(group, buttons[nextIndex].getAttribute('data-nv-tab-target'), true);
        });
      });

      var initial = buttons.find(function (button) {
        return button.getAttribute('aria-selected') === 'true';
      }) || buttons[0];
      activateSubtab(group, initial.getAttribute('data-nv-tab-target'), false);
    });
  }

  function initPolicyFilters() {
    var root = document.getElementById('calendarPolicies');
    var search = document.getElementById('calendarPolicySearch');
    var filter = document.getElementById('calendarPolicyFilter');
    var count = document.getElementById('calendarPolicyCount');
    if (!root || root.dataset.filterBound === '1') return;
    root.dataset.filterBound = '1';

    function applyFilters() {
      var query = String(search && search.value || '').trim().toLocaleLowerCase('ru-RU');
      var selectedPolicy = String(filter && filter.value || '');
      var rows = Array.prototype.slice.call(root.querySelectorAll('.calendar-policy-row'));
      var visible = 0;

      rows.forEach(function (row) {
        var policySelect = row.querySelector('select[data-policy-id]');
        var policy = policySelect ? policySelect.value : '';
        var matchesText = !query || row.textContent.toLocaleLowerCase('ru-RU').indexOf(query) !== -1;
        var matchesPolicy = !selectedPolicy || policy === selectedPolicy;
        var show = matchesText && matchesPolicy;
        row.hidden = !show;
        if (show) visible += 1;
      });

      if (count) {
        count.textContent = rows.length
          ? 'Показано ' + visible + ' из ' + rows.length
          : 'Операции ещё не загружены';
      }
    }

    if (search) search.addEventListener('input', applyFilters);
    if (filter) filter.addEventListener('change', applyFilters);
    root.addEventListener('change', function (event) {
      if (event.target && event.target.matches('select[data-policy-id]')) applyFilters();
    });

    if (window.MutationObserver) {
      var observer = new MutationObserver(applyFilters);
      observer.observe(root, { childList: true, subtree: true });
    }
    applyFilters();
  }

  function initCalendarShortcuts() {
    document.addEventListener('click', function (event) {
      var scheduleLink = event.target.closest('.nav-schedule-link[data-nav-page][data-open-subtab]');
      if (scheduleLink) {
        event.preventDefault();
        var page = scheduleLink.getAttribute('data-nav-page');
        var panel = scheduleLink.getAttribute('data-open-subtab');
        var pageNav = document.querySelector('.sidebar-nav .nav-item[data-tab="' + page + '"]');
        if (pageNav) {
          pageNav.click();
          window.setTimeout(function () {
            var group = document.querySelector('[data-nv-tab-group="' + page + '-workspace"]');
            activateSubtab(group, panel, false);
          }, 80);
        }
        return;
      }

      var trigger = event.target.closest('[data-ui-go-tab]');
      if (!trigger) return;
      var tab = trigger.getAttribute('data-ui-go-tab');
      var nav = document.querySelector('.sidebar-nav .nav-item[data-tab="' + tab + '"]');
      if (nav) nav.click();
    });
  }

  function init() {
    initSubtabs();
    initPolicyFilters();
    initCalendarShortcuts();

    // Load the ML workspace only when an administrator opens that subtab.
    // This avoids duplicate requests during the initial dashboard bootstrap.
    window.addEventListener('nevz:subtabchange', function (event) {
      var detail = event && event.detail || {};
      if (detail.group !== 'ai-workspace' || detail.panel !== 'ai-ml') return;
      window.setTimeout(function () {
        if (window.aiPanel && typeof window.aiPanel.refreshMLWorkspace === 'function') {
          window.aiPanel.refreshMLWorkspace();
        }
      }, 0);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
