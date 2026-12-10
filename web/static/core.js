/* SureClaim front end — core: templating, API client, session, router, shell, dialogs, auth screen.
 * Views live in views.js and register themselves with route(). No build step, no dependencies.
 */
'use strict';

/* ------------------------------------------------------------------ templating (escapes by default) */
class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
const raw = (s) => new Raw(String(s));
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
function htmlValue(v) {
  if (v instanceof Raw) return v.s;
  if (Array.isArray(v)) return v.map(htmlValue).join('');
  if (v === null || v === undefined || v === false) return '';
  return esc(v);
}
function html(strings, ...values) {
  let out = strings[0];
  values.forEach((v, i) => { out += htmlValue(v) + strings[i + 1]; });
  return new Raw(out);
}

/* ------------------------------------------------------------------ icons */
const ICONS = {
  shield: '<path d="M12 3l7 3v5c0 4.7-2.9 8.2-7 10-4.1-1.8-7-5.3-7-10V6l7-3z"/><path d="M9 12l2 2 4-4"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
  claim: '<path d="M7 3h10l3 3v15H4V6l3-3z"/><path d="M8 3v5h8V3M8 12h8M8 16h5"/>',
  policy: '<path d="M12 3l8 4v5c0 5-3.2 8-8 9-4.8-1-8-4-8-9V7l8-4z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  bell: '<path d="M18 8a6 6 0 00-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a7 7 0 0114 0v1"/>',
  users: '<circle cx="9" cy="8" r="3"/><path d="M3 21v-2a6 6 0 0112 0v2M16 3.5a3 3 0 010 5M17 14a5 5 0 014 5"/>',
  alert: '<path d="M12 3l9 16H3l9-16zM12 9v4M12 17h.01"/>',
  pulse: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  doc: '<path d="M6 3h9l4 4v14H6zM14 3v5h5M9 12h7M9 16h7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  logout: '<path d="M15 4h4v16h-4M10 17l5-5-5-5M15 12H3"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  back: '<path d="M15 6l-6 6 6 6"/>',
  chat: '<path d="M4 5h16v11H9l-5 4V5z"/><path d="M8 9h8M8 12h5"/>',
  car: '<path d="M5 16l1.5-5.5A2 2 0 018.4 9h7.2a2 2 0 011.9 1.5L19 16M4 16h16v3H4zM7 19v1M17 19v1"/>',
};
const icon = (name) => raw(`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ''}</svg>`);

/* ------------------------------------------------------------------ formatting */
const fmt = {
  money(v) {
    if (v === null || v === undefined || v === '') return '—';
    const n = Number(v);
    return Number.isFinite(n) ? '₹' + n.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : String(v);
  },
  date(v) {
    if (!v) return '—';
    const d = new Date(v.length === 10 ? v + 'T00:00:00' : v);
    return isNaN(d) ? v : d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  },
  datetime(v) {
    if (!v) return '—';
    const d = new Date(v);
    return isNaN(d) ? v : d.toLocaleString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  },
  ago(v) {
    if (!v) return '';
    const s = Math.round((Date.now() - new Date(v).getTime()) / 1000);
    if (s < 60) return 'just now';
    if (s < 3600) return Math.floor(s / 60) + 'm ago';
    if (s < 86400) return Math.floor(s / 3600) + 'h ago';
    if (s < 86400 * 7) return Math.floor(s / 86400) + 'd ago';
    return fmt.date(v);
  },
  bytes(n) { return n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(0) + ' KB' : (n / 1048576).toFixed(1) + ' MB'; },
  label(v) { return v ? String(v).replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase()) : '—'; },
  initials(name) { return (name || '?').split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join(''); },
  today() { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); },
};

