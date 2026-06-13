// codex-reset frontend
const SELF_USE_MODE = document.documentElement.dataset.selfUse === 'true';
const STORAGE_CDK = 'codex_cdk';
const STORAGE_TOKENS = 'codex_tokens';
const STORAGE_THEME = 'codex_theme';
const STORAGE_DENSITY = 'codex_density';
const STORAGE_FILTER_ELIG = 'codex_filter_elig';

const ICON = {
  refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>',
  bolt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
  reset: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 2v6h-6"/><path d="M3 12a9 9 0 0 1 15-6.7L21 8"/><path d="M3 22v-6h6"/><path d="M21 12a9 9 0 0 1-15 6.7L3 16"/></svg>',
  trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-2 14a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>',
};

const $ = (id) => document.getElementById(id);
const escapeHtml = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const usageTone = (n) => (n == null) ? 'na' : n >= 80 ? 'bad' : n >= 50 ? 'warn' : 'ok';
const usageFmt = (n) => (n == null) ? '—' : `${Math.round(n)}%`;

function statsRow(label, percent) {
  const t = usageTone(percent);
  const w = percent == null ? 0 : Math.max(0, Math.min(100, percent));
  return `
    <div class="tc-stat-row">
      <span class="tc-stat-k">${escapeHtml(label)}</span>
      <span class="tc-bar tc-bar-${t}"><i style="width:${w}%"></i></span>
      <span class="tc-stat-v t-${t}">${usageFmt(percent)}</span>
    </div>`;
}

function creditRow(credits) {
  const has = credits != null;
  const tone = !has ? 'na' : credits === 0 ? 'bad' : 'ok';
  return `
    <div class="tc-stat-row tc-credit">
      <span class="tc-stat-k">剩余可重置数量</span>
      <span class="tc-bar tc-bar-${tone}" style="opacity:.5"><i style="width:0"></i></span>
      <span class="tc-stat-v t-${tone}">${has ? credits : '—'}</span>
    </div>`;
}

function eligibilityValue(el) {
  if (!el || typeof el !== 'object') return null;
  if (el.is_eligible != null) return el.is_eligible === true;
  if (el.eligible != null) return el.eligible === true;
  if (el.should_show != null) return el.should_show === true;
  if (el.detail || el.ineligible_reason || el.ineligible_reason_code) return false;
  return null;
}

function eligibilityRow(eligible) {
  const tone = eligible === true ? 'ok' : eligible === false ? 'bad' : 'na';
  const text = eligible === true ? '有资格' : eligible === false ? '无资格' : '未知';
  return `
    <div class="tc-stat-row tc-credit">
      <span class="tc-stat-k">重置资格</span>
      <span class="tc-bar tc-bar-${tone}" style="opacity:.5"><i style="width:0"></i></span>
      <span class="tc-stat-v t-${tone}">${text}</span>
    </div>`;
}

