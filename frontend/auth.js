/**
 * Shared Auth, API Helper, Theme Toggle, Notifications & Sign Out
 */

const AUTH_TOKEN_KEY = 'smartmarks_token';
const AUTH_USER_KEY = 'smartmarks_user';
const THEME_KEY = 'smartmarks_theme';

function getToken() {
  return localStorage.getItem(AUTH_TOKEN_KEY);
}

function getStoredUser() {
  try {
    return JSON.parse(localStorage.getItem(AUTH_USER_KEY) || 'null');
  } catch {
    return null;
  }
}

function saveSession(token, user) {
  localStorage.setItem(AUTH_TOKEN_KEY, token);
  localStorage.setItem(AUTH_USER_KEY, JSON.stringify(user));
}

function clearSession() {
  localStorage.removeItem(AUTH_TOKEN_KEY);
  localStorage.removeItem(AUTH_USER_KEY);
}

function showToast(msg, duration = 3200) {
  let el = document.getElementById('global-toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'global-toast';
    el.className = 'toast';
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add('hidden'), duration);
}

async function apiFetch(url, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}) };
  if (token) headers['Authorization'] = `Bearer ${token}`;
  if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  const resp = await fetch(url, { ...options, headers });
  if (resp.status === 401) {
    clearSession();
    if (!window.location.pathname.endsWith('/login') && window.location.pathname !== '/') {
      window.location.href = '/login';
    }
  }
  const isJson = (resp.headers.get('content-type') || '').includes('application/json');
  const data = isJson ? await resp.json() : await resp.blob();
  if (!resp.ok) {
    const detail = isJson && data.detail ? data.detail : `Request failed (${resp.status})`;
    throw new Error(detail);
  }
  return data;
}

function redirectByRole(role) {
  if (role === 'admin') window.location.href = '/admin';
  else if (role === 'teacher') window.location.href = '/teacher-dashboard';
  else if (role === 'parent') window.location.href = '/parent-dashboard';
  else window.location.href = '/student-dashboard';
}

async function requireAuth(allowedRoles = []) {
  const token = getToken();
  if (!token) {
    window.location.href = '/login';
    return null;
  }
  try {
    const res = await apiFetch('/api/auth/me');
    const user = res.user;
    saveSession(token, user);
    if (allowedRoles.length && !allowedRoles.includes(user.role)) {
      redirectByRole(user.role);
      return null;
    }
    const badge = document.getElementById('nav-user-badge');
    if (badge) badge.textContent = `${user.full_name} • ${user.role.toUpperCase()}`;
    return user;
  } catch {
    clearSession();
    window.location.href = '/login';
    return null;
  }
}

async function signOut() {
  try {
    await apiFetch('/api/auth/logout', { method: 'POST' });
  } catch {
    // ignore
  }
  clearSession();
  window.location.href = '/login';
}

function initTheme() {
  const saved = localStorage.getItem(THEME_KEY) || 'light';
  document.documentElement.setAttribute('data-theme', saved);
  const btn = document.getElementById('theme-toggle-btn');
  if (btn) {
    btn.textContent = saved === 'dark' ? '☀️ Light' : '🌙 Dark';
    btn.onclick = () => {
      const curr = document.documentElement.getAttribute('data-theme');
      const next = curr === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      localStorage.setItem(THEME_KEY, next);
      btn.textContent = next === 'dark' ? '☀️ Light' : '🌙 Dark';
    };
  }
}

async function loadNotifications() {
  const listEl = document.getElementById('notif-list');
  const countEl = document.getElementById('notif-count');
  if (!listEl || !countEl) return;
  try {
    const data = await apiFetch('/api/notifications');
    const unread = data.notifications.filter((n) => !n.is_read).length;
    countEl.textContent = unread > 0 ? `(${unread})` : '';
    if (!data.notifications.length) {
      listEl.innerHTML = '<div style="padding:0.75rem;color:var(--text-muted);font-size:0.84rem;">No notifications yet.</div>';
      return;
    }
    listEl.innerHTML = data.notifications
      .map(
        (n) => `
        <div style="padding:0.65rem 0.85rem;border-bottom:1px solid var(--border-hairline);opacity:${n.is_read ? 0.65 : 1};">
          <div style="font-weight:600;font-size:0.82rem;">${n.title}</div>
          <div style="font-size:0.78rem;color:var(--text-secondary);">${n.message}</div>
        </div>`
      )
      .join('');
  } catch {
    // ignore
  }
}

document.addEventListener('DOMContentLoaded', () => {
  initTheme();
  const signoutBtn = document.getElementById('signout-btn');
  if (signoutBtn) signoutBtn.onclick = signOut;

  document.querySelectorAll('.pw-eye[data-target]').forEach((btn) => {
    btn.onclick = () => {
      const inp = document.getElementById(btn.dataset.target);
      if (!inp) return;
      const isHidden = inp.type === 'password';
      inp.type = isHidden ? 'text' : 'password';
      btn.textContent = isHidden ? '🙈' : '👁️';
    };
  });

  const notifBtn = document.getElementById('notif-btn');
  const notifPanel = document.getElementById('notif-panel');
  if (notifBtn && notifPanel) {
    notifBtn.onclick = () => {
      notifPanel.classList.toggle('hidden');
      if (!notifPanel.classList.contains('hidden')) loadNotifications();
    };
  }
});
