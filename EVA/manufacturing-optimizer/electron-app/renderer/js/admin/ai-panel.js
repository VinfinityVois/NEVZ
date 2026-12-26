/**
 * ================================================================
 * MANUFACTURING OPTIMIZER - AI ПАНЕЛЬ (AI Engine Integration)
 * ================================================================
 */
/**
 * fetch с повторными попытками и таймаутом
 */


/**
 * Все запросы AI API подписываются токеном текущей серверной сессии.
 * Роль и действительность токена повторно проверяются backend-ом.
 */
async function authFetch(url, options = {}) {
    let auth = null;
    try {
        auth = window.electronAPI?.storage?.get('auth') || null;
    } catch (_) {}

    if (!auth?.token) {
        throw new Error('Нет активной сессии. Выйдите и войдите в систему заново.');
    }

    // Every diagnostic request must finish. A stalled local service must never
    // leave the AI / ML workspace in a permanent loading state.
    const requestOptions = { ...options };
    const method = String(requestOptions.method || 'GET').toUpperCase();
    // Read-only diagnostics get a short deadline. Training and other POST
    // operations may legitimately take longer and receive a separate ceiling.
    const defaultTimeout = method === 'GET' || method === 'HEAD' ? 10000 : 120000;
    const timeoutMs = Math.max(1000, Number(requestOptions.timeout) || defaultTimeout);
    delete requestOptions.timeout;
    if (!requestOptions.signal && typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
        requestOptions.signal = AbortSignal.timeout(timeoutMs);
    }

    return fetch(url, {
        ...requestOptions,
        headers: {
            ...(requestOptions.headers || {}),
            Authorization: `Bearer ${auth.token}`
        }
    });
}

async function fetchWithRetry(url, options = {}, retries = 3, delayMs = 500) {
    const timeout = Math.max(1000, Number(options.timeout) || 5000);
    const retryableStatuses = new Set([408, 425, 429, 502, 503, 504]);

    for (let attempt = 1; attempt <= retries; attempt++) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), timeout);
        try {
            const response = await authFetch(url, {
                ...options,
                signal: controller.signal
            });
            if (response.ok || !retryableStatuses.has(response.status) || attempt === retries) {
                // 401/403/404/422 — это ответ API, а не повод ждать перезапуска сервера.
                return response;
            }
            console.warn(`[AI Panel] ${url} → HTTP ${response.status}; повтор ${attempt}/${retries}`);
        } catch (error) {
            if (attempt === retries) throw error;
            console.warn(`[AI Panel] ${url} → ${error.name || 'network'}: ${error.message}; повтор ${attempt}/${retries}`);
        } finally {
            clearTimeout(timer);
        }
        await new Promise(resolve => setTimeout(resolve, delayMs * attempt));
    }

    throw new Error(`Не удалось получить ответ от ${url}`);
}

export class AIPanel {
    constructor() {
        this.lastGaps = null;
        this.lastBridge = null;
        this.optimizationInProgress = false;
        this.trainingInProgress = false;
        this.lastDataQuality = null;
        this.lastPlan = null;
        this.lastComparison = null;
        this.lastBottlenecks = [];
        this.lastExplanation = null;   // ← NEW
        this.scenarioTemplates = [];
        this.scenarioQueue = [];
        this.scenarioResults = null;
        this.scenarioRunInProgress = false;
        this.API_BASE = 'http://127.0.0.1:8000';
        // ML workspace data is loaded on demand when its tab is opened.
        // Do not start protected API requests during application bootstrap.
        window.addEventListener('nevz:simulation-state', (event) => {
            const active = Boolean(event.detail?.active);
            ['aiMlRiskPanel', 'aiRecommendations'].forEach((id) => {
                const host = document.getElementById(id);
                if (!host) return;
                const existing = host.querySelector('.nevz-ai-simulation-note');
                if (!active) {
                    existing?.remove();
                    return;
                }
                if (existing || !host.childElementCount) return;
                const note = document.createElement('p');
                note.className = 'nevz-ai-simulation-note';
                note.setAttribute('role', 'status');
                note.textContent = 'Виртуальные статусы обновляются в реальном времени. ML-прогноз и AI-рекомендации остаются результатом последнего расчёта и не пересчитываются на каждом тике.';
                host.appendChild(note);
            });
        });
    }

    
    async runOptimization(operations, brigades, options = {}) {
        if (this.optimizationInProgress) {
            console.warn('Оптимизация уже выполняется');
            return { success: false, error: 'Оптимизация уже выполняется' };
        }
        this.optimizationInProgress = true;
        const reportProgress = (message) => {
            if (typeof options.onProgress === 'function') {
                try { options.onProgress(message); } catch (error) {
                    console.warn('[AI] Не удалось обновить индикатор этапа:', error);
                }
            }
        };

        try {
            const allOps = operations || [];
            reportProgress('AI оптимизация: отбор операций по горизонту…');
            const horizonDays = Math.max(1, Math.min(365, Number(options.horizonDays) || 30));
            const cutoff = new Date();
            cutoff.setDate(cutoff.getDate() + horizonDays);
            const horizonOps = allOps.filter((op) => {
              if (!op.start_date && !op.end_date) return true;
              const planned = new Date(op.start_date || op.end_date);
              return !Number.isFinite(planned.getTime()) || planned <= cutoff;
            });
            const eligibleOps = horizonOps.filter((op) => op.op_number != null && op.op_number !== '');
            const optimizationLimit = 600;
            const planOps = eligibleOps.slice(0, optimizationLimit);
            const optimizationWindowLimited = eligibleOps.length > optimizationLimit;
            if (optimizationWindowLimited) {
              console.warn('[AI] Ограничено активное окно оптимизации:', {
                horizonDays, eligible: eligibleOps.length, processed: planOps.length
              });
            }
            const activeOps = allOps.filter((op) => op.status !== 'completed');

            const skipped = {
              completed: allOps.filter((op) => op.status === 'completed').length,
              noNumber: allOps.filter(op => op.op_number == null || op.op_number === '').length,
              noDuration: allOps.filter(op => {
                const d = op.duration || (op.labor_hours && op.people_count ? op.labor_hours / op.people_count : 0);
                return !(d > 0) && op.status !== 'completed';
              }).length,
              noName: allOps.filter(op => !op.name && op.status !== 'completed').length
            };
            
            const filterReport = {
                loaded: allOps.length,
                inPlan: planOps.length,
                skippedTotal: allOps.length - planOps.length,
                activeRemaining: activeOps.length,
                reasons: skipped
            };
            console.log('📊 Фильтр операций:', filterReport);
            
            const hoursPerDay = Number(options.hoursPerDay) > 0
              ? Number(options.hoursPerDay)
              : 8;
            const brigadeHours = options.brigadeHours || {};
            const normalizePost = (value) => {
              const post = Number(value);
              return Number.isInteger(post) && post >= 1 && post <= 6 ? post : null;
            };
            const normalizeSkills = (value) => {
              if (Array.isArray(value)) return value.map(String).map(s => s.trim()).filter(Boolean);
              if (typeof value !== 'string' || !value.trim()) return [];
              try {
                const parsed = JSON.parse(value);
                if (Array.isArray(parsed)) return parsed.map(String).map(s => s.trim()).filter(Boolean);
              } catch (_) {}
              return value.split(/[;,]/).map(s => s.trim()).filter(Boolean);
            };
            const workers = (typeof AdminState !== 'undefined' && Array.isArray(AdminState.workers))
              ? AdminState.workers
              : [];
            reportProgress('AI оптимизация: подготовка ' + planOps.length.toLocaleString('ru-RU') + ' операций и ресурсов…');
            const workersByBrigade = new Map();
            for (const worker of workers) {
                const brigadeId = String(worker.brigade_id);
                if (!workersByBrigade.has(brigadeId)) workersByBrigade.set(brigadeId, []);
                workersByBrigade.get(brigadeId).push(worker);
            }
            const planData = {
                tasks: planOps.map(op => {
                  const operationHours = op.status === 'completed'
                    ? hoursPerDay * 0.01
                    : Math.max(
                        0.1,
                        Number((op.duration ||
                          (op.labor_hours && op.people_count
                            ? op.labor_hours / op.people_count
                            : 0)) || 1)
                      );
                  return ({
                    id: String(op.op_number),
                    op_number: String(op.op_number),
                    name: op.name,
                    duration_hours: operationHours,
                    duration_days: operationHours / hoursPerDay,
                    dependencies: (op.prev_ops || []).map((p) => String(p)),
                    prev_ops: (op.prev_ops || []).map((p) => String(p)),
                    next_ops: (op.next_ops || []).map((p) => String(p)),
                    // BuildPlan принимает только посты 1–6; неизвестный номер
                    // не должен превращать весь запрос оптимизации в HTTP 422.
                    post: normalizePost(op.post),
                    drawing: op.drawing || '',
                    status: op.status || 'pending',
                    priority: op.priority === 'critical' ? 1 : op.priority === 'high' ? 2 : 3,
                    brigade_id: op.brigade_id ? String(op.brigade_id) : null,
                    // Передаем только квалификации, явно сохраненные в операции.
                    // Если они не заданы, задача остается без искусственно выдуманных требований.
                    required_skills: normalizeSkills(op.required_skills ?? op.skills_required)
                  });
                }),
                brigades: (brigades || []).map(b => {
                    const brigadeWorkers = workersByBrigade.get(String(b.id)) || [];
                    const hasWorkerRoster = typeof AdminState !== 'undefined' && Array.isArray(AdminState.workers);
                    const workersCount = hasWorkerRoster
                      ? brigadeWorkers.length
                      : Math.max(0, Number(b.workers_count) || 0);
                    const configuredCapacity = Math.max(0, Number(b.max_capacity ?? b.capacity) || 0);
                    const staffedCount = configuredCapacity > 0
                      ? Math.min(workersCount, configuredCapacity)
                      : workersCount;
                    const brigadeId = String(b.id);
                    const hasCalendarHours = Object.prototype.hasOwnProperty.call(brigadeHours, brigadeId);
                    const configuredHours = hasCalendarHours ? Number(brigadeHours[brigadeId]) : hoursPerDay;
                    const availableHours = Number.isFinite(configuredHours) && configuredHours > 0
                      ? configuredHours : 0;
                    const skills = [...new Set(brigadeWorkers.flatMap(w => normalizeSkills(w.skills)))];
                    return {
                      id: brigadeId,
                      name: b.name,
                      // Пропускная способность считается по фактическому составу,
                      // а не по максимальному числу штатных мест.
                      capacity: staffedCount * availableHours,
                      max_capacity: configuredCapacity || staffedCount,
                      current_load: Number(b.current_load) || 0,
                      // Квалификации берутся из реальных профилей работников бригады.
                      skills
                    };
                  }),
                resources: [],
                do_leveling: options.calendarAwareScheduling !== true,
                horizon: horizonDays <= 30 ? 'month' : horizonDays <= 180 ? 'half_year' : 'year'
            };

            const optimizationStatus = document.getElementById('aiOptimizationStatus');
            reportProgress('AI оптимизация: анализ графа зависимостей · ' +
                planOps.length.toLocaleString('ru-RU') + ' операций · лимит ожидания 45 сек.');
            if (optimizationStatus) optimizationStatus.textContent = 'Расчёт ' + planOps.length + ' операций · лимит ожидания 45 сек.';
            console.log('📤 Отправка запроса на /ai/build-plan:', planData);

            const buildController = new AbortController();
            const buildTimer = setTimeout(() => buildController.abort(), 45000);
            let response;
            try {
              response = await authFetch(`${this.API_BASE}/ai/build-plan`, {
                signal: buildController.signal,
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(planData)
              });
            } catch (requestError) {
              if (requestError.name === 'AbortError') throw new Error('Оптимизация превысила лимит 45 секунд. Уменьшите горизонт или объём операций.');
              throw requestError;
            } finally { clearTimeout(buildTimer); }
            
            if (!response.ok) {
                const errorText = await response.text();
                throw new Error(`AI Engine error ${response.status}: ${errorText}`);
            }
            
            const result = await response.json();
            reportProgress('AI оптимизация: план построен. Анализ узких мест…');
            console.log('📥 Ответ от /ai/build-plan:', result);

            // API раньше отдавал plan «голым» — поддерживаем оба формата
            const plan = result.plan || result;
            this.lastPlan = plan;
            this.lastGaps = plan?.gaps ?? result.gaps ?? null;

            const bridge =
                plan?.bridge_proposals ??
                result.bridge_proposals ??
                plan?.bridge ??
                result.bridge ??
                null;
            this.lastBridge = bridge;
          // если пришло { proposals: [...] } — ок для renderGaps
          // если пришёл сразу массив — обернуть:
            if (Array.isArray(this.lastBridge)) {
                this.lastBridge = { proposals: this.lastBridge, auto_apply: [], need_confirm: [] };
            }


            console.log('gaps payload', this.lastGaps, this.lastBridge);

            
            
            try {
                const bnResponse = await authFetch(`${this.API_BASE}/ai/bottlenecks`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        plan: result.plan,
                        brigades: planData.brigades
                    })
                });
                