function normalizePlanType(planType) {
  return String(planType || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
}

function formatPlanType(planType) {
  const key = normalizePlanType(planType);
  const known = {
    free: 'Free',
    plus: 'Plus',
    pro: 'Pro',
    team: 'Team',
    enterprise: 'Enterprise',
    business: 'Business',
  };
  if (known[key]) return known[key];
  if (!key) return 'Unknown';
  return key.split('-').map((part) => part ? part[0].toUpperCase() + part.slice(1) : '').join(' ');
}

function planTypeBadge(planType) {
  const key = normalizePlanType(planType) || 'unknown';
  const label = formatPlanType(planType);
  return `<span class="tc-plan" data-plan="${escapeHtml(key)}">${escapeHtml(label)}</span>`;
}

function applyTokenPlanType(i, planType) {
  const card = listEl.querySelector(`.token-card[data-i="${i}"]`);
  if (!card) return;
  const badge = card.querySelector('.tc-plan');
  const key = normalizePlanType(planType) || 'unknown';
  card.dataset.plan = key;
  if (badge) {
    badge.dataset.plan = key;
    badge.textContent = formatPlanType(planType);
  }
}

// ----- theme -----
const applyTheme = (t) => {
  document.documentElement.dataset.theme = t;
  localStorage.setItem(STORAGE_THEME, t);
};
applyTheme(localStorage.getItem(STORAGE_THEME)
  || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'));
$('theme-toggle').onclick = () =>
  applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');

// ----- toast -----
let toastT;
const toast = (msg, kind = 'ok') => {
  const el = $('toast');
  el.textContent = msg;
  el.className = `toast show ${kind}`;
  clearTimeout(toastT);
  toastT = setTimeout(() => (el.className = 'toast'), 2400);
};

const setConn = () => {};

// ----- CDK -----
const cdkCard = $('cdk-card');
const cdkState = $('cdk-state');

function loadCDK() {
  setConn('active');
  if (SELF_USE_MODE) {
    const selfCdk = { valid: true, code: 'SELF_USE', max_uses: 999999, used_count: 0, remaining_uses: 999999, self_use_mode: true };
    localStorage.setItem(STORAGE_CDK, JSON.stringify(selfCdk));
    $('token-section').hidden = false;
    loadTokens();
    return;
  }
  const raw = localStorage.getItem(STORAGE_CDK);
  if (!raw) return;
  try {
    renderCDK(JSON.parse(raw));
  } catch {
    localStorage.removeItem(STORAGE_CDK);
  }
}

function renderCDK(d) {
  const used = d.used_count ?? (d.max_uses - d.remaining_uses);
  const pct = Math.round((d.remaining_uses / d.max_uses) * 100);
  cdkCard.classList.remove('empty');
  cdkCard.innerHTML = `
    <div class="cdk-meta">
      <div class="cdk-code">code <b>${escapeHtml(d.code)}</b></div>
      <div class="cdk-meta-actions">
        <button class="ghost sm" id="cdk-clear">换一个</button>
      </div>
    </div>
    <div class="cdk-bar"><i style="width:${pct}%"></i></div>
    <div class="cdk-stat mono">
      <span>剩余 <b>${d.remaining_uses}</b> / ${d.max_uses}</span>
      <span>已用 <b>${used}</b></span>
    </div>`;
  cdkState.innerHTML =
    d.remaining_uses > 0
      ? `<span class="pill ok mono"><i class="dot"></i>可用</span>`
      : `<span class="pill bad mono"><i class="dot"></i>已耗尽</span>`;
  $('cdk-clear').onclick = async () => {
    const ok = await confirmDialog({
      title: '清除本地 CDK',
      message: '仅影响当前浏览器，CDK 本身仍可重复入库使用。',
      okText: '清除',
      danger: true,
    });
    if (!ok) return;
    localStorage.removeItem(STORAGE_CDK);
    location.reload();
  };
}

function renderCDKHistory(box, data) {
  const logs = data.logs || [];
  if (!logs.length) {
    box.innerHTML = '<div class="cdk-history-empty">暂无使用记录</div>';
    return;
  }
  const rows = logs.map(r => {
    const ok = r.status === 'success';
    const time = r.created_at ? new Date(r.created_at).toLocaleString() : '—';
    const email = r.invitee_email || '—';
    const err = r.error ? `<div class="hl-err" title="${escapeHtml(r.error)}">${escapeHtml(r.error.slice(0, 80))}</div>` : '';
    return `
      <div class="hl-row${ok ? '' : ' bad'}">
        <span class="hl-dot"></span>
        <div class="hl-main">
          <div class="hl-line">
            <span class="hl-email">${escapeHtml(email)}</span>
            <span class="hl-status">${ok ? '成功' : '失败'}</span>
          </div>
          <div class="hl-time">${escapeHtml(time)}</div>
          ${err}
        </div>
      </div>`;
  }).join('');
  box.innerHTML = `
    <div class="hl-head">使用记录 · 近 ${logs.length} 条</div>
    <div class="hl-list">${rows}</div>`;
}

$('cdk-form').onsubmit = async (e) => {
  e.preventDefault();
  const code = $('cdk-input').value.trim().toUpperCase();
  const btn = $('cdk-submit');
  btn.disabled = true;
  setConn('busy');
  try {
    const res = await fetch('/api/cdk/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }),
    });
    const data = await res.json();
    if (res.ok) {
      localStorage.setItem(STORAGE_CDK, JSON.stringify(data));
      renderCDK(data);
      $('token-section').hidden = false;
      setConn('active');
      toast('cdk 已激活', 'ok');
      loadTokens();
    } else {
      toast(data.error || '激活失败', 'err');
      setConn('idle');
    }
  } catch {
    toast('网络错误', 'err');
    setConn('idle');
  } finally {
    btn.disabled = false;
  }
};

document.addEventListener('input', (e) => {
  if (e.target.id === 'cdk-input') e.target.value = e.target.value.toUpperCase();
});

// ----- Tokens -----
const listEl = $('token-list');

function applyDensity(mode) {
  const m = mode === '1' ? '1' : '2';
  listEl.classList.toggle('grid-2', m === '2');
  localStorage.setItem(STORAGE_DENSITY, m);
  const btn = $('toggle-density');
  if (btn) btn.textContent = m === '2' ? '☰ 一行一个' : '▤ 一行两个';
}
applyDensity(localStorage.getItem(STORAGE_DENSITY) || '2');
const toolbar = $('token-toolbar');

$('refresh-all').onclick = refreshAll;
$('oauth-login').onclick = startOAuthLogin;

// modal helpers
function openModal(id) {
  const dlg = $(id);
  if (!dlg) return;
  if (typeof dlg.showModal === 'function') dlg.showModal();
  else dlg.setAttribute('open', '');
}
function closeModal(dlg) {
  if (typeof dlg.close === 'function') dlg.close();
  else dlg.removeAttribute('open');
}
document.querySelectorAll('dialog.modal').forEach(dlg => {
  // backdrop click closes
  dlg.addEventListener('click', (e) => {
    if (e.target === dlg) closeModal(dlg);
  });
  dlg.querySelectorAll('[data-close]').forEach(b => {
    b.onclick = (e) => { e.preventDefault(); closeModal(dlg); };
  });
});

$('open-upload').onclick = () => openModal('upload-modal');
$('open-paste').onclick = () => {
  $('paste-input').value = '';
  openModal('paste-modal');
  setTimeout(() => $('paste-input').focus(), 50);
};

const getTokens = () => JSON.parse(localStorage.getItem(STORAGE_TOKENS) || '[]');
const setTokens = (t) => localStorage.setItem(STORAGE_TOKENS, JSON.stringify(t));
const loadTokens = () => renderTokenList(getTokens());

const selected = new Set();

let oauthPopup = null;
let pendingOAuthState = '';
let pendingOAuthRedirectUri = '';

function isOAuthMessageOrigin(origin) {
  try {
    const url = new URL(origin);
    return ['localhost', '127.0.0.1'].includes(url.hostname) && url.port === '1455';
  } catch {
    return false;
  }
}

function handleTokenStorageChange(event) {
  if (event.key !== STORAGE_TOKENS && event.key !== 'codex_oauth_last_token') return;
  loadTokens();
}
window.addEventListener('storage', handleTokenStorageChange);

function handleOAuthMessage(event) {
  if (!isOAuthMessageOrigin(event.origin)) return;
  const data = event.data || {};
  if (!data.type || data.state !== pendingOAuthState) return;

  if (data.type === 'codex-oauth-error') {
    toast(data.error || 'OAuth 登录失败', 'err');
    return;
  }
  if (data.type !== 'codex-oauth-success') return;

  const item = data.item || normalizeTokenRecord(data.token || {}, 'codex oauth');
  const tokens = getTokens();
  tokens.push(item);
  setTokens(tokens);
  renderTokenList(tokens);
  localStorage.setItem('codex_oauth_last_token', JSON.stringify(data.token || {}));
  pendingOAuthState = '';
  if (oauthPopup && !oauthPopup.closed) oauthPopup.close();
  oauthPopup = null;
  toast('OAuth token 已添加', 'ok');
}
window.addEventListener('message', handleOAuthMessage);

async function startOAuthLogin() {
  const btn = $('oauth-login');
  btn.disabled = true;
  oauthPopup = window.open('about:blank', 'codex-oauth', 'width=520,height=720');
  if (!oauthPopup) {
    btn.disabled = false;
    toast('请允许弹出窗口', 'err');
    return;
  }
  try {
    const res = await fetch('/api/oauth/codex/start');
    const data = await res.json();
    if (!res.ok || !data.auth_url) {
      oauthPopup.close();
      toast(data.error || 'OAuth 启动失败', 'err');
      return;
    }
    pendingOAuthState = data.state;
    pendingOAuthRedirectUri = data.redirect_uri || '';
    $('oauth-manual-input').value = '';
    $('oauth-manual-redirect').value = pendingOAuthRedirectUri;
    $('oauth-manual-tip').textContent = data.instructions || '登录后浏览器会跳到 localhost 回调地址，把地址栏里的完整地址粘贴回来。';
    openModal('oauth-manual-modal');
    oauthPopup.location.href = data.auth_url;
  } catch {
    oauthPopup.close();
    toast('OAuth 网络错误', 'err');
  } finally {
    btn.disabled = false;
  }
}

$('oauth-manual-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = $('oauth-manual-input').value.trim();
  if (!input) {
    toast('请粘贴回调地址或授权码', 'err');
    return;
  }
  const btn = $('oauth-manual-confirm');
  btn.disabled = true;
  try {
    const res = await fetch('/api/oauth/codex/complete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ callback_input: input }),
    });
    const data = await res.json();
    if (!res.ok || !data.success) {
      toast(data.error || 'OAuth 完成失败', 'err');
      return;
    }
    const item = data.item || normalizeTokenRecord(data.token || {}, 'codex oauth');
    const tokens = getTokens();
    tokens.push(item);
    setTokens(tokens);
    renderTokenList(tokens);
    localStorage.setItem('codex_oauth_last_token', JSON.stringify(data.token || {}));
    pendingOAuthState = '';
    pendingOAuthRedirectUri = '';
    if (oauthPopup && !oauthPopup.closed) oauthPopup.close();
    oauthPopup = null;
    closeModal($('oauth-manual-modal'));
    toast('OAuth token 已添加', 'ok');
  } catch {
    toast('OAuth 网络错误', 'err');
  } finally {
    btn.disabled = false;
  }
});