const BADGE_CLASS = {
  ACTIVE: 'b-ok', APPROVED: 'b-ok', VALID: 'b-ok', CLEARED: 'b-ok', COMPLETED: 'b-ok', LOW: 'b-ok', online: 'b-ok',
  SUBMITTED: 'b-brand', IN_REVIEW: 'b-info', PENDING: 'b-warn', MEDIUM: 'b-warn', degraded: 'b-warn', EXPIRED: 'b-warn',
  REJECTED: 'b-bad', CANCELLED: 'b-bad', INVALID: 'b-bad', HIGH: 'b-bad', CONFIRMED_FRAUD: 'b-bad', DEACTIVATED: 'b-bad', offline: 'b-bad',
  LIKELY_COVERED: 'b-ok', LIKELY_NOT_COVERED: 'b-bad', NEEDS_REVIEW: 'b-warn', COVER: 'b-ok', EXCLUSION: 'b-bad', CONDITION: 'b-info',
  VERIFIED: 'b-ok', NOT_STARTED: 'b-warn', FAILED: 'b-bad', allowed: 'b-ok', denied: 'b-bad', error: 'b-warn',
  llm: 'b-ok', rules: 'b-info', 'rules-fallback': 'b-warn',
  read: 'b-info', create: 'b-brand', update: 'b-brand', delete: 'b-bad', ai_input: 'b-warn',
};
const badge = (value, text) => html`<span class="badge ${BADGE_CLASS[value] || ''}">${text || fmt.label(value)}</span>`;

/* ------------------------------------------------------------------ storage + session */
const store = {
  get(k) { try { return sessionStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { sessionStorage.setItem(k, v); } catch { /* private mode: session lasts until reload */ } },
  del(k) { try { sessionStorage.removeItem(k); } catch { /* ignore */ } },
};
const session = { token: null, role: null, accountId: null, email: null, name: null, expiresAt: 0 };
function loadSession() {
  try {
    const saved = JSON.parse(store.get('sureclaim.session') || 'null');
    if (saved && saved.expiresAt > Date.now()) Object.assign(session, saved);
  } catch { /* corrupted: start signed out */ }
}
function saveSession(login, email) {
  Object.assign(session, {
    token: login.access_token, role: login.role, accountId: login.account_id, email,
    name: null, expiresAt: Date.now() + (login.expires_in || 1800) * 1000,
  });
  store.set('sureclaim.session', JSON.stringify(session));
}
function signOut(message) {
  Object.assign(session, { token: null, role: null, accountId: null, email: null, name: null, expiresAt: 0 });
  store.del('sureclaim.session');
  shellBuilt = false;
  document.getElementById('toasts').replaceChildren();
  if (message) toast(message);
  if (location.hash && location.hash !== '#/') location.hash = '#/'; else render();
}
const isStaff = () => session.role === 'ADJUSTER' || session.role === 'ADMIN';
const isAdmin = () => session.role === 'ADMIN';
const isCustomer = () => session.role === 'CUSTOMER';

/* ------------------------------------------------------------------ API client (same-origin proxy) */
const FRIENDLY = {
  network_error: 'Cannot reach the SureClaim web server.',
  service_unavailable: null, // server already explains which service is down
  invalid_credentials: 'Email or password is incorrect (accounts lock for 15 minutes after 5 failed attempts).',
  account_deactivated: 'This account has been deactivated.',
  email_already_registered: 'An account with this email already exists.',
  underage_customer: 'You must be at least 18 years old to register.',
  invalid_current_password: 'Your current password is incorrect.',
  password_reuse: 'Choose a password different from your current one.',
  fir_required: 'Claims above ₹50,000 need an FIR (police report) number.',
  policy_not_active: 'Claims can only be made on an active policy.',
  claim_exceeds_sum_insured: 'The claim amount is higher than the policy’s sum insured.',
  incident_outside_policy_period: 'The incident date is outside the policy period.',
  incident_date_in_future: 'The incident date cannot be in the future.',
  duplicate_claim: 'A claim for this incident has already been submitted.',
  fir_document_required: 'Upload the FIR document before approving this claim.',
  fraud_assessment_pending: 'The fraud assessment has not arrived yet. Try again in a moment.',
  fraud_review_pending: 'This claim needs a completed fraud review before approval.',
  fraud_confirmed: 'Fraud was confirmed on this claim, so it cannot be approved.',
  support_unavailable: 'The claim support assistant is switched off right now.',
  coverage_check_unavailable: 'The coverage check couldn’t reach the policy wording service. Try again shortly.',
  policy_cancelled_cannot_renew: 'A cancelled policy can never be renewed.',
  renewal_window_not_open: 'Renewal opens 30 days before the policy ends.',
  renewal_grace_period_elapsed: 'The 90-day renewal grace period has passed.',
  vehicle_already_insured: 'This vehicle already has an active policy.',
  vehicle_too_old_for_comprehensive: 'This vehicle is too old for comprehensive cover. Choose third party.',
  quote_expired: 'This quote has expired. Get a new one.',
  document_already_uploaded: 'This exact file is already attached to the claim.',
  unsupported_media_type: 'Only PDF, JPEG and PNG files are accepted.',
  file_too_large: 'Files must be 10 MB or smaller.',
  payload_too_large: 'That request is too large to send.',
  rate_limited: null, // server says how many seconds to wait
  concurrent_modification: 'Someone else changed this record. Reload and try again.',
  kyc_required: 'Verify your identity (KYC) first. Open “Identity (KYC)” in the menu, it takes a minute.',
  kyc_verification_failed: 'Some of your details could not be verified. Check the highlighted fields.',
  kyc_already_verified: 'Your identity is already verified.',
  kyc_identity_in_use: 'This PAN or Aadhaar is already verified on another account.',
  kyc_attempts_exceeded: 'Too many failed attempts. You can try again 24 hours after the first failed attempt.',
  kyc_name_locked: 'Your name is locked to your verified ID and can’t be changed here.',
  customer_service_unavailable: 'We can’t verify your identity right now. Please try again shortly.',
  assistant_disabled: 'The policy assistant is switched off right now.',
  wording_unavailable: 'The policy wording isn’t available right now. Try again shortly.',
  // claim_exceeds_available_cover: the server's detail already says “You can claim up to ₹X on this policy.”
};
class ApiError extends Error {
  constructor(status, body) {
    const type = String((body && body.type) || 'error').split('/').pop();
    super(FRIENDLY[type] || (body && body.detail) || `Request failed (${status}).`);
    this.status = status; this.type = type; this.errors = (body && body.errors) || [];
  }
}
async function readJson(res) { try { return await res.json(); } catch { return null; } }

async function api(service, path, { method = 'GET', json, form, query, rawResponse = false } = {}) {
  const url = new URL(`/svc/${service}/api/v1/${path}`, location.origin);
  for (const [k, v] of Object.entries(query || {})) if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v);
  const headers = { Accept: 'application/json' };
  if (session.token) headers.Authorization = 'Bearer ' + session.token;
  let body;
  if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); } else if (form) body = form;
  let res;
  try { res = await fetch(url, { method, headers, body }); } catch { throw new ApiError(0, { type: 'network_error' }); }
  if (res.status === 401 && session.token && path !== 'auth/token') {
    signOut('Your session has ended. Please sign in again.');
    throw new ApiError(401, await readJson(res));
  }
  if (!res.ok) throw new ApiError(res.status, await readJson(res));
  if (rawResponse) return res;
  return res.status === 204 ? null : readJson(res);
}

