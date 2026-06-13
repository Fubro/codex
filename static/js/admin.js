// admin dashboard
const $ = (id) => document.getElementById(id);
const STORAGE_THEME = 'codex_theme';

// theme
const applyTheme = (t) => {
  document.documentElement.dataset.theme = t;
  localStorage.setItem(STORAGE_THEME, t);
};
applyTheme(localStorage.getItem(STORAGE_THEME)
  || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'));
$('theme-toggle').onclick = () =>
  applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');

const escapeHtml = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtTime = (t) => t ? new Date(t).toLocaleString() : '—';

let toastT;
const toast = (msg, kind = 'ok') => {
  const el = $('toast');
  el.textContent = msg;
  el.className = `toast show ${kind}`;
  clearTimeout(toastT);
  toastT = setTimeout(() => (el.className = 'toast'), 2400);
};

// ---------- Tabs ----------
const TABS = ['overview', 'inviters', 'cdks', 'logs'];
const tabHandlers = {};
let currentTab = 'overview';

function setTab(name, opts = {}) {
  if (!TABS.includes(name)) name = 'overview';
  currentTab = name;
  document.querySelectorAll('.tab').forEach(b =>
    b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab-panel').forEach(p =>
    p.hidden = (p.dataset.panel !== name));
  if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
  tabHandlers[name]?.(opts);
}

document.querySelectorAll('.tab').forEach(b =>
  b.onclick = () => setTab(b.dataset.tab));

// ---------- PagedTable ----------
class PagedTable {
  constructor({ mount, url, columns, renderRow, empty = '暂无数据', pageSize = 10, params = () => ({}) }) {
    this.mount = typeof mount === 'string' ? $(mount) : mount;
    this.url = url;
    this.columns = columns;
    this.renderRow = renderRow;
    this.empty = empty;
    this.page = 1;
    this.pageSize = pageSize;
    this.total = 0;
    this.params = params;
  }

  buildUrl() {
    const qs = new URLSearchParams({ page: this.page, page_size: this.pageSize });
    const extra = this.params() || {};
    for (const [k, v] of Object.entries(extra)) {
      if (v !== '' && v != null) qs.set(k, v);
    }
    return `${this.url}?${qs}`;
  }

  async load(page = this.page) {
    this.page = Math.max(1, page);
    try {
      const res = await fetch(this.buildUrl());
      if (!res.ok) throw new Error('http ' + res.status);
      const data = await res.json();
      this.total = data.total || 0;
      this.render(data.items || []);
    } catch {
      this.mount.innerHTML = '<div class="empty">加载失败</div>';
    }
  }

  render(rows) {
    if (!rows.length) {
      this.mount.innerHTML = `<div class="empty">${this.empty}</div>`;
      return;
    }
    const head = this.columns.map(c =>
      `<th${c.cls ? ` class="${c.cls}"` : ''}>${escapeHtml(c.label)}</th>`).join('');
    const body = rows.map(this.renderRow).join('');
    this.mount.innerHTML = `
      <div class="tbl-wrap with-pager">
        <table class="t">
          <thead><tr>${head}</tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>
      ${this.pagerHtml()}`;
    this.bindPager();
  }

  pagerHtml() {
    const totalPages = Math.max(1, Math.ceil(this.total / this.pageSize));
    const from = this.total === 0 ? 0 : (this.page - 1) * this.pageSize + 1;
    const to = Math.min(this.total, this.page * this.pageSize);
    return `
      <div class="pager">
        <div class="info"><b>${from}</b>–<b>${to}</b> / <b>${this.total}</b></div>
        <div class="ctrls">
          <select data-pg-size>
            ${[10, 20, 50, 100].map(n =>
              `<option value="${n}"${n === this.pageSize ? ' selected' : ''}>${n} / 页</option>`).join('')}
          </select>
          <button class="ghost sm" data-pg="first" ${this.page === 1 ? 'disabled' : ''}>«</button>
          <button class="ghost sm" data-pg="prev"  ${this.page === 1 ? 'disabled' : ''}>‹</button>
          <span class="pg">${this.page} / ${totalPages}</span>
          <button class="ghost sm" data-pg="next" ${this.page >= totalPages ? 'disabled' : ''}>›</button>
          <button class="ghost sm" data-pg="last" ${this.page >= totalPages ? 'disabled' : ''}>»</button>
        </div>
      </div>`;
  }

  bindPager() {
    const totalPages = Math.max(1, Math.ceil(this.total / this.pageSize));
    this.mount.querySelectorAll('button[data-pg]').forEach(btn => {
      btn.onclick = () => {
        const dir = btn.dataset.pg;
        if (dir === 'first') this.load(1);
        else if (dir === 'prev') this.load(this.page - 1);
        else if (dir === 'next') this.load(this.page + 1);
        else if (dir === 'last') this.load(totalPages);
      };
    });
    const sel = this.mount.querySelector('select[data-pg-size]');
    if (sel) sel.onchange = () => { this.pageSize = +sel.value; this.load(1); };
  }
}

// ---------- stats ----------
async function fetchStats() {
  try {
    const res = await fetch('/admin/api/stats');
    const d = await res.json();
    $('stat-mode').textContent = d.self_use_mode ? '自用模式' : 'CDK 模式';
    $('stat-inviter').textContent = d.inviter_count ?? 0;
    $('stat-cdk').textContent = d.active_cdk_count ?? 0;
    $('stat-resets').textContent = d.success_resets ?? 0;
  } catch {/* silent */}
}

async function loadQueueConfig() {
  try {
    const res = await fetch('/admin/api/reset_queue_config');
    const d = await res.json();
    if (res.ok) $('queue-max-pending').value = d.max_pending ?? 5;
  } catch {/* silent */}
}

async function loadCdkPurchaseConfig() {
  try {
    const res = await fetch('/admin/api/cdk_purchase_config');
    const d = await res.json();
    if (res.ok) $('cdk-purchase-url').value = d.configured_cdk_purchase_url || d.cdk_purchase_url || '';
  } catch {/* silent */}
}

$('save-queue-config').onclick = async () => {
  const maxPending = +$('queue-max-pending').value;
  try {
    const res = await fetch('/admin/api/reset_queue_config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ max_pending: maxPending }),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.error || '保存失败', 'err');
    $('queue-max-pending').value = d.max_pending;
    toast('队列配置已保存', 'ok');
  } catch {
    toast('保存失败', 'err');
  }
};

$('save-cdk-purchase-url').onclick = async () => {
  const cdkPurchaseUrl = $('cdk-purchase-url').value.trim();
  try {
    const res = await fetch('/admin/api/cdk_purchase_config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cdk_purchase_url: cdkPurchaseUrl }),
    });
    const d = await res.json();
    if (!res.ok) return toast(d.error || '保存失败', 'err');
    $('cdk-purchase-url').value = d.configured_cdk_purchase_url || '';
    toast('购买地址已保存', 'ok');
  } catch {
    toast('保存失败', 'err');
  }
};

// recent logs (overview)
async function fetchRecentLogs() {
  const box = $('recent-logs');
  try {
    const res = await fetch('/admin/api/reset_logs?page=1&page_size=8');
    const data = await res.json();
    const rows = data.items || [];
    if (!rows.length) { box.innerHTML = '<div class="empty">暂无重置记录</div>'; return; }
    let h = '<div class="tbl-wrap"><table class="t"><thead><tr>'
      + '<th class="num">id</th><th>cdk</th><th>邮箱</th><th>状态</th><th>time</th>'
      + '</tr></thead><tbody>';
    for (const r of rows) {
      const badge = r.status === 'success'
        ? '<span class="badge ok">success</span>'
        : '<span class="badge bad">failed</span>';
      h += `<tr>
        <td class="num muted">${r.id}</td>
        <td><code>${escapeHtml(r.cdk_code)}</code></td>
        <td>${escapeHtml(r.invitee_email || '—')}</td>
        <td>${badge}</td>
        <td class="muted">${fmtTime(r.created_at)}</td>
      </tr>`;
    }
    h += '</tbody></table></div>';
    box.innerHTML = h;
  } catch {
    box.innerHTML = '<div class="empty">加载失败</div>';
  }
}

// ---------- CDK filters ----------
const cdkFilter = { q: '', status: '' };

const cdkTable = new PagedTable({
  mount: 'cdk-table',
  url: '/admin/api/cdk_list',
  empty: '无匹配 cdk',
  params: () => cdkFilter,
  columns: [
    { label: '名称' },
    { label: '类型' },
    { label: 'code' },
    { label: 'max', cls: 'num' },
    { label: 'used', cls: 'num' },
    { label: '进度' },
    { label: '状态' },
    { label: 'created' },
    { label: '' },
  ],
  renderRow: (c) => {
    const badge = c.status === 'active'
      ? '<span class="badge ok">active</span>'
      : '<span class="badge bad">exhausted</span>';
    const pct = c.max_uses ? Math.round((c.used_count / c.max_uses) * 100) : 0;
    return `<tr>
      <td>${escapeHtml(c.name || '—')}</td>
      <td class="muted">${escapeHtml(c.cdk_type || `${c.max_uses}次`)}</td>
      <td><code data-copy="${escapeHtml(c.code)}" title="点击复制">${escapeHtml(c.code)}</code></td>
      <td class="num">${c.max_uses}</td>
      <td class="num">${c.used_count}</td>
      <td><div class="mini-bar" title="${pct}%"><i style="width:${pct}%"></i></div></td>
      <td>${badge}</td>
      <td class="muted">${fmtTime(c.created_at)}</td>
      <td>
        <div class="row-actions">
          <button class="ghost sm" data-act="cdk-logs" data-code="${escapeHtml(c.code)}">日志</button>
          <button class="ghost sm danger" data-act="cdk-delete" data-code="${escapeHtml(c.code)}">删除</button>
        </div>
      </td>
    </tr>`;
  },
});

let qDebT;
$('cdk-q').oninput = (e) => {
  clearTimeout(qDebT);
  qDebT = setTimeout(() => {
    cdkFilter.q = e.target.value.trim();
    cdkTable.load(1);
  }, 250);
};
$('cdk-status-seg').addEventListener('click', (e) => {
  const b = e.target.closest('.seg-btn'); if (!b) return;
  $('cdk-status-seg').querySelectorAll('.seg-btn').forEach(x => x.classList.remove('active'));
  b.classList.add('active');
  cdkFilter.status = b.dataset.val;
  cdkTable.load(1);
});

// ---------- Reset logs ----------
const logFilter = { cdk_code: '', invitee_email: '', inviter_email: '', status: '' };

const resetTable = new PagedTable({
  mount: 'reset-logs-table',
  url: '/admin/api/reset_logs',
  empty: '暂无重置记录',
  params: () => logFilter,
  columns: [
    { label: 'cdk' },
    { label: '邮箱' },
    { label: '邀请方邮箱' },
    { label: '状态' },
    { label: '错误' },
    { label: 'time' },
  ],
  renderRow: (r) => {
    const badge = r.status === 'success'
      ? '<span class="badge ok">success</span>'
      : '<span class="badge bad">failed</span>';
    return `<tr>
      <td><code data-copy="${escapeHtml(r.cdk_code)}">${escapeHtml(r.cdk_code)}</code></td>
      <td>${escapeHtml(r.invitee_email || '—')}</td>
      <td>${escapeHtml(r.inviter_email || '—')}</td>
      <td>${badge}</td>
      <td class="muted" title="${escapeHtml(r.error || '')}">${escapeHtml((r.error || '—').slice(0, 60))}</td>
      <td class="muted">${fmtTime(r.created_at)}</td>
    </tr>`;
  },
});

let logDebT;
function bindLogSearch(id, key) {
  $(id).oninput = (e) => {
    clearTimeout(logDebT);
    logDebT = setTimeout(() => {
      logFilter[key] = e.target.value.trim();
      updateLogClearBtn();
      resetTable.load(1);
    }, 250);
  };
}
bindLogSearch('log-invitee', 'invitee_email');
bindLogSearch('log-inviter', 'inviter_email');
bindLogSearch('log-cdk', 'cdk_code');
$('log-status-seg').addEventListener('click', (e) => {
  const b = e.target.closest('.seg-btn'); if (!b) return;
  $('log-status-seg').querySelectorAll('.seg-btn').forEach(x => x.classList.remove('active'));
  b.classList.add('active');
  logFilter.status = b.dataset.val;
  resetTable.load(1);
});
$('log-clear-filter').onclick = () => {
  logFilter.cdk_code = '';
  logFilter.invitee_email = '';
  logFilter.inviter_email = '';
  $('log-cdk').value = '';
  $('log-invitee').value = '';
  $('log-inviter').value = '';
  updateLogClearBtn();
  resetTable.load(1);
};
function updateLogClearBtn() {
  $('log-clear-filter').hidden = !logFilter.cdk_code && !logFilter.invitee_email && !logFilter.inviter_email;
}

// ---------- Inviters ----------
const inviterFilter = { email: '', inviter_email: '' };

const inviterTable = new PagedTable({
  mount: 'inviter-table',
  url: '/admin/api/inviter_list',
  empty: '暂无账号',
  params: () => inviterFilter,
  columns: [
    { label: '邮箱' },
    { label: '邀请方邮箱' },
    { label: '状态' },
    { label: '剩余', cls: 'num' },
    { label: '最后状态' },
    { label: 'created' },
    { label: '' },
  ],
  renderRow: (inv) => {
    const enabled = inv.enabled === 1;
    const badge = enabled
      ? '<span class="badge ok">启用</span>'
      : '<span class="badge bad">禁用</span>';
    return `<tr>
      <td>${escapeHtml(inv.email || '—')}</td>
      <td>${escapeHtml(inv.inviter_email || '—')}</td>
      <td>${badge}</td>
      <td class="num">${inv.remaining_invites ?? '—'}</td>
      <td class="muted status-cell" data-tip="${escapeHtml(inv.last_status || '')}">${escapeHtml(inv.last_status || '—')}</td>
      <td class="muted">${fmtTime(inv.created_at)}</td>
      <td>
        <div class="row-actions">
          <button class="ghost sm" data-act="inv-refresh" data-id="${inv.id}">重置状态</button>
          <button class="ghost sm" data-act="inv-send" data-id="${inv.id}" data-email="${escapeHtml(inv.email || '')}">手动发送</button>
          <button class="ghost sm" data-act="inv-ws-ping" data-id="${inv.id}">发送消息ping</button>
          <button class="ghost sm" data-act="inv-toggle" data-id="${inv.id}">${enabled ? '禁用' : '启用'}</button>
          <button class="ghost sm danger" data-act="inv-delete" data-id="${inv.id}">删除</button>
        </div>
      </td>
    </tr>`;
  },
});

let invDebT;
function bindInviterSearch(id, key) {
  $(id).oninput = (e) => {
    clearTimeout(invDebT);
    invDebT = setTimeout(() => {
      inviterFilter[key] = e.target.value.trim();
      inviterTable.load(1);
    }, 250);
  };
}
bindInviterSearch('inviter-email', 'email');
bindInviterSearch('inviter-from-email', 'inviter_email');

// refresh buttons
$('refresh-cdk').onclick = () => cdkTable.load(cdkTable.page);
$('refresh-reset').onclick = () => resetTable.load(resetTable.page);
$('refresh-inviter').onclick = () => inviterTable.load(inviterTable.page);

$('cleanup-inviter').onclick = async () => {
  if (!await confirmDialog({
    title: '清理号池',
    message: '删除所有剩余邀请 = 0 的账号？\n此操作不可恢复。',
    okText: '删除',
    danger: true,
  })) return;
  try {
    const res = await fetch('/admin/api/inviter/cleanup_used', { method: 'POST' });
    const data = await res.json();
    if (!res.ok) { toast(data.error || '清理失败', 'err'); return; }
    toast(`已删除 ${data.deleted}`);
    inviterTable.load(1);
    fetchStats();
  } catch {
    toast('网络错误', 'err');
  }
};

$('delete-all-inviter').onclick = async () => {
  if (!await confirmDialog({
    title: '清空号池',
    message: '删除全部号池账号？\n此操作不可恢复。',
    okText: '全部删除',
    danger: true,
  })) return;
  try {
    const res = await fetch('/admin/api/inviter/delete_all', { method: 'DELETE' });
    const data = await res.json();
    if (!res.ok) { toast(data.error || '删除失败', 'err'); return; }
    toast(`已删除 ${data.deleted}`);
    inviterTable.load(1);
    fetchStats();
  } catch {
    toast('网络错误', 'err');
  }
};

// ---------- delegated actions ----------

// Status cell tooltip tracking
let tipEl;
document.addEventListener('mousemove', (e) => {
  const cell = e.target.closest('.status-cell');
  if (!cell) {
    if (tipEl) tipEl.style.display = 'none';
    return;
  }
  const tip = cell.dataset.tip;
  if (!tip) return;
  if (!tipEl) {
    tipEl = document.createElement('div');
    tipEl.className = 'status-tip';
    document.body.appendChild(tipEl);
  }
  tipEl.textContent = tip;
  tipEl.style.display = 'block';
  const pad = 12;
  let left = e.clientX + pad;
  let top = e.clientY + pad;
  const rect = tipEl.getBoundingClientRect();
  if (left + rect.width > window.innerWidth - pad) left = e.clientX - rect.width - pad;
  if (top + rect.height > window.innerHeight - pad) top = e.clientY - rect.height - pad;
  tipEl.style.left = left + 'px';
  tipEl.style.top = top + 'px';
});

document.addEventListener('click', async (e) => {
  // copy
  const code = e.target.closest('code[data-copy]');
  if (code) {
    const txt = code.dataset.copy;
    if (txt) {
      try { await navigator.clipboard.writeText(txt); toast('已复制'); }
      catch { toast('复制失败', 'err'); }
    }
    return;
  }

  // tab jumps
  const goto = e.target.closest('[data-goto]');
  if (goto) { e.preventDefault(); setTab(goto.dataset.goto); return; }

  const btn = e.target.closest('button[data-act]');
  if (!btn) return;
  const act = btn.dataset.act;

  if (act === 'inv-send') {
    const email = prompt(`使用 ${btn.dataset.email || '该账号'} 手动发送邀请到：`);
    if (email == null) return;
    const inviteeEmail = email.trim();
    if (!inviteeEmail) return;
    btn.disabled = true;
    try {
      const res = await fetch(`/admin/api/inviter/${btn.dataset.id}/send_invite`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ invitee_email: inviteeEmail }),
      });
      const data = await res.json();
      if (!res.ok) return toast(data.error || '发送失败', 'err');
      toast('已发送邀请');
      inviterTable.load(inviterTable.page);
      fetchStats();
    } catch {
      toast('网络错误', 'err');
    } finally {
      btn.disabled = false;
    }
  } else if (act === 'inv-refresh') {
    btn.disabled = true;
    try {
      const res = await fetch(`/admin/api/inviter/${btn.dataset.id}/refresh`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) return toast(data.error || '刷新失败', 'err');
      toast('状态已刷新');
      inviterTable.load(inviterTable.page);
    } catch {
      toast('网络错误', 'err');
    } finally {
      btn.disabled = false;
    }
  } else if (act === 'inv-ws-ping') {
    btn.disabled = true;
    try {
      const res = await fetch(`/admin/api/inviter/${btn.dataset.id}/ws_ping`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) return toast(data.error || '发送失败', 'err');
      toast('ping 已发送');
      inviterTable.load(inviterTable.page);
    } catch {
      toast('网络错误', 'err');
    } finally {
      btn.disabled = false;
    }
  } else if (act === 'inv-toggle') {
    if (!await confirmDialog({
      title: '切换账号状态',
      message: '切换该账号启用 / 禁用状态？',
      okText: '切换',
    })) return;
    const res = await fetch(`/admin/api/inviter/${btn.dataset.id}/toggle`, { method: 'POST' });
    if (res.ok) { toast('已更新'); inviterTable.load(inviterTable.page); fetchStats(); }
    else toast('操作失败', 'err');
  } else if (act === 'inv-delete') {
    if (!await confirmDialog({
      title: '删除账号',
      message: '删除该账号？此操作不可恢复。',
      okText: '删除',
      danger: true,
    })) return;
    const res = await fetch(`/admin/api/inviter/${btn.dataset.id}/delete`, { method: 'DELETE' });
    if (res.ok) { toast('已删除'); inviterTable.load(inviterTable.page); fetchStats(); }
    else toast('删除失败', 'err');
  } else if (act === 'cdk-delete') {
    if (!await confirmDialog({
      title: '删除 CDK',
      message: `删除 cdk ${btn.dataset.code}？\n相关日志保留，但 cdk 将不可用。`,
      okText: '删除',
      danger: true,
    })) return;
    const res = await fetch(`/admin/api/cdk/${encodeURIComponent(btn.dataset.code)}`, { method: 'DELETE' });
    if (res.ok) { toast('已删除'); cdkTable.load(cdkTable.page); fetchStats(); }
    else toast('删除失败', 'err');
  } else if (act === 'cdk-logs') {
    logFilter.cdk_code = btn.dataset.code;
    logFilter.invitee_email = '';
    logFilter.inviter_email = '';
    logFilter.status = '';
    $('log-cdk').value = btn.dataset.code;
    $('log-invitee').value = '';
    $('log-inviter').value = '';
    $('log-status-seg').querySelectorAll('.seg-btn').forEach(x =>
      x.classList.toggle('active', x.dataset.val === ''));
    updateLogClearBtn();
    setTab('logs', { force: true });
  }
});