function renderTokenList(tokens) {
  selected.clear();
  if (!tokens.length) {
    toolbar.hidden = true;
    listEl.innerHTML = `
      <div class="empty">
        尚无 token ·
        <a href="#" data-open="upload-modal">上传</a>
        <span class="muted">或</span>
        <a href="#" data-open="paste-modal">粘贴 JSON</a>
      </div>`;
    listEl.querySelectorAll('a[data-open]').forEach(a => {
      a.onclick = (e) => { e.preventDefault(); openModal(a.dataset.open); };
    });
    return;
  }
  toolbar.hidden = false;
  listEl.innerHTML = tokens.map((t, i) => {
    const email = t.email || '';
    const acct = t.account_id || '';
    const primary = email || acct || '—';
    const sub = email && acct ? acct : '';
    const planType = t.plan_type || '';
    const planKey = normalizePlanType(planType) || 'unknown';
    return `
    <div class="card token-card" data-i="${i}" data-plan="${escapeHtml(planKey)}">
      <header class="tc-head">
        <label class="t-check">
          <input type="checkbox" class="row-check" data-i="${i}" disabled>
        </label>
        <div class="tc-id">
          <div class="tc-primary-line">
            ${planTypeBadge(planType)}
            <div class="tc-primary" title="${escapeHtml(primary)}">${escapeHtml(primary)}</div>
          </div>
          ${sub ? `<code class="tc-acct" title="${escapeHtml(acct)}" data-copy="${escapeHtml(acct)}">${escapeHtml(acct.slice(0, 24))}…</code>` : ''}
        </div>
        <button class="btn-act tc-refresh" title="查询 5h / 周 / 额度" data-act="refresh" data-i="${i}">${ICON.refresh}<span>查询</span></button>
      </header>
      <div class="tc-stats" id="ts-${i}">
        ${statsRow('5h 用量', null)}
        ${statsRow('周用量', null)}
        ${creditRow(null)}
      </div>
      <div class="tc-job" id="tj-${i}" hidden></div>
      <footer class="tc-foot">
        <button class="btn-act danger" title="删除" data-act="delete" data-i="${i}">${ICON.trash}<span>删除</span></button>
        <button class="btn-act" title="消耗 1 次已有重置额度，刷新 5h/周用量" data-act="consume" data-i="${i}" disabled>${ICON.bolt}<span>使用重置</span><span class="badge-num" id="cn-${i}">—</span></button>
        <button class="btn-act primary" title="获取 1 次重置额度（需 CDK）" data-act="reset" data-i="${i}" disabled>${ICON.reset}<span>获取重置额度</span></button>
      </footer>
    </div>`;
  }).join('');
  $('check-all').checked = false;
  updateSelectionUI();
  tokens.forEach((_, i) => refreshToken(i));
}

