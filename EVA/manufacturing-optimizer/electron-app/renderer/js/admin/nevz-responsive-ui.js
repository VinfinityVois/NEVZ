/* NEVZ responsive shell, icon normalization and progressive disclosure. */
(function () {
  'use strict';

  var EMOJI_PATTERN = /[▶]|(?:\p{Extended_Pictographic}(?:\uFE0F|\uFE0E)?\p{Emoji_Modifier}?(?:\u200D\p{Extended_Pictographic}(?:\uFE0F|\uFE0E)?\p{Emoji_Modifier}?)*|\p{Regional_Indicator}{2})/gu;
  var ICON_DEFS = {
    '▶': { name: 'play', tone: 'info', paths: ['M8 5v14l11-7Z'] },
    '✅': { name: 'check-circle', tone: 'success', paths: ['M21 11.1V12a9 9 0 1 1-5.3-8.2', 'm8 11 3 3L22 3'] },
    '✔': { name: 'check', tone: 'success', paths: ['m5 12 4 4L19 6'] },
    '❌': { name: 'x-circle', tone: 'danger', paths: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z', 'm15 9-6 6', 'm9 9 6 6'] },
    '✖': { name: 'x', tone: 'danger', paths: ['M18 6 6 18', 'm6 6 12 12'] },
    '📊': { name: 'chart', tone: 'info', paths: ['M3 3v18h18', 'M8 16V9', 'M13 16V5', 'M18 16v-6'] },
    '📄': { name: 'file-text', tone: 'info', paths: ['M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z', 'M14 2v6h6', 'M8 13h8', 'M8 17h8'] },
    '📁': { name: 'folder', tone: 'info', paths: ['M3 6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z', 'M3 9h18'] },
    '🔴': { name: 'status', tone: 'danger', paths: ['M12 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0'] },
    '🟡': { name: 'status', tone: 'warning', paths: ['M12 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0'] },
    '⚪': { name: 'status', tone: 'muted', paths: ['M12 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0'] },
    '🔵': { name: 'status', tone: 'info', paths: ['M12 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0'] },
    '🟢': { name: 'status', tone: 'success', paths: ['M12 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0'] },
    '✏': { name: 'edit', tone: 'info', paths: ['M12 20h9', 'M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z'] },
    '🗑': { name: 'trash', tone: 'danger', paths: ['M3 6h18', 'M8 6V4h8v2', 'm19 6-1 14H6L5 6', 'M10 11v5', 'M14 11v5'] },
    '🔄': { name: 'refresh', tone: 'info', paths: ['M20 7v5h-5', 'M4 17v-5h5', 'M5.6 9A7 7 0 0 1 18 6l2 1', 'M4 17l2 1a7 7 0 0 0 12.4-3'] },
    '🔥': { name: 'flame', tone: 'warning', paths: ['M12 22a7 7 0 0 0 7-7c0-4-3-6-4-10-2 2-2 4-2 5-2-2-3-4-3-7-3 3-5 7-5 12a7 7 0 0 0 7 7Z', 'M12 22a3 3 0 0 0 3-3c0-2-1-3-3-5-2 2-3 3-3 5a3 3 0 0 0 3 3Z'] },
    '⭐': { name: 'star', tone: 'warning', paths: ['m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9Z'] },
    '📌': { name: 'pin', tone: 'info', paths: ['M16 3 21 8l-4 1-4 4-1 5-3-3-5 5', 'm8 8 8 8'] },
    '🔹': { name: 'diamond', tone: 'info', paths: ['m12 3 9 9-9 9-9-9Z'] },
    '👑': { name: 'crown', tone: 'warning', paths: ['m2 8 5 4 5-8 5 8 5-4-2 12H4Z', 'M4 20h16'] },
    '👥': { name: 'users', tone: 'info', paths: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z', 'M22 21v-2a4 4 0 0 0-3-3.87', 'M16 3.13a4 4 0 0 1 0 7.75'] },
    '👤': { name: 'user', tone: 'info', paths: ['M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2', 'M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z'] },
    '⚡': { name: 'zap', tone: 'warning', paths: ['m13 2-3 9h7l-6 11 2-9H6Z'] },
    '➕': { name: 'plus', tone: 'success', paths: ['M12 5v14', 'M5 12h14'] },
    '➖': { name: 'minus', tone: 'muted', paths: ['M5 12h14'] },
    '📋': { name: 'clipboard', tone: 'info', paths: ['M9 5H7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2', 'M9 3h6v4H9Z', 'M9 12h6', 'M9 16h6'] },
    '⏳': { name: 'clock', tone: 'warning', paths: ['M8 2h8', 'M8 22h8', 'M6 2c0 5 6 6 6 10s-6 5-6 10', 'M18 2c0 5-6 6-6 10s6 5 6 10'] },
    '🚫': { name: 'ban', tone: 'danger', paths: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z', 'm4.9 4.9 14.2 14.2'] },
    '📅': { name: 'calendar', tone: 'info', paths: ['M3 5h18v16H3Z', 'M16 3v4', 'M8 3v4', 'M3 10h18', 'M8 14h.01', 'M12 14h.01', 'M16 14h.01'] },
    '🗓': { name: 'calendar', tone: 'info', paths: ['M3 5h18v16H3Z', 'M16 3v4', 'M8 3v4', 'M3 10h18', 'M8 14h.01', 'M12 14h.01', 'M16 14h.01'] },
    '💾': { name: 'save', tone: 'success', paths: ['M5 3h12l4 4v14H3V3Z', 'M7 3v6h10V3', 'M7 21v-8h10v8'] },
    '📤': { name: 'upload', tone: 'info', paths: ['M12 16V4', 'm7 9 5-5 5 5', 'M4 20h16'] },
    '⚠': { name: 'alert', tone: 'warning', paths: ['M12 3 2 21h20Z', 'M12 9v5', 'M12 17h.01'] },
    '🆔': { name: 'id', tone: 'info', paths: ['M3 5h18v14H3Z', 'M8 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z', 'M5 15c.8-2 5.2-2 6 0', 'M14 9h4', 'M14 13h4'] },
    '📞': { name: 'phone', tone: 'success', paths: ['M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.4 19.4 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7l.5 2.8a2 2 0 0 1-.6 1.9L7.1 10a16 16 0 0 0 6 6l1.6-1.9a2 2 0 0 1 1.9-.6l2.8.5a2 2 0 0 1 1.6 2Z'] },
    '📧': { name: 'mail', tone: 'info', paths: ['M3 5h18v14H3Z', 'm3 6 9 7 9-7'] },
    '🔐': { name: 'shield', tone: 'success', paths: ['M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z', 'm9 12 2 2 4-4'] },
    '🔒': { name: 'lock', tone: 'muted', paths: ['M5 11h14v10H5Z', 'M8 11V7a4 4 0 0 1 8 0v4', 'M12 15v2'] },
    '📦': { name: 'package', tone: 'info', paths: ['m12 3 9 5-9 5-9-5Z', 'M3 8v9l9 5 9-5V8', 'M12 13v9', 'm7 5 9 5'] },
    '🚀': { name: 'rocket', tone: 'info', paths: ['M5 15c-2 1-2 4-2 4s3 0 4-2', 'M9 13l-2 2', 'M11 5c4-4 9-3 9-3s1 5-3 9l-5 5-6-6Z', 'M14 10h.01'] },
    '🔍': { name: 'search', tone: 'muted', paths: ['M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Z', 'm21 21-4.3-4.3'] },
    '🔎': { name: 'search', tone: 'muted', paths: ['M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Z', 'm21 21-4.3-4.3'] },
    '🔧': { name: 'wrench', tone: 'info', paths: ['m14.7 6.3 3 3', 'M4 20 14.8 9.2', 'M14 4.5a5 5 0 0 0 5.5 6.8L10 20.8 5.2 16Z', 'M4.5 5.5 8 9'] },
    '🤖': { name: 'bot', tone: 'info', paths: ['M12 3v3', 'M9 3h6', 'M5 8h14a2 2 0 0 1 2 2v8a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3v-8a2 2 0 0 1 2-2Z', 'M8 13h.01', 'M16 13h.01', 'M9 17h6'] },
    '🧠': { name: 'brain', tone: 'info', paths: ['M12 5a4 4 0 0 0-7.5 2A4 4 0 0 0 4 14a4 4 0 0 0 4 6h4Z', 'M12 5a4 4 0 0 1 7.5 2A4 4 0 0 1 20 14a4 4 0 0 1-4 6h-4Z', 'M8 9v2', 'M16 9v2', 'M8 15h.01', 'M16 15h.01', 'M12 5v15'] },
    '➡': { name: 'arrow-right', tone: 'info', paths: ['M4 12h16', 'm13 5 7 7-7 7'] },
    '⬇': { name: 'arrow-down', tone: 'info', paths: ['M12 3v18', 'm5 14 7 7 7-7'] },
    '🌳': { name: 'network', tone: 'success', paths: ['M12 3v5', 'M12 8H6v5', 'M12 8h6v5', 'M6 13H4v5h4v-5H6Z', 'M18 13h-2v5h4v-5h-2Z', 'M12 8v5', 'M10 13h4v5h-4Z'] },
    '🔷': { name: 'diamond', tone: 'info', paths: ['m12 3 9 9-9 9-9-9Z'] },
    '🌀': { name: 'orbit', tone: 'info', paths: ['M12 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z', 'M12 12c-5 0-8-2-8-5 0-2 2-3 4-2', 'M12 12c0 5 2 8 5 8 2 0 3-2 2-4', 'M12 12c5 0 8-2 8-5 0-2-2-3-4-2'] },
    '💡': { name: 'lightbulb', tone: 'warning', paths: ['M9 18h6', 'M10 22h4', 'M8.2 14.5A7 7 0 1 1 15.8 14.5c-.9.7-1.3 1.5-1.3 2.5h-5c0-1-.4-1.8-1.3-2.5Z', 'M12 2v2'] },
    '🎯': { name: 'target', tone: 'success', paths: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z', 'M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z', 'M12 12h.01'] },
    '🔗': { name: 'link', tone: 'info', paths: ['M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7.1-7.1l-1.7 1.7', 'M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7.1 7.1l1.7-1.7'] },
    '📈': { name: 'chart-up', tone: 'success', paths: ['M3 3v18h18', 'm7 14 4-4 3 3 6-7', 'M15 6h5v5'] },
    '🏭': { name: 'factory', tone: 'info', paths: ['M3 21V9l6 3V9l6 3V5h6v16Z', 'M7 16h.01', 'M11 16h.01', 'M16 9h2', 'M16 13h2'] },
    '📥': { name: 'download', tone: 'info', paths: ['M12 3v12', 'm7 10 5 5 5-5', 'M4 20h16'] }
  };

  function isMobile() {
    return !!(window.matchMedia && window.matchMedia('(max-width: 760px)').matches);
  }

  function isHubMobile() {
    return !!(window.matchMedia && window.matchMedia('(max-width: 800px)').matches);
  }

  function sanitizeLabel(value) {
    return String(value || '').replace(EMOJI_PATTERN, '').replace(/\s{2,}/g, ' ').trim();
  }

  function createInlineIcon(symbol) {
    var definition = ICON_DEFS[symbol] || { name: 'sparkles', tone: 'muted', paths: ['M12 3v3', 'M12 18v3', 'M3 12h3', 'M18 12h3', 'm5 5 2 2', 'm17 17 2 2', 'm19 5-2 2', 'm7 17-2 2'] };
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'nevz-inline-icon');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '1em');
    svg.setAttribute('height', '1em');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.8');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    svg.setAttribute('data-icon', definition.name);
    if (definition.tone) svg.setAttribute('data-tone', definition.tone);

    definition.paths.forEach(function (path) {
      var element = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      element.setAttribute('d', path);
      if (definition.name === 'status') {
        element.setAttribute('fill', 'currentColor');
        element.setAttribute('stroke', 'none');
      }
      svg.appendChild(element);
    });
    return svg;
  }

  function shouldSkipTextNode(node) {
    var parent = node && node.parentElement;
    if (!parent) return true;
    return !!parent.closest('script,style,noscript,svg,textarea,input,code,pre');
  }

  function replaceEmojiInTextNode(node) {
    if (!node || !node.parentNode || !node.nodeValue || !EMOJI_PATTERN.test(node.nodeValue)) {
      EMOJI_PATTERN.lastIndex = 0;
      return;
    }
    EMOJI_PATTERN.lastIndex = 0;
    var parent = node.parentElement;
    if (parent && parent.closest('option')) {
      node.nodeValue = sanitizeLabel(node.nodeValue);
      return;
    }
    if (shouldSkipTextNode(node)) return;

    var text = node.nodeValue;
    var pattern = new RegExp(EMOJI_PATTERN.source, 'gu');
    var fragment = document.createDocumentFragment();
    var cursor = 0;
    var match;
    while ((match = pattern.exec(text))) {
      if (match.index > cursor) fragment.appendChild(document.createTextNode(text.slice(cursor, match.index)));
      fragment.appendChild(createInlineIcon(match[0].replace(/[\uFE0E\uFE0F\p{Emoji_Modifier}]/gu, '')));
      cursor = match.index + match[0].length;
    }
    if (cursor < text.length) fragment.appendChild(document.createTextNode(text.slice(cursor)));
    node.parentNode.replaceChild(fragment, node);
  }

  function sanitizeControlAttributes(root) {
    if (!root || root.nodeType !== 1) return;
    var elements = [root].concat(Array.prototype.slice.call(root.querySelectorAll(
      'input,textarea,button,option,[title],[aria-label]'
    )));
    elements.forEach(function (element) {
      ['placeholder', 'title', 'aria-label'].forEach(function (attribute) {
        if (!element.hasAttribute(attribute)) return;
        var current = element.getAttribute(attribute);
        var clean = sanitizeLabel(current);
        if (clean !== current) element.setAttribute(attribute, clean);
      });
    });
  }

  function normalizeEmojiIcons(root) {
    if (!root) return;
    if (root.nodeType === 3) {
      replaceEmojiInTextNode(root);
      return;
    }
    if (root.nodeType === 1) sanitizeControlAttributes(root);
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    var textNodes = [];
    while (walker.nextNode()) {
      if (!shouldSkipTextNode(walker.currentNode)) textNodes.push(walker.currentNode);
      else if (walker.currentNode.parentElement && walker.currentNode.parentElement.closest('option')) textNodes.push(walker.currentNode);
    }
    textNodes.forEach(replaceEmojiInTextNode);
  }

  function setupEmojiObserver() {
    normalizeEmojiIcons(document.body);
    if (!window.MutationObserver || !document.body) return;
    var observer = new MutationObserver(function (records) {
      records.forEach(function (record) {
        if (record.type === 'attributes') {
          sanitizeControlAttributes(record.target);
          if (record.attributeName === 'style') applyLegacyThemeCompatibility(record.target);
          return;
        }
        record.addedNodes.forEach(function (node) {
          if (node.nodeType === 1 || node.nodeType === 3) {
            normalizeEmojiIcons(node);
            if (node.nodeType === 1) applyLegacyThemeCompatibility(node);
          }
        });
      });
    });
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['placeholder', 'title', 'aria-label', 'style']
    });
  }

  function colorLuminance(value) {
    if (!value) return null;
    var rgb;
    var functional = String(value).match(/rgba?\(([^)]+)\)/i);
    if (functional) {
      var parts = functional[1].split(/[\s,/]+/).filter(Boolean).map(Number);
      if (parts.length < 3 || parts.slice(0, 3).some(function (part) { return !Number.isFinite(part); })) return null;
      if (parts.length > 3 && Number.isFinite(parts[3]) && parts[3] < 0.08) return null;
      rgb = parts.slice(0, 3);
    } else {
      var hex = String(value).match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
      if (!hex) return null;
      var raw = hex[1];
      rgb = raw.length === 3
        ? raw.split('').map(function (part) { return parseInt(part + part, 16); })
        : [parseInt(raw.slice(0, 2), 16), parseInt(raw.slice(2, 4), 16), parseInt(raw.slice(4, 6), 16)];
    }
    var linear = rgb.map(function (channel) {
      var normalized = channel / 255;
      return normalized <= 0.04045 ? normalized / 12.92 : Math.pow((normalized + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
  }

  function isSemanticStatusElement(element) {
    var className = typeof element.className === 'string' ? element.className : '';
    return /(?:^|[-_\s])(status|priority|critical|danger|success|warning|info|error|overdue|badge)(?:$|[-_\s])/i.test(className)
      || !!element.closest('.status-badge,.op-status,.priority-badge,.calendar-status,.badge,.status-pill');
  }

  function isLegacyBrightSurface(element) {
    var computed = window.getComputedStyle(element);
    var background = colorLuminance(computed.backgroundColor);
    if (background !== null && background >= 0.80) return true;

    var image = computed.backgroundImage;
    if (!image || image === 'none') return false;
    var colors = image.match(/rgba?\([^)]+\)|#[0-9a-f]{3,6}\b/ig) || [];
    if (!colors.length) return false;
    var values = colors.map(colorLuminance).filter(function (value) { return value !== null; });
    if (!values.length) return false;
    var average = values.reduce(function (sum, value) { return sum + value; }, 0) / values.length;
    return average >= 0.82;
  }

  function isLegacyDarkSurface(element) {
    var computed = window.getComputedStyle(element);
    var background = colorLuminance(computed.backgroundColor);
    if (background !== null && background <= 0.095) return true;

    var image = computed.backgroundImage;
    if (!image || image === 'none') return false;
    var colors = image.match(/rgba?\([^)]+\)|#[0-9a-f]{3,6}\b/ig) || [];
    if (!colors.length) return false;
    var values = colors.map(colorLuminance).filter(function (value) { return value !== null; });
    if (!values.length) return false;
    var average = values.reduce(function (sum, value) { return sum + value; }, 0) / values.length;
    return average <= 0.085;
  }

  function isThemeProtectedElement(element) {
    return !!element.closest(
      '.sidebar,.hub-sidebar,.sidebar-nav,.hub-nav,.nav-item,.hub-nav-item,.hub-logout,' +
      'button,a,.btn,.badge,.badge-role,.badge-st,.status-badge,.op-status,.priority-badge,.status-pill,' +
      '.chip,.theme-btn,.qr-frame,.chat-bubble.me,.progress-fill,.ring-fg,.ring-bg,' +
      '.modal-overlay,.chat-new-overlay,.notifications-container,.loading-overlay'
    );
  }

  function applyLegacyThemeCompatibility(root) {
    if (!root || !root.querySelectorAll) return;
    var isDark = document.documentElement.getAttribute('data-theme') !== 'light';
    var scope = '.admin-layout, .hub-layout, .modal, .modal-overlay, .chat-new-overlay, .notifications-container, .loading-overlay';
    var elements;

    if (root === document.body || root === document.documentElement) {
      elements = Array.prototype.slice.call(document.querySelectorAll(
        '.admin-layout, .admin-layout *, .hub-layout, .hub-layout *, .modal, .modal *, .modal-overlay, .modal-overlay *, ' +
        '.chat-new-overlay, .chat-new-overlay *, .notifications-container, .notifications-container *, .loading-overlay, .loading-overlay *'
      ));
    } else if (root.nodeType === 1 && (root.matches(scope) || root.closest(scope))) {
      elements = [root].concat(Array.prototype.slice.call(root.querySelectorAll('*')));
    } else {
      return;
    }

    elements.forEach(function (element) {
      if (/^(CANVAS|SVG|PATH|IMG|VIDEO|IFRAME|SCRIPT|STYLE)$/.test(element.tagName)) return;
      var semantic = isSemanticStatusElement(element);

      /* Remove previous markers before reading the legacy computed surface. */
      element.classList.remove(
        'nevz-legacy-bright-surface',
        'nevz-legacy-dark-text',
        'nevz-legacy-dark-surface',
        'nevz-legacy-light-text'
      );

      if (isDark) {
        var bright = !semantic && isLegacyBrightSurface(element);
        element.classList.toggle('nevz-legacy-bright-surface', bright);
        var hasBrightSurface = bright || !!element.closest('.nevz-legacy-bright-surface');
        if (hasBrightSurface && !semantic) {
          var darkForeground = colorLuminance(window.getComputedStyle(element).color);
          if (darkForeground !== null && darkForeground < 0.24) {
            element.classList.add('nevz-legacy-dark-text');
          }
        }
        return;
      }

      var supportedSurface = !!element.closest('.admin-layout, .hub-layout');
      var protectedElement = isThemeProtectedElement(element);
      var darkSurface = supportedSurface && !semantic && !protectedElement && isLegacyDarkSurface(element);
      element.classList.toggle('nevz-legacy-dark-surface', darkSurface);

      var hasDarkSurface = darkSurface || !!element.closest('.nevz-legacy-dark-surface');
      if (hasDarkSurface && !semantic && !protectedElement) {
        var lightForeground = colorLuminance(window.getComputedStyle(element).color);
        if (lightForeground !== null && lightForeground >= 0.68) {
          element.classList.add('nevz-legacy-light-text');
        }
      }
    });
  }

  var MENU_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
  var CLOSE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m18 6-12 12M6 6l12 12"/></svg>';
  var CHEVRON_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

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
      headerLeft.insertBefore(toggle, headerLeft.firstChild);
    }
    toggle.setAttribute('aria-controls', 'sidebar');
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-label', 'Открыть меню');
    toggle.innerHTML = MENU_ICON;

    var backdrop = document.querySelector('.nevz-sidebar-backdrop');
    if (!backdrop) {
      backdrop = document.createElement('div');
      backdrop.className = 'nevz-sidebar-backdrop';
      backdrop.setAttribute('aria-hidden', 'true');
      document.body.appendChild(backdrop);
    }

    function syncToggle(open) {
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      toggle.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
      toggle.innerHTML = open ? CLOSE_ICON : MENU_ICON;
    }

    function closeMenu(restoreFocus) {
      sidebar.classList.remove('mobile-open');
      backdrop.classList.remove('is-visible');
      document.body.classList.remove('nevz-admin-menu-open');
      sidebar.setAttribute('aria-hidden', isMobile() ? 'true' : 'false');
      sidebar.inert = isMobile();
      syncToggle(false);
      if (restoreFocus && isMobile()) toggle.focus();
    }

    function openMenu() {
      sidebar.classList.add('mobile-open');
      backdrop.classList.add('is-visible');
      document.body.classList.add('nevz-admin-menu-open');
      sidebar.setAttribute('aria-hidden', 'false');
      sidebar.inert = false;
      syncToggle(true);
      var firstLink = sidebar.querySelector('.nav-item');
      if (firstLink) window.setTimeout(function () { firstLink.focus(); }, 40);
    }

    toggle.addEventListener('click', function () {
      if (sidebar.classList.contains('mobile-open')) closeMenu(true);
      else openMenu();
    });
    backdrop.addEventListener('click', function () { closeMenu(true); });
    sidebar.querySelectorAll('.nav-item').forEach(function (item) {
      item.addEventListener('click', function () {
        if (isMobile()) closeMenu(false);
      });
    });
    document.addEventListener('keydown', function (event) {
      if (!isMobile() || !sidebar.classList.contains('mobile-open')) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        closeMenu(true);
        return;
      }
      if (event.key === 'Tab') {
        var focusable = Array.prototype.slice.call(sidebar.querySelectorAll(
          'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'
        )).filter(function (element) { return element.offsetParent !== null; });
        if (!focusable.length) return;
        var first = focusable[0];
        var last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });
    window.addEventListener('resize', function () {
      if (isMobile()) {
        if (!sidebar.classList.contains('mobile-open')) {
          sidebar.setAttribute('aria-hidden', 'true');
          sidebar.inert = true;
        }
      } else {
        closeMenu(false);
        sidebar.inert = false;
        sidebar.setAttribute('aria-hidden', 'false');
      }
    });

    if (isMobile()) {
      closeMenu(false);
    } else {
      sidebar.inert = false;
      sidebar.setAttribute('aria-hidden', 'false');
    }
  }

  function setupRoleThemeControl() {
    if (!document.querySelector('.hub-layout')) return;

    var isBrigadier = String(document.title || '').toLocaleLowerCase('ru').includes('бригадира');
    var storageKey = isBrigadier ? 'brigTheme' : 'workerTheme';
    var select = document.getElementById('roleThemeSelect');

    function normalizeTheme(value) {
      return value === 'light' ? 'light' : 'dark';
    }

    function applyTheme(value) {
      var theme = normalizeTheme(value);
      var root = document.documentElement;
      var stylesheet = document.getElementById('theme-stylesheet');
      root.setAttribute('data-theme', theme);
      root.style.colorScheme = theme;
      if (stylesheet) stylesheet.href = 'css/themes/' + theme + '.css';
      if (select && select.value !== theme) select.value = theme;
      return theme;
    }

    var stored = 'dark';
    try {
      stored = normalizeTheme(localStorage.getItem(storageKey) || 'dark');
    } catch (_) {}

    applyTheme(stored);
    if (!select || select.dataset.roleThemeBound === '1') return;
    select.dataset.roleThemeBound = '1';
    select.addEventListener('change', function () {
      var theme = applyTheme(select.value);
      try {
        localStorage.setItem(storageKey, theme);
      } catch (error) {
        console.warn('[Theme] Не удалось сохранить тему интерфейса:', error);
      }
    });
  }

  function setupHubMobileNavigation() {
    var sidebar = document.getElementById('hubSidebar');
    var topLeft = document.querySelector('.hub-topbar .hub-top-left');
    if (!sidebar || !topLeft) return;

    var toggle = document.getElementById('sidebarToggleMobile');
    var ownsToggle = false;
    if (!toggle) {
      toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.id = 'sidebarToggleMobile';
      toggle.className = 'btn-icon mobile-only';
      toggle.title = 'Меню';
      toggle.setAttribute('aria-label', 'Открыть меню');
      toggle.innerHTML = MENU_ICON;
      topLeft.insertBefore(toggle, topLeft.firstChild);
      ownsToggle = true;
    }
    toggle.setAttribute('aria-controls', 'hubSidebar');

    var backdrop = document.querySelector('.nevz-hub-backdrop');
    if (!backdrop) {
      backdrop = document.createElement('div');
      backdrop.className = 'nevz-hub-backdrop';
      backdrop.setAttribute('aria-hidden', 'true');
      document.body.appendChild(backdrop);
    }

    var wasOpen = false;
    function isOpen() {
      return isHubMobile() && !sidebar.classList.contains('mobile-hidden');
    }

    function sync() {
      var open = isOpen();
      sidebar.classList.toggle('nevz-mobile-open', open);
      backdrop.classList.toggle('is-visible', open);
      document.body.classList.toggle('nevz-hub-menu-open', open);
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      toggle.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
      toggle.title = open ? 'Закрыть меню' : 'Открыть меню';
      toggle.innerHTML = open ? CLOSE_ICON : MENU_ICON;
      sidebar.setAttribute('aria-hidden', open || !isHubMobile() ? 'false' : 'true');
      sidebar.inert = isHubMobile() && !open;
      if (open && !wasOpen) {
        var firstItem = sidebar.querySelector('.hub-nav-item');
        if (firstItem) window.setTimeout(function () { firstItem.focus(); }, 40);
      }
      wasOpen = open;
    }

    function closeMenu(restoreFocus) {
      sidebar.classList.add('mobile-hidden');
      sync();
      if (restoreFocus && isHubMobile()) toggle.focus();
    }

    function openMenu() {
      sidebar.classList.remove('mobile-hidden');
      sync();
    }

    if (ownsToggle) {
      toggle.addEventListener('click', function () {
        if (isOpen()) closeMenu(true);
        else openMenu();
      });
    } else {
      /* The role controller owns the existing button's class toggle; sync after it runs. */
      toggle.addEventListener('click', function () { window.setTimeout(sync, 0); });
    }

    backdrop.addEventListener('click', function () { closeMenu(true); });
    sidebar.querySelectorAll('.hub-nav-item').forEach(function (item) {
      item.addEventListener('click', function () {
        if (isHubMobile()) closeMenu(false);
      });
    });

    document.addEventListener('keydown', function (event) {
      if (!isHubMobile() || !isOpen()) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        closeMenu(true);
        return;
      }
      if (event.key !== 'Tab') return;

      var focusable = Array.prototype.slice.call(sidebar.querySelectorAll(
        'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'
      )).filter(function (element) {
        return !element.closest('[inert]') && element.offsetParent !== null;
      });
      if (!focusable.length) return;
      var first = focusable[0];
      var last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });

    if (isHubMobile()) {
      sidebar.classList.add('mobile-hidden');
    } else {
      sidebar.classList.remove('mobile-hidden');
    }
    sync();

    window.addEventListener('resize', function () {
      if (isHubMobile()) {
        if (!isOpen()) sidebar.classList.add('mobile-hidden');
      } else {
        sidebar.classList.remove('mobile-hidden');
      }
      sync();
    }, { passive: true });
  }

  function setupCollapsiblePanels() {
    var panels = document.querySelectorAll('.simulation-panel, .card, .chart-card, .info-card, .qwen-assistant-panel');
    panels.forEach(function (panel, index) {
      if (panel.dataset.nevzCollapseReady === '1') return;
      if (panel.closest('.modal, .modal-overlay, .chat-new-overlay, .nevz-bulk-toolbar')) return;

      var heading = panel.querySelector(':scope > .simulation-section-heading, :scope > .card-header, :scope > .chart-header, :scope > .qwen-assistant-header');
      if (!heading) return;
      var contents = Array.from(panel.children).filter(function (child) { return child !== heading; });
      if (!contents.length) return;

      panel.dataset.nevzCollapseReady = '1';
      panel.classList.add('nevz-collapsible');
      if (!panel.id) panel.id = 'nevz-collapsible-panel-' + index;
      contents.forEach(function (child) {
        child.classList.add('nevz-collapse-content');
      });

      var controlledIds = contents.map(function (child, childIndex) {
        if (!child.id) child.id = panel.id + '-content-' + childIndex;
        return child.id;
      });

      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'nevz-collapse-toggle';
      button.innerHTML = CHEVRON_ICON;
      button.title = 'Свернуть блок';
      button.setAttribute('aria-label', 'Свернуть блок');
      button.setAttribute('aria-expanded', 'true');
      button.setAttribute('aria-controls', controlledIds.join(' '));
      heading.classList.add('nevz-collapsible-heading');
      heading.appendChild(button);

      var storageKey = 'nevz_panel_collapsed_' + panel.id;
      try {
        if (localStorage.getItem(storageKey) === '1') {
          panel.classList.add('nevz-is-collapsed');
          button.title = 'Развернуть блок';
          button.setAttribute('aria-label', 'Развернуть блок');
          button.setAttribute('aria-expanded', 'false');
        }
      } catch (_) {}

      button.addEventListener('click', function (event) {
        event.preventDefault();
        event.stopPropagation();
        var collapsed = panel.classList.toggle('nevz-is-collapsed');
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
    if (!window.Chart || !window.Chart.defaults || !document.documentElement) return;
    var styles = window.getComputedStyle(document.documentElement);
    var text = styles.getPropertyValue('--nv-text-soft').trim() || '#cbd8e7';
    var muted = styles.getPropertyValue('--nv-muted').trim() || '#93a6bc';
    var border = styles.getPropertyValue('--nv-border').trim() || 'rgba(155,181,208,.16)';
    var font = 'Inter, "Segoe UI", system-ui, sans-serif';

    window.Chart.defaults.color = text;
    window.Chart.defaults.borderColor = border;
    window.Chart.defaults.font = window.Chart.defaults.font || {};
    window.Chart.defaults.font.family = font;
    window.Chart.defaults.font.size = 12;

    var instances = window.Chart.instances || {};
    Object.keys(instances).forEach(function (key) {
      var chart = instances[key];
      if (!chart || !chart.options) return;
      chart.options.color = text;
      chart.options.font = chart.options.font || {};
      chart.options.font.family = font;
      if (chart.options.plugins && chart.options.plugins.legend && chart.options.plugins.legend.labels) {
        chart.options.plugins.legend.labels.color = text;
      }
      var scales = chart.options.scales || {};
      Object.keys(scales).forEach(function (scaleKey) {
        var scale = scales[scaleKey];
        if (!scale) return;
        scale.ticks = scale.ticks || {};
        scale.grid = scale.grid || {};
        scale.ticks.color = muted;
        scale.grid.color = border;
        if (scale.title) scale.title.color = text;
      });
      if (typeof chart.update === 'function') chart.update('none');
    });
  }

  function watchThemeChanges() {
    if (!window.MutationObserver || !document.documentElement) return;
    var observer = new MutationObserver(function (records) {
      if (records.some(function (record) { return record.attributeName === 'data-theme'; })) {
        window.requestAnimationFrame(function () {
          applyChartPalette();
          applyLegacyThemeCompatibility(document.body);
        });
      }
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    window.addEventListener('resize', function () {
      window.requestAnimationFrame(function () { applyLegacyThemeCompatibility(document.body); });
    }, { passive: true });
  }

  function init() {
    setupEmojiObserver();
    setupRoleThemeControl();
    applyLegacyThemeCompatibility(document.body);
    setupAdminMobileNavigation();
    setupHubMobileNavigation();
    setupCollapsiblePanels();
    applyChartPalette();
    watchThemeChanges();

    if (window.MutationObserver && document.body) {
      var panelObserverQueued = false;
      var observer = new MutationObserver(function (records) {
        var hasNewElements = records.some(function (record) {
          return Array.prototype.some.call(record.addedNodes, function (node) {
            return node.nodeType === 1 && (node.matches('.card,.chart-card,.info-card,.simulation-panel,.qwen-assistant-panel') || node.querySelector('.card,.chart-card,.info-card,.simulation-panel,.qwen-assistant-panel'));
          });
        });
        if (!hasNewElements || panelObserverQueued) return;
        panelObserverQueued = true;
        window.requestAnimationFrame(function () {
          panelObserverQueued = false;
          setupCollapsiblePanels();
        });
      });
      observer.observe(document.body, { childList: true, subtree: true });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();