/* Visual timeline bars under calendar shifts (design only) */
(function () {
  function toMin(v) {
    if (!v || !String(v).includes(':')) return null;
    const [h, m] = String(v).split(':').map(Number);
    if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
    return h * 60 + m;
  }
  function enhance() {
    document.querySelectorAll('#calendarWeekEditor .calendar-shift-card').forEach(card => {
      if (card.querySelector('.nv-cal-tl')) card.querySelector('.nv-cal-tl').remove();
      const start = card.querySelector('[data-field="start"]')?.value;
      const end = card.querySelector('[data-field="end"]')?.value;
      const s = toMin(start);
      let e = toMin(end);
      if (s == null || e == null) return;
      if (e <= s) e += 24 * 60;
      const day = 24 * 60;
      const left = (s / day) * 100;
      const width = ((e - s) / day) * 100;
      const tl = document.createElement('div');
      tl.className = 'nv-cal-tl';
      const fill = document.createElement('div');
      fill.className = 'nv-cal-tl-fill';
      fill.style.left = left + '%';
      fill.style.width = Math.max(width, 0.5) + '%';
      tl.appendChild(fill);
      card.querySelectorAll('.calendar-break-row').forEach(row => {
        const bs = toMin(row.querySelector('[data-field="break-start"]')?.value);
        const be = toMin(row.querySelector('[data-field="break-end"]')?.value);
        if (bs == null || be == null) return;
        const b = document.createElement('div');
        b.className = 'nv-cal-tl-break';
        b.style.left = (bs / day) * 100 + '%';
        b.style.width = Math.max(((be - bs + (be < bs ? day : 0)) / day) * 100, 0.3) + '%';
        tl.appendChild(b);
      });
      card.appendChild(tl);
    });
  }
  const obs = new MutationObserver(() => enhance());
  function boot() {
    const root = document.getElementById('calendarWeekEditor');
    if (!root) { setTimeout(boot, 400); return; }
    obs.observe(root, { childList: true, subtree: true });
    enhance();
    root.addEventListener('change', enhance, true);
    root.addEventListener('input', enhance, true);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