/* ------------------------------------------------------------------ toasts, dialogs, forms */
function toast(message, kind = 'info') {
  const el = document.createElement('div');
  el.className = 'toast' + (kind === 'error' ? ' error' : '');
  el.textContent = message;
  const box = document.getElementById('toasts');
  while (box.children.length >= 3) box.firstElementChild.remove();
  box.append(el);
  setTimeout(() => el.remove(), kind === 'error' ? 6000 : 3500);
}

const handlers = { actions: {}, forms: {}, dialogActions: {}, dialogForms: {} };
const dialog = () => document.getElementById('dialog');
function openDialog(content, { actions = {}, forms = {}, mount } = {}) {
  const d = dialog();
  d.innerHTML = htmlValue(content);
  handlers.dialogActions = actions; handlers.dialogForms = forms;
  if (!d.open) d.showModal();
  if (mount) mount(d);
  const first = d.querySelector('input:not([type=hidden]), select, textarea');
  if (first) first.focus();
}
function closeDialog() { if (dialog().open) dialog().close(); }

function formErrorHtml(err) {
  const fields = err.errors
    .map((e) => `${(e.loc || []).filter((p) => p !== 'body').join(' › ')}: ${e.msg}`)
    .filter((s) => !s.startsWith(': '));
  return html`<div class="form-error">${err.message}${fields.length ? html`<ul>${fields.map((f) => html`<li>${f}</li>`)}</ul>` : ''}</div>`;
}
/** Marks the inputs named by field-level API errors (``loc: ["body", "<name>"]``) right on the field. */
function markFieldErrors(form, err) {
  for (const e of err.errors || []) {
    const name = (e.loc || []).filter((p) => p !== 'body').pop();
    const input = typeof name === 'string' ? form.querySelector(`[name="${CSS.escape(name)}"]`) : null;
    if (!input) continue;
    const field = input.closest('.field');
    input.classList.add('invalid'); input.setAttribute('aria-invalid', 'true');
    if (field) field.insertAdjacentHTML('beforeend', htmlValue(html`<small class="field-error">${e.msg}</small>`));
    input.addEventListener('input', () => {
      input.classList.remove('invalid'); input.removeAttribute('aria-invalid');
      if (field) field.querySelectorAll('.field-error').forEach((x) => x.remove());
    }, { once: true });
  }
}
/** Runs ``fn`` for a submitted form: disables its buttons, shows API errors inside the form and on the fields. */
async function submitting(form, fn) {
  const buttons = [...form.querySelectorAll('button')];
  form.querySelectorAll('.form-error, .field-error').forEach((e) => e.remove());
  form.querySelectorAll('.invalid').forEach((e) => { e.classList.remove('invalid'); e.removeAttribute('aria-invalid'); });
  buttons.forEach((b) => { b.disabled = true; });
  try {
    await fn();
  } catch (err) {
    if (!(err instanceof ApiError)) { console.error(err); err = new ApiError(0, { detail: 'Something went wrong.' }); }
    if (err.status !== 401) { form.insertAdjacentHTML('beforeend', htmlValue(formErrorHtml(err))); markFieldErrors(form, err); }
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}
function formData(form) {
  const out = {};
  for (const [k, v] of new FormData(form).entries()) if (typeof v === 'string') out[k] = v.trim();
  form.querySelectorAll('input[type=checkbox]').forEach((c) => { out[c.name] = c.checked; });
  return out;
}
const nullIfEmpty = (v) => (v === '' || v === undefined ? null : v);

document.addEventListener('click', (event) => {
  const el = event.target.closest('[data-action], tr[data-href]');
  if (!el) return;
  if (el.matches('tr[data-href]')) { if (!event.target.closest('a, button')) location.hash = el.dataset.href; return; }
  const name = el.dataset.action;
  if (name === 'close-dialog') { closeDialog(); return; }
  const inDialog = !!el.closest('dialog');
  const fn = (inDialog ? handlers.dialogActions : handlers.actions)[name] || handlers.actions[name];
  if (fn) { event.preventDefault(); fn(el, event); }
});
document.addEventListener('submit', (event) => {
  const form = event.target.closest('form[data-form]');
  if (!form) return;
  event.preventDefault();
  const inDialog = !!form.closest('dialog');
  const fn = (inDialog ? handlers.dialogForms : handlers.forms)[form.dataset.form];
  if (fn) submitting(form, () => fn(formData(form), form));
});

/* ------------------------------------------------------------------ router */
const routes = [];
/** Register a view. ``roles`` limits who may open it; ``nav`` names the sidebar item it highlights. */
function route(pattern, { roles, nav }, view) {
  const keys = [];
  const regex = new RegExp('^' + pattern.replace(/:(\w+)/g, (_, k) => { keys.push(k); return '([^/]+)'; }) + '$');
  routes.push({ regex, keys, roles, nav, view });
}
function currentLocation() {
  const hash = location.hash.slice(1) || '/';
  const [path, qs = ''] = hash.split('?');
  return { path, query: Object.fromEntries(new URLSearchParams(qs)) };
}
function hrefWith(query) {
  const { path, query: current } = currentLocation();
  const merged = { ...current, ...query };
  const qs = new URLSearchParams(Object.entries(merged).filter(([, v]) => v !== '' && v !== null && v !== undefined)).toString();
  return '#' + path + (qs ? '?' + qs : '');
}

let renderSeq = 0;
let shellBuilt = false;
async function render() {
  const seq = ++renderSeq;
  closeDialog();
  if (!session.token || session.expiresAt <= Date.now()) {
    shellBuilt = false;
    if (session.token) signOut('Your session has expired. Please sign in again.');
    else renderAuth();
    return;
  }
  if (!shellBuilt) buildShell();
  const { path, query } = currentLocation();
  let match = null;
  let params = {};
  for (const r of routes) {
    const m = path.match(r.regex);
    if (m && (!r.roles || r.roles.includes(session.role))) { match = r; r.keys.forEach((k, i) => { params[k] = decodeURIComponent(m[i + 1]); }); break; }
  }
  document.querySelectorAll('.nav-item').forEach((a) => a.classList.toggle('active', !!match && a.dataset.nav === match.nav));
  const activeNav = match && document.querySelector(`.nav-item[data-nav="${match.nav}"] span`);
  document.getElementById('appbar-section').textContent = activeNav ? activeNav.textContent : 'SureClaim';
  const main = document.getElementById('main');
  handlers.actions = {}; handlers.forms = {};
  if (!match) { page({ title: 'Page not found' }, html`<div class="card empty"><strong>Nothing here.</strong><a href="#/">Back to overview</a></div>`); return; }
  main.innerHTML = '<div class="loading"><div class="spinner"></div>Loading…</div>';
  try {
    await match.view(params, query, () => seq === renderSeq);
  } catch (err) {
    if (seq !== renderSeq || (err instanceof ApiError && err.status === 401)) return;
    console.error(err);
    const message = err instanceof ApiError ? err.message : 'Something went wrong while loading this page.';
    page({ title: err.status === 404 ? 'Not found' : 'Could not load this page' },
      html`<div class="card empty"><strong>${message}</strong><button class="btn btn-secondary btn-sm" data-action="retry">Try again</button></div>`,
      { actions: { retry: () => render() } });
  }
  refreshBadges();
}
/** Render a page into <main>. ``actions``/``forms`` are delegated handlers by data-action / data-form name. */
function page({ title, subtitle, actions: headerActions, crumb }, body, { actions = {}, forms = {}, mount } = {}) {
  handlers.actions = actions; handlers.forms = forms;
  document.title = `${title} · SureClaim`;
  const main = document.getElementById('main');
  main.innerHTML = htmlValue(html`
    <header class="topbar">
      <div>
        ${crumb ? html`<a class="crumb" href="${crumb.href}">${icon('back')}${crumb.label}</a>` : ''}
        <h1>${title}</h1>${subtitle ? html`<p>${subtitle}</p>` : ''}
      </div>
      ${headerActions ? html`<div class="top-actions">${headerActions}</div>` : ''}
    </header>
    ${body}`);
  if (mount) mount(main);
  main.focus({ preventScroll: true });
}
function pager(total, limit, offset) {
  if (total <= limit) return '';
  const prev = Math.max(0, offset - limit);
  return html`<div class="form-actions" style="align-items:center">
    <span class="muted small">${offset + 1}–${Math.min(total, offset + limit)} of ${total}</span>
    ${offset > 0 ? html`<a class="btn btn-secondary btn-sm" href="${hrefWith({ offset: prev || '' })}">Previous</a>` : ''}
    ${offset + limit < total ? html`<a class="btn btn-secondary btn-sm" href="${hrefWith({ offset: offset + limit })}">Next</a>` : ''}
  </div>`;
}
const emptyState = (title, text, action) => html`<div class="empty"><strong>${title}</strong>${text}${action ? html`<div style="margin-top:12px">${action}</div>` : ''}</div>`;

/* ------------------------------------------------------------------ shell */
function navItems() {
  if (isCustomer()) {
    return [['overview', '#/', 'grid', 'Overview'], ['policies', '#/policies', 'policy', 'My policies'],
      ['claims', '#/claims', 'claim', 'My claims'], ['assistant', '#/assistant', 'chat', 'Policy assistant'],
      ['notifications', '#/notifications', 'bell', 'Notifications'],
      ['kyc', '#/kyc', 'shield', 'Identity (KYC)'], ['profile', '#/profile', 'user', 'Profile']];
  }
  const items = [['overview', '#/', 'grid', 'Overview'], ['claims', '#/claims', 'claim', 'Claims'],
    ['fraud', '#/fraud', 'alert', 'Fraud review'], ['policies', '#/policies', 'policy', 'Policies'],
    ['assistant', '#/assistant', 'chat', 'Policy assistant']];
  if (isAdmin()) items.push(['customers', '#/customers', 'users', 'Customers & staff'], ['access-log', '#/access-log', 'doc', 'Access log']);
  items.push(['label', 'System'], ['health', '#/health', 'pulse', 'Platform health'], ['profile', '#/profile', 'user', 'Account']);
  return items;
}
function buildShell() {
  const root = document.getElementById('root');
  root.innerHTML = htmlValue(html`
    <div class="app">
      <aside>
        <div class="brand"><div class="brand-icon">${icon('shield')}</div>
          <span><span class="brand-name">SureClaim</span><span class="brand-sub">Motor Insurance</span></span></div>
        <nav aria-label="Main">
          ${navItems().map(([key, href, ic, label]) => key === 'label'
            ? html`<div class="nav-label">${href}</div>`
            : html`<a class="nav-item" data-nav="${key}" href="${href}">${icon(ic)}<span>${label}</span><b class="nav-count" data-count="${key}" hidden></b></a>`)}
        </nav>
        <div class="side-foot"><strong>${isCustomer() ? 'Customer portal' : 'Claims operations'}</strong>Need help? Use the policy assistant.</div>
      </aside>
      <div class="shell">
        <header class="appbar">
          <div class="appbar-path"><span>SureClaim</span><span class="sep">/</span><strong id="appbar-section">Overview</strong></div>
          <div class="appbar-right">
            <span class="appbar-date">${new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</span>
            <span class="env-tag" title="Local development build">Development</span>
            <div class="who"><div class="avatar" id="who-avatar">${fmt.initials(session.name || session.email)}</div>
              <div class="who-text"><strong id="who-name">${session.name || session.email || 'Signed in'}</strong><span>${fmt.label(session.role)}</span></div></div>
            <button class="btn btn-secondary btn-sm" data-action="sign-out" title="Sign out">${icon('logout')}<span>Sign out</span></button>
          </div>
        </header>
        <main id="main" tabindex="-1"></main>
        <footer class="app-footer">
          <span>© ${new Date().getFullYear()} SureClaim · Motor insurance policy and claims administration</span>
          <span>AI assessments are advisory; every claim decision is made by an authorised adjuster.</span>
        </footer>
      </div>
    </div>`);
  shellBuilt = true;
  if (isCustomer() && !session.name) {
    api('customer', 'customers/me').then((me) => {
      session.name = me.full_name; store.set('sureclaim.session', JSON.stringify(session));
      document.getElementById('who-name').textContent = me.full_name;
      document.getElementById('who-avatar').textContent = fmt.initials(me.full_name);
    }).catch(() => {});
  }
}
document.addEventListener('click', (event) => {
  const el = event.target.closest('[data-action="sign-out"]');
  if (el) { event.preventDefault(); signOut('Signed out.'); }
});

function setCount(key, n) {
  const el = document.querySelector(`[data-count="${key}"]`);
  if (!el) return;
  el.hidden = !n; el.textContent = n > 99 ? '99+' : String(n || '');
}
async function refreshBadges() {
  if (!session.token) return;
  try {
    if (isCustomer()) {
      const inbox = await api('notification', 'notifications', { query: { limit: 1 } });
      setCount('notifications', inbox.unread_count);
    } else {
      const queue = await api('fraud', 'fraud/assessments', { query: { review_status: 'PENDING', limit: 1 } });
      setCount('fraud', queue.total);
    }
  } catch { /* badges are best effort */ }
}
setInterval(() => { if (document.visibilityState === 'visible') refreshBadges(); }, 30000);

/* ------------------------------------------------------------------ auth screen */
function renderAuth(mode = 'signin') {
  document.title = 'Sign in · SureClaim';
  handlers.actions = {
    tab: (el) => renderAuth(el.dataset.mode),
    'use-admin': () => {
      const f = document.querySelector('form[data-form="signin"]');
      f.email.value = 'admin@insurer.example.com'; f.password.value = 'Admin-Pass-123'; f.requestSubmit();
    },
  };
  handlers.forms = {
    signin: async (d) => { await signIn(d.email, d.password); },
    register: async (d) => {
      await api('customer', 'customers', {
        method: 'POST',
        json: {
          full_name: d.full_name, email: d.email, phone: d.phone, date_of_birth: d.date_of_birth, password: d.password,
          address: { line1: d.line1, line2: nullIfEmpty(d.line2), city: d.city, state: d.state, pincode: d.pincode },
        },
      });
      toast('Account created. Welcome to SureClaim!');
      await signIn(d.email, d.password);
    },
  };
  const signinForm = html`
    <form data-form="signin" autocomplete="on">
      <div class="form-grid">
        <label class="field full"><span>Email</span><input name="email" type="email" required autocomplete="username"></label>
        <label class="field full"><span>Password</span><input name="password" type="password" required autocomplete="current-password"></label>
      </div>
      <div class="form-actions"><button class="btn btn-primary" style="width:100%">Sign in</button></div>
    </form>
    <p class="demo">Running locally? <button class="btn-link" data-action="use-admin">Sign in as the local admin</button>
      (created by <span class="mono">scripts/run_local.py</span>). Admins can add adjusters under Customers & staff.</p>`;
  const registerForm = html`
    <form data-form="register" autocomplete="on">
      <div class="form-grid">
        <label class="field full"><span>Full name</span><input name="full_name" required minlength="2" maxlength="100" autocomplete="name"></label>
        <label class="field"><span>Email</span><input name="email" type="email" required autocomplete="email"></label>
        <label class="field"><span>Mobile</span><input name="phone" required placeholder="98765 43210" autocomplete="tel"></label>
        <label class="field"><span>Date of birth</span><input name="date_of_birth" type="date" required max="${fmt.today()}"></label>
        <label class="field"><span>Password</span><input name="password" type="password" required minlength="10" autocomplete="new-password">
          <small>10+ characters with upper case, lower case and a digit.</small></label>
        <label class="field full"><span>Address</span><input name="line1" required maxlength="200" placeholder="House, street" autocomplete="address-line1"></label>
        <label class="field full"><input name="line2" maxlength="200" placeholder="Area, landmark (optional)" autocomplete="address-line2"></label>
        <label class="field"><span>City</span><input name="city" required maxlength="100" autocomplete="address-level2"></label>
        <label class="field"><span>State</span><input name="state" required maxlength="100" autocomplete="address-level1"></label>
        <label class="field"><span>PIN code</span><input name="pincode" required pattern="[1-9][0-9]{5}" inputmode="numeric" autocomplete="postal-code"></label>
      </div>
      <div class="form-actions"><button class="btn btn-primary" style="width:100%">Create account</button></div>
    </form>`;
  document.getElementById('root').innerHTML = htmlValue(html`
    <div class="auth">
      <section class="auth-hero">
        <div class="brand"><div class="brand-icon">${icon('shield')}</div>
          <span><span class="brand-name">SureClaim</span><span class="brand-sub">Motor Insurance</span></span></div>
        <div>
          <div class="auth-kicker">Policy &amp; claims administration</div>
          <h1>Motor insurance cover and claims, handled with care.</h1>
          <p>Purchase and renew car or two-wheeler policies, report a claim and follow its assessment from
            submission to settlement.</p>
          <ul>
            <li>Policies<span>Quotations, purchase and renewal</span></li>
            <li>Claims<span>Submission with a full audit trail</span></li>
            <li>Documents<span>FIR, licence and reports, verified</span></li>
            <li>Notifications<span>Updated at every status change</span></li>
          </ul>
        </div>
        <div class="auth-legal"><span>© ${new Date().getFullYear()} SureClaim</span><span>Local development build</span></div>
      </section>
      <section class="auth-panel">
        <div class="auth-card">
          <h2>${mode === 'signin' ? 'Sign in to your account' : 'Open a customer account'}</h2>
          <p class="lede">${mode === 'signin' ? 'Customers, adjusters and administrators sign in here.' : 'Register to obtain quotations, purchase cover and report claims.'}</p>
          <div class="tabs" role="tablist">
            <button class="${mode === 'signin' ? 'active' : ''}" data-action="tab" data-mode="signin" role="tab">Sign in</button>
            <button class="${mode === 'register' ? 'active' : ''}" data-action="tab" data-mode="register" role="tab">Register</button>
          </div>
          ${mode === 'signin' ? signinForm : registerForm}
          <div class="auth-secure">${icon('shield')}<span>Sessions end automatically when your sign-in expires.</span></div>
        </div>
      </section>
    </div>`);
  const first = document.querySelector('.auth form input');
  if (first) first.focus();
}
async function signIn(email, password) {
  const login = await api('customer', 'auth/token', { method: 'POST', json: { email, password } });
  saveSession(login, email);
  shellBuilt = false;
  toast(`Signed in as ${fmt.label(login.role)}.`);
  if (location.hash && location.hash !== '#/') location.hash = '#/'; else render();
}

window.addEventListener('hashchange', render);
loadSession();
