// admin login
const form = document.getElementById('login-form');
const errEl = document.getElementById('error-msg');

form.onsubmit = async (e) => {
  e.preventDefault();
  errEl.classList.remove('show');
  const username = document.getElementById('username').value;
  const password = document.getElementById('password').value;
  const btn = form.querySelector('button[type="submit"]');
  btn.disabled = true;
  try {
    const res = await fetch('/admin/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });
    if (res.ok) {
      window.location.href = '/admin';
    } else {
      errEl.textContent = '✗ 用户名或密码错误';
      errEl.classList.add('show');
    }
  } catch {
    errEl.textContent = '✗ 网络错误，请稍后重试';
    errEl.classList.add('show');
  } finally {
    btn.disabled = false;
  }
};

// theme bootstrap (shared key with app.js)
const STORAGE_THEME = 'codex_theme';
document.documentElement.dataset.theme =
  localStorage.getItem(STORAGE_THEME) ||
  (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
