/* Operations summary chips from table rows / AdminState if available */
(function () {
  'use strict';

  function countFromTable() {
    const body = document.getElementById('operationsTableBody');
    if (!body) return null;
    const rows = Array.from(body.querySelectorAll('tr')).filter((tr) => tr.querySelectorAll('td').length > 3);
    if (!rows.length) return null;
    const stats = { total: rows.length, done: 0, active: 0, pending: 0, blocked: 0 };
    rows.forEach((tr) => {
      const text = (tr.textContent || '').toLowerCase();
      if (/завершен|completed|выполнено/.test(text)) stats.done += 1;
      else if (/в работе|in_progress|выполняется/.test(text)) stats.active += 1;
      else if (/блок|blocked|приостанов/.test(text)) stats.blocked += 1;
      else stats.pending += 1;
    });
    return stats;
  }

  function countFromState() {
    try {
      // Весь список операций, а не 25 строк текущей страницы.
      const ops = window.allOperationsCache;
      if (!Array.isArray(ops) || !ops.length) return null;
      const stats = { total: ops.length, done: 0, active: 0, pending: 0, blocked: 0 };
      ops.forEach((op) => {
        const s = String(op.status || '').toLowerCase();
        if (s === 'completed' || s === 'done') stats.done += 1;
        else if (s === 'in_progress' || s === 'active') stats.active += 1;
        else if (s === 'blocked') stats.blocked += 1;
        else stats.pending += 1;
      });
      return stats;
    } catch (e) {
      return null;
    }
  }

  function apply(stats) {
    if (!stats) return;
    const map = {
      opsChipTotal: stats.total,
      opsChipDone: stats.done,
      opsChipActive: stats.active,
      opsChipPending: stats.pending,
      opsChipBlocked: stats.blocked
    };
    Object.keys(map).forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.textContent = String(map[id]);
    });
  }

  function refresh() {
    apply(countFromState() || countFromTable());
  }

  function boot() {
    refresh();
    const body = document.getElementById('operationsTableBody');
    if (body) {
      new MutationObserver(refresh).observe(body, { childList: true, subtree: true });
    }
    setInterval(refresh, 2500);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