                if (bnResponse.ok) {
                    const bnResult = await bnResponse.json();
                    this.lastBottlenecks = bnResult.bottlenecks || [];
                } else {
                    this.lastBottlenecks = [];
                }
            } catch (bnErr) {
                console.warn('Bottleneck analysis failed:', bnErr);
                this.lastBottlenecks = [];
            }
            
            reportProgress('AI оптимизация: завершён анализ узких мест. Формирование рекомендаций…');
            if (optimizationStatus) optimizationStatus.textContent = 'План рассчитан · анализ узких мест...';
            let recommendations = result.recommendations || [];

            // Если рекомендаций нет — берём из узких мест
            if (recommendations.length === 0) {
                const bns = (this.lastBottlenecks && this.lastBottlenecks.length)
                    ? this.lastBottlenecks
                    : (result.plan && result.plan.bottlenecks) ? result.plan.bottlenecks : [];
                recommendations = bns.map(bn => ({
                    type: bn.type || 'bottleneck',
                    severity: bn.severity || 'medium',
                    message: bn.message || bn.reason || 'Узкое место',
                    suggestion: bn.suggestion || '',
                    task_id: bn.task_id,
                    task_name: bn.task_name,
                    brigade_id: bn.brigade_id
                }));
            }
            if (recommendations.length === 0) {
                const ids = (
                  plan?.critical_path_ids ||
                  plan?.critical_path ||
                  []
                )
                  .map((x) =>
                    typeof x === "object"
                      ? String(x.id ?? x.op_number ?? "")
                      : String(x ?? "")
                  )
                  .map((s) => s.replace(/^T/i, ""))
                  .filter(Boolean);

                if (ids.length) {
                  const taskById = new Map(
                    (plan?.tasks || []).map((t) => [
                      String(t.id ?? t.op_number ?? "").replace(/^T/i, ""),
                      t,
                    ])
                  );
                  recommendations = ids.slice(0, 25).map((id) => {
                    const t = taskById.get(id) || {};
                    return {
                      type: "critical_path_task",
                      severity: "critical",
                      task_name: t.name || `#${id}`,
                      task_id: id,
                      op_number: id,
                      duration_hours: t.duration_hours
                        ?? ((t.duration_days ?? t.duration) != null ? Number(t.duration_days ?? t.duration) * 8 : null),
                      message: `Критический путь: ${t.name || "#" + id}`,
                      suggestion:
                        "Контроль сроков — нет резерва времени",
                    };
                  });
                }
            }
            
            return {
                success: result.success !== false,
                plan: plan,
                recommendations: recommendations,
                summary: {
                    // totalOperations: plan?.tasks?.length || activeOps.length,
                    totalOperations: plan?.tasks?.length || planOps.length,
                    loadedOperations: filterReport.loaded,
                    horizonOperations: eligibleOps.length,
                    optimizedOperations: planOps.length,
                    optimizationWindowLimited,
                    skippedOperations: filterReport.skippedTotal,
                    filterReport,
                    projectDuration: Number(
                        plan?.total_duration_days
                        ?? plan?.project_duration_days
                        ?? plan?.project_duration
                        ?? plan?.cpm_stats?.project_duration
                        ?? result?.total_duration_days
                        ?? 0
                      ) || 0,
                      criticalPathBasis: plan?.critical_path_basis || null,
                    optimizationComparison: plan?.optimization_comparison || null,
                    criticalPath: (() => {
                        const raw =
                          plan?.critical_path_ids ||
                          result?.critical_path_ids ||
                          plan?.critical_path ||
                          result?.critical_path ||
                          [];
                        if (!Array.isArray(raw)) return [];
                        return raw
                          .map((x) => {
                            if (x == null) return null;
                            if (typeof x === "object")
                              return x.id ?? x.op_number ?? x.task_id ?? null;
                            return x;
                          })
                          .filter((x) => x != null && x !== "")
                          .map((x) => String(x).replace(/^T/i, ""));
                      })(),
                    leveled: !!(plan?.leveled
                        || plan?.leveling?.leveled
                        || plan?.stats?.leveling_applied),
                    postConflicts: Array.isArray(plan?.post_conflicts) ? plan.post_conflicts : [],
                    brigadeConflicts: Array.isArray(plan?.brigade_conflicts) ? plan.brigade_conflicts : [],
                    postLeveling: plan?.resource_leveling || plan?.post_leveling || null
                }
            };
            
        } catch (error) {
            if (error?.name === 'AbortError' || String(error?.message || '').includes('превысила лимит 45 секунд')) {
                return {
                    success: false,
                    mode: 'timeout',
                    error: error.message || 'Оптимизация прервана по тайм-ауту',
                    summary: { totalOperations: (operations || []).length, projectDuration: 0, criticalPath: [], degraded: true }
                };
            }
            if (String(error?.message || '').startsWith('AI Engine error ')) {
                return {
                    success: false,
                    mode: 'server-error',
                    error: error.message,
                    summary: { totalOperations: (operations || []).length, projectDuration: 0, criticalPath: [], degraded: true }
                };
            }
            reportProgress('AI оптимизация: основной API недоступен. Проверка резервного режима…');
            console.error('AI Engine недоступен, пробуем fallback:', error);
            
            try {
                const legacyResult = await this.fallbackOptimize();
                return this.processOptimizationResult(legacyResult);
            } catch (legacyErr) {
                console.error('Fallback тоже не сработал:', legacyErr);
                
                const localRecs = this.generateLocalRecommendations(operations, brigades);
                
                return {
                    // Локальные эвристики полезны как подсказки, но не являются
                    // результатом серверной оптимизации или AI-плана.
                    success: false,
                    mode: 'local-fallback',
                    plan: null,
                    recommendations: localRecs,
                    error: `AI Engine и серверный оптимизатор недоступны: ${legacyErr.message || error.message}`,
                    summary: {
                        totalOperations: (operations || []).length,
                        projectDuration: 0,
                        criticalPath: [],
                        leveled: false,
                        postConflicts: [],
                        degraded: true
                    }
                };
            }
        } finally {
            this.optimizationInProgress = false;
        }
    }

    

    /**
     * Прогноз риска срыва срока проекта — реально использует обученную
     * ML-модель (GradientBoostingRegressor) через engine.predictor,
     * а не эвристику build-plan. Если модель ещё не обучена, backend
     * сам откатится на эвристический метод (см. predictor.py) и это
     * будет видно в ответе по полю method внутри каждого прогноза.
     */

    async comparePlans(before, after) {
        if (!before || !after || typeof before !== 'object' || typeof after !== 'object') {
            return { success: false, error: 'Для сравнения нужны оба плана' };
        }
        try {
            const response = await authFetch(this.API_BASE + '/ai/plan/compare', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ before, after })
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok || payload.success === false) {
                throw new Error(payload.detail || payload.error || ('HTTP ' + response.status));
            }
            this.lastComparison = payload;
            return payload;
        } catch (error) {
            console.warn('Plan comparison failed:', error);
            return { success: false, error: error.message };
        }
    }

    async predictProjectRisk(plan) {
        if (!plan || !Array.isArray(plan.tasks) || plan.tasks.length === 0) {
            return { success: false, message: 'Нет плана для оценки риска' };
        }
        try {
            const response = await authFetch(`${this.API_BASE}/ai/predict/project-risk`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(plan)
            });
            if (!response.ok) {
                const errorText = await response.text();
                throw new Error(`ML risk error ${response.status}: ${errorText}`);
            }
            return await response.json();
        } catch (error) {
            console.warn('predictProjectRisk failed:', error);
            return { success: false, message: error.message };
        }
    }

    renderMlRisk(containerId, risk) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const format = (value, digits = 1) => {
            if (value == null || value === '') return '—';
            const numeric = Number(value);
            return Number.isFinite(numeric) ? numeric.toLocaleString('ru-RU', { maximumFractionDigits: digits }) : '—';
        };
        if (!risk || risk.success === false) {
            container.innerHTML = `<div class="nevz-ai-empty-state is-warning" role="status">${escapeHtml(risk?.message || 'Прогноз риска недоступен')}</div>`;
            return;
        }
        const level = ['high', 'medium', 'low'].includes(String(risk.level || '').toLowerCase())
            ? String(risk.level).toLowerCase() : 'unknown';
        const levelLabels = { high: 'Высокий риск', medium: 'Средний риск', low: 'Низкий риск', unknown: 'Уровень не определён' };
        const score = Number(risk.risk_score);
        const scoreWidth = Number.isFinite(score) ? Math.max(0, Math.min(100, score <= 1 ? score * 100 : score)) : 0;
        container.classList.add('nevz-ai-risk-panel');
        container.innerHTML = `
            <div class="nevz-ai-risk-overview">
                <article class="nevz-ai-risk-card is-${level}">
                    <span class="nevz-ai-risk-label">Оценка риска</span>
                    <strong>${escapeHtml(risk.message || levelLabels[level])}</strong>
                    <span class="nevz-ai-risk-subtitle">${levelLabels[level]}</span>
                    <div class="nevz-ai-risk-track" role="progressbar" aria-label="Риск срыва срока"
                        aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(scoreWidth)}">
                        <span style="width:${scoreWidth.toFixed(1)}%"></span>
                    </div>
                    <small>Риск-скор: ${format(risk.risk_score, 2)}</small>
                </article>
                <article class="nevz-ai-risk-metric"><span>Критических работ</span><strong>${format(risk.critical_tasks_count, 0)}</strong><small>По текущему расчёту CPM</small></article>
                <article class="nevz-ai-risk-metric"><span>Ожидаемая задержка</span><strong>${format(risk.expected_total_delay_days, 2)} календарных дн.</strong><small>Целевая метрика по разнице плановой и фактической даты</small></article>
            </div>
            <p class="nevz-ai-risk-disclaimer">Прогноз строится по критическим работам моделью задержек. Если обученная модель недоступна, backend может использовать резервную эвристику.</p>
            ${this._renderTopRiskDriver(risk.top_risk_driver)}
        `;
    }

    _renderTopRiskDriver(driver) {
        if (!driver || !driver.explanation || !Array.isArray(driver.explanation.top_factors)
            || driver.explanation.top_factors.length === 0) return '';
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const factorsHtml = driver.explanation.top_factors.slice(0, 8).map((factor) => {
            const importance = Number(factor.importance);
            const share = Number.isFinite(importance) ? Math.max(0, Math.min(100, importance * 100)) : 0;
            return `
                <div class="nevz-ai-risk-factor">
                    <div class="nevz-ai-risk-factor-line">
                        <span>${escapeHtml(factor.label)}</span>
                        <span>Значение: <b>${escapeHtml(factor.value)}</b> · Вес: <b>${share.toFixed(0)}%</b></span>
                    </div>
                    <div class="nevz-ai-risk-factor-track" role="progressbar" aria-label="Важность признака"
                        aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(share)}">
                        <span style="width:${share.toFixed(1)}%"></span>
                    </div>
                </div>`;
        }).join('');
        const expectedDelay = driver.expected_delay_days == null ? '—' : escapeHtml(driver.expected_delay_days);
        return `
            <section class="nevz-ai-risk-driver">
                <div class="nevz-ai-risk-driver-heading">
                    <div><span>ГЛАВНЫЙ ФАКТОР</span><strong>${escapeHtml(driver.name)}</strong></div>
                    <b>Прогноз задержки: ${expectedDelay} календарных дн.</b>
                </div>
                <div class="nevz-ai-risk-factors">${factorsHtml}</div>
                <p>Показана глобальная важность признаков обученной модели применительно к этой задаче. Это ориентир, а не точная SHAP-атрибуция.</p>
            </section>`;
    }

    renderAnomalies(containerId, data) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const formatScore = (value) => {
            if (value == null || value === '') return '—';
            const numeric = Number(value);
            return Number.isFinite(numeric) ? numeric.toFixed(2) : '—';
        };
        if (!data || data.success === false) {
            container.innerHTML = `<div class="nevz-ai-empty-state is-warning" role="status">${escapeHtml(data?.message || 'Проверка аномалий недоступна')}</div>`;
            return;
        }
        const anomalies = Array.isArray(data.anomalies) ? data.anomalies : [];
        if (anomalies.length === 0) {
            container.innerHTML = `
                <div class="nevz-ai-anomaly-empty">
                    <strong>Аномалий не найдено</strong>
                    <span>${escapeHtml(data.message || 'Проверенные данные не содержат отмеченных отклонений.')}</span>
                </div>`;
            return;
        }
        const rows = anomalies.map((item) => `
            <article class="nevz-ai-anomaly-item">
                <div class="nevz-ai-anomaly-copy">
                    <strong>Операция №${escapeHtml(item.op_number ?? item.task_id ?? '—')}${item.name ? ' · ' + escapeHtml(item.name) : ''}</strong>
                    <span>${escapeHtml(item.message || 'Описание аномалии отсутствует')}</span>
                </div>
                <span class="nevz-ai-anomaly-score">Score ${formatScore(item.anomaly_score)}</span>
            </article>`).join('');
        container.innerHTML = `
            <div class="nevz-ai-anomaly-list">${rows}</div>
            ${data.message ? `<p class="nevz-ai-anomaly-footer">${escapeHtml(data.message)}</p>` : ''}
        `;
    }

    async detectAndReplan(currentPlan, operations, brigades = [], resources = []) {
        const planTasks = Array.isArray(currentPlan?.tasks) ? currentPlan.tasks : [];
        if (!planTasks.length) {
            return { success: false, status: 'unavailable', message: 'Нет построенного плана для сопоставления с фактом.' };
        }

        const normalizeId = (value) => String(value ?? '').replace(/^T/i, '').trim();
        const byNumber = new Map((operations || []).map((operation) => [
            normalizeId(operation.op_number ?? operation.id),
            operation
        ]));
        const actualTasks = [];
        for (const planned of planTasks) {
            const operation = byNumber.get(normalizeId(planned.id ?? planned.op_number));
            if (!operation) continue;
            const sourceStatus = String(operation.status || 'pending').toLowerCase();
            const status = ['completed', 'in_progress', 'blocked', 'delayed'].includes(sourceStatus)
                ? sourceStatus
                : 'planned';
            actualTasks.push({
                id: String(planned.id ?? planned.op_number),
                status,
                progress: status === 'completed'
                    ? 1
                    : Math.min(1, Math.max(0, Number(operation.progress) || (status === 'in_progress' ? 0.25 : 0))),
                actual_start: operation.actual_start || null,
                actual_end: operation.actual_end || null,
                reported_at: operation.updated_at || new Date().toISOString(),
                delay_reason: operation.delay_reason || operation.block_reason || null,
                blocked_by: operation.blocked_by == null ? null : String(operation.blocked_by)
            });
        }

        if (!actualTasks.length) {
            return {
                success: true,
                status: 'ok',
                message: 'В плане нет операций с сопоставленными фактическими записями.',
                anomalies: { details: [], summary: {} },
                matched_operations: 0
            };
        }

        try {
            const response = await authFetch(`${this.API_BASE}/ai/detect-and-replan`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    current_plan: currentPlan,
                    actual_tasks: actualTasks,
                    brigades: (brigades || []).map((brigade) => ({
                        id: String(brigade.id),
                        name: String(brigade.name || ('Бригада ' + brigade.id)),
                        skills: Array.isArray(brigade.skills) ? brigade.skills : [],
                        capacity: Math.max(0, Number(brigade.capacity ?? brigade.max_capacity) || 0)
                    })),
                    resources: (resources || []).map((resource) => ({
                        id: String(resource.id),
                        name: String(resource.name || resource.id),
                        type: String(resource.type || 'equipment'),
                        capacity: Math.max(0, Number(resource.capacity) || 1)
                    })),
                    timestamp: new Date().toISOString()
                })
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(payload.detail || `Rule anomaly engine HTTP ${response.status}`);
            }
            return { ...payload, matched_operations: actualTasks.length };
        } catch (error) {
            console.warn('detectAndReplan failed:', error);
            return { success: false, status: 'error', message: error.message, matched_operations: actualTasks.length };
        }
    }

    renderRuleAnomalies(containerId, result) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        if (!result || result.success === false) {
            container.innerHTML = `<div class="nevz-ai-empty-state is-warning" role="status">${escapeHtml(result?.message || 'Rule-based anomaly engine недоступен')}</div>`;
            return;
        }
        const anomalySet = result.anomalies || {};
        const details = Array.isArray(anomalySet.details) ? anomalySet.details : [];
        const status = String(result.status || anomalySet.status || 'ok');
        const statusLabel = status === 'replanned' ? 'Подготовлено перепланирование'
            : status === 'critical' ? 'Критические отклонения'
            : status === 'warning' ? 'Есть предупреждения'
            : 'Критических отклонений не найдено';
        const rows = details.slice(0, 30).map((item) => `
            <article class="nevz-ai-anomaly-item">
                <div class="nevz-ai-anomaly-copy">
                    <strong>Операция ${escapeHtml(item.task_id || '—')} · ${escapeHtml(item.type || 'Отклонение')}</strong>
                    <span>${escapeHtml(item.reason || item.message || 'Требуется проверка')}</span>
                    ${item.suggestion ? `<small>${escapeHtml(item.suggestion)}</small>` : ''}
                </div>
                <span class="nevz-ai-anomaly-score">${escapeHtml(item.severity || 'info')}</span>
            </article>`).join('');
        const summary = anomalySet.summary || {};
        const summaryText = [
            Number(summary.delayed) ? 'задержки: ' + summary.delayed : '',
            Number(summary.blocked) ? 'блокировки: ' + summary.blocked : '',
            Number(summary.stalled) ? 'застои: ' + summary.stalled : '',
            Number(summary.overdue_critical) ? 'критические сроки: ' + summary.overdue_critical : ''
        ].filter(Boolean).join(' · ');
        container.innerHTML = `
            <div class="nevz-ai-rule-anomaly-result is-${escapeHtml(status)}">
                <strong>${escapeHtml(result.message || anomalySet.message || statusLabel)}</strong>
                <span>Сопоставлено операций: ${Number(result.matched_operations) || 0} · ${escapeHtml(summaryText || statusLabel)}</span>
                ${rows ? `<div class="nevz-ai-anomaly-list">${rows}</div>` : '<p class="nevz-ai-anomaly-footer">Все сопоставленные операции находятся в пределах контрольных правил.</p>'}
                ${result.new_plan ? '<p class="nevz-ai-anomaly-footer">Сформирован вариант нового плана. Он не сохранён в производственную БД.</p>' : ''}
            </div>`;
    }

    async detectAnomalies() {
        try {
            const response = await authFetch(`${this.API_BASE}/ai/anomalies/detect`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' }
            });
            if (!response.ok) {
                const errorText = await response.text();
                throw new Error(`Anomaly detection error ${response.status}: ${errorText}`);
            }
            return await response.json();
        } catch (error) {
            console.warn('detectAnomalies failed:', error);
            return { success: false, message: error.message, anomalies: [] };
        }
    }

    async fallbackOptimize() {
        const res = await authFetch(`${this.API_BASE}/optimize`, { method: 'POST' });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(payload.detail || payload.message || `Legacy optimizer HTTP ${res.status}`);
        }
        if (payload.status && payload.status !== 'success') {
            throw new Error(payload.message || 'Legacy optimizer returned an unsuccessful status');
        }
        return payload;
    }

    processOptimizationResult(result) {
        const source = result?.summary || {};
        const durationHours = Number(
            result?.critical_path_length ?? source.critical_path_length ?? 0
        );
        return {
            success: result?.status === 'success' || result?.success === true,
            mode: 'legacy-server-optimizer',
            plan: null,
            recommendations: Array.isArray(result?.recommendations) ? result.recommendations : [],
            summary: {
                totalOperations: Number(source.total_operations ?? source.total_ops ?? 0),
                // Legacy /optimize reports CPM duration in operation-hours.
                // Convert to the day unit expected by the optimization dashboard.
                projectDuration: durationHours > 0 ? durationHours / 8 : 0,
                criticalPath: [],
                criticalPathCount: Number(result?.critical_path_operations ?? 0),
                timeSaved: Number(source.total_time_saved ?? source.potential_time_saving ?? 0),
                timeSavedPercent: Number(source.time_saved_percent ?? 0),
                overloadedBrigades: Number(source.overloaded_brigades_count ?? 0),
                underloadedBrigades: Number(source.underloaded_brigades_count ?? 0),
                recommendationsCount: Number(source.recommendations_count ?? result?.recommendations?.length ?? 0)
            }
        };
    }

    async loadMLObservability(period = 'month') {
        const host = document.getElementById('mlObservabilityPanel');
        if (!host) return null;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const formatMetric = (value, digits = 2) => {
            if (value == null || value === '') return '—';
            const numeric = Number(value);
            return Number.isFinite(numeric) ? numeric.toFixed(digits) : '—';
        };
        const safePeriod = ['day', 'week', 'month'].includes(period) ? period : 'month';
        const periods = [{ value: 'day', label: 'Дни' }, { value: 'week', label: 'Недели' }, { value: 'month', label: 'Месяцы' }];
        host.innerHTML = '<div class="nevz-ml-loading" role="status">Загрузка исторической аналитики ML…</div>';
        try {
            const [analyticsResponse, compareResponse] = await Promise.all([
                authFetch(`${this.API_BASE}/ai/ml-training/analytics?period=${encodeURIComponent(safePeriod)}&limit=24`),
                authFetch(`${this.API_BASE}/ai/ml-training/compare-versions?limit=20`)
            ]);
            const analytics = analyticsResponse.ok ? await analyticsResponse.json() : null;
            const comparison = compareResponse.ok ? await compareResponse.json() : null;
            if (!analyticsResponse.ok) throw new Error('Историческая аналитика API недоступна');

            const trend = Array.isArray(analytics.trend) ? analytics.trend : [];
            const maxMae = Math.max(0.001, ...trend.map((item) => Number(item.mae) || 0));
            const trendHtml = trend.length ? trend.map((item) => {
                const mae = Number(item.mae);
                const width = Number.isFinite(mae) ? Math.max(0, Math.min(100, mae / maxMae * 100)) : 0;
                return `
                    <div class="nevz-ml-trend-row">
                        <time class="nevz-ml-trend-period">${escapeHtml(item.period)}</time>
                        <div class="nevz-ml-trend-track" role="progressbar" aria-label="Относительная ошибка MAE"
                            aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(width)}">
                            <span style="width:${width.toFixed(1)}%"></span>
                        </div>
                        <b class="nevz-ml-trend-mae">MAE ${formatMetric(item.mae)}</b>
                        <span class="nevz-ml-trend-rmse">RMSE ${formatMetric(item.rmse)}</span>
                    </div>`;
            }).join('') : '<div class="nevz-ml-empty">Пока нет пар «сохранённый прогноз + фактическое завершение». История начнёт накапливаться автоматически.</div>';

            const dimensions = analytics.dimensions || {};
            const labels = { post: 'Посты', shift: 'Смены', brigade_id: 'Бригады', operation_type: 'Типы операций' };
            const dimensionsHtml = Object.entries(labels).map(([key, label]) => {
                const values = Array.isArray(dimensions[key]) ? dimensions[key] : [];
                const rows = values.slice(0, 8).map((item) => `
                    <div class="nevz-ml-dimension-row">
                        <span>${escapeHtml(item.key)}</span>
                        <b>MAE ${formatMetric(item.mae)} · n=${Number(item.samples) || 0}</b>
                    </div>`).join('');
                return `<section class="nevz-ml-dimension-card"><h5>${label}</h5>${rows || '<p class="nevz-ml-empty-inline">Нет сохранённых значений измерения</p>'}</section>`;
            }).join('');

            const versions = Array.isArray(comparison?.versions) ? comparison.versions : [];
            const versionsHtml = versions.length ? versions.map((item) => `
                <div class="nevz-ml-version-compare-row">
                    <div class="nevz-ml-version-name"><b>${escapeHtml(item.version)}</b><span>${escapeHtml(item.status)}</span></div>
                    <b>${item.available ? formatMetric(item.mae, 3) : '—'} <small>MAE</small></b>
                    <span>${item.available ? formatMetric(item.rmse, 3) : '—'} <small>RMSE</small></span>
                    <span>n=${Number(item.samples) || '—'}</span>
                </div>`).join('') : '<div class="nevz-ml-empty">Нет доступных production-артефактов для сравнения.</div>';

            const buttons = periods.map((item) => `
                <button class="nevz-ml-period ${safePeriod === item.value ? 'is-active' : ''}" type="button"
                    aria-pressed="${safePeriod === item.value ? 'true' : 'false'}"
                    onclick="window.aiPanel&&window.aiPanel.loadMLObservability('${item.value}')">${item.label}</button>`).join('');
            const matched = Number(analytics.matched_prediction_samples) || 0;
            const unmatched = Number(analytics.unmatched_feedback_records) || 0;
            host.innerHTML = `
                <div class="nevz-ml-observability">
                    <div class="nevz-ml-observability-head">
                        <div class="nevz-ml-observability-summary">
                            <span>Прогнозы с подтверждённым результатом</span>
                            <strong>${matched.toLocaleString('ru-RU')}</strong>
                            <small>Фактов без прогноза: ${unmatched.toLocaleString('ru-RU')}</small>
                        </div>
                        <div class="nevz-ml-period-switch" role="group" aria-label="Период аналитики">${buttons}</div>
                    </div>
                    <section class="nevz-ml-observability-section">
                        <div class="nevz-ml-section-heading">
                            <div><h4>Динамика ошибок прогноза</h4><p>Чем ниже MAE и RMSE, тем точнее прогноз на накопленных фактах.</p></div>
                            <span class="nevz-ml-section-tag">${trend.length} период(ов)</span>
                        </div>
                        <div class="nevz-ml-trend-list">${trendHtml}</div>
                        <p class="nevz-ml-footnote">MAE — средняя абсолютная ошибка; RMSE сильнее учитывает крупные промахи. Знак bias показывает систематическое завышение или занижение прогноза.</p>
                    </section>
                    <section class="nevz-ml-observability-section">
                        <div class="nevz-ml-section-heading"><div><h4>Ошибки по производственным разрезам</h4><p>Разбивка помогает находить посты, смены и типы операций с большим отклонением.</p></div></div>
                        <div class="nevz-ml-dimensions">${dimensionsHtml}</div>
                    </section>
                    <section class="nevz-ml-observability-section">
                        <div class="nevz-ml-section-heading"><div><h4>Сравнение версий на одном holdout</h4><p>${Number(comparison?.holdout_samples) || 0} одинаковых последних примеров · ${escapeHtml(comparison?.holdout_from || '—')} — ${escapeHtml(comparison?.holdout_to || '—')}</p></div></div>
                        <div class="nevz-ml-version-compare">${versionsHtml}</div>
                    </section>
                    ${analytics.note ? `<p class="nevz-ml-footnote">${escapeHtml(analytics.note)}</p>` : ''}
                </div>`;
            return { analytics, comparison };
        } catch (error) {
            host.innerHTML = `<div class="nevz-ml-empty is-error" role="alert">Не удалось загрузить ML-аналитику: ${escapeHtml(error.message || error)}</div>`;
            return null;
        }
    }

    async loadTrainingManager() {
        const host = document.getElementById('mlTrainingManagerPanel');
        if (!host) return null;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const formatMetric = (value, digits = 3) => {
            if (value == null || value === '') return '—';
            const numeric = Number(value);
            return Number.isFinite(numeric) ? numeric.toFixed(digits) : '—';
        };
        const formatDate = (value) => escapeHtml(value ? String(value).replace('T', ' ').slice(0, 16) : '—');
        const statusClass = (status) => ({
            success: 'is-success', completed: 'is-success', failed: 'is-danger',
            error: 'is-danger', running: 'is-info', skipped: 'is-muted'
        }[String(status || '').toLowerCase()] || 'is-muted');

        host.innerHTML = '<div class="nevz-ml-loading" role="status">Загрузка состояния менеджера обучения…</div>';
        try {
            const response = await authFetch(`${this.API_BASE}/ai/ml-training/status`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
            const historyResponse = await authFetch(`${this.API_BASE}/ai/ml-training/history?limit=10`);
            const historyPayload = historyResponse.ok ? await historyResponse.json() : { runs: [] };
            const latest = data.latest_run || {};

            const history = (Array.isArray(historyPayload.runs) ? historyPayload.runs : []).map((run) => {
                const runStatus = String(run.status || '—');
                return `
                    <div class="nevz-ml-history-row">
                        <time>${formatDate(run.started_at)}</time>
                        <span class="nevz-ml-history-message">${escapeHtml(run.message || runStatus)}</span>
                        <span class="nevz-ml-run-status ${statusClass(runStatus)}">${escapeHtml(runStatus)}</span>
                    </div>`;
            }).join('');

            const versions = (Array.isArray(data.versions) ? data.versions : []).map((version) => {
                let metrics = {};
                try {
                    metrics = typeof version.metrics_json === 'string'
                        ? JSON.parse(version.metrics_json || '{}')
                        : (version.metrics_json || {});
                } catch (_) { metrics = {}; }
                const anomaly = metrics.anomaly_detection || {};
                const anomalyRate = Number(anomaly.anomaly_rate);
                const anomalyText = anomaly.available
                    ? `Аномалии на holdout: ${Number(anomaly.anomaly_count) || 0}/${Number(anomaly.validation_samples) || 0} (${Number.isFinite(anomalyRate) ? (anomalyRate * 100).toFixed(1) : '—'}%). Это диагностика без размеченных меток, не accuracy.`
                    : 'Диагностика аномалий недоступна';
                const versionId = String(version.version || '—');
                const safeVersion = escapeHtml(versionId);
                const versionStatus = String(version.status || '—');
                const isActive = versionStatus === 'active';
                const canRollback = version.dataset_kind === 'production' && !isActive
                    && /^[a-zA-Z0-9T:_-]+$/.test(versionId);

                return `
                    <article class="nevz-ml-training-version">
                        <div class="nevz-ml-training-version-head">
                            <div class="nevz-ml-training-version-name">
                                <b>${safeVersion}</b>
                                <span class="nevz-ml-version-status ${isActive ? 'is-active' : 'is-idle'}">${escapeHtml(versionStatus)}</span>
                            </div>
                            <div class="nevz-ml-training-version-actions">
                                <span class="nevz-ml-primary-metric">${formatMetric(version.validation_mae)} <small>MAE</small></span>
                                ${canRollback ? `<button type="button" class="btn btn-ghost btn-sm" data-ml-rollback="${safeVersion}">Восстановить</button>` : ''}
                            </div>
                        </div>
                        <div class="nevz-ml-training-metrics">
                            <span>Baseline MAE: <b>${formatMetric(metrics.baseline_mae)}</b></span>
                            <span>RMSE: <b>${formatMetric(metrics.candidate_rmse)}</b></span>
                            <span>Выборка: <b>${Number(metrics.train_samples) || '—'} / ${Number(metrics.validation_samples) || '—'}</b></span>
                            <span>Train / validation MAE: <b>${formatMetric(metrics.train_mae)} / ${formatMetric(metrics.validation_mae)}</b></span>
                            <span>Overfit: <b>${metrics.overfit_warning ? 'возможен' : 'не выявлен'}</b> · Δ ${formatMetric(metrics.overfit_gap_mae)}</span>
                        </div>
                        <p class="nevz-ml-anomaly-note">${escapeHtml(anomalyText)}</p>
                    </article>`;
            }).join('');

            const activeVersion = escapeHtml(data.active_version || 'Не опубликована');
            const datasetKind = data.dataset_kind === 'synthetic_demo' ? 'Демо / синтетика' : 'Производственные данные';
            const datasetSummary = document.getElementById('mlDatasetSummary');
            if (datasetSummary) {
                datasetSummary.dataset.datasetKind = datasetKind;
                const sampleCount = datasetSummary.dataset.sampleCount;
                datasetSummary.textContent = [datasetKind, sampleCount ? sampleCount + ' образцов' : ''].filter(Boolean).join(' · ');
                datasetSummary.dataset.state = datasetSummary.dataset.qualityState || 'info';
            }
            const latestStatus = String(latest.status || 'Нет запусков');
            const minSamples = Number(data.min_samples) || 40;
            const activeVersionRecord = (Array.isArray(data.versions) ? data.versions : [])
                .find((version) => String(version.status || '').toLowerCase() === 'active')
                || (Array.isArray(data.versions) ? data.versions[0] : null);
            let activeMetrics = {};
            try {
                const rawMetrics = activeVersionRecord?.metrics_json;
                activeMetrics = typeof rawMetrics === 'string' ? JSON.parse(rawMetrics || '{}') : (rawMetrics || {});
            } catch (_) { activeMetrics = {}; }
            const validationMae = activeVersionRecord?.validation_mae ?? activeMetrics.validation_mae;
            const validationRmse = activeMetrics.candidate_rmse ?? activeMetrics.validation_rmse;
            const activeVersionLabel = activeVersionRecord?.version || data.active_version || 'Не опубликована';

            host.innerHTML = `
                <div class="nevz-ml-training">
                    <div class="nevz-ml-training-kpis nv-ml-training-dashboard-kpis">
                        <article class="nevz-ml-training-kpi"><span class="nevz-ml-kpi-label">Последний запуск</span><strong>${formatDate(data.last_run_at)}</strong><small><span class="nevz-ml-run-status ${statusClass(latestStatus)}">${escapeHtml(latestStatus)}</span></small></article>
                        <article class="nevz-ml-training-kpi"><span class="nevz-ml-kpi-label">MAE · валидация</span><strong>${formatMetric(validationMae)}</strong><small>Активная версия модели</small></article>
                        <article class="nevz-ml-training-kpi"><span class="nevz-ml-kpi-label">RMSE · валидация</span><strong>${formatMetric(validationRmse)}</strong><small>Активная версия модели</small></article>
                        <article class="nevz-ml-training-kpi"><span class="nevz-ml-kpi-label">Production версия</span><strong>${escapeHtml(activeVersionLabel)}</strong><small>${data.active_version ? 'Опубликована' : 'Нет активного production-артефакта'}</small></article>
                    </div>
                    <div class="nevz-ml-training-note"><span class="nevz-ml-note-icon" aria-hidden="true">i</span><p>Плановый цикл: ежедневно в 02:00 UTC. Для допуска к обучению требуется минимум ${minSamples} подтверждённых фактов. Если новых фактов недостаточно, запуск пропускается; демо-версии не заменяют производственную модель. Источник: ${escapeHtml(datasetKind)}.</p></div>
                    <details class="nevz-ml-training-details">
                        <summary>История запусков и версии моделей <span>До 10 запусков · метрики · откат production</span></summary>
                        <section class="nevz-ml-training-block">
                            <div class="nevz-ml-section-heading"><div><h4>Последний результат</h4><p>Состояние и итог последней проверки.</p></div><span class="nevz-ml-run-status ${statusClass(latestStatus)}">${escapeHtml(latestStatus)}</span></div>
                            <div class="nevz-ml-latest-message">${escapeHtml(latest.message || 'Обучение ещё не запускалось.')}</div>
                        </section>
                        <section class="nevz-ml-training-block"><div class="nevz-ml-section-heading"><div><h4>История запусков</h4><p>Последние десять попыток проверки и обучения.</p></div></div><div class="nevz-ml-history">${history || '<div class="nevz-ml-empty">Запусков пока нет.</div>'}</div></section>
                        <section class="nevz-ml-training-block"><div class="nevz-ml-section-heading"><div><h4>Версии моделей</h4><p>Метрики качества и возможность возврата к предыдущей production-версии.</p></div></div><div class="nevz-ml-training-versions">${versions || '<div class="nevz-ml-empty">История версий пока пуста.</div>'}</div></section>
                    </details>
                </div>`;
            host.querySelectorAll('[data-ml-rollback]').forEach((button) => {
                button.addEventListener('click', () => this.rollbackModelVersion(button.dataset.mlRollback));
            });
            this.loadMLObservability('month');
            return data;
        } catch (error) {
            host.innerHTML = `<div class="nevz-ml-empty is-error" role="alert">Менеджер обучения недоступен: ${escapeHtml(error.message || error)}</div>`;
            return null;
        }
    }

    async rollbackModelVersion(version) {
        if (!version || !/^[a-zA-Z0-9T:_-]+$/.test(version)) return;
        if (!window.confirm(`Восстановить версию ML ${version}? Текущая активная версия будет заменена.`)) return;
        try {
            const response = await authFetch(`${this.API_BASE}/ai/ml-training/rollback`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ version })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
            if (typeof showNotification === 'function') showNotification('ML', data.message, 'success');
            await this.loadTrainingManager();
        } catch (error) {
            if (typeof showNotification === 'function') showNotification('ML', error.message || String(error), 'error');
        }
    }

    async runManagedTraining() {
        const button = document.getElementById('mlTrainingRunBtn');
        if (button) { button.disabled = true; button.textContent = 'Проверка и обучение…'; }
        try {
            const response = await authFetch(`${this.API_BASE}/ai/ml-training/run`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ force: true })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
            if (typeof showNotification === 'function') {
                showNotification('ML Training Manager', data.message || data.status, data.promoted ? 'success' : 'warning');
            }
            await this.loadTrainingManager();
            await this.checkDataQuality();
            const modelStatus = await this.getModelStatus();
            this.renderModelStatus('aiModelStatus', modelStatus);
            await this.loadFeatureImportance();
            return data;
        } catch (error) {
            if (typeof showNotification === 'function') showNotification('ML Training Manager', error.message || String(error), 'error');
            return { success: false, error: String(error) };
        } finally {
            if (button) { button.disabled = false; button.textContent = 'Проверить и обучить'; }
        }
    }

    async checkDataQuality() {
        const button = document.getElementById('mlDataQualityRefreshBtn');
        if (button) {
            button.disabled = true;
            button.textContent = 'Проверка…';
        }
        try {
            const res = await authFetch(`${this.API_BASE}/ai/data/quality`);
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
            this.lastDataQuality = data;
            this.renderDataQuality('aiDataQualityPanel', data);
            return data;
        } catch (e) {
            console.error('data quality', e);
            this.renderDataQuality('aiDataQualityPanel', {
                status: 'error',
                message: e.message || 'Не удалось получить качество данных'
            });
            if (typeof showNotification === 'function') {
                showNotification('Данные ML', e.message || String(e), 'error');
            }
            return null;
        } finally {
            if (button) {
                button.disabled = false;
                button.textContent = 'Проверить данные';
            }
        }
    }

    renderDataQuality(containerId, data) {
        const el = document.getElementById(containerId);
        if (!el) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const numeric = (value, digits = 0) => {
            if (value == null || value === '') return '—';
            const number = Number(value);
            return Number.isFinite(number) ? number.toLocaleString('ru-RU', { maximumFractionDigits: digits }) : '—';
        };
        if (!data || data.status === 'error') {
            const datasetSummary = document.getElementById('mlDatasetSummary');
            if (datasetSummary) {
                datasetSummary.dataset.qualityState = 'error';
                const parts = [
                    datasetSummary.dataset.datasetKind || '',
                    datasetSummary.dataset.sampleCount ? datasetSummary.dataset.sampleCount + ' образцов' : '',
                    'качество недоступно'
                ].filter(Boolean);
                datasetSummary.textContent = parts.join(' · ') || 'Недоступно';
                datasetSummary.dataset.state = 'error';
            }
            el.innerHTML = `<div class="nevz-ai-empty-state is-error" role="alert">${escapeHtml(data?.message || data?.detail || 'Нет данных')}</div>`;
            return;
        }
        const ready = data.ready_to_train === true;
        const datasetSummary = document.getElementById('mlDatasetSummary');
        if (datasetSummary) {
            const sampleCount = Number(data.trainable_samples) || 0;
            datasetSummary.dataset.sampleCount = sampleCount.toLocaleString('ru-RU');
            datasetSummary.dataset.qualityState = ready ? 'success' : 'warning';
            const parts = [
                datasetSummary.dataset.datasetKind || '',
                datasetSummary.dataset.sampleCount + ' образцов'
            ].filter(Boolean);
            datasetSummary.textContent = parts.join(' · ');
            datasetSummary.dataset.state = ready ? 'success' : 'warning';
        }
        const skipped = data.skipped || {};
        const delayStats = data.delay_stats || {};
        const skippedHtml = Object.entries(skipped).map(([key, value]) => `
            <span class="nevz-ai-quality-skip"><b>${escapeHtml(key)}</b><span>${numeric(value)}</span></span>`).join('');
        const hasDelayStats = delayStats.mean != null || delayStats.median != null;
        el.innerHTML = `
            <div class="nevz-ai-quality-panel ${ready ? 'is-ready' : 'is-not-ready'}">
                <div class="nevz-ai-quality-heading">
                    <div><span class="nevz-ai-quality-eyebrow">ПРОВЕРКА ДАННЫХ</span>
                        <strong>${ready ? 'Можно обучать модель' : 'Недостаточно подтверждённых фактов'}</strong></div>
                    <span class="nevz-ai-quality-state">${ready ? 'Готово' : 'Ожидание данных'}</span>
                </div>
                <div class="nevz-ai-quality-grid">
                    <article><span>Всего операций</span><strong>${numeric(data.total_operations)}</strong></article>
                    <article><span>Завершено</span><strong>${numeric(data.completed)}</strong></article>
                    <article><span>С actual_end</span><strong>${numeric(data.completed_with_actual_end)}</strong></article>
                    <article><span>Образцов для ML</span><strong>${numeric(data.trainable_samples)}</strong><small>Нужно ≥ ${numeric(data.min_samples_recommended ?? 20)}</small></article>
                </div>
                ${hasDelayStats ? `
                    <div class="nevz-ai-quality-delay">
                        <span>Задержка: mean <b>${numeric(delayStats.mean, 2)}</b></span>
                        <span>median <b>${numeric(delayStats.median, 2)}</b></span>
                        <span>Позже срока <b>${numeric(delayStats.positive_delay_count)}</b></span>
                        <span>В срок / раньше <b>${numeric(delayStats.zero_or_early_count)}</b></span>
                    </div>` : ''}
                <div class="nevz-ai-quality-skipped">
                    <span class="nevz-ai-quality-caption">Причины исключения записей</span>
                    <div>${skippedHtml || '<span class="nevz-ai-quality-skip">Пропусков нет</span>'}</div>
                </div>
                ${data.message ? `<p class="nevz-ai-quality-message">${escapeHtml(data.message)}</p>` : ''}
                ${data.db_path ? `<div class="nevz-ai-quality-source"><span>База данных</span><code>${escapeHtml(data.db_path)}</code></div>` : ''}
            </div>`;
    }

    async trainDelayModel() {
        // Один безопасный путь обучения для всех кнопок:
        // versioned manager, chronological holdout, dataset_kind и отдельные артефакты demo.
        return this.runManagedTraining();
    }

    /**
     * Получение статуса моделей
     */
    async getModelStatus() {
        try {
            const response = await fetchWithRetry(
                `${this.API_BASE}/ai/models/status`,
                { timeout: 6000 },
                1,
                0
            );
            if (!response.ok) {
                const detail = await response.text().catch(() => '');
                return {
                    ...this.getDefaultModelStatus(),
                    status_available: false,
                    status_error: `API ${response.status}${detail ? ': ' + detail.slice(0, 400) : ''}`
                };
            }
            return { ...(await response.json()), status_available: true };
        } catch (error) {
            console.warn('[AI Panel] Статус моделей недоступен:', error.message);
            return {
                ...this.getDefaultModelStatus(),
                status_available: false,
                status_error: error.message || 'Не удалось получить статус моделей'
            };
        }
    }

    /**
     * Ожидание готовности сервера перед первым запросом
     */
        async waitForServer(maxWaitMs = 15000) {
            const start = Date.now();
            while (Date.now() - start < maxWaitMs) {
                try {
                    const res = await authFetch(`${this.API_BASE}/health`, {
                        signal: AbortSignal.timeout(2000)
                    });
                    if (res.ok) {
                        console.log('[AI Panel] Сервер готов');
                        return true;
                    }
                    
                } catch (_) {}
                await new Promise(r => setTimeout(r, 800));
            }
            console.warn('[AI Panel] Сервер не ответил за', maxWaitMs, 'мс');
            return false;
        }

    getDefaultModelStatus() {
        return {
            status_available: false,
            ml_runtime_available: false,
            predictor_available: false,
            delay_model_loaded: false,
            anomaly_model_loaded: false,
            rule_anomaly_detector_available: false
        };
    }

    /**
     * Получение статуса AI Engine
     */
    async getEngineStatus() {
        try {
            const response = await fetchWithRetry(
                `${this.API_BASE}/ai/status`,
                { timeout: 6000 },
                1,
                0
            );
            if (!response.ok) return null;
            return await response.json();
        } catch (error) {
            console.warn('[AI Panel] AI Engine недоступен:', error.message);
            return null;
        }
    }
    /**
     * Рендер статуса системы (AI Engine + ML Модели)
     */
    renderSystemStatus(containerId, engineStatus, modelStatus) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const engineReady = engineStatus?.status === 'ok';
        const predictorReady = modelStatus?.predictor_available === true;
        const planDuration = engineStatus?.engine?.project_duration_days;
        const planHours = planDuration == null || !Number.isFinite(Number(planDuration))
            ? null : Number(planDuration) * 8;
        const formattedDuration = planHours == null
            ? null : planHours.toLocaleString('ru-RU', { maximumFractionDigits: 1 });
        const formattedShifts = planHours == null
            ? null : (planHours / 8).toLocaleString('ru-RU', { maximumFractionDigits: 2 });
        const moduleLabels = {
            scheduler: 'Планировщик',
            resource_optimizer: 'Оптимизатор ресурсов',
            rule_anomaly_detector: 'Контроль отклонений',
            bottleneck_analyzer: 'Узкие места',
            dependency_gap_detector: 'Поиск разрывов',
            dependency_gap_bridger: 'Связывание цепочек',
            critical_path_finder: 'Критический путь',
            gantt_consistency_analyzer: 'Проверка Ганта',
            ml_predictor: 'ML Predictor',
            ml_delay_model: 'Модель задержек',
            ml_anomaly_model: 'Isolation Forest',
            scenario_simulator: 'Симулятор «что если»',
            versioned_ml_training: 'Версионное ML-обучение',
            ml_prediction_feedback: 'Журнал прогнозов и фактов'
        };
        const modules = engineStatus?.engine?.modules || {};
        const moduleEntries = Object.entries(modules);
        const moduleHtml = moduleEntries.length ? `
            <section class="nevz-ai-engine-modules" aria-label="Подключённые модули AI Engine">
                <div class="nevz-ai-engine-modules-head"><strong>Компоненты AI Engine</strong><span>${moduleEntries.filter(([, item]) => item?.available).length}/${moduleEntries.length} готовы</span></div>
                <div class="nevz-ai-engine-module-grid">
                    ${moduleEntries.map(([key, item]) => {
                        const available = item?.available === true;
                        return `<span class="nevz-ai-engine-module ${available ? 'is-ready' : 'is-missing'}"><i aria-hidden="true"></i>${moduleLabels[key] || key}</span>`;
                    }).join('')}
                </div>
            </section>` : '';
        container.innerHTML = `
            <div class="nevz-ai-system-status">
                <article class="nevz-ai-system-status-card ${engineReady ? 'is-online' : 'is-offline'}">
                    <span class="nevz-ai-system-status-icon" aria-hidden="true">◉</span>
                    <div><span>AI Engine</span><strong>${engineReady ? 'Работает' : 'Недоступен'}</strong></div>
                </article>
                <article class="nevz-ai-system-status-card ${predictorReady ? 'is-online' : 'is-idle'}">
                    <span class="nevz-ai-system-status-icon" aria-hidden="true">◎</span>
                    <div><span>ML Predictor</span><strong>${predictorReady ? 'Готов к прогнозу' : 'Runtime недоступен'}</strong></div>
                </article>
                ${formattedDuration != null ? `
                    <article class="nevz-ai-system-status-card is-plan">
                        <span class="nevz-ai-system-status-icon" aria-hidden="true">◷</span>
                        <div><span>Плановая длительность CPM</span><strong>${formattedDuration} ч</strong><small>${formattedShifts} смены по 8 ч</small></div>
                    </article>` : ''}
            </div>
            ${moduleHtml}`;
    }

    renderCriticalPathChart(containerId, plan) {
        const container = document.getElementById(containerId);
        if (!container) return;

        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const ids = Array.isArray(plan?.critical_path_ids) ? plan.critical_path_ids : [];
        const tasks = Array.isArray(plan?.tasks) ? plan.tasks : [];
        const byId = new Map(tasks.map((task) => [String(task.id), task]));

        if (!ids.length) {
            container.innerHTML = '<div class="nevz-ai-empty-state">Запустите AI для построения критического пути.</div>';
            return;
        }

        const top = ids.slice(0, 15);
        const rest = ids.slice(15);
        const hoursPerShift = Number(plan?.hours_per_workday || plan?.hours_per_shift) > 0
            ? Number(plan.hours_per_workday || plan.hours_per_shift) : 8;
        const rawDurationHours = plan?.total_duration_hours
            ?? ((plan?.total_duration_days ?? plan?.project_duration_days) != null
                ? Number(plan.total_duration_days ?? plan.project_duration_days) * hoursPerShift
                : null);
        const duration = rawDurationHours == null || !Number.isFinite(Number(rawDurationHours))
            ? '—' : Number(rawDurationHours).toLocaleString('ru-RU', { maximumFractionDigits: 1 });
        const formatOperation = (id) => {
            const task = byId.get(String(id)) || {};
            const name = task.name || id;
            const durationHours = task.duration_hours != null
                ? Number(task.duration_hours)
                : Number(task.duration_days ?? task.duration ?? NaN) * hoursPerShift;
            const durationLabel = Number.isFinite(durationHours) && durationHours >= 0
                ? `${durationHours.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} ч · ${(durationHours / hoursPerShift).toLocaleString('ru-RU', { maximumFractionDigits: 2 })} см.`
                : '—';
            const operationNumber = String(id).replace(/^T/i, '');
            return `
                <button type="button" class="nevz-ai-critical-row" data-operation-number="${escapeHtml(operationNumber)}">
                    <span class="nevz-ai-critical-id">#${escapeHtml(id)}</span>
                    <span class="nevz-ai-critical-name">${escapeHtml(name)}</span>
                    <span class="nevz-ai-critical-duration">${durationLabel}</span>
                    <span class="nevz-ai-critical-arrow" aria-hidden="true">→</span>
                </button>`;
        };
        container.innerHTML = `
            <div class="nevz-ai-critical-summary">
                <div><strong>${ids.length.toLocaleString('ru-RU')}</strong><span>критических операций</span></div>
                <div><strong>${duration} ч</strong><span>рабочих часов · 8-часовая смена</span></div>
                <span class="nevz-ai-critical-hint">Сменный эквивалент рассчитан по норме 8 ч; фактические интервалы проверяются по календарю смен</span>
            </div>
            <div class="nevz-ai-critical-list">
                ${top.map(formatOperation).join('')}
                ${rest.length ? `
                    <details class="nevz-ai-critical-more">
                        <summary>Показать ещё ${rest.length.toLocaleString('ru-RU')} операций</summary>
                        <div class="nevz-ai-critical-rest">${rest.map(formatOperation).join('')}</div>
                    </details>` : ''}
            </div>`;
        container.querySelectorAll('.nevz-ai-critical-row').forEach((button) => {
            button.addEventListener('click', () => {
                if (typeof window.goToOperation === 'function') {
                    window.goToOperation(button.dataset.operationNumber);
                }
            });
        });
    }

    renderBottleneckAnalysis(containerId, bottlenecks) {
        const container = document.getElementById(containerId);
        if (!container) return;

        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        if (!Array.isArray(bottlenecks) || !bottlenecks.length) {
            container.innerHTML = '<div class="nevz-ai-empty-state">Узких мест не обнаружено.</div>';
            return;
        }

        const severityOrder = { critical: 0, high: 1, medium: 2, low: 3 };
        const severityLabels = { critical: 'Критический', high: 'Высокий', medium: 'Средний', low: 'Низкий' };
        const sorted = [...bottlenecks].sort((a, b) =>
            (severityOrder[String(a.severity || 'medium').toLowerCase()] ?? 9)
            - (severityOrder[String(b.severity || 'medium').toLowerCase()] ?? 9)
        );
        const counts = { critical: 0, high: 0, medium: 0, low: 0 };
        sorted.forEach((item) => {
            const severity = String(item.severity || 'medium').toLowerCase();
            if (Object.prototype.hasOwnProperty.call(counts, severity)) counts[severity] += 1;
        });

        const rows = sorted.map((item, index) => {
            const rawSeverity = String(item.severity || 'medium').toLowerCase();
            const severity = Object.prototype.hasOwnProperty.call(severityLabels, rawSeverity) ? rawSeverity : 'medium';
            const payload = encodeURIComponent(JSON.stringify({
                severity,
                name: item.task_name || item.brigade_name || item.task_id || `Пункт ${index + 1}`,
                message: item.message || item.reason || '',
                suggestion: item.suggestion || '',
                task_id: item.task_id || '',
                type: item.type || '',
                brigade_id: item.brigade_id || ''
            }));
            return `
                <tr class="nevz-ai-bottleneck-row" data-severity="${severity}"
                    data-bottleneck="${escapeHtml(payload)}" tabindex="0" role="button"
                    aria-label="Открыть подробности: ${escapeHtml(item.task_name || item.brigade_name || item.task_id || `Пункт ${index + 1}`)}">
                    <td><span class="nevz-ai-severity is-${severity}">${severityLabels[severity]}</span></td>
                    <td class="nevz-ai-bottleneck-name">${escapeHtml(item.task_name || item.brigade_name || item.task_id || `Пункт ${index + 1}`)}</td>
                    <td class="nevz-ai-bottleneck-message">${escapeHtml(item.message || item.reason || '—')}</td>
                    <td class="nevz-ai-bottleneck-suggestion">${escapeHtml(item.suggestion || '—')}</td>
                </tr>`;
        }).join('');

        const filters = ['all', 'critical', 'high', 'medium', 'low']
            .filter((severity) => severity === 'all' || counts[severity] > 0)
            .map((severity) => {
                const label = severity === 'all' ? 'Все' : severityLabels[severity];
                const count = severity === 'all' ? sorted.length : counts[severity];
                return `
                    <button type="button" class="nevz-ai-bottleneck-filter ${severity === 'all' ? 'is-active' : ''}"
                        data-severity-filter="${severity}" aria-pressed="${severity === 'all' ? 'true' : 'false'}">
                        ${label} <span>${count}</span>
                    </button>`;
            }).join('');

        container.innerHTML = `
            <div class="nevz-ai-bottleneck-toolbar">
                <div><strong>${sorted.length.toLocaleString('ru-RU')}</strong><span>выявленных узких мест</span></div>
                <div class="nevz-ai-bottleneck-filters" role="group" aria-label="Фильтр по уровню критичности">${filters}</div>
            </div>
            <div class="nevz-ai-bottleneck-table-wrap">
                <table class="nevz-ai-bottleneck-table">
                    <thead><tr><th>Уровень</th><th>Объект</th><th>Проблема</th><th>Рекомендация</th></tr></thead>
                    <tbody>${rows}</tbody>
                </table>
            </div>`;

        container.querySelectorAll('[data-severity-filter]').forEach((button) => {
            button.addEventListener('click', () => {
                const selected = button.dataset.severityFilter;
                container.querySelectorAll('[data-severity-filter]').forEach((filter) => {
                    const active = filter === button;
                    filter.classList.toggle('is-active', active);
                    filter.setAttribute('aria-pressed', active ? 'true' : 'false');
                });
                container.querySelectorAll('.nevz-ai-bottleneck-row').forEach((row) => {
                    row.hidden = selected !== 'all' && row.dataset.severity !== selected;
                });
            });
        });

        const openDetails = (row) => {
            try {
                const payload = decodeURIComponent(row.dataset.bottleneck || '');
                if (typeof window.showBottleneckDetail === 'function') {
                    window.showBottleneckDetail(payload);
                }
            } catch (error) {
                console.warn('Не удалось открыть сведения об узком месте:', error);
            }
        };
        container.querySelectorAll('.nevz-ai-bottleneck-row').forEach((row) => {
            row.addEventListener('click', () => openDetails(row));
            row.addEventListener('keydown', (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    openDetails(row);
                }
            });
        });
    }

    renderGaps(containerId, gapsReport, bridge) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const gaps = Array.isArray(gapsReport?.gaps) ? gapsReport.gaps : [];
        const proposals = Array.isArray(bridge?.proposals) ? bridge.proposals : [];
        const autoApply = Array.isArray(bridge?.auto_apply) ? bridge.auto_apply : [];

        if (!gaps.length && !proposals.length) {
            container.innerHTML = '<div class="nevz-ai-empty-state is-success">Разрывов цепочки не найдено.</div>';
            return;
        }

        const gapRows = gaps.slice(0, 40).map((gap, index) => {
            const operationNumber = String(gap.op_number ?? '').trim();
            const hasOperation = operationNumber.length > 0;
            return `
                <article class="nevz-ai-gap-item">
                    <div class="nevz-ai-gap-item-copy">
                        <strong>${escapeHtml(gap.type || 'Разрыв зависимости')}</strong>
                        <span>${hasOperation ? '#' + escapeHtml(operationNumber) : 'Операция не определена'}</span>
                    </div>
                    <div class="nevz-ai-gap-name">${escapeHtml(gap.name || `Пункт ${index + 1}`)}</div>
                    <p>${escapeHtml(gap.message || 'Описание отсутствует')}</p>
                    ${hasOperation ? `<button type="button" class="nevz-ai-gap-open" data-operation-number="${escapeHtml(operationNumber)}">Открыть операцию</button>` : ''}
                </article>`;
        }).join('');

        const proposalRows = proposals.slice(0, 40).map((proposal) => {
            const from = String(proposal.from ?? '');
            const to = String(proposal.to ?? '');
            const confidenceValue = Number(proposal.confidence);
            const confidence = Number.isFinite(confidenceValue)
                ? Math.max(0, Math.min(100, Math.round(confidenceValue * 100))) : 0;
            const reasons = Array.isArray(proposal.reasons) ? proposal.reasons : [];
            const payload = encodeURIComponent(JSON.stringify(proposal));
            return `
                <article class="nevz-ai-proposal-card">
                    <label class="nevz-ai-proposal-select">
                        <input type="checkbox" class="bridge-check" data-from="${escapeHtml(from)}" data-to="${escapeHtml(to)}">
                        <span class="nevz-ai-proposal-route">#${escapeHtml(from)} <span aria-hidden="true">→</span> #${escapeHtml(to)}</span>
                        <span class="nevz-ai-proposal-confidence">${confidence}%</span>
                    </label>
                    <p>${escapeHtml(reasons.join(' · ') || 'Причины связи не указаны')}</p>
                    <button type="button" class="btn btn-outline btn-sm nevz-ai-proposal-apply"
                        data-proposal-payload="${escapeHtml(payload)}">Применить связь</button>
                </article>`;
        }).join('');

        const gapTotal = Number(gapsReport?.total);
        const displayedGapTotal = Number.isFinite(gapTotal) ? gapTotal : gaps.length;
        container.innerHTML = `
            <div class="nevz-ai-gaps-summary">
                <span>Разрывов: <strong>${displayedGapTotal.toLocaleString('ru-RU')}</strong></span>
                <span>Предложений: <strong>${proposals.length.toLocaleString('ru-RU')}</strong></span>
                <span>Автоприменено: <strong>${autoApply.length.toLocaleString('ru-RU')}</strong></span>
            </div>
            <div class="nevz-ai-gaps-grid">
                <section class="nevz-ai-gaps-column is-gaps">
                    <header><div><h4>Разрывы цепочки</h4><p>Операции с неполной связностью графа</p></div></header>
                    <div class="nevz-ai-gaps-list">${gapRows || '<div class="nevz-ai-empty-state">Разрывов нет.</div>'}</div>
                </section>
                <section class="nevz-ai-gaps-column is-proposals">
                    <header>
                        <div><h4>Предложенные связи</h4><p>Проверьте пары операций перед применением</p></div>
                        <span class="nevz-ai-proposal-count">${proposals.length}</span>
                    </header>
                    <div class="nevz-ai-proposals-toolbar">
                        <button type="button" class="btn btn-ghost btn-sm" data-bridge-action="select-all">Выбрать все</button>
                        <button type="button" class="btn btn-ghost btn-sm" data-bridge-action="clear">Снять выбор</button>
                        <button type="button" class="btn btn-outline btn-sm" data-bridge-action="apply-selected">Применить выбранные</button>
                        <button type="button" class="btn btn-primary btn-sm" data-bridge-action="apply-all">Применить все</button>
                    </div>
                    <div class="nevz-ai-proposals-list">${proposalRows || '<div class="nevz-ai-empty-state">Предложений нет.</div>'}</div>
                </section>
            </div>`;

        container.querySelectorAll('.nevz-ai-gap-open').forEach((button) => {
            button.addEventListener('click', () => {
                if (typeof window.goToOperation === 'function') {
                    window.goToOperation(button.dataset.operationNumber);
                }
            });
        });
        container.querySelectorAll('.nevz-ai-proposal-apply').forEach((button) => {
            button.addEventListener('click', () => {
                try {
                    const proposal = JSON.parse(decodeURIComponent(button.dataset.proposalPayload || ''));
                    if (typeof window.applyBridgeLink === 'function') window.applyBridgeLink(proposal);
                } catch (error) {
                    console.warn('Не удалось применить предложенную связь:', error);
                }
            });
        });
        container.querySelectorAll('[data-bridge-action]').forEach((button) => {
            button.addEventListener('click', () => {
                const action = button.dataset.bridgeAction;
                if (action === 'select-all' && typeof window.selectAllBridgeChecks === 'function') {
                    window.selectAllBridgeChecks(true);
                } else if (action === 'clear' && typeof window.selectAllBridgeChecks === 'function') {
                    window.selectAllBridgeChecks(false);
                } else if (action === 'apply-selected' && typeof window.applySelectedBridgeLinks === 'function') {
                    window.applySelectedBridgeLinks();
                } else if (action === 'apply-all' && typeof window.applyAllBridgeLinks === 'function') {
                    window.applyAllBridgeLinks();
                }
            });
        });
    }

    renderPlanSummary(containerId, summary) {
        const container = document.getElementById(containerId);
        if (!container) return;

        const source = summary || {};
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const asCount = (value) => {
            const numeric = Number(value);
            return Number.isFinite(numeric) ? Math.max(0, Math.round(numeric)) : 0;
        };
        const formatCount = (value) => asCount(value).toLocaleString('ru-RU');
        const formatHours = (value) => {
            const hours = Number(value);
            return Number.isFinite(hours)
                ? `${hours.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} ч`
                : '—';
        };
        const formatDateTime = (value) => {
            if (!value) return '—';
            const date = new Date(value);
            return Number.isNaN(date.getTime())
                ? '—'
                : date.toLocaleString('ru-RU', { dateStyle: 'medium', timeStyle: 'short' });
        };

        const loaded = asCount(source.loadedOperations ?? source.totalOperations ?? 0);
        const inPlan = asCount(source.totalOperations ?? 0);
        const skipped = asCount(source.skippedOperations ?? Math.max(0, loaded - inPlan));
        const reasons = source.filterReport?.reasons || {};
        const criticalCount = Array.isArray(source.criticalPath) ? source.criticalPath.length : 0;
        const postConflicts = Array.isArray(source.postConflicts) ? source.postConflicts : [];
        const brigadeConflicts = Array.isArray(source.brigadeConflicts) ? source.brigadeConflicts : [];
        const resourceConflicts = postConflicts.length + brigadeConflicts.length;
        const postLeveling = source.postLeveling || {};
        const shiftedOperations = asCount(postLeveling.shifted_tasks_count);
        const postExtensionDays = Number(postLeveling.extension_days || 0);
        const postExtensionHours = Number.isFinite(postExtensionDays) ? postExtensionDays * 8 : 0;
        const comparison = source.optimizationComparison || null;
        const baselineHours = comparison?.baseline_duration_hours == null || comparison.baseline_duration_hours === ''
            ? NaN : Number(comparison.baseline_duration_hours);
        const optimizedHours = comparison?.optimized_duration_hours == null || comparison.optimized_duration_hours === ''
            ? NaN : Number(comparison.optimized_duration_hours);
        const hasComparison = comparison?.available === true
            && Number.isFinite(baselineHours) && baselineHours > 0
            && Number.isFinite(optimizedHours) && optimizedHours >= 0;

        const projectDurationDays = Number(source.projectDuration);
        const hasProjectDuration = Number.isFinite(projectDurationDays) && projectDurationDays > 0;
        // The legacy CPM summary exposes duration_days. The backend fallback path
        // converts operation-hours to 8-hour working days, so display the
        // equivalent hours explicitly rather than labelling the value as days.
        const projectHours = hasComparison
            ? optimizedHours
            : (hasProjectDuration ? projectDurationDays * 8 : NaN);
        const projectHoursCaption = hasComparison
            ? 'по ресурсному расписанию'
            : (hasProjectDuration ? 'эквивалент CPM · 8 ч на рабочий день' : 'расчётная длительность недоступна');

        const savedHoursValue = comparison?.saved_duration_hours == null || comparison.saved_duration_hours === ''
            ? NaN : Number(comparison.saved_duration_hours);
        const savedHours = hasComparison
            ? (Number.isFinite(savedHoursValue) ? savedHoursValue : baselineHours - optimizedHours)
            : NaN;
        const savedPercentValue = comparison?.saved_percent == null || comparison.saved_percent === ''
            ? NaN : Number(comparison.saved_percent);
        const savedPercent = hasComparison
            ? (Number.isFinite(savedPercentValue) ? savedPercentValue : (savedHours / baselineHours) * 100)
            : NaN;
        const ratio = hasComparison
            ? Math.max(0, Math.min(100, (optimizedHours / baselineHours) * 100))
            : 0;

        const comparisonHtml = hasComparison ? `
            <section class="optimization-result-overview" aria-label="Сравнение длительности производственного графа">
                <div class="optimization-result-heading">
                    <div class="optimization-result-heading-copy">
                        <span class="optimization-result-eyebrow">ПРОИЗВОДСТВЕННЫЙ ГРАФ · ИСТОК → СТОК</span>
                        <h3>Срок завершения всего графа</h3>
                        <p>Одна и та же выборка из ${formatCount(comparison.tasks_compared || inPlan)} операций. Сравнение исходного CPM и расписания после учёта ресурсов.</p>
                    </div>
                    <div class="optimization-result-saving ${savedHours >= 0 ? 'is-saving' : 'is-extension'}">
                        <strong>${Number.isFinite(savedHours) ? (savedHours > 0 ? '−' : savedHours < 0 ? '+' : '') + formatHours(Math.abs(savedHours)) : '—'}</strong>
                        <span>${Number.isFinite(savedPercent) ? (savedPercent > 0 ? 'сокращение' : savedPercent < 0 ? 'увеличение' : 'без изменения') + ' · ' + Math.abs(savedPercent).toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + '%' : 'сравнение'}</span>
                    </div>
                </div>
                <div class="optimization-result-flow">
                    <div class="optimization-flow-node">
                        <span>ИСТОК</span>
                        <strong>${escapeHtml(formatDateTime(comparison.source_at))}</strong>
                        <small>Начало графа</small>
                    </div>
                    <div class="optimization-flow-track" aria-hidden="true"><i></i><i></i><i></i></div>
                    <div class="optimization-flow-node">
                        <span>СТОК ДО</span>
                        <strong>${escapeHtml(formatDateTime(comparison.sink_before_at))}</strong>
                        <small>${formatHours(baselineHours)}</small>
                    </div>
                    <div class="optimization-flow-track" aria-hidden="true"><i></i><i></i><i></i></div>
                    <div class="optimization-flow-node is-optimized">
                        <span>СТОК ПОСЛЕ</span>
                        <strong>${escapeHtml(formatDateTime(comparison.sink_after_at))}</strong>
                        <small>${formatHours(optimizedHours)}</small>
                    </div>
                </div>
                <div class="optimization-result-bars" aria-label="Сравнение длительности до и после оптимизации">
                    <div class="optimization-result-bar-row">
                        <span>${escapeHtml(comparison.baseline_label || 'До выравнивания ресурсов')}</span>
                        <strong>${formatHours(baselineHours)}</strong>
                        <div class="optimization-result-bar"><i class="is-before" style="width:100%"></i></div>
                    </div>
                    <div class="optimization-result-bar-row">
                        <span>${escapeHtml(comparison.optimized_label || 'После выравнивания ресурсов')}</span>
                        <strong>${formatHours(optimizedHours)}</strong>
                        <div class="optimization-result-bar"><i class="is-after" style="width:${ratio.toFixed(1)}%"></i></div>
                    </div>
                </div>
                <p class="optimization-result-note">Показаны календарные часы графа. Это расчётное сравнение до/после выравнивания ресурсов, а не сопоставление с историческим планом до запуска оптимизатора.</p>
            </section>
        ` : `
            <section class="optimization-result-overview is-unavailable">
                <div class="optimization-result-unavailable-icon" aria-hidden="true">i</div>
                <div>
                    <strong>Сравнение «до / после» пока недоступно</strong>
                    <p>${source.optimizationComparison ? 'Для этого результата недостаточно данных CPM.' : 'Сервер не вернул исходную длительность CPM. Не подменяем её оценочным значением.'}</p>
                </div>
            </section>
        `;

        const metricCards = [
            { tone: 'info', label: 'Операций в плане', value: formatCount(inPlan), detail: `Загружено: ${formatCount(loaded)}` },
            { tone: 'danger', label: 'Критических операций', value: formatCount(criticalCount), detail: 'Работы на критическом пути' },
            { tone: 'success', label: 'Срок проекта', value: formatHours(projectHours), detail: projectHoursCaption },
            { tone: source.leveled ? 'success' : 'muted', label: 'Выравнивание ресурсов', value: source.leveled ? 'Выполнено' : 'Не применено', detail: 'Посты и бригады' },
            { tone: resourceConflicts ? 'danger' : 'success', label: 'Ресурсные конфликты', value: formatCount(resourceConflicts), detail: 'Пересечения постов / бригад' },
            { tone: 'info', label: 'Сдвинуто операций', value: formatCount(shiftedOperations), detail: 'Постовое выравнивание' }
        ];
        const metricsHtml = metricCards.map((item) => `
            <article class="nevz-ai-summary-kpi is-${item.tone}">
                <span class="nevz-ai-summary-kpi-label">${item.label}</span>
                <strong>${item.value}</strong>
                <small>${item.detail}</small>
            </article>`).join('');

        const coverageHtml = `
            <section class="nevz-ai-plan-coverage" aria-label="Охват исходных операций">
                <div><span>Загружено</span><strong>${formatCount(loaded)}</strong></div>
                <span class="nevz-ai-coverage-arrow" aria-hidden="true">→</span>
                <div><span>В плане</span><strong>${formatCount(inPlan)}</strong></div>
                ${skipped ? `<div class="nevz-ai-coverage-skipped"><span>Исключено из плана</span><strong>${formatCount(skipped)}</strong></div>` : ''}
            </section>
            ${skipped ? `
                <div class="nevz-ai-exclusion-note">
                    <span>Завершено: <b>${formatCount(reasons.completed)}</b></span>
                    <span>Без номера: <b>${formatCount(reasons.noNumber)}</b></span>
                    <span>Без длительности: <b>${formatCount(reasons.noDuration)}</b></span>
                </div>` : ''}
        `;

        const criticalityText = source.criticalPathBasis === 'dependencies_posts_brigades_actual_schedule'
            ? 'Критический путь рассчитан с учётом зависимостей, постов и бригад.'
            : 'Критический путь определён по исходному CPM / резервному расчёту.';
        const resourceNotice = resourceConflicts
            ? `<div class="nevz-ai-resource-alert is-danger" role="alert">
                    <strong>Обнаружено пересечений: ${formatCount(resourceConflicts)}</strong>
                    <span>После расчёта остались конфликты по постам или бригадам. Проверьте расписание перед утверждением плана.</span>
               </div>`
            : `<div class="nevz-ai-resource-alert is-success" role="status">
                    <strong>Ресурсных конфликтов не обнаружено</strong>
                    <span>По постам и бригадам пересечений не выявлено.</span>
               </div>`;
        const postLevelingNote = shiftedOperations
            ? `<div class="nevz-ai-leveling-note">Постовое выравнивание сдвинуло ${formatCount(shiftedOperations)} операций. Увеличение срока — ${formatHours(postExtensionHours)} <small>(эквивалент 8 ч на рабочий день)</small>.</div>`
            : '';

        container.innerHTML = `
            <div class="nevz-ai-plan-result">
                ${comparisonHtml}
                <div class="nevz-ai-plan-metrics">${metricsHtml}</div>
                ${coverageHtml}
                <div class="nevz-ai-criticality-note">${criticalityText}</div>
                ${resourceNotice}
                ${postLevelingNote}
            </div>`;
    }
    generateLocalRecommendations(operations, brigades) {
        const recs = [];
        const ops = operations || [];
        const brigs = brigades || [];
        
        // Перегрузка бригад
        const load = {};
        ops.forEach(op => {
            if (op.brigade_id && op.status !== 'completed') {
                load[op.brigade_id] = (load[op.brigade_id] || 0) + (op.labor_hours || 0);
            }
        });
        brigs.forEach(b => {
            const cap = (b.max_capacity || 10) * 8 * 20;
            const l = load[b.id] || 0;
            if (l > cap * 0.9) {
                recs.push({
                    type: 'brigade_overload',
                    severity: l > cap ? 'critical' : 'high',
                    message: `Бригада "${b.name}" перегружена`,
                    suggestion: `Распределите ${Math.round(l - cap)} ч на другие бригады`,
                    brigade_id: b.id
                });
            }
        });
        
        // Приоритетные операции
        ops.filter(o => o.status !== 'completed' && (o.priority === 'critical' || !(o.prev_ops?.length)))
            .forEach(o => {
                recs.push({
                    type: o.priority === 'critical' ? 'critical_path_task' : 'near_critical',
                    severity: o.priority === 'critical' ? 'critical' : 'medium',
                    message: `Приоритетная операция: ${o.name}`,
                    suggestion: 'Убедитесь в наличии ресурсов',
                    task_id: `T${o.op_number}`,
                    op_number: String(o.op_number)
                });
            });
        
        return recs;
    }