// ---------- generate cdk ----------
$('gen-cdk').onclick = async () => {
  const name = $('cdk-name').value.trim();
  const maxUses = parseInt($('max-uses').value);
  const count = parseInt($('gen-count').value);
  const out = $('gen-result');

  try {
    const res = await fetch('/admin/api/generate_cdk', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, max_uses: maxUses, count }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      out.innerHTML = `<div class="note err">✗ ${escapeHtml(data.error || '生成失败')}</div>`;
      return;
    }
    const csv = await res.text();
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const disp = res.headers.get('Content-Disposition') || '';
    const m = disp.match(/filename="?([^\"]+)"?/);
    const fn = m ? m[1] : 'cdk-export.csv';
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = fn;
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(url);

    out.innerHTML = `<div class="note ok">✓ 生成成功 · csv 已下载</div>
      <textarea readonly class="csv-out">${escapeHtml(csv.replace(/^\uFEFF/, '').trim())}</textarea>`;
    toast('已生成');
    fetchStats();
    cdkFilter.q = ''; cdkFilter.status = '';
    $('cdk-q').value = '';
    $('cdk-status-seg').querySelectorAll('.seg-btn').forEach(x =>
      x.classList.toggle('active', x.dataset.val === ''));
    cdkTable.load(1);
  } catch {
    out.innerHTML = '<div class="note err">✗ 网络错误</div>';
  }
};

