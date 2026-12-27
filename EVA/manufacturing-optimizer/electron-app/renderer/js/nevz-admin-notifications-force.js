/* Force compact notifications regardless of admin-main styles */
(function () {
  function styleBox(box) {
    if (!box) return;
    Object.assign(box.style, {
      position: 'fixed', top: '16px', right: '16px', left: 'auto', bottom: 'auto',
      width: 'auto', maxWidth: '380px', zIndex: '10000',
      display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '10px',
      pointerEvents: 'none'
    });
  }
  function styleNote(n, type) {
    Object.assign(n.style, {
      width: '360px', maxWidth: 'min(360px, calc(100vw - 32px))', minWidth: '280px',
      boxSizing: 'border-box', pointerEvents: 'auto',
      display: 'flex', alignItems: 'flex-start', gap: '10px',
      padding: '12px 14px', borderRadius: '12px',
      background: '#fff', color: '#0f172a', fontSize: '13px', lineHeight: '1.4',
      boxShadow: '0 10px 28px rgba(15,23,42,.15)',
      borderLeft: type === 'warning' ? '4px solid #f59e0b'
                : type === 'error' ? '4px solid #ef4444'
                : type === 'success' ? '4px solid #10b981'
                : '4px solid #3b82f6',
      marginLeft: 'auto', alignSelf: 'flex-end', flex: '0 0 auto'
    });
  }
  function ensureBox() {
    var box = document.getElementById('notificationsContainer');
    if (!box) {
      box = document.createElement('div');
      box.id = 'notificationsContainer';
      box.className = 'notifications-container';
      document.body.appendChild(box);
    }
    styleBox(box);
    return box;
  }
  function compactShow(title, msg, type) {
    type = type || 'info';
    var box = ensureBox();
    var n = document.createElement('div');
    n.className = 'notification ' + type + ' notification-' + type;
    styleNote(n, type);
    var esc = function (s) {
      return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
        return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
      });
    };
    n.innerHTML =
      '<div style="flex:1;min-width:0;overflow:hidden">' +
        '<div style="font-weight:700;margin-bottom:2px">' + esc(title) + '</div>' +
        '<div style="color:#64748b;word-break:break-word;max-height:4.8em;overflow:auto">' + esc(msg) + '</div>' +
      '</div>' +
      '<button type="button" aria-label="Close" style="border:0;background:transparent;cursor:pointer;font-size:18px;color:#94a3b8;line-height:1">&times;</button>';
    n.querySelector('button').onclick = function () { n.remove(); };
    box.appendChild(n);
    setTimeout(function () { n.remove(); }, 5000);
    return n;
  }

  function install() {
    if (!document.getElementById('nevzNotifForceStyle')) {
      var st = document.createElement('style');
      st.id = 'nevzNotifForceStyle';
      st.textContent =
        '#notificationsContainer,.notifications-container{position:fixed!important;top:16px!important;right:16px!important;left:auto!important;width:auto!important;max-width:380px!important;z-index:10000!important;display:flex!important;flex-direction:column!important;align-items:flex-end!important;pointer-events:none!important}' +
        '#notificationsContainer .notification,.notifications-container .notification,.notification{width:360px!important;max-width:min(360px,calc(100vw - 32px))!important;min-width:280px!important;box-sizing:border-box!important;pointer-events:auto!important;flex:0 0 auto!important;align-self:flex-end!important;margin-left:auto!important}';
      document.head.appendChild(st);
    }
    ensureBox();
    window.showNotification = compactShow;
    var box = ensureBox();
    if (!box._nevzObs) {
      box._nevzObs = true;
      new MutationObserver(function (muts) {
        muts.forEach(function (m) {
          m.addedNodes && m.addedNodes.forEach(function (node) {
            if (node.nodeType === 1 && node.classList && node.classList.contains('notification')) {
              var type = 'info';
              if (node.classList.contains('warning')) type = 'warning';
              if (node.classList.contains('error')) type = 'error';
              if (node.classList.contains('success')) type = 'success';
              styleNote(node, type);
              styleBox(box);
            }
          });
        });
      }).observe(box, { childList: true });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install);
  else install();
  setTimeout(install, 500);
  setTimeout(install, 2000);
})();