function updateSelectionUI() {
  const enabled = [...listEl.querySelectorAll('.row-check')].filter(cb => !cb.disabled);
  $('sel-count').textContent = `${selected.size} 选中`;
  $('check-all').disabled = enabled.length === 0;
  $('bulk-delete').disabled = selected.size === 0;
  $('bulk-reset').disabled = selected.size === 0;
}

$('check-all').onchange = (e) => {
  const on = e.target.checked;
  selected.clear();
  listEl.querySelectorAll('.row-check').forEach(cb => {
    if (cb.disabled) {
      cb.checked = false;
      return;
    }
    cb.checked = on;
    if (on) selected.add(+cb.dataset.i);
  });
  updateSelectionUI();
};

$('bulk-reset').onclick = bulkRequestReset;
$('toggle-density').onclick = () => {
  const cur = localStorage.getItem(STORAGE_DENSITY) || '2';
  applyDensity(cur === '2' ? '1' : '2');
};

function applyTokenFilter() {
  const elig = $('f-elig')?.value || 'all';
  localStorage.setItem(STORAGE_FILTER_ELIG, elig);
  let shown = 0;
  listEl.querySelectorAll('.token-card').forEach((card) => {
    const i = +card.dataset.i;
    const st = tokenStatus[i] || {};
    let ok = true;
    if (elig === 'yes' && st.eligible !== true) ok = false;
    if (elig === 'no' && st.eligible === true) ok = false;
    card.classList.toggle('is-hidden', !ok);
    if (ok) shown++;
  });
  const sc = $('sel-count');
  if (sc) sc.textContent = `${selected.size} 选中 · 显示 ${shown}`;
}

const _savedElig = localStorage.getItem(STORAGE_FILTER_ELIG);
if (_savedElig && $('f-elig')) $('f-elig').value = _savedElig;
$('f-elig').onchange = applyTokenFilter;

$('bulk-delete').onclick = async () => {
  if (!selected.size) return;
  const ok = await confirmDialog({
    title: '批量删除',
    message: `删除选中的 ${selected.size} 个 token？`,
    okText: '删除',
    danger: true,
  });
  if (!ok) return;
  const tokens = getTokens().filter((_, i) => !selected.has(i));
  setTokens(tokens);
  renderTokenList(tokens);
  toast('已删除', 'ok');
};