// ---------- upload inviters ----------
const dropzone = $('dropzone');
const fileInput = $('file-input');

dropzone.onclick = () => fileInput.click();
['dragenter', 'dragover'].forEach(ev =>
  dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.add('drag'); }));
['dragleave', 'drop'].forEach(ev =>
  dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.remove('drag'); }));
dropzone.addEventListener('drop', (e) => {
  if (e.dataTransfer.files?.length) handleFiles(e.dataTransfer.files);
});
fileInput.onchange = (e) => {
  if (e.target.files.length) handleFiles(e.target.files);
  e.target.value = '';
};

async function handleFiles(files) {
  const fd = new FormData();
  for (const f of files) fd.append('files', f);
  const out = $('upload-result');
  out.innerHTML = '<div class="note">上传中…</div>';
  try {
    const res = await fetch('/admin/api/upload_inviters', { method: 'POST', body: fd });
    const results = await res.json();
    const ok = results.filter(r => r.success).length;
    const fail = results.filter(r => !r.success).length;
    let h = `<div class="note ${fail ? 'err' : 'ok'}">✓ 成功 ${ok}${fail ? ` · 失败 ${fail}` : ''}</div>`;
    if (fail) {
      h += '<details style="margin-top:8px"><summary>失败详情</summary><div>'
        + results.filter(r => !r.success)
            .map(r => `<div>${escapeHtml(r.filename)} — ${escapeHtml(r.error || '')}</div>`).join('')
        + '</div></details>';
    }
    out.innerHTML = h;
    toast(`已上传 ${ok}`, fail ? 'err' : 'ok');
    fetchStats();
    inviterTable.load(1);
  } catch {
    out.innerHTML = '<div class="note err">✗ 网络错误</div>';
  }
}

// logout
$('logout').onclick = async () => {
  await fetch('/admin/logout', { method: 'POST' });
  window.location.href = '/admin';
};

// ---------- tab loaders (lazy) ----------
const loaded = new Set();

tabHandlers.overview = () => {
  fetchStats();
  loadQueueConfig();
  loadCdkPurchaseConfig();
  fetchRecentLogs();
};
tabHandlers.inviters = () => {
  if (!loaded.has('inviters')) { inviterTable.load(); loaded.add('inviters'); }
};
tabHandlers.cdks = () => {
  if (!loaded.has('cdks')) { cdkTable.load(); loaded.add('cdks'); }
};
tabHandlers.logs = (opts = {}) => {
  if (opts.force || !loaded.has('logs')) {
    resetTable.load(1);
    loaded.add('logs');
  }
};

// boot — restore tab from hash
const initTab = (location.hash || '').replace(/^#/, '');
setTab(TABS.includes(initTab) ? initTab : 'overview');

// auto refresh overview stats
setInterval(() => {
  if (currentTab === 'overview') {
    fetchStats();
    fetchRecentLogs();
  }
}, 5000);
