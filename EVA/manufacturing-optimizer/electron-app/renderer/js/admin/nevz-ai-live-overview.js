/* Live overview for the AI optimization workspace. */
(function () {
  'use strict';
  const API_BASE = 'http://127.0.0.1:8000';
  const $ = (id) => document.getElementById(id);
  const number = (value) => Number(value || 0).toLocaleString('ru-RU');

  function getOperations() {
    const base = window.allOperationsCache || window.__BOOTSTRAP__?.operations || [];
    return window.nevzGetEffectiveOperations ? window.nevzGetEffectiveOperations(base) : base;
  }
  function getBrigades() {
    const base = window.allBrigadesCache || window.__BOOTSTRAP__?.brigades || [];
    return window.nevzGetEffectiveBrigades ? window.nevzGetEffectiveBrigades(base) : base;
  }
  function getWorkers() {
    return window.allWorkersCache || window.__BOOTSTRAP__?.workers || [];
  }
  function setText(id, value) {
    const element = $(id);
    if (element) element.textContent = value;
  }
  function hasDuration(operation) {
    const direct = Number(operation.duration || operation.duration_hours || operation.planned_hours || 0);
    const labor = Number(operation.labor_hours || 0);
    const people = Number(operation.people_count || 0);
    return direct > 0 || (labor > 0 && people > 0);
  }
  function updatePlanSummary(plan, persisted) {
    const target = $('aiLivePlanSummary');
    if (!target) return;
    if (!plan || !Array.isArray(plan.tasks) || !plan.tasks.length) {
      target.textContent = 'Сохранённая версия не найдена. Запустите AI-оптимизацию или расчёт календаря.';
      return;
    }
    const start = plan.start || '—';
    const end = plan.end || '—';
    const totalHours = Number(plan.total_work_hours || plan.total_duration_hours || 0);
    const tag = persisted ? 'Сохранённая версия' : 'Текущий результат AI';
    target.textContent = tag + ': ' + number(plan.tasks.length) + ' операций · ' +
      (totalHours > 0 ? totalHours.toLocaleString('ru-RU') + ' ч · ' : '') + start + ' — ' + end;
  }
  async function loadSavedPlan() {
    const manager = window.productionCalendarManager;
    const aiPlan = window.aiPanel?.lastPlan;
    if (aiPlan && Array.isArray(aiPlan.tasks) && aiPlan.tasks.length) {
      updatePlanSummary(aiPlan, false);
    } else if (manager?.lastPlan && Array.isArray(manager.lastPlan.tasks) && manager.lastPlan.tasks.length) {
      updatePlanSummary(manager.lastPlan, false);
    } else {
      updatePlanSummary(null, false);
    }

    const auth = window.electronAPI?.storage?.get('auth');
    if (!auth?.token) return;
    try {
      const response = await fetch(API_BASE + '/ai/calendar/plan/latest', {
        headers: { Authorization: 'Bearer ' + auth.token }
      });
      if (!response.ok) return;
      const data = await response.json();
      const plan = data.snapshot?.plan;
      if (plan && Array.isArray(plan.tasks) && plan.tasks.length &&
          !(window.aiPanel?.lastPlan?.tasks?.length)) {
        updatePlanSummary(plan, true);
      }
    } catch (error) {
      console.debug('[AI Overview] Latest calendar snapshot unavailable:', error);
    }
  }

  function render() {
    if (!$('aiLiveDataOverview')) return;
    const operations = getOperations();
    const brigades = getBrigades();
    const workers = getWorkers();
    const completed = operations.filter((op) => op.status === 'completed').length;
    const inProgress = operations.filter((op) => op.status === 'in_progress' || op.status === 'progress').length;
    const blocked = operations.filter((op) => op.status === 'blocked').length;
    const pending = operations.filter((op) => op.status === 'pending' || op.status === 'ready').length;
    const active = operations.length - completed;
    const missingDuration = operations.filter((op) => op.status !== 'completed' && !hasDuration(op)).length;
    const missingNumber = operations.filter((op) => op.op_number == null || String(op.op_number).trim() === '').length;
    const percent = operations.length ? Math.round(completed / operations.length * 100) : 0;

    setText('aiLiveTotal', number(operations.length));
    setText('aiLiveInProgress', number(inProgress));
    setText('aiLivePending', number(pending));
    setText('aiLiveCompleted', number(completed));
    setText('aiLiveBrigades', number(brigades.length));
    setText('aiLiveWorkers', number(workers.length));
    setText('aiLiveTotalSub', percent + '% завершено · ' + number(active) + ' активных');

    if (!operations.length) {
      setText('aiLiveDataMeta', 'Данные ещё не загружены. Проверьте подключение к backend.');
      setText('aiLiveQuality', 'Ожидание списка операций и ресурсного состава.');
    } else {
      setText('aiLiveDataMeta', 'Источник: текущая производственная база · обновлено ' +
        new Date().toLocaleTimeString('ru-RU', { hour:'2-digit', minute:'2-digit', second:'2-digit' }));
      const quality = [];
      if (missingDuration) quality.push('без длительности: ' + number(missingDuration));
      if (missingNumber) quality.push('без номера: ' + number(missingNumber));
      if (blocked) quality.push('заблокировано: ' + number(blocked));
      setText('aiLiveQuality', quality.length ? quality.join(' · ') : 'Ключевые поля длительности и номера заполнены.');
    }

    const livePlan = window.aiPanel?.lastPlan || window.productionCalendarManager?.lastPlan;
    if (livePlan?.tasks?.length) updatePlanSummary(livePlan, false);
  }

  function init() {
    if (!$('aiLiveDataOverview')) return;
    $('aiLiveDataRefresh')?.addEventListener('click', () => {
      render();
      loadSavedPlan();
    });
    window.addEventListener('nevz:admin-data-updated', render);
    window.addEventListener('nevz:simulation-state', (event) => {
      const state = event.detail?.state;
      render();
      if (state && state.state !== 'stopped') {
        setText('aiLiveDataMeta', 'Источник: виртуальная симуляция · время ' +
          (state.virtual_time ? new Date(state.virtual_time).toLocaleString('ru-RU') : '—'));
      }
    });
    window.addEventListener('nevz:calendar-plan-updated', (event) => {
      const plan = event.detail?.plan || window.productionCalendarManager?.lastPlan;
      if (plan) updatePlanSummary(plan, Boolean(event.detail?.persisted));
      render();
    });
    window.addEventListener('nevz:subtabchange', (event) => {
      if (event.detail?.panel === 'ai-optimization') {
        render();
        loadSavedPlan();
      }
    });
    const observeTargets = ['aiPlanSummary', 'aiRecommendations', 'aiMlRiskPanel', 'aiCriticalPathChart'];
    if (window.MutationObserver) {
      observeTargets.forEach((id) => {
        const node = $(id);
        if (!node) return;
        new MutationObserver(() => {
          render();
          if (window.aiPanel?.lastPlan?.tasks?.length) updatePlanSummary(window.aiPanel.lastPlan, false);
        }).observe(node, { childList:true, subtree:true, characterData:true });
      });
    }
    render();
    loadSavedPlan();
    // Bootstrap caches can be filled shortly after the HTML is ready.
    [250, 750, 1500, 3000, 6000].forEach((delay) => window.setTimeout(render, delay));
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once:true });
  else init();
})();