/**
 * Beautify #aiModelStatus / #aiEngineStatus content with SVG icon cards.
 * Observes DOM changes so backend-injected text is re-rendered as cards.
 */
(function () {
  'use strict';

  const ICONS = {
    runtime: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/><circle cx="12" cy="12" r="3.5"/></svg>',
    predictor: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M7 14l4-4 3 3 5-6"/></svg>',
    delay: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    anomaly: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l9 16H3L12 3z"/><path d="M12 10v4M12 17h.01"/></svg>',
    rules: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 12h6M9 16h4"/></svg>',
    engine: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 15a3 3 0 100-6 3 3 0 000 6z"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 01-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z"/></svg>',
    chevron: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg>',
    default: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a10 10 0 100 20 10 10 0 000-20z"/><path d="M12 8v4M12 16h.01"/></svg>'
  };

  function pickIcon(title) {
    const t = (title || '').toLowerCase();
    if (t.includes('runtime') || t.includes('scikit') || t.includes('среда')) return ICONS.runtime;
    if (t.includes('predictor') || t.includes('предсказ')) return ICONS.predictor;
    if (t.includes('задерж') || t.includes('delay')) return ICONS.delay;
    if (t.includes('isolation') || t.includes('аномал') || t.includes('anomaly') || t.includes('forest')) return ICONS.anomaly;
    if (t.includes('rule') || t.includes('правил') || t.includes('detector')) return ICONS.rules;
    if (t.includes('engine') || t.includes('движок')) return ICONS.engine;
    return ICONS.default;
  }

  function detectState(text) {
    const t = (text || '').toLowerCase();
    if (/ошибк|error|fail|недоступ|unavailable|не загруж/.test(t)) return 'error';
    if (/загружено|работает|доступен|ok|ready|инициализ|loaded|available|работает/.test(t)) return 'ok';
    if (/ожидан|pending|загрузк|loading|warn|частич/.test(t)) return 'warn';
    return 'ok';
  }

  function statusLabel(state) {
    if (state === 'error') return 'Ошибка';
    if (state === 'warn') return 'Внимание';
    return 'Работает';
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function parseBlocks(root) {
    // If already enhanced, skip
    if (root.querySelector('.nevz-ml-card')) return null;

    const text = (root.innerText || '').trim();
    if (!text || text === 'Загрузка...' || text === 'Загрузка…') return null;

    // Prefer structured children
    const children = Array.from(root.children).filter((el) => {
      const tag = el.tagName;
      return tag !== 'SCRIPT' && tag !== 'STYLE';
    });

    const blocks = [];

    if (children.length >= 1) {
      children.forEach((el) => {
        const titleEl = el.querySelector('h3,h4,strong,b,.title') || el;
        let title = (titleEl === el ? '' : titleEl.textContent || '').trim();
        const full = (el.innerText || '').trim();
        if (!title) {
          const lines = full.split(/\n+/).map((l) => l.trim()).filter(Boolean);
          title = lines[0] || 'Компонент';
        }
        const desc = full.replace(title, '').replace(/\n+/g, ' ').trim();
        const keyMatch = full.match(/\b[a-z_][a-z0-9_]{3,}\b/i);
        const hasBtn = !!el.querySelector('button');
        blocks.push({
          title,
          desc: desc || full,
          key: keyMatch ? keyMatch[0] : '',
          state: detectState(full),
          action: hasBtn,
          rawEl: el
        });
      });
    } else {
      // Plain text: split by blank lines or known keys
      const chunks = text.split(/\n{2,}/).map((c) => c.trim()).filter(Boolean);
      const pieces = chunks.length > 1 ? chunks : text.split(/\n(?=[A-ZА-Я]|\w+_)/).map((c) => c.trim()).filter(Boolean);
      pieces.forEach((chunk) => {
        const lines = chunk.split(/\n/).map((l) => l.trim()).filter(Boolean);
        if (!lines.length) return;
        const title = lines[0];
        const desc = lines.slice(1).join(' ') || title;
        const keyMatch = chunk.match(/\b[a-z_][a-z0-9_]{3,}\b/);
        blocks.push({
          title,
          desc,
          key: keyMatch ? keyMatch[0] : '',
          state: detectState(chunk),
          action: /техническая|диагностик/i.test(chunk)
        });
      });
    }

    return blocks.length ? blocks : null;
  }

  function renderCards(root, blocks) {
    const okCount = blocks.filter((b) => b.state === 'ok').length;
    const summary = document.createElement('div');
    summary.className = 'nevz-ml-models-summary';
    summary.innerHTML = '<span>Загружено компонентов</span><strong>' + okCount + ' / ' + blocks.length + '</strong>';

    const frag = document.createDocumentFragment();
    frag.appendChild(summary);

    blocks.forEach((b) => {
      const card = document.createElement('article');
      card.className = 'nevz-ml-card';
      card.innerHTML =
        '<div class="nevz-ml-card-top">' +
          '<div class="nevz-ml-card-icon is-' + b.state + '">' + pickIcon(b.title) + '</div>' +
          '<div class="nevz-ml-card-body">' +
            '<div class="nevz-ml-card-status is-' + b.state + '"><span class="nevz-ml-card-status-dot"></span>' + statusLabel(b.state) + '</div>' +
            '<h4 class="nevz-ml-card-title">' + escapeHtml(b.title) + '</h4>' +
            '<p class="nevz-ml-card-desc">' + escapeHtml(b.desc).slice(0, 220) + '</p>' +
            (b.key ? '<span class="nevz-ml-card-key">' + escapeHtml(b.key) + '</span>' : '') +
          '</div>' +
        '</div>' +
        (b.action
          ? '<button type="button" class="nevz-ml-card-action">' + ICONS.chevron + ' Техническая диагностика</button>'
          : '');
      frag.appendChild(card);
    });

    root.innerHTML = '';
    root.appendChild(frag);
    root.dataset.nevzEnhanced = '1';
  }

  function enhance(root) {
    if (!root || root.dataset.nevzEnhanced === '1') return;
    const blocks = parseBlocks(root);
    if (!blocks) return;
    renderCards(root, blocks);
  }

  function enhanceEngine(root) {
    if (!root || root.dataset.nevzEnhanced === '1') return;
    const text = (root.innerText || '').trim();
    if (!text || text === 'Загрузка...' || text === 'Загрузка…') return;
    if (root.querySelector('.nevz-ml-card')) {
      root.dataset.nevzEnhanced = '1';
      return;
    }
    const state = detectState(text);
    root.innerHTML =
      '<article class="nevz-ml-card">' +
        '<div class="nevz-ml-card-top">' +
          '<div class="nevz-ml-card-icon is-' + state + '">' + ICONS.engine + '</div>' +
          '<div class="nevz-ml-card-body">' +
            '<div class="nevz-ml-card-status is-' + state + '"><span class="nevz-ml-card-status-dot"></span>' + statusLabel(state) + '</div>' +
            '<h4 class="nevz-ml-card-title">AI Engine</h4>' +
            '<p class="nevz-ml-card-desc">' + escapeHtml(text) + '</p>' +
          '</div>' +
        '</div>' +
      '</article>';
    root.dataset.nevzEnhanced = '1';
  }

  function run() {
    const models = document.getElementById('aiModelStatus');
    const engine = document.getElementById('aiEngineStatus');
    if (models) {
      models.dataset.nevzEnhanced = '';
      enhance(models);
    }
    if (engine) {
      engine.dataset.nevzEnhanced = '';
      enhanceEngine(engine);
    }
  }

  function observe(id, handler) {
    const el = document.getElementById(id);
    if (!el) return;
    const mo = new MutationObserver(() => {
      el.dataset.nevzEnhanced = '';
      handler(el);
    });
    mo.observe(el, { childList: true, subtree: true, characterData: true });
  }

  function boot() {
    run();
    observe('aiModelStatus', enhance);
    observe('aiEngineStatus', enhanceEngine);
    // periodic light retry for late async fills
    let n = 0;
    const t = setInterval(() => {
      n += 1;
      run();
      if (n > 20) clearInterval(t);
    }, 1500);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
