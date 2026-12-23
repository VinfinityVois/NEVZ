/**
 * Beautify #aiModelStatus / #aiEngineStatus + sync AI rec height to left diag grid.
 */
(function () {
  'use strict';

  const KNOWN = [
    { keys: ['ml_runtime', 'runtime', 'scikit', 'вычислительная среда'], title: 'ML Runtime · scikit-learn', icon: 'runtime' },
    { keys: ['predictor', 'ml predictor', 'предсказ'], title: 'ML Predictor', icon: 'predictor' },
    { keys: ['delay_model', 'задерж', 'delay'], title: 'Модель задержек', icon: 'delay' },
    { keys: ['anomaly_model', 'isolation', 'forest', 'аномал'], title: 'Isolation Forest', icon: 'anomaly' },
    { keys: ['rule_anomaly', 'rule', 'правил', 'detector'], title: 'Rule Anomaly Detector', icon: 'rules' }
  ];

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

  function escapeHtml(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function detectState(text) {
    const t = (text || '').toLowerCase();
    if (/ошибк|error|fail|недоступ|unavailable|не загруж|missing|absent/.test(t)) return 'error';
    if (/ожидан|pending|загрузк|loading|warn|частич|partial/.test(t)) return 'warn';
    if (/загружено|работает|доступен|ok|ready|инициализ|loaded|available/.test(t)) return 'ok';
    return 'ok';
  }

  function statusLabel(state) {
    if (state === 'error') return 'Ошибка';
    if (state === 'warn') return 'Внимание';
    return 'Работает';
  }

  function matchKnown(chunk) {
    const low = chunk.toLowerCase();
    for (const k of KNOWN) {
      if (k.keys.some((key) => low.includes(key))) return k;
    }
    return null;
  }

  function extractChunks(root) {
    const raw = root.dataset.nevzRaw || '';
    const text = (raw || root.innerText || '').trim();
    if (!text || /^загрузка/i.test(text)) return null;
    let chunks = text.split(/\n{2,}/).map((c) => c.trim()).filter(Boolean);
    if (chunks.length < 2) {
      chunks = text.split(/\n(?=(?:ML |Модел|Isolation|Rule |Вычислительн|Predictor|Runtime|delay_|anomaly_|rule_|ml_|predictor_))/i).map((c) => c.trim()).filter(Boolean);
    }
    if (chunks.length < 2) chunks = [text];
    return chunks;
  }

  function buildBlocks(chunks) {
    const found = [];
    const used = new Set();
    chunks.forEach((chunk) => {
      const known = matchKnown(chunk);
      const lines = chunk.split(/\n/).map((l) => l.trim()).filter(Boolean);
      let title = known ? known.title : (lines[0] || 'Компонент');
      if (/загружено\s+компонент/i.test(title) || /^\d+\s*\/\s*\d+/.test(title)) return;
      if (/недостающ/i.test(title) && lines.length < 2) return;
      const desc = lines.slice(known ? 0 : 1).join(' ') || chunk;
      const keyMatch = chunk.match(/\b[a-z_][a-z0-9_]{3,}\b/);
      const state = detectState(chunk);
      const icon = known ? known.icon : 'default';
      const id = known ? known.title : title;
      if (used.has(id)) return;
      used.add(id);
      found.push({ title, desc: desc.slice(0, 280), key: keyMatch ? keyMatch[0] : '', state, icon, action: /техническая|диагностик/i.test(chunk) });
    });
    const totalHint = (chunks.join('\n').match(/(\d+)\s*\/\s*(\d+)/) || [])[2];
    const expectFive = totalHint === '5' || found.some((b) => KNOWN.some((k) => k.title === b.title));
    if (expectFive) {
      KNOWN.forEach((k) => {
        if ([...used].some((u) => u === k.title)) return;
        found.push({ title: k.title, desc: 'Компонент не обнаружен в текущем ответе статуса.', key: k.keys[0], state: 'error', icon: k.icon, action: true });
        used.add(k.title);
      });
    }
    return found.length ? found : null;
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
      const icon = ICONS[b.icon] || ICONS.default;
      card.innerHTML =
        '<div class="nevz-ml-card-top">' +
          '<div class="nevz-ml-card-icon is-' + b.state + '">' + icon + '</div>' +
          '<div class="nevz-ml-card-body">' +
            '<div class="nevz-ml-card-status is-' + b.state + '"><span class="nevz-ml-card-status-dot"></span>' + (b.state === 'error' ? 'Ошибка' : b.state === 'warn' ? 'Внимание' : 'Работает') + '</div>' +
            '<h4 class="nevz-ml-card-title">' + escapeHtml(b.title) + '</h4>' +
            '<p class="nevz-ml-card-desc">' + escapeHtml(b.desc) + '</p>' +
            (b.key ? '<span class="nevz-ml-card-key">' + escapeHtml(b.key) + '</span>' : '') +
          '</div>' +
        '</div>' +
        (b.action ? '<button type="button" class="nevz-ml-card-action">' + ICONS.chevron + ' Техническая диагностика</button>' : '');
      frag.appendChild(card);
    });
    root.innerHTML = '';
    root.appendChild(frag);
    root.dataset.nevzEnhanced = '1';
  }

  function enhanceModels(root) {
    if (!root) return;
    if (!root.dataset.nevzRaw && root.dataset.nevzEnhanced !== '1') {
      const t = (root.innerText || '').trim();
      if (t && !/^загрузка/i.test(t)) root.dataset.nevzRaw = t;
    }
    if (root.dataset.nevzEnhanced === '1' && root.querySelectorAll('.nevz-ml-card').length >= 2) return;
    const chunks = extractChunks(root);
    if (!chunks) return;
    const blocks = buildBlocks(chunks);
    if (!blocks) return;
    renderCards(root, blocks);
  }

  function enhanceEngine(root) {
    if (!root || root.dataset.nevzEnhanced === '1') return;
    const text = (root.innerText || '').trim();
    if (!text || /^загрузка/i.test(text)) return;
    if (root.querySelector('.nevz-ml-card')) { root.dataset.nevzEnhanced = '1'; return; }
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

  function syncRecHeight() {
    const row = document.querySelector('.nevz-ai-diag-rec-row');
    if (!row) return;
    const left = row.querySelector('.nevz-ai-diag-grid');
    const rec = row.querySelector('.nevz-ai-rec-card');
    if (!left || !rec) return;
    if (window.matchMedia('(max-width: 1100px)').matches) {
      rec.style.height = '';
      rec.style.maxHeight = '420px';
      return;
    }
    const h = left.getBoundingClientRect().height;
    if (h > 80) {
      rec.style.height = Math.round(h) + 'px';
      rec.style.maxHeight = Math.round(h) + 'px';
    }
  }

  function run() {
    enhanceModels(document.getElementById('aiModelStatus'));
    enhanceEngine(document.getElementById('aiEngineStatus'));
    syncRecHeight();
  }

  function observe(id, handler) {
    const el = document.getElementById(id);
    if (!el) return;
    const mo = new MutationObserver(() => {
      if (!el.querySelector('.nevz-ml-card')) {
        el.dataset.nevzEnhanced = '';
        el.dataset.nevzRaw = (el.innerText || '').trim();
      }
      handler(el);
      syncRecHeight();
    });
    mo.observe(el, { childList: true, subtree: true, characterData: true });
  }

  function boot() {
    run();
    observe('aiModelStatus', enhanceModels);
    observe('aiEngineStatus', enhanceEngine);
    const row = document.querySelector('.nevz-ai-diag-rec-row');
    if (row) {
      const left = row.querySelector('.nevz-ai-diag-grid');
      if (left && typeof ResizeObserver !== 'undefined') new ResizeObserver(() => syncRecHeight()).observe(left);
      window.addEventListener('resize', syncRecHeight);
    }
    let n = 0;
    const t = setInterval(() => { n += 1; run(); if (n > 25) clearInterval(t); }, 1200);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
