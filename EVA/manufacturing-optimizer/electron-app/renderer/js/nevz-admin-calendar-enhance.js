/* Visual timeline bars + week axis for calendar (design only) */
(function () {
  'use strict';

  function toMin(v) {
    if (!v || !String(v).includes(':')) return null;
    const [h, m] = String(v).split(':').map(Number);
    if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
    return h * 60 + m;
  }

  function ensureWeekChrome(root) {
    const panel = root.closest('.calendar-week-panel') || root.parentElement;
    if (!panel) return;
    const body = panel.querySelector('.calendar-panel-body') || panel;
    if (body.querySelector('.nv-cal-week-toolbar')) return;

    const toolbar = document.createElement('div');
    toolbar.className = 'nv-cal-week-toolbar';
    toolbar.innerHTML =
      '<div class="nv-cal-week-tabs">' +
        '<button type="button" class="nv-cal-week-tab is-active" data-nv-cal-tab="shifts">Смены</button>' +
        '<button type="button" class="nv-cal-week-tab" data-nv-cal-tab="breaks">Правила прерывания</button>' +
      '</div>' +
      '<div class="nv-cal-axis-wrap">' +
        '<div class="nv-cal-axis">' +
          '<span>00:00</span><span>02:00</span><span>04:00</span><span>06:00</span>' +
          '<span>08:00</span><span>10:00</span><span>12:00</span><span>14:00</span>' +
          '<span>16:00</span><span>18:00</span><span>20:00</span><span>22:00</span><span>24:00</span>' +
        '</div>' +
        '<div class="nv-cal-axis-bar" aria-hidden="true"></div>' +
      '</div>';

    body.insertBefore(toolbar, root);

    toolbar.querySelectorAll('.nv-cal-week-tab').forEach((btn) => {
      btn.addEventListener('click', () => {
        toolbar.querySelectorAll('.nv-cal-week-tab').forEach((b) => b.classList.remove('is-active'));
        btn.classList.add('is-active');
      });
    });
  }

  function enhance() {
    const root = document.getElementById('calendarWeekEditor');
    if (!root) return;
    ensureWeekChrome(root);

    root.querySelectorAll('.calendar-shift-card').forEach((card) => {
      const old = card.querySelector('.nv-cal-tl');
      if (old) old.remove();

      const start = card.querySelector('[data-field="start"]')?.value
        || card.querySelector('input[type="time"]')?.value;
      const endInputs = card.querySelectorAll('[data-field="end"], input[type="time"]');
      let end = card.querySelector('[data-field="end"]')?.value;
      if (!end && endInputs.length > 1) end = endInputs[1].value;

      // try text content like 06:00 – 23:59
      if (start == null || end == null) {
        const txt = card.textContent || '';
        const m = txt.match(/(\d{1,2}:\d{2})\s*[–\-—]\s*(\d{1,2}:\d{2})/);
        if (m) {
          var s2 = toMin(m[1]);
          var e2 = toMin(m[2]);
        }
      }

      let s = toMin(start);
      let e = toMin(end);
      if (s == null || e == null) {
        const txt = card.textContent || '';
        const m = txt.match(/(\d{1,2}:\d{2})\s*[–\-—]\s*(\d{1,2}:\d{2})/);
        if (m) {
          s = toMin(m[1]);
          e = toMin(m[2]);
        }
      }
      if (s == null || e == null) return;
      if (e <= s) e += 24 * 60;
      const day = 24 * 60;
      const tl = document.createElement('div');
      tl.className = 'nv-cal-tl';
      const fill = document.createElement('div');
      fill.className = 'nv-cal-tl-fill';
      fill.style.left = (s / day) * 100 + '%';
      fill.style.width = Math.max(((e - s) / day) * 100, 0.5) + '%';
      tl.appendChild(fill);

      card.querySelectorAll('.calendar-break-row').forEach((row) => {
        const bs = toMin(row.querySelector('[data-field="break-start"]')?.value);
        const be = toMin(row.querySelector('[data-field="break-end"]')?.value);
        if (bs == null || be == null) return;
        const b = document.createElement('div');
        b.className = 'nv-cal-tl-break';
        let be2 = be;
        if (be2 < bs) be2 += day;
        b.style.left = (bs / day) * 100 + '%';
        b.style.width = Math.max(((be2 - bs) / day) * 100, 0.3) + '%';
        tl.appendChild(b);
      });

      card.appendChild(tl);
    });
  }

  function boot() {
    const root = document.getElementById('calendarWeekEditor');
    if (!root) {
      setTimeout(boot, 400);
      return;
    }
    const obs = new MutationObserver(() => enhance());
    obs.observe(root, { childList: true, subtree: true });
    root.addEventListener('change', enhance, true);
    root.addEventListener('input', enhance, true);
    enhance();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
