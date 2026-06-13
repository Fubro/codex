// Shared confirm dialog. Drop-in async replacement for window.confirm.
// API: await confirmDialog({ title, message, okText, cancelText, danger })
//      → Promise<boolean>
(function () {
  let dlg = null;
  let elTitle, elMsg, elOk, elCancel;
  let resolver = null;

  function ensure() {
    if (dlg) return;
    dlg = document.createElement('dialog');
    dlg.className = 'modal confirm-modal';
    dlg.innerHTML = `
      <div class="modal-card confirm-card">
        <header class="modal-head"><span data-role="title">确认</span></header>
        <div class="confirm-body" data-role="msg"></div>
        <footer class="modal-foot">
          <button type="button" class="ghost sm" data-role="cancel">取消</button>
          <button type="button" class="sm" data-role="ok">确定</button>
        </footer>
      </div>`;
    document.body.appendChild(dlg);
    elTitle = dlg.querySelector('[data-role=title]');
    elMsg = dlg.querySelector('[data-role=msg]');
    elOk = dlg.querySelector('[data-role=ok]');
    elCancel = dlg.querySelector('[data-role=cancel]');

    elOk.addEventListener('click', () => done(true));
    elCancel.addEventListener('click', () => done(false));
    dlg.addEventListener('cancel', (e) => { e.preventDefault(); done(false); });
    dlg.addEventListener('click', (e) => { if (e.target === dlg) done(false); });
  }

  function done(v) {
    if (!resolver) return;
    const r = resolver;
    resolver = null;
    try { dlg.close(); } catch (_) {}
    r(v);
  }

  function show(opts) {
    ensure();
    const o = typeof opts === 'string' ? { message: opts } : (opts || {});
    elTitle.textContent = o.title || '确认';
    elMsg.textContent = '';
    const lines = String(o.message || '').split(/\n+/);
    lines.forEach((line, i) => {
      if (i > 0) elMsg.appendChild(document.createElement('br'));
      elMsg.appendChild(document.createTextNode(line));
    });
    elOk.textContent = o.okText || '确定';
    elCancel.textContent = o.cancelText || '取消';
    elOk.classList.toggle('danger', !!o.danger);
    if (resolver) resolver(false);
    return new Promise((resolve) => {
      resolver = resolve;
      try { dlg.showModal(); } catch (_) { dlg.setAttribute('open', ''); }
      setTimeout(() => elOk.focus(), 0);
    });
  }

  window.confirmDialog = show;
})();