listEl.addEventListener('click', async (e) => {
  // copy account id
  const code = e.target.closest('code[data-copy]');
  if (code && code.dataset.copy) {
    try { await navigator.clipboard.writeText(code.dataset.copy); toast('已复制'); }
    catch { toast('复制失败', 'err'); }
    return;
  }
  const btn = e.target.closest('button[data-act]');
  if (!btn) return;
  const i = +btn.dataset.i;
  const act = btn.dataset.act;
  if (act === 'refresh') refreshToken(i);
  else if (act === 'reset') requestResetCredit(i);
  else if (act === 'consume') consumeResetCredit(i);
  else if (act === 'delete') deleteToken(i);
});

listEl.addEventListener('change', (e) => {
  const cb = e.target.closest('.row-check');
  if (!cb) return;
  const i = +cb.dataset.i;
  if (cb.checked) selected.add(i); else selected.delete(i);
  const enabled = [...listEl.querySelectorAll('.row-check')].filter(cb => !cb.disabled);
  $('check-all').checked = enabled.length > 0 && selected.size === enabled.length;
  updateSelectionUI();
});

function pickText(...values) {
  for (const value of values) {
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return '';
}

function pickNestedText(obj, ...keys) {
  if (!obj || typeof obj !== 'object') return '';
  return pickText(...keys.map((key) => obj[key]));
}

function normalizeTokenRecord(data, fallbackLabel) {
  data = data && typeof data === 'object' ? data : {};
  const token = pickText(data.access_token, data.accessToken, data.token);
  const accountId = pickText(
    data.account_id,
    data.accountId,
    data.chatgpt_account_id,
    data.user_id,
    pickNestedText(data.account, 'account_id', 'accountId', 'id'),
    pickNestedText(data.user, 'account_id', 'accountId', 'id'),
  );
  if (!token || !accountId) {
    throw new Error(`${fallbackLabel || 'token'} 缺少 access_token/token 或 account_id`);
  }
  const email = pickText(
    data.email,
    pickNestedText(data.account, 'email'),
    pickNestedText(data.user, 'email'),
  );
  return { token, account_id: accountId, email };
}

function parseTokenPayload(text, source = 'token') {
  const raw = text.trim();
  if (!raw) return [];
  let data;
  try {
    data = JSON.parse(raw);
  } catch {
    const lines = raw.split(/\n+/).map(line => line.trim()).filter(Boolean);
    if (lines.length <= 1) throw new Error('json 解析失败');
    return lines.flatMap((line, i) => parseTokenPayload(line, `${source} ${i + 1}`));
  }
  const items = Array.isArray(data) ? data : Array.isArray(data.tokens) ? data.tokens : [data];
  return items.map((item, i) => normalizeTokenRecord(item, `${source} ${i + 1}`));
}

async function importRecords(records, sourceLabel) {
  if (!records.length) { toast('未找到有效 token', 'err'); return 0; }
  const tokens = getTokens();
  const existing = new Map(tokens.map((t, i) => [t.account_id, i]));
  let added = 0, updated = 0;
  for (const r of records) {
    const row = { token: r.token, account_id: r.account_id, email: r.email || '' };
    const idx = existing.get(r.account_id);
    if (idx == null) {
      existing.set(r.account_id, tokens.length);
      tokens.push(row);
      added++;
    } else {
      tokens[idx] = { ...tokens[idx], ...row };
      updated++;
    }
  }
  setTokens(tokens);
  renderTokenList(tokens);
  const skipped = records.length - added - updated;
  const parts = [`新增 ${added}`];
  if (updated) parts.push(`更新 ${updated}`);
  if (skipped > 0) parts.push(`跳过 ${skipped}`);
  toast(parts.join(' · '), added || updated ? 'ok' : 'err');
  return added + updated;
}

// upload modal
const dropzone = $('dropzone');
const uploadInput = $('upload-files');
dropzone.onclick = () => uploadInput.click();
['dragenter','dragover'].forEach(ev =>
  dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.add('drag'); }));
['dragleave','drop'].forEach(ev =>
  dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.remove('drag'); }));
dropzone.addEventListener('drop', async (e) => {
  if (e.dataTransfer.files?.length) await handleUploadFiles(e.dataTransfer.files);
});
uploadInput.onchange = async (e) => {
  if (e.target.files.length) await handleUploadFiles(e.target.files);
  e.target.value = '';
};

async function handleUploadFiles(fileList) {
  const files = Array.from(fileList);
  try {
    const batches = await Promise.all(files.map(async (file) => {
      const text = await file.text();
      const name = file.name.replace(/\.json$/i, '') || 'token';
      return parseTokenPayload(text, name);
    }));
    const records = batches.flat();
    const n = await importRecords(records);
    if (n > 0) closeModal($('upload-modal'));
  } catch (err) {
    toast(err.message || '解析失败', 'err');
  }
}

