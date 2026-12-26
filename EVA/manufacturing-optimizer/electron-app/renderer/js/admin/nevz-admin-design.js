/* NEVZ admin motion layer — Anime.js enhancement with native fallback. */
(function () {
  'use strict';

  var motionPreference = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  var reducedMotion = !!(motionPreference && motionPreference.matches);
  var lastAnimatedTab = null;

  function syncMotionPreference(event) {
    reducedMotion = !!(event ? event.matches : motionPreference && motionPreference.matches);
    if (!reducedMotion || typeof document.getAnimations !== 'function') return;
    document.getAnimations().forEach(function (animation) {
      if (animation && typeof animation.cancel === 'function') animation.cancel();
    });
  }

  if (motionPreference) {
    if (typeof motionPreference.addEventListener === 'function') {
      motionPreference.addEventListener('change', syncMotionPreference);
    } else if (typeof motionPreference.addListener === 'function') {
      motionPreference.addListener(syncMotionPreference);
    }
  }

  function activeTabElement() {
    return document.querySelector('.admin-layout .tab-pane.active, .admin-layout .tab-pane.show.active')
      || document.querySelector('.admin-layout .content-body');
  }

  function animateElements(elements) {
    if (reducedMotion || !elements || !elements.length) return;
    var targets = Array.prototype.slice.call(elements).slice(0, 10);
    if (!targets.length) return;

    if (window.anime && typeof window.anime === 'function') {
      window.anime.remove(targets);
      window.anime({
        targets: targets,
        opacity: [0, 1],
        translateY: [10, 0],
        delay: window.anime.stagger ? window.anime.stagger(32) : 0,
        duration: 360,
        easing: 'easeOutCubic'
      });
      return;
    }

    targets.forEach(function (element, index) {
      if (!element.animate) return;
      element.animate(
        [
          { opacity: 0, transform: 'translateY(10px)' },
          { opacity: 1, transform: 'translateY(0)' }
        ],
        { duration: 280, delay: index * 24, easing: 'cubic-bezier(.2,.8,.2,1)' }
      );
    });
  }

  function animateActiveTab(force) {
    var tab = activeTabElement();
    if (!tab || (!force && tab === lastAnimatedTab)) return;
    lastAnimatedTab = tab;
    var elements = tab.querySelectorAll(
      ':scope > .card, :scope > .info-card, :scope > .stat-card, ' +
      ':scope > .grid, :scope > .page-header, .nevz-ml-card'
    );
    animateElements(elements);
  }

  function bindNavigationMotion() {
    document.querySelectorAll('.admin-layout .nav-item').forEach(function (item) {
      item.addEventListener('click', function () {
        window.setTimeout(function () { animateActiveTab(true); }, 80);
      });
    });
  }

  function observeOperationRows() {
    var body = document.getElementById('operationsTableBody');
    if (!body || !window.MutationObserver) return;
    var observer = new MutationObserver(function (records) {
      var added = [];
      records.forEach(function (record) {
        record.addedNodes.forEach(function (node) {
          if (node.nodeType !== 1) return;
          if (node.matches && node.matches('tr[data-id]')) added.push(node);
          if (node.querySelectorAll) {
            node.querySelectorAll('tr[data-id]').forEach(function (row) { added.push(row); });
          }
        });
      });
      animateElements(added);
    });
    observer.observe(body, { childList: true });
  }

  function init() {
    document.body.classList.add('nevz-design-ready');
    bindNavigationMotion();
    observeOperationRows();
    window.setTimeout(function () { animateActiveTab(true); }, 120);

    var themeSelect = document.getElementById('themeSelect');
    if (themeSelect && !themeSelect.value) {
      try { themeSelect.value = localStorage.getItem('admin_theme') || 'light'; } catch (_) {}
    }

    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) animateActiveTab(false);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