/**
 * Форматирование одной рекомендации в читаемый HTML
 */
    formatRecommendation(rec) {
        if (!rec) return '';
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const message = rec.message || rec.reason || '';
        const suggestion = rec.suggestion || '';
        const taskId = rec.task_id || rec.op_number || '';
        const taskName = rec.task_name || rec.operation_name || rec.brigade_name || taskId || 'Задача';
        const durationHours = rec.duration_hours == null || rec.duration_hours === ''
            ? null : Number(rec.duration_hours);
        const duration = durationHours == null || !Number.isFinite(durationHours)
            ? '' : ` · ${durationHours.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} ч`;

        if (message || suggestion) {
            return `
                <div class="nevz-ai-rec-copy">
                    ${message ? `<div class="nevz-ai-rec-message">${escapeHtml(message)}</div>` : ''}
                    ${suggestion ? `<div class="nevz-ai-rec-suggestion">${escapeHtml(suggestion)}</div>` : ''}
                    ${taskId ? `<div class="nevz-ai-rec-meta">Операция: ${escapeHtml(taskId)}</div>` : ''}
                </div>`;
        }

        switch (rec.type) {
            case 'critical_path_task':
                return `
                    <div class="nevz-ai-rec-copy">
                        <strong>${escapeHtml(taskName)}</strong>
                        <span class="nevz-ai-rec-meta">Критический путь${duration}</span>
                    </div>`;
            case 'assign_operation':
                return `
                    <div class="nevz-ai-rec-copy">
                        <strong>${escapeHtml(rec.operation_name || rec.op_number || 'Операция')}</strong>
                        <span>Назначить: <b>${escapeHtml(rec.to_brigade_name || rec.to_brigade_id || 'бригаду')}</b></span>
                    </div>`;
            default:
                return `
                    <div class="nevz-ai-rec-copy">
                        <strong>${escapeHtml(taskName)}</strong>
                        <span>${escapeHtml(message || 'Подробности рекомендации доступны по нажатию.')}</span>
                        ${suggestion ? `<span class="nevz-ai-rec-suggestion">${escapeHtml(suggestion)}</span>` : ''}
                    </div>`;
        }
    }

    renderRecommendations(containerId, recommendations) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        if (!Array.isArray(recommendations) || recommendations.length === 0) {
            container.innerHTML = '<div class="nevz-ai-empty-state">Нет рекомендаций. Запустите оптимизацию, чтобы получить предложения.</div>';
            return;
        }

        const typeConfig = {
            assign_operation: { tone: 'info', icon: '🎯', label: 'Назначения' },
            critical_path_task: { tone: 'danger', icon: '🔥', label: 'Критический путь' },
            bottleneck: { tone: 'danger', icon: '⚠️', label: 'Узкие места' },
            dependency_bottleneck: { tone: 'warning', icon: '🔗', label: 'Зависимости' },
            near_critical: { tone: 'warning', icon: '⚡', label: 'Почти критические' },
            brigade_overload: { tone: 'warning', icon: '👥', label: 'Перегрузка бригад' },
            overload: { tone: 'warning', icon: '👥', label: 'Перегрузка' },
            reorder: { tone: 'info', icon: '🔄', label: 'Изменение порядка' },
            parallelize: { tone: 'info', icon: '⚡', label: 'Параллелизация' },
            delay_risk: { tone: 'warning', icon: '⚠️', label: 'Риски задержки' }
        };
        const groups = new Map();
        recommendations.forEach((recommendation) => {
            const type = String(recommendation?.type || 'recommendation').slice(0, 100);
            if (!groups.has(type)) groups.set(type, []);
            groups.get(type).push(recommendation);
        });
        const safeContainerId = String(containerId).replace(/[^a-zA-Z0-9_-]/g, '-');

        const groupsHtml = Array.from(groups.entries()).map(([type, items], groupIndex) => {
            const config = typeConfig[type] || { tone: 'muted', icon: '📌', label: type.replace(/_/g, ' ') };
            const groupId = `nevz-ai-rec-${safeContainerId}-${groupIndex}`;
            const itemsHtml = items.map((recommendation) => {
                const payload = escapeHtml(encodeURIComponent(JSON.stringify(recommendation)));
                const formatted = this.formatRecommendation(recommendation);
                const title = recommendation?.message || recommendation?.suggestion
                    || recommendation?.task_name || recommendation?.operation_name || config.label;
                return `
                    <div class="rec-item nevz-ai-rec-item" data-payload="${payload}"
                        role="button" tabindex="0" aria-label="Открыть рекомендацию: ${escapeHtml(title)}"
                        title="Открыть подробности">${formatted}</div>`;
            }).join('');

            return `
                <section class="nevz-ai-rec-group is-${config.tone}">
                    <button type="button" class="rec-group-header nevz-ai-rec-group-header"
                        data-rec-group-toggle="${groupIndex}" aria-expanded="true" aria-controls="${groupId}">
                        <span class="nevz-ai-rec-group-icon" aria-hidden="true">${config.icon}</span>
                        <span class="nevz-ai-rec-group-title">${escapeHtml(config.label)}</span>
                        <span class="nevz-ai-rec-group-count">${items.length.toLocaleString('ru-RU')}</span>
                        <svg class="rec-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                            stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                            <path d="m6 9 6 6 6-6"/>
                        </svg>
                    </button>
                    <div id="${groupId}" class="rec-group-body nevz-ai-rec-group-body"
                        data-rec-group-panel="${groupIndex}">${itemsHtml}</div>
                </section>`;
        }).join('');

        container.innerHTML = `
            <div class="nevz-ai-recommendations">
                <div class="nevz-ai-recommendations-summary">
                    <strong>${recommendations.length.toLocaleString('ru-RU')}</strong>
                    <span>рекомендаций в ${groups.size.toLocaleString('ru-RU')} группах</span>
                </div>
                <div class="nevz-ai-recommendations-groups">${groupsHtml}</div>
            </div>`;

        container.querySelectorAll('[data-rec-group-toggle]').forEach((button) => {
            button.addEventListener('click', () => {
                const index = button.dataset.recGroupToggle;
                const panel = Array.from(container.querySelectorAll('[data-rec-group-panel]'))
                    .find((element) => element.dataset.recGroupPanel === index);
                if (!panel) return;
                const expanded = button.getAttribute('aria-expanded') === 'true';
                button.setAttribute('aria-expanded', expanded ? 'false' : 'true');
                panel.hidden = expanded;
            });
        });

        const openRecommendation = (element) => {
            try {
                const payload = decodeURIComponent(element.getAttribute('data-payload') || '');
                const recommendation = JSON.parse(payload);
                if (typeof window.showRecommendationDetail === 'function') {
                    window.showRecommendationDetail(recommendation);
                }
            } catch (error) {
                console.warn('Не удалось открыть рекомендацию:', error);
            }
        };
        container.querySelectorAll('.nevz-ai-rec-item').forEach((element) => {
            element.addEventListener('click', () => openRecommendation(element));
            element.addEventListener('keydown', (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    openRecommendation(element);
                }
            });
        });
    }

    renderModelStatus(containerId, status) {
        const container = document.getElementById(containerId);
        if (!container) return;

        const safeText = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const items = [
            {
                key: 'ml_runtime_available',
                errorKey: 'ml_runtime_error',
                label: 'ML Runtime · scikit-learn',
                group: 'Вычислительная среда',
                description: 'Python runtime и библиотеки для обучения и инференса.',
                activeDescription: 'Scikit-learn доступен для обучения и прогнозирования.',
                diagnostics: () => [
                    ['Модуль', status?.has_sklearn === true ? 'scikit-learn доступен' : 'scikit-learn не подтверждён'],
                    ['Состояние Predictor', status?.predictor_available ? 'инициализирован' : 'не инициализирован'],
                    ['Причина', status?.ml_runtime_error || '—']
                ]
            },
            {
                key: 'predictor_available',
                label: 'ML Predictor',
                group: 'Вычислительная среда',
                description: 'Общий модуль подготовки признаков и выполнения ML-прогнозов.',
                activeDescription: 'Predictor инициализирован в текущем AI Engine.',
                diagnostics: () => [
                    ['Число признаков', status?.feature_count ?? '—'],
                    ['Каталог моделей', status?.model_dir || '—'],
                    ['Каталог существует', status?.model_dir_exists == null ? '—' : (status.model_dir_exists ? 'да' : 'нет')]
                ]
            },
            {
                key: 'delay_model_loaded',
                errorKey: 'delay_model_load_error',
                artifactKey: 'delay_artifact_exists',
                label: 'Модель задержек',
                group: 'Модели прогнозирования',
                description: 'Gradient Boosting · оценивает ожидаемое отклонение длительности от плана.',
                activeDescription: 'Артефакт модели задержек загружен и готов к инференсу.',
                diagnostics: () => [
                    ['Артефакт', status?.delay_artifact_exists == null ? '—' : (status.delay_artifact_exists ? 'найден' : 'не найден')],
                    ['Путь', status?.model_dir ? status.model_dir + '/delay_model.joblib' : '—'],
                    ['Обучающих образцов', status?.delay_training_samples ?? '—'],
                    ['Обучена', status?.delay_model_trained_at || '—'],
                    ['Ошибка загрузки', status?.delay_model_load_error || '—'],
                    ['Ошибка метаданных', status?.delay_meta_load_error || '—']
                ]
            },
            {
                key: 'anomaly_model_loaded',
                errorKey: 'anomaly_model_load_error',
                artifactKey: 'anomaly_artifact_exists',
                label: 'Isolation Forest',
                group: 'Модели обнаружения',
                description: 'Поиск статистически нетипичных сочетаний срока, трудозатрат и состава бригады.',
                activeDescription: 'Обученный артефакт Isolation Forest загружен.',
                diagnostics: () => [
                    ['Артефакт', status?.anomaly_artifact_exists == null ? '—' : (status.anomaly_artifact_exists ? 'найден' : 'не найден')],
                    ['Путь', status?.model_dir ? status.model_dir + '/anomaly_model.joblib' : '—'],
                    ['Ошибка загрузки', status?.anomaly_model_load_error || '—']
                ]
            },
            {
                key: 'rule_anomaly_detector_available',
                label: 'Rule Anomaly Detector',
                group: 'Контрольные механизмы',
                description: 'Детерминированные правила отклонений, независимые от ML-артефактов.',
                activeDescription: 'Контроль отклонений по правилам доступен.',
                diagnostics: () => [
                    ['Тип', 'Правила и эвристики'],
                    ['Независимость', 'Не требует обученного ML-артефакта']
                ]
            }
        ];

        if (status?.status_available === false) {
            const reason = safeText(status?.status_error || 'Нет достоверного ответа от /ai/models/status');
            container.innerHTML = `
                <div class="nv-ml-status-unavailable" role="alert">
                    <strong>Не удалось получить реестр моделей</strong>
                    <p>${reason}</p>
                    <small>Ни один компонент не помечен как «не загружен»: backend не вернул статус.</small>
                </div>`;
            const runtimeSummary = document.getElementById('mlRuntimeSummary');
            const modelSummary = document.getElementById('mlModelReadySummary');
            if (runtimeSummary) runtimeSummary.textContent = 'Нет ответа';
            if (modelSummary) modelSummary.textContent = '— / —';
            return;
        }

        const activeCount = items.filter(item => status?.[item.key] === true).length;
        const percent = Math.round((activeCount / items.length) * 100);
        const runtimeSummary = document.getElementById('mlRuntimeSummary');
        const modelSummary = document.getElementById('mlModelReadySummary');
        if (runtimeSummary) {
            runtimeSummary.textContent = status?.ml_runtime_available
                ? (status?.predictor_available ? 'Доступен' : 'Runtime без Predictor')
                : 'Недоступен';
        }
        if (modelSummary) modelSummary.textContent = `${activeCount} / ${items.length}`;

        const cards = items.map((item) => {
            const active = status?.[item.key] === true;
            const loadError = item.errorKey ? String(status?.[item.errorKey] || '').trim() : '';
            const artifactExists = item.artifactKey ? status?.[item.artifactKey] : null;
            let stateLabel = active ? 'РАБОТАЕТ' : 'НЕ ГОТОВА';
            let stateClass = active ? 'is-active' : 'is-idle';
            let description = active ? item.activeDescription : item.description;

            if (!active && artifactExists === false) {
                stateLabel = 'НЕТ ФАЙЛА';
                stateClass = 'is-error';
                description = 'Артефакт модели отсутствует в ожидаемом каталоге.';
            } else if (!active && loadError) {
                stateLabel = 'ОШИБКА ЗАГРУЗКИ';
                stateClass = 'is-error';
                description = `Ошибка чтения артефакта: ${loadError.slice(0, 220)}`;
            } else if (!active && item.key === 'ml_runtime_available' && status?.ml_runtime_error) {
                stateLabel = 'RUNTIME ERROR';
                stateClass = 'is-error';
                description = 'Среда ML не готова. Причина приведена в диагностике.';
            } else if (!active && item.key === 'predictor_available') {
                stateLabel = 'PREDICTOR OFFLINE';
                stateClass = 'is-warning';
                description = 'Общий Predictor не инициализирован.';
            } else if (!active && (item.key === 'delay_model_loaded' || item.key === 'anomaly_model_loaded') && artifactExists === true) {
                stateLabel = 'НЕ ЗАГРУЖЕНА';
                stateClass = 'is-warning';
                description = 'Файл найден, но модель не загружена в память.';
            }

            const diagnosticRows = item.diagnostics().map(([label, value]) => `
                <div class="nv-ml-diagnostic-row"><dt>${safeText(label)}</dt><dd>${safeText(value)}</dd></div>`
            ).join('');
            const iconPaths = {
                ml_runtime_available: '<rect x="4" y="5" width="16" height="14" rx="2"/><path d="M8 9h8M8 13h5M9 2v3M15 2v3M9 19v3M15 19v3"/>',
                predictor_available: '<path d="M12 3a7 7 0 0 0-4 12.75V19h8v-3.25A7 7 0 0 0 12 3Z"/><path d="M9 22h6M9 11l2 2 4-4"/>',
                delay_model_loaded: '<path d="M4 19V5M4 19h16"/><path d="m7 15 3-4 3 2 5-7"/><circle cx="18" cy="6" r="1"/>',
                anomaly_model_loaded: '<path d="M12 3 20 6v5c0 5-3.4 8.5-8 10-4.6-1.5-8-5-8-10V6l8-3Z"/><path d="m9 12 2 2 4-4"/>',
                rule_anomaly_detector_available: '<path d="M8 6h12M8 12h12M8 18h12"/><path d="m3 6 1 1 2-2M3 12l1 1 2-2M3 18l1 1 2-2"/>'
            };
            const iconSvg = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${iconPaths[item.key] || '<circle cx="12" cy="12" r="8"/>'}</svg>`;
            const iconState = active ? 'is-active' : stateClass;
            return `
                <article class="nv-ml-model-card ${stateClass}">
                    <div class="nv-ml-model-card-top">
                        <span class="nv-ml-model-icon ${iconState}">${iconSvg}</span>
                        <div class="nv-ml-model-card-heading">
                            <span class="nv-ml-model-family">${safeText(item.group)}</span>
                            <span class="nv-ml-model-state ${stateClass}"><i></i>${safeText(stateLabel)}</span>
                        </div>
                    </div>
                    <h4>${safeText(item.label)}</h4>
                    <p>${safeText(description)}</p>
                    <div class="nv-ml-model-card-bottom">
                        <code>${safeText(item.key)}</code>
                        <details class="nv-ml-model-details">
                            <summary>Техническая диагностика</summary>
                            <dl>${diagnosticRows}</dl>
                        </details>
                    </div>
                </article>`;
        }).join('');

        container.innerHTML = `
            <div class="nv-ml-registry-summary">
                <div><span class="nv-ml-registry-label">ЗАГРУЖЕНО КОМПОНЕНТОВ</span><strong>${activeCount}<small> / ${items.length}</small></strong></div>
                <div class="nv-ml-registry-progress" role="progressbar" aria-label="Готовность ML-компонентов"
                    aria-valuemin="0" aria-valuemax="${items.length}" aria-valuenow="${activeCount}">
                    <span style="width:${percent}%"></span>
                </div>
                <span>${activeCount === items.length ? 'Все компоненты готовы' : 'Недостающие компоненты показаны с диагностикой'}</span>
            </div>
            <div class="nv-ml-model-grid">${cards}</div>
            <div class="nv-ml-runtime-footnote">
                <span>Каталог артефактов</span><code>${safeText(status?.model_dir || 'Backend не сообщил путь')}</code>
                <span>ML Runtime</span><code>${status?.ml_runtime_available ? 'available' : 'unavailable'}</code>
            </div>`;
    }

    async getQwenStatus() {
        try {
            const response = await fetchWithRetry(`${this.API_BASE}/ai/qwen/status`, { timeout: 6000 }, 1, 0);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            return await response.json();
        } catch (error) {
            return { reachable: false, model_available: false, connection_error: error.message || String(error) };
        }
    }

    renderQwenWorkspaceStatus(status) {
        const state = document.getElementById('mlQwenStatus');
        const model = document.getElementById('mlQwenModel');
        if (!state || !model) return;
        const connected = status?.reachable === true && status?.model_available === true;
        const modelMissing = status?.reachable === true && status?.model_available === false;
        const providerStatusUnknown = status?.reachable === true && status?.model_available == null;
        state.textContent = connected ? 'Подключено · готово к работе'
            : modelMissing ? 'Служба доступна · модель не найдена'
            : providerStatusUnknown ? 'Служба доступна · модель не проверяется провайдером'
            : status?.configured === false ? 'Не настроено' : 'Нет подключения';
        state.dataset.state = connected ? 'success' : (modelMissing || providerStatusUnknown) ? 'warning' : 'error';
        const provider = status?.provider || 'provider';
        const modelName = status?.model || 'модель не указана';
        model.textContent = `${provider} · ${modelName}`;
        model.title = status?.connection_error || status?.setup_hint || '';
    }

    async refreshMLWorkspace() {
        const button = document.getElementById('mlWorkspaceRefreshBtn');
        const engineTile = document.getElementById('mlEngineHealth');
        const updated = document.getElementById('mlWorkspaceUpdated');
        if (button) {
            button.disabled = true;
            button.textContent = 'Обновление…';
        }
        if (engineTile) engineTile.textContent = 'Проверка…';

        try {
            const [engineResult, modelResult, qwenResult] = await Promise.allSettled([
                this.getEngineStatus(),
                this.getModelStatus(),
                this.getQwenStatus()
            ]);
            const engineStatus = engineResult.status === 'fulfilled' ? engineResult.value : null;
            const modelStatus = modelResult.status === 'fulfilled'
                ? modelResult.value
                : { ...this.getDefaultModelStatus(), status_available: false, status_error: String(modelResult.reason || 'Ошибка запроса') };
            const qwenStatus = qwenResult.status === 'fulfilled'
                ? qwenResult.value
                : { reachable: false, configured: false, connection_error: String(qwenResult.reason || 'Ошибка запроса') };
            this.renderQwenWorkspaceStatus(qwenStatus);

            if (engineTile) {
                engineTile.textContent = engineStatus?.status === 'ok' ? 'Доступно' : 'Нет ответа';
                engineTile.dataset.state = engineStatus?.status === 'ok' ? 'success' : 'error';
            }
            this.renderModelStatus('aiModelStatus', modelStatus);

            const sections = await Promise.allSettled([
                this.loadTrainingManager(),
                this.checkDataQuality(),
                this.loadFeatureImportance()
            ]);
            if (updated) {
                const time = new Date();
                updated.textContent = 'Обновлено: ' + time.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
                updated.dataset.state = 'success';
            }
            return { engineStatus, modelStatus, sections };
        } finally {
            if (button) {
                button.disabled = false;
                button.textContent = 'Обновить диагностику';
            }
        }
    }

    async runAnomalyDiagnostics() {
        const host = document.getElementById('mlAnomalyDiagnostics');
        const button = document.getElementById('mlAnomalyScanBtn');
        if (!host) return null;
        const safeText = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        if (button) {
            button.disabled = true;
            button.textContent = 'Проверка…';
        }
        host.innerHTML = '<div class="nv-ml-loading-state">Анализируются активные операции…</div>';
        try {
            const response = await authFetch(`${this.API_BASE}/ai/anomalies/detect`, { method: 'POST' });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
            const anomalies = Array.isArray(payload.anomalies) ? payload.anomalies : [];
            const checked = Number(payload.checked) || 0;
            const rows = anomalies.map((item) => `
                <article class="nv-ml-anomaly-row">
                    <div><strong>${safeText(item.op_number || item.task_id)}</strong><span>${safeText(item.name || 'Операция без названия')}</span></div>
                    <p>${safeText(item.message || 'Нетипичное сочетание признаков')}</p>
                    <small>Schedule ratio: ${safeText(item.schedule_ratio)} · Labor intensity: ${safeText(item.labor_intensity)} · Score: ${safeText(item.anomaly_score)}</small>
                </article>`
            ).join('');
            host.innerHTML = `
                <div class="nv-ml-anomaly-summary">
                    <div><span>Проверено</span><strong>${checked.toLocaleString('ru-RU')}</strong></div>
                    <div><span>Аномалий</span><strong>${anomalies.length.toLocaleString('ru-RU')}</strong></div>
                    <p>${safeText(payload.message || 'Проверка завершена.')}${checked > 0 && checked < 10 ? ' Малая выборка: результат предварительный.' : ''}</p>
                </div>
                <div class="nv-ml-anomaly-list">${rows || '<div class="nv-ml-empty-state">Аномалии не обнаружены в проверенной выборке.</div>'}</div>
                <small class="nv-ml-disclaimer">Isolation Forest не является классификатором с размеченными целями: список выбросов требует проверки специалистом и сам по себе не доказывает ошибку операции.</small>`;
            return payload;
        } catch (error) {
            host.innerHTML = `<div class="nv-ml-status-unavailable" role="alert"><strong>Диагностика не выполнена</strong><p>${safeText(error.message || error)}</p></div>`;
            return { success: false, error: error.message || String(error) };
        } finally {
            if (button) {
                button.disabled = false;
                button.textContent = 'Проверить операции';
            }
        }
    }

    setAiConfigStatus(element, message, state = 'idle') {
        if (!element) return;
        element.textContent = String(message ?? '');
        element.dataset.state = ['idle', 'loading', 'success', 'warning', 'error'].includes(state) ? state : 'idle';
    }

    async initScenarioWorkspace() {
        const panel = document.getElementById('ai-scenario');
        if (!panel || panel.dataset.initialized === 'true') return;
        panel.dataset.initialized = 'true';

        const brigadeSelect = document.getElementById('aiScenarioBrigade');
        if (brigadeSelect) {
            const brigades = (typeof AdminState !== 'undefined' && Array.isArray(AdminState.brigades))
                ? AdminState.brigades : [];
            brigadeSelect.innerHTML = '<option value="">Не отключать бригаду</option>' +
                brigades.map((brigade) => {
                    const id = String(brigade.id ?? '');
                    const name = String(brigade.name || ('Бригада №' + id));
                    return `<option value="${id.replace(/[&<>"']/g, '')}">${name.replace(/[&<>"']/g, '')}</option>`;
                }).join('');
        }

        document.getElementById('aiScenarioTemplate')?.addEventListener('change', (event) => {
            const template = this.scenarioTemplates.find((item) => item.name === event.target.value);
            if (!template) return;
            const name = document.getElementById('aiScenarioName');
            const description = document.getElementById('aiScenarioDescription');
            const operationId = document.getElementById('aiScenarioOperationId');
            const extraDays = document.getElementById('aiScenarioExtraDays');
            const multiplier = document.getElementById('aiScenarioDurationMultiplier');
            if (name) name.value = template.name || '';
            if (description) description.value = template.description || '';
            const delay = Object.entries(template.task_delays || {})[0];
            const durationChange = Object.entries(template.duration_multipliers || {})[0];
            if (delay) {
                if (operationId) operationId.value = delay[0];
                if (extraDays) extraDays.value = delay[1];
            } else if (extraDays) extraDays.value = '';
            if (durationChange) {
                if (operationId) operationId.value = durationChange[0];
                if (multiplier) multiplier.value = durationChange[1];
            } else if (multiplier) multiplier.value = '1';
            if (brigadeSelect && Array.isArray(template.disabled_brigades) && template.disabled_brigades.length) {
                brigadeSelect.value = String(template.disabled_brigades[0]);
            } else if (brigadeSelect) {
                brigadeSelect.value = '';
            }
        });

        document.getElementById('aiScenarioAddBtn')?.addEventListener('click', () => this.addScenarioVariant());
        document.getElementById('aiScenarioRunBtn')?.addEventListener('click', () => this.runScenarioComparison());
        document.getElementById('aiScenarioQueue')?.addEventListener('click', (event) => {
            const remove = event.target.closest('[data-ai-scenario-remove]');
            if (!remove) return;
            const index = Number(remove.dataset.aiScenarioRemove);
            if (Number.isInteger(index)) {
                this.scenarioQueue.splice(index, 1);
                this.renderScenarioQueue();
            }
        });

        this.renderScenarioQueue();
        await this.loadScenarioTemplates();
    }

    async loadScenarioTemplates() {
        const select = document.getElementById('aiScenarioTemplate');
        const status = document.getElementById('aiScenarioStatus');
        if (!select) return [];
        try {
            const response = await authFetch(`${this.API_BASE}/ai/scenarios/templates`);
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
            this.scenarioTemplates = Array.isArray(payload.templates) ? payload.templates : [];
            const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
                '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
            }[char]));
            select.innerHTML = '<option value="">Выберите тип сценария…</option>' +
                this.scenarioTemplates.map((template) =>
                    `<option value="${escapeHtml(template.name)}">${escapeHtml(template.name)}</option>`
                ).join('');
            if (status) {
                status.textContent = `Загружено шаблонов: ${this.scenarioTemplates.length}. Сценарии запускаются на копии текущего плана.`;
                status.dataset.state = 'success';
            }
            return this.scenarioTemplates;
        } catch (error) {
            if (status) {
                status.textContent = 'Шаблоны сценариев недоступны: ' + (error.message || error);
                status.dataset.state = 'error';
            }
            return [];
        }
    }

    addScenarioVariant() {
        if (this.scenarioQueue.length >= 4) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Можно сравнить не более четырёх вариантов за один запуск.', 'warning');
            return false;
        }

        const templateName = document.getElementById('aiScenarioTemplate')?.value || '';
        const template = this.scenarioTemplates.find((item) => item.name === templateName) || {};
        const name = (document.getElementById('aiScenarioName')?.value || template.name || '').trim();
        const description = (document.getElementById('aiScenarioDescription')?.value || template.description || '').trim();
        const rawOperationId = (document.getElementById('aiScenarioOperationId')?.value || '').trim();
        // build_ai_plan_from_db assigns task IDs as T<op_number>.
        const operationId = rawOperationId
            ? ('T' + rawOperationId.replace(/^T/i, ''))
            : '';
        const extraDays = Number(document.getElementById('aiScenarioExtraDays')?.value || 0);
        const multiplier = Number(document.getElementById('aiScenarioDurationMultiplier')?.value || 1);
        const brigadeId = document.getElementById('aiScenarioBrigade')?.value || '';

        if (!name) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Укажите название варианта.', 'warning');
            return false;
        }
        if (operationId && !/^[A-Za-z0-9_-]{1,80}$/.test(operationId)) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Номер операции должен содержать только буквы, цифры, дефис или подчёркивание.', 'warning');
            return false;
        }
        if (extraDays < 0 || !Number.isFinite(extraDays)) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Задержка не может быть отрицательной.', 'warning');
            return false;
        }
        if (!Number.isFinite(multiplier) || multiplier <= 0 || multiplier > 10) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Множитель длительности должен быть больше 0 и не выше 10.', 'warning');
            return false;
        }
        if ((extraDays > 0 || multiplier !== 1) && !operationId) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Для задержки или изменения длительности укажите номер операции.', 'warning');
            return false;
        }

        const taskDelays = { ...(template.task_delays || {}) };
        const durationMultipliers = { ...(template.duration_multipliers || {}) };
        if (operationId && extraDays > 0) taskDelays[operationId] = extraDays;
        if (operationId && multiplier !== 1) durationMultipliers[operationId] = multiplier;
        const disabledBrigades = new Set((template.disabled_brigades || []).map(String));
        if (brigadeId) disabledBrigades.add(String(brigadeId));

        if (!Object.keys(taskDelays).length && !Object.keys(durationMultipliers).length && !disabledBrigades.size) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Добавьте задержку, множитель длительности или отключённую бригаду.', 'warning');
            return false;
        }

        this.scenarioQueue.push({
            name,
            description,
            task_delays: taskDelays,
            duration_multipliers: durationMultipliers,
            disabled_brigades: [...disabledBrigades],
        });
        this.renderScenarioQueue();

        const extraInput = document.getElementById('aiScenarioExtraDays');
        const multiplierInput = document.getElementById('aiScenarioDurationMultiplier');
        const brigadeSelect = document.getElementById('aiScenarioBrigade');
        if (extraInput) extraInput.value = '';
        if (multiplierInput) multiplierInput.value = '1';
        if (brigadeSelect) brigadeSelect.value = '';
        const status = document.getElementById('aiScenarioStatus');
        if (status) {
            status.textContent = `Вариант добавлен. В очереди: ${this.scenarioQueue.length}/4.`;
            status.dataset.state = 'success';
        }
        return true;
    }

    renderScenarioQueue() {
        const host = document.getElementById('aiScenarioQueue');
        const runButton = document.getElementById('aiScenarioRunBtn');
        if (!host) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        if (!this.scenarioQueue.length) {
            host.innerHTML = '<div class="nevz-ai-scenario-empty">Очередь пуста. Добавьте один или несколько вариантов для сравнения.</div>';
        } else {
            host.innerHTML = this.scenarioQueue.map((scenario, index) => {
                const effects = [];
                Object.entries(scenario.task_delays || {}).forEach(([id, days]) => effects.push(`Операция #${id}: +${days} дн.`));
                Object.entries(scenario.duration_multipliers || {}).forEach(([id, value]) => effects.push(`Операция #${id}: ×${value}`));
                (scenario.disabled_brigades || []).forEach((id) => effects.push(`Бригада #${id}: недоступна`));
                return `
                    <article class="nevz-ai-scenario-queue-item">
                        <div><strong>${escapeHtml(scenario.name)}</strong><span>${escapeHtml(effects.join(' · '))}</span></div>
                        <button type="button" class="btn btn-ghost btn-sm" data-ai-scenario-remove="${index}" aria-label="Удалить вариант">Удалить</button>
                    </article>`;
            }).join('');
        }
        if (runButton) runButton.disabled = this.scenarioRunInProgress || !this.scenarioQueue.length;
    }

    async runScenarioComparison() {
        if (this.scenarioRunInProgress) return null;
        if (!this.scenarioQueue.length) {
            if (typeof showNotification === 'function') showNotification('Сценарии', 'Сначала добавьте хотя бы один вариант.', 'warning');
            return null;
        }
        this.scenarioRunInProgress = true;
        const runButton = document.getElementById('aiScenarioRunBtn');
        const status = document.getElementById('aiScenarioStatus');
        const resultsHost = document.getElementById('aiScenarioResults');
        if (runButton) runButton.disabled = true;
        if (resultsHost) resultsHost.innerHTML = '<div class="nevz-ai-scenario-loading" role="status">Строим базовый план и рассчитываем варианты на одинаковом наборе операций…</div>';
        if (status) {
            status.textContent = 'Выполняется сценарная симуляция…';
            status.dataset.state = 'loading';
        }
        try {
            const horizonValue = Number(document.getElementById('aiScenarioHorizonDays')?.value || 30);
            const horizonDays = Math.min(90, Math.max(1, Number.isFinite(horizonValue) ? Math.round(horizonValue) : 30));
            const response = await authFetch(`${this.API_BASE}/ai/scenarios/run-multiple-from-db`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ scenarios: this.scenarioQueue, horizon_days: horizonDays })
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok || payload.success === false) {
                throw new Error(payload.detail || payload.message || `HTTP ${response.status}`);
            }
            this.scenarioResults = payload;
            this.renderScenarioResults(payload);
            if (status) {
                const windowInfo = payload.scenario_window || {};
                const limitedLabel = windowInfo.limited ? ' · выборка ограничена до 600 задач' : '';
                status.textContent = `Сравнение завершено: ${(payload.results || []).length} вариантов · ${Number(payload.base_plan_task_count) || 0} незавершённых задач · горизонт ${horizonDays} дн.${limitedLabel}.`;
                status.dataset.state = 'success';
            }
            return payload;
        } catch (error) {
            if (resultsHost) resultsHost.innerHTML = `<div class="nevz-ai-scenario-empty is-error" role="alert">${String(error.message || error).replace(/[&<>"']/g, '')}</div>`;
            if (status) {
                status.textContent = 'Сценарная симуляция не выполнена: ' + (error.message || error);
                status.dataset.state = 'error';
            }
            return { success: false, error: String(error) };
        } finally {
            this.scenarioRunInProgress = false;
            this.renderScenarioQueue();
        }
    }

    renderScenarioResults(payload) {
        const host = document.getElementById('aiScenarioResults');
        if (!host) return;
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const format = (value) => Number.isFinite(Number(value))
            ? Number(value).toLocaleString('ru-RU', { maximumFractionDigits: 2 })
            : '—';
        const label = {
            none: 'Нет влияния', low: 'Низкое', medium: 'Среднее',
            high: 'Высокое', critical: 'Критическое'
        };
        const results = Array.isArray(payload.results) ? payload.results : [];
        if (!results.length) {
            host.innerHTML = '<div class="nevz-ai-scenario-empty">Модуль не вернул результатов. Проверьте параметры сценариев.</div>';
            return;
        }
        const rows = results.map((item, index) => {
            const comparison = item.comparison || {};
            const recommendations = Array.isArray(item.recommendations) ? item.recommendations : [];
            const affected = Array.isArray(item.affected_tasks) ? item.affected_tasks : [];
            const reassigned = Array.isArray(item.reassigned_tasks) ? item.reassigned_tasks : [];
            const details = [
                ...affected.map((task) => `Операция #${task.task_id}: ${format(task.old_duration)} → ${format(task.new_duration)} дн.`),
                ...reassigned.map((task) => `Бригада для #${task.task_id}: ${task.from_brigade} → ${task.to_brigade}`)
            ];
            const recommendationHtml = recommendations.map((rec) =>
                `<li><strong>${escapeHtml(rec.severity || 'info')}</strong> · ${escapeHtml(rec.message || '')}<br><span>${escapeHtml(rec.suggestion || '')}</span></li>`
            ).join('');
            return `
                <article class="nevz-ai-scenario-result">
                    <div class="nevz-ai-scenario-result-head">
                        <div><span class="nevz-ai-scenario-index">ВАРИАНТ ${index + 1}</span><h4>${escapeHtml(item.name || 'Сценарий')}</h4></div>
                        <span class="nevz-ai-scenario-impact is-${escapeHtml(item.impact_level || (item.error ? 'error' : 'none'))}">${escapeHtml(label[item.impact_level] || (item.error ? 'Ошибка' : 'Без влияния'))}</span>
                    </div>
                    ${item.error ? `<p class="nevz-ai-scenario-error">${escapeHtml(item.error)}</p>` : `
                        <div class="nevz-ai-scenario-metrics">
                            <div><span>Было</span><strong>${format(comparison.original_duration_days)} дн.</strong></div>
                            <div><span>Стало</span><strong>${format(comparison.new_duration_days)} дн.</strong></div>
                            <div><span>Сдвиг срока</span><strong>${Number(comparison.delay_days) > 0 ? '+' : ''}${format(comparison.delay_days)} дн.</strong></div>
                            <div><span>Критический путь</span><strong>${comparison.critical_path_changed ? 'Изменился' : 'Без изменений'}</strong></div>
                        </div>
                        <p class="nevz-ai-scenario-detail">${escapeHtml(details.join(' · ') || 'Нет отдельных переназначений или изменённых операций.')}</p>
                        ${recommendationHtml ? `<details class="nevz-ai-scenario-recommendations"><summary>Рекомендации (${recommendations.length})</summary><ul>${recommendationHtml}</ul></details>` : ''}
                    `}
                </article>`;
        }).join('');
        const successful = results.filter((item) => !item.error);
        host.innerHTML = `
            <div class="nevz-ai-scenario-results-summary">
                <strong>Результаты сценарного анализа</strong>
                <span>${successful.length} из ${results.length} вариантов рассчитано · ${Number(payload.base_plan_task_count) || 0} незавершённых операций · горизонт ${Number(payload.scenario_window?.horizon_days) || 30} дн.${payload.scenario_window?.limited ? ' · ограничение до 600 задач' : ''}</span>
            </div>
            <div class="nevz-ai-scenario-results-grid">${rows}</div>
            <p class="nevz-ai-scenario-safety">Предварительная симуляция на копии плана. Исходные операции, назначения и производственная БД не изменялись.</p>`;
    }

    async loadProductionPostsDraft() {
        const statusEl = document.getElementById('productionPostsStatus');
        const editor = document.getElementById('productionPostsDraft');
        const resultEl = document.getElementById('productionPostsValidationResult');
        if (!statusEl || !editor || !resultEl) return;

        this.setAiConfigStatus(statusEl, 'Загрузка конфигурации…', 'loading');
        resultEl.textContent = '';
        resultEl.hidden = true;
        try {
            const response = await authFetch(`${this.API_BASE}/ai/posts`);
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
            const posts = Array.isArray(payload.posts) ? payload.posts : [];
            editor.value = JSON.stringify(posts, null, 2);
            this.setAiConfigStatus(statusEl, `Загружено постов: ${posts.length}. Это локальный черновик.`, 'success');
        } catch (error) {
            this.setAiConfigStatus(statusEl, 'Не удалось загрузить конфигурацию', 'error');
            resultEl.textContent = error.message || String(error);
            resultEl.hidden = false;
        }
    }

    async validateProductionPostsDraft() {
        const statusEl = document.getElementById('productionPostsStatus');
        const editor = document.getElementById('productionPostsDraft');
        const resultEl = document.getElementById('productionPostsValidationResult');
        if (!statusEl || !editor || !resultEl) return;

        resultEl.textContent = '';
        resultEl.hidden = true;
        let posts;
        try {
            posts = JSON.parse(editor.value);
        } catch (error) {
            this.setAiConfigStatus(statusEl, 'Некорректный JSON', 'error');
            resultEl.textContent = error.message || String(error);
            resultEl.hidden = false;
            return;
        }
        if (!Array.isArray(posts) || posts.length !== 6) {
            this.setAiConfigStatus(statusEl, 'Нужно передать ровно шесть постов', 'warning');
            return;
        }

        this.setAiConfigStatus(statusEl, 'Проверка конфигурации…', 'loading');
        try {
            const response = await authFetch(`${this.API_BASE}/ai/posts/validate`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ posts })
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);

            if (Array.isArray(payload.posts)) editor.value = JSON.stringify(payload.posts, null, 2);
            this.setAiConfigStatus(statusEl, 'Конфигурация корректна. Изменения не сохранены.', 'success');
            resultEl.textContent = JSON.stringify({ count: payload.count, persisted: payload.persisted }, null, 2);
            resultEl.hidden = false;
        } catch (error) {
            this.setAiConfigStatus(statusEl, 'Конфигурация не прошла проверку', 'error');
            resultEl.textContent = error.message || String(error);
            resultEl.hidden = false;
        }
    }

    async previewProductionCalendar() {
        const statusEl = document.getElementById('productionCalendarStatus');
        const resultEl = document.getElementById('productionCalendarResult');
        const intervalsEl = document.getElementById('productionCalendarIntervals');
        const startEl = document.getElementById('productionCalendarStart');
        const durationEl = document.getElementById('productionCalendarDuration');
        if (!statusEl || !resultEl || !intervalsEl || !startEl || !durationEl) {
            console.warn('[AI Calendar] Элементы предварительного расчёта не найдены');
            return;
        }

        resultEl.textContent = '';
        resultEl.classList.remove('is-visible', 'is-error');
        let intervals;
        try {
            intervals = JSON.parse(intervalsEl.value);
        } catch (error) {
            this.setAiConfigStatus(statusEl, 'Ошибка: проверьте JSON интервалов', 'error');
            resultEl.textContent = error.message || String(error);
            resultEl.classList.add('is-visible', 'is-error');
            return;
        }
        if (!Array.isArray(intervals) || intervals.length === 0) {
            this.setAiConfigStatus(statusEl, 'Укажите хотя бы один рабочий интервал', 'warning');
            return;
        }

        const start = startEl.value;
        const durationHours = Number(durationEl.value);
        if (!start || !Number.isFinite(durationHours) || durationHours <= 0) {
            this.setAiConfigStatus(statusEl, 'Укажите начало и положительную длительность', 'warning');
            return;
        }

        this.setAiConfigStatus(statusEl, 'Проверка календаря…', 'loading');
        try {
            const response = await authFetch(`${this.API_BASE}/ai/calendar/preview`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ intervals, start, duration_hours: durationHours })
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);

            this.setAiConfigStatus(statusEl, 'Календарь корректен', 'success');
            resultEl.textContent = [
                `Начало: ${payload.start ?? '—'}`,
                `Завершение: ${payload.finish ?? '—'}`,
                `Рабочая длительность: ${payload.working_hours_in_calendar ?? '—'} ч`,
                'Результат предварительный: календарь не сохранён и не подключён к планировщику.'
            ].join(' · ');
            resultEl.classList.add('is-visible');
        } catch (error) {
            this.setAiConfigStatus(statusEl, 'Проверка не выполнена', 'error');
            resultEl.textContent = error.message || 'Не удалось проверить календарь';
            resultEl.classList.add('is-visible', 'is-error');
        }
    }

    async loadFeatureImportance() {
        try {
            const res = await authFetch(`${this.API_BASE}/ai/explain/feature-importance`, {
                signal: AbortSignal.timeout(8000)
            });
            if (!res.ok) {
                const t = await res.text().catch(() => '');
                console.warn('[AI] explain HTTP', res.status, t);
                this.renderFeatureImportance('aiExplainPanel', {
                    available: false,
                    message: `API ${res.status}. Нужен endpoint /ai/explain/feature-importance и обучение модели.`
                });
                return null;
            }
            const data = await res.json();
            console.log('[AI] explain payload', data);
            this.lastExplanation = data;
            this.renderFeatureImportance('aiExplainPanel', data);
            return data;
        } catch (e) {
            console.warn('loadFeatureImportance', e);
            this.renderFeatureImportance('aiExplainPanel', {
                available: false,
                message: e.message || 'Не удалось загрузить объяснимость'
            });
            return null;
        }
    }

    renderFeatureImportance(containerId, explanation) {
        const el = document.getElementById(containerId);
        if (!el) {
            console.warn('[AI] feature importance host not found:', containerId);
            return;
        }
        const escapeHtml = (value) => String(value ?? '—').replace(/[&<>"']/g, (char) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
        const features = Array.isArray(explanation?.features)
            ? explanation.features
            : Array.isArray(explanation?.feature_importances) ? explanation.feature_importances : [];
        const available = explanation?.available !== false && features.length > 0;
        if (!available) {
            el.innerHTML = `<div class="nevz-ai-empty-state">${escapeHtml(
                explanation?.message || explanation?.detail
                || 'Обучите модель задержек — здесь появится важность признаков.'
            )}</div>`;
            return;
        }
        const normalized = features.map((feature) => {
            const rawValue = Number(feature.pct ?? (feature.importance || 0) * 100);
            const percentage = Number.isFinite(rawValue) ? Math.max(0, Math.min(100, rawValue)) : 0;
            return { label: feature.label || feature.feature || 'Признак', percentage };
        }).sort((a,b) => b.percentage-a.percentage);
        const maxPercentage = Math.max(...normalized.map((item) => item.percentage), 1);
        const rows = normalized.map((item) => {
            const width = Math.max(0, Math.min(100, item.percentage / maxPercentage * 100));
            return `
                <div class="nevz-ai-feature-row">
                    <div class="nevz-ai-feature-label">
                        <span>${escapeHtml(item.label)}</span>
                        <b>${item.percentage.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%</b>
                    </div>
                    <div class="nevz-ai-feature-track" role="progressbar" aria-label="${escapeHtml(item.label)}"
                        aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(item.percentage)}">
                        <span style="width:${width.toFixed(1)}%"></span>
                    </div>
                </div>`;
        }).join('');
        el.innerHTML = `
            <div class="nevz-ai-feature-importance">
                <div class="nevz-ai-feature-summary">
                    <span>${escapeHtml(explanation.summary_ru || 'Вклад признаков в прогноз задержки (feature_importances_).')}</span>
                    <div><span>R²</span><strong>${escapeHtml(explanation.r2_train)}</strong><span>Выборка</span><strong>${escapeHtml(explanation.samples)}</strong></div>
                </div>
                <div class="nevz-ai-feature-list">${rows}</div>
                <p>Проценты показывают глобальную важность признаков модели, а не точный вклад каждого признака в отдельный прогноз.</p>
            </div>`;
    }


}