// paste modal
$('paste-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = $('paste-input').value.trim();
  if (!text) { toast('请粘贴 JSON', 'err'); return; }
  try {
    const records = parseTokenPayload(text, '粘贴');
    const n = await importRecords(records);
    if (n > 0) closeModal($('paste-modal'));
  } catch (err) {
    toast(err.message || 'json 解析失败', 'err');
  }
});

const tokenStatus = {};  // i -> { p5h, pwk, credits, eligible, planType }

function updateTokenControls(i) {
  const st = tokenStatus[i] || {};
  const credits = Number(st.credits || 0);
  const card = listEl.querySelector(`.token-card[data-i="${i}"]`);
  if (!card) return;

  const checkbox = card.querySelector('.row-check');
  const resetBtn = card.querySelector('button[data-act="reset"]');
  const consumeBtn = card.querySelector('button[data-act="consume"]');
  if (checkbox) checkbox.disabled = false;
  if (resetBtn) resetBtn.disabled = false;
  if (consumeBtn) consumeBtn.disabled = credits <= 0;
  updateSelectionUI();
}

async function refreshToken(i) {
  const tokens = getTokens();
  const t = tokens[i];
  if (!t) return;
  const stats = $(`ts-${i}`);
  if (!stats) return;
  stats.innerHTML = '<div class="tc-stat-row"><span class="spin"></span><span class="muted">查询中…</span></div>';
  try {
    const res = await fetch('/api/token/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: t.token, account_id: t.account_id }),
    });
    const data = await res.json();
    if (!res.ok || !data.success) {
      stats.innerHTML = '<div class="tc-stat-row tc-err">✗ 查询失败</div>';
      tokenStatus[i] = { eligible: false, credits: 0 };
      updateTokenControls(i);
      return;
    }
    const usage = data.usage || {};
    const rateLimit = usage.rate_limit || {};
    const p = rateLimit.primary_window || {};
    const s = rateLimit.secondary_window || {};
    const credits = usage.rate_limit_reset_credits?.available_count ?? data.credits?.available_count ?? null;
    const eligible = eligibilityValue(data.eligibility);
    const planType = usage.plan_type || '';
    stats.innerHTML = eligibilityRow(eligible)
      + statsRow('5h 用量', p.used_percent ?? null)
      + statsRow('周用量', s.used_percent ?? null)
      + creditRow(credits);
    tokenStatus[i] = { p5h: p.used_percent ?? null, pwk: s.used_percent ?? null, credits, eligible, planType };
    tokens[i] = { ...t, plan_type: planType };
    setTokens(tokens);
    applyTokenPlanType(i, planType);
    const cn = $(`cn-${i}`);
    if (cn) cn.textContent = credits == null ? '—' : credits;
    updateTokenControls(i);
    applyTokenFilter();
  } catch {
    stats.innerHTML = '<div class="tc-stat-row tc-err">✗ 网络错误</div>';
    tokenStatus[i] = { eligible: false, credits: 0 };
    updateTokenControls(i);
    applyTokenFilter();
  }
}

async function refreshAll() {
  setConn('busy');
  const tokens = getTokens();
  for (let i = 0; i < tokens.length; i++) await refreshToken(i);
  setConn('active');
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const JOB_LABEL = { queued: '排队中…', running: '重置中…', success: '已完成', failed: '失败' };

function friendlyJobError(raw) {
  const s = String(raw || '').trim();
  if (/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i.test(s)) return '请重试或联系客服';
  return s || '重置失败，请联系商家';
}

function setCardJob(i, kind, msg) {
  const el = $(`tj-${i}`);
  if (!el) return;
  el.hidden = false;
  el.className = `tc-job ${kind || ''}`;
  const spin = kind === 'busy' ? '<span class="spin"></span>' : '';
  el.innerHTML = `${spin}<span>${escapeHtml(msg)}</span>`;
}
function clearCardJob(i, delay = 0) {
  const el = $(`tj-${i}`);
  if (!el) return;
  const hide = () => { el.hidden = true; el.innerHTML = ''; el.className = 'tc-job'; };
  if (delay) setTimeout(hide, delay); else hide();
}

async function pollResetJob(jobId, onProgress) {
  let last;
  for (let attempt = 0; attempt < 90; attempt++) {
    const res = await fetch(`/api/reset/jobs/${encodeURIComponent(jobId)}`);
    const job = await res.json();
    if (!res.ok) throw new Error(friendlyJobError(job.error));
    if (job.status !== last) { onProgress?.(job); last = job.status; }
    if (job.status === 'success') return job;
    if (job.status === 'failed') throw new Error(friendlyJobError(job.error));
    await sleep(1000);
  }
  throw new Error('重置仍在排队，请稍后刷新状态');
}

const BUY_CDK_URL = $('buy-cdk-link')?.href || '';
function promptBuyCDK(reason) {
  confirmDialog({
    title: '需要 CDK',
    message: `${reason}\n\n需要先购买并激活 CDK 才能重置额度。\n点击“购买”前往购买，“输入 CDK” 定位到输入框。`,
    okText: '购买',
    cancelText: '输入 CDK',
  }).then((ok) => {
    if (ok) {
      window.open(BUY_CDK_URL, '_blank', 'noopener');
    } else {
      const input = $('cdk-input');
      if (input) {
        input.scrollIntoView({ behavior: 'smooth', block: 'center' });
        input.focus();
      }
    }
  });
}

async function requestResetCredit(i) {
  const cdkRaw = localStorage.getItem(STORAGE_CDK);
  if (!cdkRaw) return promptBuyCDK('还未激活 CDK');
  const cdk = JSON.parse(cdkRaw);
  if (cdk.remaining_uses <= 0) return promptBuyCDK('当前 CDK 次数不足');

  const tokens = getTokens();
  const t = tokens[i];
  if (!t) return;

  // ensure we have usage to evaluate warning
  if (!tokenStatus[i]) {
    toast('查询中…');
    await refreshToken(i);
  }
  const st = tokenStatus[i] || {};
  const warn = st.pwk != null && st.pwk >= 80;
  const display = t.email || (t.account_id || '').slice(0, 16) + '…';
  const lines = [
    `将为 “${display}” 获取 1 次重置额度。`,
    `消耗 1 次 CDK（剩 ${cdk.remaining_uses}）。`,
  ];
  if (warn) lines.push(`⚠ 周用量已 ${Math.round(st.pwk)}%，是否确定？`);
  if (!(await confirmDialog({
    title: '重置额度',
    message: lines.join('\n'),
    okText: '确认获取',
    danger: warn,
  }))) return;

  setConn('busy');
  try {
    clearCardJob(i);
    const res = await fetch('/api/reset/execute', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        cdk_code: SELF_USE_MODE ? 'SELF_USE' : cdk.code,
        token: t.token,
        account_id: t.account_id,
        inviter_email: t.email || '',
      }),
    });
    const data = await res.json();
    if (!res.ok || !data.queued) {
      setCardJob(i, 'err', data.error || '入队失败');
      return;
    }
    setCardJob(i, 'busy', JOB_LABEL.queued);
    const job = await pollResetJob(data.job_id, (j) => {
      setCardJob(i, 'busy', JOB_LABEL[j.status] || j.status);
    });
    const updated = job.cdk || (job.result && job.result.cdk);
    if (updated) {
      cdk.used_count = updated.used_count;
      cdk.remaining_uses = updated.remaining_uses;
      localStorage.setItem(STORAGE_CDK, JSON.stringify(cdk));
      renderCDK(cdk);
    }
    setCardJob(i, 'ok', '获取成功 · 重置额度 +1');
    clearCardJob(i, 3000);
    await refreshToken(i);
  } catch (e) {
    setCardJob(i, 'err', e.message || '网络错误');
  } finally {
    setConn('active');
  }
}

async function consumeResetCredit(i) {
  const tokens = getTokens();
  const t = tokens[i];
  if (!t) return;

  if (!tokenStatus[i]) {
    setCardJob(i, 'busy', '查询中…');
    await refreshToken(i);
  }
  const st = tokenStatus[i] || {};
  if (!st.credits || st.credits <= 0) {
    setCardJob(i, 'err', '无可用重置额度，请先获取');
    clearCardJob(i, 4000);
    return;
  }

  const display = t.email || (t.account_id || '').slice(0, 16) + '…';
  if (!(await confirmDialog({
    title: '使用重置额度',
    message: `将为 “${display}” 消耗 1 次重置额度（剩 ${st.credits}）。5h 与周用量将被重置。`,
    okText: '确认使用',
  }))) return;

  setConn('busy');
  setCardJob(i, 'busy', '使用中…');
  try {
    const res = await fetch('/api/token/consume_credit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: t.token, account_id: t.account_id }),
    });
    const data = await res.json();
    if (!res.ok || !data.success) {
      setCardJob(i, 'err', data.error || '使用失败');
      clearCardJob(i, 5000);
      return;
    }
    setCardJob(i, 'ok', '重置成功');
    clearCardJob(i, 3000);
    await refreshToken(i);
  } catch (e) {
    setCardJob(i, 'err', e.message || '网络错误');
    clearCardJob(i, 5000);
  } finally {
    setConn('active');
  }
}

async function bulkRequestReset() {
  const ids = [...selected];
  if (!ids.length) return toast('请先选中 token', 'err');
  const cdkRaw = localStorage.getItem(STORAGE_CDK);
  if (!cdkRaw) return promptBuyCDK('还未激活 CDK');
  const cdk = JSON.parse(cdkRaw);

  const tokens = getTokens();
  const targets = ids.map(i => ({ i, t: tokens[i], s: tokenStatus[i] || {} })).filter(x => x.t);

  if (targets.length > cdk.remaining_uses) {
    return promptBuyCDK(`CDK 仅剩 ${cdk.remaining_uses} 次，需要 ${targets.length} 次`);
  }

  const highWk = targets.filter(({ i }) => {
    const s = tokenStatus[i];
    return s && s.pwk != null && s.pwk >= 80;
  });

  const lines = [
    `即将为 ${targets.length} 个 token 重置额度。`,
    `消耗 ${targets.length} 次 CDK（剩 ${cdk.remaining_uses}）。`,
  ];
  if (highWk.length) lines.push(`⚠ ${highWk.length} 个 token 周用量 ≥ 80%。`);
  if (!(await confirmDialog({
    title: '批量重置额度',
    message: lines.join('\n'),
    okText: '确认批量获取',
    danger: highWk.length > 0,
  }))) return;

  setConn('busy');
  let ok = 0, fail = 0;
  for (const { i } of targets) { clearCardJob(i); setCardJob(i, 'busy', '排队等待…'); }
  for (let idx = 0; idx < targets.length; idx++) {
    const { i, t } = targets[idx];
    setCardJob(i, 'busy', `提交中 (${idx + 1}/${targets.length})`);
    try {
      const res = await fetch('/api/reset/execute', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          cdk_code: SELF_USE_MODE ? 'SELF_USE' : cdk.code,
          token: t.token,
          account_id: t.account_id,
          inviter_email: t.email || '',
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.queued) {
        setCardJob(i, 'err', data.error || '入队失败');
        fail++;
        continue;
      }
      const job = await pollResetJob(data.job_id, (j) => {
        setCardJob(i, 'busy', JOB_LABEL[j.status] || j.status);
      });
      const updated = job.cdk || (job.result && job.result.cdk);
      if (updated) {
        cdk.used_count = updated.used_count;
        cdk.remaining_uses = updated.remaining_uses;
        localStorage.setItem(STORAGE_CDK, JSON.stringify(cdk));
        renderCDK(cdk);
      }
      setCardJob(i, 'ok', '获取成功 +1');
      clearCardJob(i, 3000);
      ok++;
      await refreshToken(i);
    } catch (e) {
      setCardJob(i, 'err', e.message || '网络错误');
      fail++;
    }
  }
  setConn('active');
  toast(`完成 · 成功 ${ok}${fail ? ` · 失败 ${fail}` : ''}`, fail ? 'err' : 'ok');
}

function deleteToken(i) {
  confirmDialog({
    title: '删除 token',
    message: '删除此 token？',
    okText: '删除',
    danger: true,
  }).then((ok) => {
    if (!ok) return;
    const tokens = getTokens();
    tokens.splice(i, 1);
    setTokens(tokens);
    renderTokenList(tokens);
    toast('已删除', 'ok');
  });
}

// ----- CDK history lookup (header button) -----
const historyPanel = $('history-lookup');
const historyInput = $('history-input');
const historyResult = $('history-result');

$('open-history').onclick = () => {
  historyPanel.hidden = !historyPanel.hidden;
  if (!historyPanel.hidden) {
    const cdk = JSON.parse(localStorage.getItem(STORAGE_CDK) || 'null');
    if (cdk?.code && !historyInput.value) historyInput.value = cdk.code;
    historyInput.focus();
  }
};
$('close-history').onclick = () => { historyPanel.hidden = true; };
historyInput.addEventListener('input', e => { e.target.value = e.target.value.toUpperCase(); });

$('history-form').onsubmit = async (e) => {
  e.preventDefault();
  const code = historyInput.value.trim().toUpperCase();
  if (!code) return;
  historyResult.innerHTML = '<div class="cdk-history-empty"><span class="spin"></span> 查询中…</div>';
  try {
    const res = await fetch(`/api/cdk/${encodeURIComponent(code)}/history`);
    const data = await res.json();
    if (!res.ok) {
      historyResult.innerHTML = `<div class="cdk-history-empty err">✗ ${escapeHtml(data.error || '查询失败')}</div>`;
      return;
    }
    const meta = `
      <div class="hl-meta">
        <span>code <b>${escapeHtml(data.code)}</b></span>
        <span>剩余 <b>${data.remaining_uses}</b> / ${data.max_uses}</span>
      </div>`;
    historyResult.innerHTML = meta + '<div id="hl-body"></div>';
    renderCDKHistory($('hl-body'), data);
  } catch {
    historyResult.innerHTML = '<div class="cdk-history-empty err">✗ 网络错误</div>';
  }
};

// ----- boot -----
loadCDK();
loadTokens();
