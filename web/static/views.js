/* SureClaim front end — views. Depends on core.js. */
'use strict';

const STAFF = ['ADJUSTER', 'ADMIN'];
const CLAIM_STATUSES = ['SUBMITTED', 'IN_REVIEW', 'APPROVED', 'REJECTED', 'CLOSED'];
const POLICY_STATUSES = ['ACTIVE', 'EXPIRED', 'CANCELLED'];
const DOC_TYPES = ['FIR', 'DRIVING_LICENCE', 'REGISTRATION_CERTIFICATE', 'REPAIR_ESTIMATE', 'INVOICE', 'PHOTO', 'OTHER'];
const FIR_THRESHOLD = 50000;

/** Resolve to ``fallback`` instead of failing the whole page when one service is down. */
const safe = (promise, fallback = null) => promise.catch((err) => { if (err.status === 401) throw err; return fallback; });
const platformStatus = () => fetch('/api/status').then((r) => r.json()).catch(() => []);
const options = (values, selected, labels = {}) =>
  values.map((v) => html`<option value="${v}" ${v === selected ? raw('selected') : ''}>${labels[v] || fmt.label(v)}</option>`);
const filterSelect = (name, values, selected, allLabel) => html`
  <select data-filter="${name}" aria-label="${fmt.label(name)}">
    <option value="">${allLabel}</option>${options(values, selected)}</select>`;
/** Filters are <select data-filter> / <input type=checkbox data-filter>; changing one rewrites the URL query. */
function bindFilters(root) {
  root.querySelectorAll('[data-filter]').forEach((el) => el.addEventListener('change', () => {
    const value = el.type === 'checkbox' ? (el.checked ? 'true' : '') : el.value;
    location.hash = hrefWith({ [el.dataset.filter]: value, offset: '' });
  }));
}
const offsetOf = (q) => Math.max(0, parseInt(q.offset || '0', 10) || 0);

/* FR-CUS-06: buying and claiming need verified KYC (POL-BR-27, CLM-BR-37). null = status unknown (service down). */
const kycStatus = () => (isCustomer() ? safe(api('customer', 'customers/me/kyc'), null) : Promise.resolve(null));
const kycBanner = (k) => (k && k.kyc_status !== 'VERIFIED'
  ? html`<div class="callout warn" style="margin-bottom:12px">${icon('shield')} <strong>Verify your identity to buy a policy or make a claim.</strong>
      It takes a minute with your PAN and Aadhaar. <a href="#/kyc">Complete KYC →</a></div>`
  : '');

/* ------------------------------------------------------------------ shared fragments */
function claimsTable(items, { staff = false } = {}) {
  if (!items.length) return emptyState('No claims yet.', staff ? 'Claims appear here when customers submit them.' : 'When you submit a claim you can follow it here.');
  return html`<div class="table-wrap"><table>
    <thead><tr><th>Claim</th><th>Policy</th><th>Incident</th><th class="num">Amount</th><th>Status</th>${staff ? html`<th>Fraud</th>` : ''}</tr></thead>
    <tbody>${items.map((c) => html`<tr class="clickable" data-href="#/claims/${c.id}">
      <td><a class="id-link" href="#/claims/${c.id}">${c.claim_number}</a><div class="muted small">${fmt.ago(c.submitted_at)}</div></td>
      <td class="mono">${c.policy_number}</td>
      <td>${fmt.date(c.incident_date)}<div class="muted small">${c.category ? fmt.label(c.category) : ''}</div></td>
      <td class="num">${fmt.money(c.claim_amount)}</td>
      <td>${badge(c.status)}</td>
      ${staff ? html`<td>${fraudCell(c.staff_view)}</td>` : ''}
    </tr>`)}</tbody></table></div>`;
}
function fraudCell(sv) {
  if (!sv || sv.fraud_risk_score === null || sv.fraud_risk_score === undefined) return html`<span class="muted small">Not assessed</span>`;
  if (sv.fraud_review_outcome) return badge(sv.fraud_review_outcome);
  if (sv.fraud_review_required) return badge('PENDING', `Review · ${sv.fraud_risk_score}`);
  return badge(sv.fraud_risk_level, `${fmt.label(sv.fraud_risk_level)} · ${sv.fraud_risk_score}`);
}
function scoreBar(score) {
  const color = score >= 70 ? 'var(--bad)' : score >= 40 ? 'var(--warn)' : 'var(--ok)';
  return html`<div class="score"><strong style="min-width:26px">${score}</strong><div class="score-bar"><i style="width:${Math.max(2, score)}%;background:${color}"></i></div></div>`;
}
const REF_HREF = { POLICY: '#/policies/', CLAIM: '#/claims/', CUSTOMER: '#/profile' };
function notificationList(items) {
  if (!items.length) return emptyState('You’re all caught up.', 'Updates about your policies and claims appear here.');
  return html`<div class="list">${items.map((n) => html`
    <div class="list-item ${n.read ? '' : 'unread'}">
      <div class="li-icon">${icon(n.reference_type === 'CLAIM' ? 'claim' : n.reference_type === 'POLICY' ? 'policy' : 'user')}</div>
      <div><div class="li-title">${n.title}</div><div class="li-body">${n.body}</div>
        <div style="margin-top:6px;display:flex;gap:12px">
          <button class="btn-link" data-action="open-notification" data-id="${n.id}" data-read="${n.read}"
            data-href="${REF_HREF[n.reference_type] + (n.reference_type === 'CUSTOMER' ? '' : n.reference_id)}">View</button>
          ${n.read ? '' : html`<button class="btn-link" data-action="mark-read" data-id="${n.id}">Mark as read</button>`}
        </div></div>
      <div class="li-meta">${fmt.ago(n.created_at)}</div>
    </div>`)}</div>`;
}
const notificationActions = {
  'mark-read': async (el) => {
    try { await api('notification', `notifications/${el.dataset.id}/read`, { method: 'POST' }); render(); } catch (e) { toast(e.message, 'error'); }
  },
  'open-notification': async (el) => {
    if (el.dataset.read !== 'true') await safe(api('notification', `notifications/${el.dataset.id}/read`, { method: 'POST' }));
    if (location.hash === el.dataset.href) render(); else location.hash = el.dataset.href;
  },
};
function healthList(services) {
  if (!services.length) return emptyState('Status unavailable.', 'The web server could not check the services.');
  return html`<div class="services">${services.map((s) => html`
    <div class="service"><div><strong>${s.name}</strong><span class="port mono">127.0.0.1:${s.port}</span></div>${badge(s.status)}</div>`)}</div>`;
}
const metric = (label, value, foot, href) => html`
  <a class="card metric" href="${href || '#/'}"><div class="metric-label">${label}</div><div class="metric-value">${value}</div><div class="metric-foot">${foot}</div></a>`;

/* ------------------------------------------------------------------ overview */
route('/', { nav: 'overview' }, async (params, query, alive) => (isCustomer() ? customerOverview(alive) : staffOverview(alive)));

async function customerOverview(alive) {
  const [policies, claims, inbox, kyc] = await Promise.all([
    api('policy', 'policies', { query: { limit: 100 } }),
    api('claim', 'claims', { query: { limit: 100 } }),
    safe(api('notification', 'notifications', { query: { limit: 5 } }), { items: [], unread_count: 0 }),
    kycStatus(),
  ]);
  if (!alive()) return;
  const active = policies.items.filter((p) => p.status === 'ACTIVE');
  const open = claims.items.filter((c) => c.status === 'SUBMITTED' || c.status === 'IN_REVIEW');
  const approved = claims.items.filter((c) => c.approved_amount);
  const soon = active.filter((p) => (new Date(p.end_date) - Date.now()) / 86400000 <= 30);
  const firstName = (session.name || '').split(' ')[0];
  page({
    title: firstName ? `Hello, ${firstName}` : 'Overview',
    subtitle: 'Your cover, claims and updates in one place.',
    actions: html`<a class="btn btn-secondary" href="#/policies?quote=1">${icon('plus')}Get a quote</a>
      ${active.length ? html`<a class="btn btn-primary" href="#/claims/new">${icon('claim')}Make a claim</a>` : ''}`,
  }, html`
    ${kycBanner(kyc)}
    ${soon.map((p) => html`<div class="callout warn" style="margin-bottom:12px">Policy <strong>${p.policy_number}</strong> ends on ${fmt.date(p.end_date)}.
      <a href="#/policies/${p.id}">Renew it</a> to stay covered.</div>`)}
    <section class="metrics">
      ${metric('Active policies', active.length, `${policies.total} in total`, '#/policies?status=ACTIVE')}
      ${metric('Open claims', open.length, `${claims.total} submitted overall`, '#/claims')}
      ${metric('Approved payouts', fmt.money(approved.reduce((s, c) => s + Number(c.approved_amount), 0)), `${approved.length} claim(s) approved`, '#/claims?status=APPROVED')}
      ${metric('Unread updates', inbox.unread_count, 'Notifications', '#/notifications')}
    </section>
    <section class="grid-2">
      <article class="card panel"><div class="panel-header"><h2>Recent claims</h2><a class="small" href="#/claims">View all →</a></div>
        ${claimsTable(claims.items.slice(0, 5))}</article>
      <article class="card panel"><div class="panel-header"><h2>Latest updates</h2><a class="small" href="#/notifications">Inbox →</a></div>
        ${notificationList(inbox.items)}</article>
    </section>`, { actions: notificationActions });
}

async function staffOverview(alive) {
  const count = (svc, path, query) => safe(api(svc, path, { query: { ...query, limit: 1 } }).then((r) => r.total), '—');
  const [submitted, inReview, fraudPending, activePolicies, recent, queue, services] = await Promise.all([
    count('claim', 'claims', { status: 'SUBMITTED' }),
    count('claim', 'claims', { status: 'IN_REVIEW' }),
    count('fraud', 'fraud/assessments', { review_status: 'PENDING' }),
    count('policy', 'policies', { status: 'ACTIVE' }),
    api('claim', 'claims', { query: { limit: 8 } }),
    safe(api('fraud', 'fraud/assessments', { query: { review_status: 'PENDING', limit: 5 } }), { items: [] }),
    platformStatus(),
  ]);
  if (!alive()) return;
  page({ title: 'Claims workspace', subtitle: new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' }) }, html`
    <section class="metrics">
      ${metric('New claims', submitted, 'Waiting to be picked up', '#/claims?status=SUBMITTED')}
      ${metric('In review', inReview, 'Being worked on', '#/claims?status=IN_REVIEW')}
      ${metric('Fraud reviews', fraudPending, 'Need a decision', '#/fraud')}
      ${metric('Active policies', activePolicies, 'Across all customers', '#/policies?status=ACTIVE')}
    </section>
    <section class="grid-2">
      <article class="card panel"><div class="panel-header"><h2>Latest claims</h2><a class="small" href="#/claims">All claims →</a></div>
        ${claimsTable(recent.items, { staff: true })}</article>
      <div class="stack">
        <article class="card panel"><div class="panel-header"><h2>Fraud review queue</h2><a class="small" href="#/fraud">Open queue →</a></div>
          ${queue.items.length ? html`<div class="list">${queue.items.map((a) => html`
            <a class="list-item" href="#/fraud/${a.claim_id}" style="color:inherit;text-decoration:none">
              <div class="li-icon">${icon('alert')}</div>
              <div><div class="li-title">${a.claim_number}</div><div class="li-body">${a.flags.map((f) => fmt.label(f.code)).join(', ') || 'Above review threshold'}</div></div>
              <div>${badge(a.risk_level, String(a.risk_score))}</div></a>`)}</div>`
            : emptyState('Queue is clear.', 'No claims are waiting for a fraud decision.')}
        </article>
        <article class="card panel"><div class="panel-header"><h2>Platform health</h2><a class="small" href="#/health">Details →</a></div>${healthList(services)}</article>
      </div>
    </section>`);
}

/* ------------------------------------------------------------------ policies */
route('/policies', { nav: 'policies' }, async (params, query, alive) => {
  const offset = offsetOf(query);
  const [data, kyc] = await Promise.all([
    api('policy', 'policies', { query: { status: query.status, limit: 20, offset } }),
    kycStatus(),
  ]);
  if (!alive()) return;
  const rows = data.items.map((p) => html`<tr class="clickable" data-href="#/policies/${p.id}">
    <td><a class="id-link" href="#/policies/${p.id}">${p.policy_number}</a><div class="muted small">Term ${p.term_number}</div></td>
    <td>${p.vehicle.make} ${p.vehicle.model}<div class="muted small mono">${p.vehicle.registration_number}</div></td>
    <td>${fmt.label(p.policy_type)}</td>
    <td>${fmt.date(p.start_date)} – ${fmt.date(p.end_date)}</td>
    <td class="num">${fmt.money(p.premium.total_premium)}</td>
    <td>${badge(p.status)}</td></tr>`);
  page({
    title: isCustomer() ? 'My policies' : 'Policies',
    subtitle: isCustomer() ? 'Motor cover you have bought with SureClaim.' : 'All customer policies.',
    actions: isCustomer() ? html`<button class="btn btn-primary" data-action="quote">${icon('plus')}Get a quote</button>` : '',
  }, html`${kycBanner(kyc)}<article class="card panel">
      <div class="panel-header"><h2>${data.total} ${data.total === 1 ? 'policy' : 'policies'}</h2>
        <div class="filters">${filterSelect('status', POLICY_STATUSES, query.status, 'All statuses')}</div></div>
      ${data.items.length ? html`<div class="table-wrap"><table><thead><tr><th>Policy</th><th>Vehicle</th><th>Cover</th><th>Period</th>
        <th class="num">Premium</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table></div>${pager(data.total, 20, offset)}`
        : emptyState('No policies found.', isCustomer() ? 'Get a quote to insure your vehicle in a couple of minutes.' : '',
          isCustomer() ? html`<button class="btn btn-primary" data-action="quote">Get a quote</button>` : '')}
    </article>`, {
    actions: { quote: openQuoteDialog },
    mount: (root) => { bindFilters(root); if (query.quote && isCustomer()) openQuoteDialog(); },
  });
});

function openQuoteDialog() {
  const year = new Date().getFullYear();
  openDialog(html`
    <h2>Get a quote</h2><p class="sub">Prices include 18% GST. A quote is valid for 7 days.</p>
    <form data-form="quote">
      <div class="form-grid">
        <label class="field"><span>Cover</span><select name="policy_type">
          <option value="COMPREHENSIVE">Comprehensive (own damage + third party)</option><option value="THIRD_PARTY">Third party only</option></select></label>
        <label class="field"><span>Vehicle type</span><select name="vehicle_type"><option value="PRIVATE_CAR">Private car</option><option value="TWO_WHEELER">Two-wheeler</option></select></label>
        <label class="field"><span>Registration number</span><input name="registration_number" required placeholder="MH12AB1234" maxlength="13" style="text-transform:uppercase"></label>
        <label class="field"><span>Year of manufacture</span><input name="manufacture_year" type="number" required min="1980" max="${year}" value="${year - 2}"></label>
        <label class="field"><span>Make</span><input name="make" required maxlength="50" placeholder="Hyundai"></label>
        <label class="field"><span>Model</span><input name="model" required maxlength="50" placeholder="Creta"></label>
        <label class="field"><span>Engine (cc)</span><input name="engine_cc" type="number" required min="50" max="8000" value="1197"></label>
        <label class="field"><span>Insured declared value (₹)</span><input name="idv" type="number" min="1" step="0.01" placeholder="Optional">
          <small>Comprehensive only. Leave blank for the standard value.</small></label>
      </div>
      <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Cancel</button>
        <button class="btn btn-primary">Calculate premium</button></div>
    </form>`, {
    forms: {
      quote: async (d) => {
        const quote = await api('policy', 'quotes', {
          method: 'POST',
          json: {
            policy_type: d.policy_type,
            idv: d.policy_type === 'COMPREHENSIVE' && d.idv ? Number(d.idv).toFixed(2) : null,
            vehicle: {
              registration_number: d.registration_number.toUpperCase().replace(/[\s-]/g, ''), vehicle_type: d.vehicle_type,
              make: d.make, model: d.model, manufacture_year: Number(d.manufacture_year), engine_cc: Number(d.engine_cc),
            },
          },
        });
        showQuote(quote);
      },
    },
  });
}
function showQuote(q) {
  const pr = q.premium;
  openDialog(html`
    <h2>${fmt.money(pr.total_premium)} <span class="muted" style="font-size:14px;font-weight:600">/ year</span></h2>
    <p class="sub">${fmt.label(q.policy_type)} cover for ${q.vehicle.make} ${q.vehicle.model} (${q.vehicle.registration_number}). Valid until ${fmt.datetime(q.valid_until)}.</p>
    <div class="premium">
      <div><span>Sum insured</span><span>${fmt.money(q.sum_insured)}</span></div>
      <div><span>Third-party premium</span><span>${fmt.money(pr.tp_premium)}</span></div>
      <div><span>Own-damage premium</span><span>${fmt.money(pr.od_premium)}</span></div>
      <div><span>GST</span><span>${fmt.money(pr.gst)}</span></div>
      <div class="total"><span>Total</span><span>${fmt.money(pr.total_premium)}</span></div>
    </div>
    <form data-form="buy" style="margin-top:16px">
      <label class="field"><span>Cover starts</span><input name="start_date" type="date" min="${fmt.today()}" value="${fmt.today()}"></label>
      <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Not now</button>
        <button class="btn btn-primary">Buy policy</button></div>
    </form>`, {
    forms: {
      buy: async (d) => {
        const policy = await api('policy', 'policies', { method: 'POST', json: { quote_id: q.id, start_date: nullIfEmpty(d.start_date) } });
        closeDialog();
        toast(`Policy ${policy.policy_number} is active. A confirmation is on its way.`);
        location.hash = '#/policies/' + policy.id;
      },
    },
  });
}

route('/policies/:id', { nav: 'policies' }, async ({ id }, query, alive) => {
  const [p, history, claims] = await Promise.all([
    api('policy', `policies/${id}`),
    safe(api('policy', `policies/${id}/history`), []),
    safe(api('claim', 'claims', { query: { policy_id: id, limit: 20 } }), { items: [] }),
  ]);
  if (!alive()) return;
  const pr = p.premium;
  const canRenew = isCustomer() && p.status !== 'CANCELLED';
  const canCancel = (isCustomer() || isAdmin()) && p.status === 'ACTIVE';
  page({
    title: p.policy_number,
    subtitle: html`${badge(p.status)} &nbsp;${fmt.label(p.policy_type)} · ${p.vehicle.make} ${p.vehicle.model}`,
    crumb: { href: '#/policies', label: isCustomer() ? 'My policies' : 'Policies' },
    actions: html`
      ${isCustomer() && p.status === 'ACTIVE' ? html`<a class="btn btn-primary" href="#/claims/new?policy=${p.id}">${icon('claim')}Make a claim</a>` : ''}
      <a class="btn btn-secondary" href="#/assistant?policy=${p.id}">${icon('chat')}Ask about this policy</a>
      ${canRenew ? html`<button class="btn btn-secondary" data-action="renew">Renew</button>` : ''}
      ${canCancel ? html`<button class="btn btn-danger" data-action="cancel">Cancel policy</button>` : ''}`,
  }, html`
    ${p.status === 'CANCELLED' ? html`<div class="callout bad" style="margin-bottom:16px">Cancelled on ${fmt.datetime(p.cancelled_at)}${p.cancellation_reason ? ` — ${p.cancellation_reason}` : ''}. A cancelled policy can’t be renewed.</div>` : ''}
    <section class="grid-2">
      <div class="stack">
        <article class="card panel"><div class="panel-header"><h2>Cover</h2></div>
          <dl class="kv">
            <dt>Period</dt><dd>${fmt.date(p.start_date)} – ${fmt.date(p.end_date)} (term ${p.term_number})</dd>
            <dt>First insured</dt><dd>${fmt.date(p.inception_date)}</dd>
            <dt>Sum insured</dt><dd>${fmt.money(p.sum_insured)}</dd>
            <dt>Insured declared value</dt><dd>${fmt.money(p.idv)}</dd>
            ${isStaff() ? html`<dt>Customer</dt><dd class="mono">${p.customer_id}</dd>` : ''}
          </dl></article>
        <article class="card panel"><div class="panel-header"><h2>Vehicle</h2></div>
          <dl class="kv">
            <dt>Registration</dt><dd class="mono">${p.vehicle.registration_number}</dd>
            <dt>Vehicle</dt><dd>${p.vehicle.make} ${p.vehicle.model} · ${fmt.label(p.vehicle.vehicle_type)}</dd>
            <dt>Year</dt><dd>${p.vehicle.manufacture_year}</dd><dt>Engine</dt><dd>${p.vehicle.engine_cc} cc</dd>
          </dl></article>
        <article class="card panel"><div class="panel-header"><h2>Claims on this policy</h2></div>${claimsTable(claims.items, { staff: isStaff() })}</article>
      </div>
      <div class="stack">
        <article class="card panel"><div class="panel-header"><h2>Premium (current term)</h2></div>
          <div class="premium">
            <div><span>Third party</span><span>${fmt.money(pr.tp_premium)}</span></div>
            <div><span>Own damage</span><span>${fmt.money(pr.od_premium)}</span></div>
            <div><span>Net premium</span><span>${fmt.money(pr.net_premium)}</span></div>
            <div><span>GST</span><span>${fmt.money(pr.gst)}</span></div>
            <div class="total"><span>Total</span><span>${fmt.money(pr.total_premium)}</span></div>
          </div></article>
        <article class="card panel"><div class="panel-header"><h2>History</h2></div>
          ${history.length ? html`<ul class="timeline">${history.map((h) => html`<li><strong>${fmt.label(h.action)}</strong>
            ${h.to_status ? html` → ${badge(h.to_status)}` : ''}<div class="muted small">${fmt.datetime(h.occurred_at)}${h.reason ? ` · ${h.reason}` : ''}</div></li>`)}</ul>`
            : emptyState('No history yet.', '')}</article>
      </div>
    </section>`, {
    actions: {
      renew: async (el) => {
        el.disabled = true;
        try {
          const renewed = await api('policy', `policies/${id}/renew`, { method: 'POST' });
          toast(`Renewed until ${fmt.date(renewed.end_date)}.`); render();
        } catch (e) { toast(e.message, 'error'); el.disabled = false; }
      },
      cancel: () => openDialog(html`
        <h2>Cancel ${p.policy_number}?</h2><p class="sub">The vehicle will no longer be covered, and a cancelled policy can never be renewed.</p>
        <form data-form="cancel"><label class="field"><span>Reason</span><textarea name="reason" required minlength="5" maxlength="500" placeholder="For example: vehicle sold"></textarea></label>
          <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Keep policy</button>
            <button class="btn btn-danger">Cancel policy</button></div></form>`, {
        forms: {
          cancel: async (d) => {
            await api('policy', `policies/${id}/cancel`, { method: 'POST', json: { reason: d.reason } });
            closeDialog(); toast('Policy cancelled.'); render();
          },
        },
      }),
    },
  });
});

/* ------------------------------------------------------------------ claims */
route('/claims', { nav: 'claims' }, async (params, query, alive) => {
  const offset = offsetOf(query);
  const data = await api('claim', 'claims', {
    query: {
      status: query.status, limit: 20, offset,
      fraud_review_required: isStaff() ? query.fraud_review_required : undefined,
      customer_id: isStaff() ? query.customer_id : undefined,
    },
  });
  if (!alive()) return;
  page({
    title: isCustomer() ? 'My claims' : 'Claims',
    subtitle: isCustomer() ? 'Track every claim from submission to settlement.'
      : query.customer_id ? html`Claims of customer <span class="mono">${query.customer_id}</span> · <a href="#/claims">show all</a>`
        : 'Newest first. Open a claim to review, approve or reject it.',
    actions: isCustomer() ? html`<a class="btn btn-primary" href="#/claims/new">${icon('plus')}Make a claim</a>` : '',
  }, html`<article class="card panel">
    <div class="panel-header"><h2>${data.total} ${data.total === 1 ? 'claim' : 'claims'}</h2>
      <div class="filters">${filterSelect('status', CLAIM_STATUSES, query.status, 'All statuses')}
        ${isStaff() ? html`<label class="check small"><input type="checkbox" data-filter="fraud_review_required" ${query.fraud_review_required === 'true' ? raw('checked') : ''}>Needs fraud review</label>` : ''}</div></div>
    ${claimsTable(data.items, { staff: isStaff() })}${pager(data.total, 20, offset)}</article>`, { mount: bindFilters });
});

route('/claims/new', { nav: 'claims', roles: ['CUSTOMER'] }, async (params, query, alive) => {
  const [policies, kyc] = await Promise.all([api('policy', 'policies', { query: { status: 'ACTIVE', limit: 100 } }), kycStatus()]);
  if (!alive()) return;
  if (kyc && kyc.kyc_status !== 'VERIFIED') {
    page({ title: 'Make a claim', crumb: { href: '#/claims', label: 'My claims' } },
      html`<div class="card">${emptyState('Verify your identity before making a claim.',
        'We check your PAN and Aadhaar once, so claims can be paid to the right person.',
        html`<a class="btn btn-primary" href="#/kyc">Complete KYC</a>`)}</div>`);
    return;
  }
  if (!policies.items.length) {
    page({ title: 'Make a claim', crumb: { href: '#/claims', label: 'My claims' } },
      html`<div class="card">${emptyState('You need an active policy to make a claim.', 'Buy or renew a policy first.', html`<a class="btn btn-primary" href="#/policies?quote=1">Get a quote</a>`)}</div>`);
    return;
  }
  const chosen = query.policy || policies.items[0].id;
  page({ title: 'Make a claim', subtitle: 'Tell us what happened. You can add photos and documents right after submitting.', crumb: { href: '#/claims', label: 'My claims' } }, html`
    <section class="grid-2"><article class="card panel">
      <form data-form="claim">
        <div class="form-grid">
          <label class="field full"><span>Policy</span><select name="policy_id" required>
            ${policies.items.map((p) => html`<option value="${p.id}" ${p.id === chosen ? raw('selected') : ''}>${p.policy_number} · ${p.vehicle.registration_number} (${p.vehicle.make} ${p.vehicle.model}) · cover up to ${fmt.money(p.sum_insured)}</option>`)}
          </select></label>
          <label class="field"><span>Date of incident</span><input name="incident_date" type="date" required max="${fmt.today()}" value="${fmt.today()}"></label>
          <label class="field"><span>Time (approx.)</span><input name="incident_time" type="time"></label>
          <label class="field full"><span>Where did it happen?</span><input name="incident_location" required minlength="3" maxlength="200" placeholder="Road, area, city"></label>
          <label class="field full"><span>What happened?</span><textarea name="description" required minlength="20" maxlength="5000"
            placeholder="Describe the incident and the damage (at least 20 characters)."></textarea></label>
          <label class="field"><span>Estimated amount (₹)</span><input name="claim_amount" type="number" required min="1" step="0.01" max="10000000" id="claim-amount">
            <small id="cover-hint" aria-live="polite">Checking how much you can claim…</small></label>
          <label class="field"><span>FIR number</span><input name="fir_number" id="fir-number" maxlength="50" placeholder="Required above ₹50,000">
            <small id="fir-hint">Only needed for claims above ₹50,000.</small></label>
          <label class="check full"><input type="checkbox" name="has_witness">Someone witnessed the incident</label>
        </div>
        <div class="form-actions"><a class="btn btn-secondary" href="#/claims">Cancel</a><button class="btn btn-primary">Submit claim</button></div>
      </form></article>
      <article class="card panel"><div class="panel-header"><h2>What happens next</h2></div>
        <ul class="timeline">
          <li><strong>Submitted</strong><div class="muted small">You get a claim number straight away.</div></li>
          <li><strong>Add documents</strong><div class="muted small">Upload photos, your licence, RC, and the FIR if the claim is above ₹50,000.</div></li>
          <li><strong>In review</strong><div class="muted small">An adjuster checks the claim and documents.</div></li>
          <li><strong>Decision</strong><div class="muted small">You’re notified when it’s approved or rejected, and again when it’s settled.</div></li>
        </ul></article>
    </section>`, {
    forms: {
      claim: async (d) => {
        const claim = await api('claim', 'claims', {
          method: 'POST',
          json: {
            policy_id: d.policy_id, incident_date: d.incident_date, incident_time: nullIfEmpty(d.incident_time),
            incident_location: d.incident_location, description: d.description,
            claim_amount: Number(d.claim_amount).toFixed(2), fir_number: nullIfEmpty(d.fir_number), has_witness: d.has_witness,
          },
        });
        toast(`Claim ${claim.claim_number} submitted. Next, add your documents.`);
        location.hash = '#/claims/' + claim.id;
      },
    },
    mount: (root) => {
      const amount = root.querySelector('#claim-amount');
      const fir = root.querySelector('#fir-number');
      const hint = root.querySelector('#fir-hint');
      // FR-CLM-09 / CLM-BR-38: the field itself shows the remaining cover and refuses more (the server enforces it too).
      const policySelect = root.querySelector('select[name="policy_id"]');
      const coverHint = root.querySelector('#cover-hint');
      let cover = null;
      const checkAmount = () => {
        if (!cover) { amount.setCustomValidity(''); return; }
        const limit = Number(cover.available_cover);
        const over = amount.value !== '' && Number(amount.value) > limit;
        const msg = limit <= 0 ? 'There is no cover left on this policy for this term.' : `You can claim up to ${fmt.money(limit)} on this policy.`;
        amount.setCustomValidity(over || limit <= 0 ? msg : '');
        amount.classList.toggle('invalid', over || limit <= 0);
        coverHint.className = over || limit <= 0 ? 'hint-bad' : 'hint-ok';
        coverHint.textContent = over ? msg : `${msg} (${fmt.money(cover.approved_amount)} approved and ${fmt.money(cover.pending_amount)} in open claims of ${fmt.money(cover.sum_insured)}.)`;
      };
      const loadCover = async () => {
        cover = null; checkAmount();
        coverHint.className = ''; coverHint.textContent = 'Checking how much you can claim…';
        const id = policySelect.value;
        const c = await safe(api('claim', `policies/${encodeURIComponent(id)}/available-cover`), null);
        if (policySelect.value !== id) return; // the customer switched policy meanwhile
        if (!c) { coverHint.textContent = 'Couldn’t check the remaining cover right now; we’ll check it when you submit.'; return; }
        cover = c; amount.max = String(Math.max(0, Number(c.available_cover))); checkAmount();
      };
      policySelect.addEventListener('change', loadCover);
      amount.addEventListener('input', checkAmount);
      loadCover();
      amount.addEventListener('input', () => {
        const needed = Number(amount.value) > FIR_THRESHOLD;
        fir.required = needed;
        hint.textContent = needed ? 'Required: claims above ₹50,000 need a police report (FIR).' : 'Only needed for claims above ₹50,000.';
        hint.style.color = needed ? 'var(--warn)' : '';
      });
    },
  });
});

route('/claims/:id', { nav: 'claims' }, async ({ id }, query, alive) => {
  const [c, history, docs] = await Promise.all([
    api('claim', `claims/${id}`),
    safe(api('claim', `claims/${id}/history`), []),
    safe(api('document', `claims/${id}/documents`), null),
  ]);
  // FR-CLM-07: staff-only coverage check; 404 coverage_not_assessed simply means "not run yet".
  const coverage = c.staff_view ? await safe(api('claim', `claims/${id}/coverage`), null) : null;
  if (!alive()) return;
  const sv = c.staff_view;
  const settled = c.status === 'CLOSED' || c.status === 'REJECTED';
  const transitions = {
    SUBMITTED: html`<button class="btn btn-primary" data-action="start-review">Start review</button>`,
    IN_REVIEW: html`<button class="btn btn-danger" data-action="reject">Reject</button><button class="btn btn-ok" data-action="approve">Approve</button>`,
    APPROVED: html`<button class="btn btn-primary" data-action="close-claim">Close with settlement</button>`,
    REJECTED: html`<button class="btn btn-secondary" data-action="close-claim">Close claim</button>`,
  };
  page({
    title: c.claim_number,
    subtitle: html`${badge(c.status)} &nbsp;Policy <a href="#/policies/${c.policy_id}">${c.policy_number}</a> · submitted ${fmt.datetime(c.submitted_at)}`,
    crumb: { href: '#/claims', label: isCustomer() ? 'My claims' : 'Claims' },
    actions: isStaff() ? transitions[c.status] || '' : '',
  }, html`
    ${c.fir_required && !c.fir_document_received && !settled
      ? html`<div class="callout warn" style="margin-bottom:16px">This claim is above ₹50,000, so the FIR document must be uploaded before it can be approved.</div>` : ''}
    ${c.status === 'REJECTED' && c.rejection_reason ? html`<div class="callout bad" style="margin-bottom:16px"><strong>Rejected:</strong> ${c.rejection_reason}</div>` : ''}
    <section class="grid-2">
      <div class="stack">
        <article class="card panel"><div class="panel-header"><h2>Claim details</h2></div>
          <dl class="kv">
            <dt>Incident</dt><dd>${fmt.date(c.incident_date)}${c.incident_time ? ` at ${c.incident_time}` : ''}</dd>
            <dt>Location</dt><dd>${c.incident_location}</dd>
            <dt>Amount claimed</dt><dd><strong>${fmt.money(c.claim_amount)}</strong></dd>
            ${c.approved_amount ? html`<dt>Amount approved</dt><dd><strong style="color:var(--ok)">${fmt.money(c.approved_amount)}</strong></dd>` : ''}
            ${c.settlement_reference ? html`<dt>Settlement ref.</dt><dd class="mono">${c.settlement_reference}</dd>` : ''}
            <dt>FIR</dt><dd>${c.fir_number || (c.fir_required ? 'Required' : 'Not required')}${c.fir_required ? html` · ${c.fir_document_received ? badge('VALID', 'Document received') : badge('PENDING', 'Document missing')}` : ''}</dd>
            <dt>Category</dt><dd>${c.category ? html`${fmt.label(c.category)} · ${fmt.label(c.severity)} severity <span class="muted small">(AI suggestion)</span>` : '—'}</dd>
            ${c.closed_at ? html`<dt>Closed</dt><dd>${fmt.datetime(c.closed_at)}</dd>` : ''}
          </dl>
          <h3 class="small muted" style="margin:18px 0 6px;text-transform:uppercase;letter-spacing:.5px">Description</h3>
          <p class="prose">${c.description}</p></article>
        ${documentsPanel(c, docs)}
      </div>
      <div class="stack">
        ${sv ? coveragePanel(coverage) : ''}
        ${sv ? riskPanel(c, sv) : ''}
        ${supportPanel(c)}
        <article class="card panel"><div class="panel-header"><h2>Timeline</h2></div>
          <ul class="timeline">
            <li><strong>Submitted</strong><div class="muted small">${fmt.datetime(c.submitted_at)}</div></li>
            ${history.filter((h) => h.from_status).map((h) => html`<li><strong>${fmt.label(h.to_status)}</strong>
              <div class="muted small">${fmt.datetime(h.occurred_at)}${h.reason ? ` · ${h.reason}` : ''}</div></li>`)}
          </ul></article>
      </div>
    </section>`, (() => {
    const support = supportHandlers(c);
    return { actions: { ...claimActions(c), ...support.actions }, forms: { ...documentForms(c), ...support.forms }, mount: support.mount };
  })());
});

function documentsPanel(c, docs) {
  if (docs === null) return html`<article class="card panel"><div class="panel-header"><h2>Documents</h2></div>${emptyState('Documents are unavailable right now.', 'The document service did not respond.')}</article>`;
  const staff = isStaff();
  return html`<article class="card panel"><div class="panel-header"><h2>Documents</h2><span class="muted small">PDF, JPEG or PNG · up to 10 MB</span></div>
    ${docs.length ? html`<div class="table-wrap"><table><thead><tr><th>Type</th><th>File</th><th>Check</th><th>Uploaded</th><th></th></tr></thead><tbody>
      ${docs.map((d) => html`<tr>
        <td><strong>${fmt.label(d.doc_type)}</strong></td>
        <td>${d.original_filename}<div class="muted small">${fmt.bytes(d.size_bytes)}${d.staff_view && d.staff_view.duplicate_document ? html` · ${badge('HIGH', 'Duplicate file')}` : ''}</div></td>
        <td>${badge(d.validation_status)}
          ${d.staff_view && d.staff_view.issues.length ? html`<div class="muted small">${d.staff_view.issues.map((i) => i.message).join('; ')}</div>`
            : d.issue_codes.length ? html`<div class="muted small">${d.issue_codes.map(fmt.label).join(', ')}</div>` : ''}</td>
        <td class="small">${fmt.ago(d.uploaded_at)}</td>
        <td class="num" style="white-space:nowrap">
          <button class="btn btn-secondary btn-sm" data-action="download" data-id="${d.id}" data-name="${d.original_filename}" title="Download">${icon('download')}</button>
          ${staff ? html`<button class="btn btn-secondary btn-sm" data-action="verify" data-id="${d.id}" data-type="${d.doc_type}">Verify</button>` : ''}
        </td></tr>`)}</tbody></table></div>`
      : emptyState('No documents yet.', c.fir_required ? 'Start with the FIR, then add photos and your licence.' : 'Add photos of the damage, your licence and RC.')}
    ${c.status !== 'CLOSED' ? html`<form data-form="upload" style="margin-top:14px">
      <div class="filters">
        <select name="doc_type" aria-label="Document type" style="min-height:38px">${options(DOC_TYPES, c.fir_required && !c.fir_document_received ? 'FIR' : 'PHOTO')}</select>
        <input name="file" type="file" required accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" style="flex:1;min-width:200px;min-height:38px">
        <button class="btn btn-primary">Upload</button>
      </div></form>` : ''}
  </article>`;
}
function documentForms(c) {
  return {
    upload: async (d, form) => {
      const file = form.file.files[0];
      if (!file) return;
      if (file.size > 10 * 1024 * 1024) throw new ApiError(413, { type: 'file_too_large' });
      const body = new FormData();
      body.append('file', file); body.append('doc_type', d.doc_type);
      const doc = await api('document', `claims/${c.id}/documents`, { method: 'POST', form: body });
      toast(`${fmt.label(doc.doc_type)} uploaded${doc.validation_status === 'INVALID' ? ' — but it did not pass the automatic check.' : '.'}`);
      render();
    },
  };
}

/* ------------------------------------------------------------------ claim support chat (CLM-BR-42…45) */
const SUPPORT_SUGGESTIONS = ['What is the status of my claim?', 'Is my FIR document received?',
  'Which documents are missing?', 'When will I get my payout?'];
// One conversation per claim, kept only in this tab (the server keeps none).
const supportChat = { claimId: null, turns: [] };
// The badge says which branch of the LangGraph workflow produced the text the user sees.
const SUPPORT_PATHS = {
  rules: ['rules', 'Rules', 'Answered from fixed templates over the claim facts.'],
  'rules-fallback': ['rules-fallback', 'Rules fallback', 'The LLM was unavailable or the question was blocked, so the rules answered.'],
};
function supportPath(backend) {
  const [key, label, hint] = SUPPORT_PATHS[backend] || ['llm', `LLM · ${backend}`, 'Written by the LLM and checked against the claim facts.'];
  return html`<span title="${hint}">${badge(key, label)}</span>`;
}
function supportLog(pending) {
  if (!supportChat.turns.length && !pending) {
    return html`<div class="chat-intro"><strong>Ask about this claim.</strong>
      <span class="muted small">I answer from this claim’s status, FIR and settlement records. I can’t change or decide the claim.</span>
      <div class="suggestions">${SUPPORT_SUGGESTIONS.map((q) => html`<button type="button" class="chip" data-action="support-suggest" data-q="${q}">${q}</button>`)}</div></div>`;
  }
  return html`${supportChat.turns.map((t) => (t.role === 'user'
    ? html`<div class="msg user">${t.content}</div>`
    : html`<div class="msg bot"><div class="msg-text">${t.content}</div><div class="msg-meta">${supportPath(t.backend)}</div></div>`))}
    ${pending ? html`<div class="msg bot typing">Checking your claim…</div>` : ''}`;
}
function supportPanel(c) {
  if (supportChat.claimId !== c.id) { supportChat.claimId = c.id; supportChat.turns = []; }
  return html`<article class="card panel chat"><div class="panel-header"><h2>Ask about this claim</h2>
      ${supportChat.turns.length ? html`<button type="button" class="btn btn-secondary btn-sm" data-action="support-clear">New conversation</button>` : ''}</div>
    <div class="chat-log" id="support-log" aria-live="polite" style="min-height:160px;max-height:40vh">${supportLog(false)}</div>
    <form data-form="support" class="chat-form">
      <label class="field"><span class="sr-only">Your question</span>
        <textarea name="question" rows="2" required minlength="3" maxlength="1000" placeholder="For example: has my FIR been received?"></textarea></label>
      <button class="btn btn-primary">${icon('chat')}Send</button>
    </form></article>`;
}
function supportHandlers(c) {
  const redraw = (pending = false) => {
    const log = document.getElementById('support-log');
    if (!log) return;
    log.innerHTML = htmlValue(supportLog(pending));
    log.scrollTop = log.scrollHeight;
  };
  return {
    actions: {
      'support-suggest': (el) => { const f = document.querySelector('form[data-form="support"]'); f.question.value = el.dataset.q; f.requestSubmit(); },
      'support-clear': () => { supportChat.turns = []; render(); },
    },
    forms: {
      support: async (d, form) => {
        const question = d.question;
        supportChat.turns.push({ role: 'user', content: question });
        form.reset(); redraw(true);
        try {
          const reply = await api('claim', 'support/chat', { method: 'POST', json: { question, claim_id: c.id } });
          supportChat.turns.push({ role: 'assistant', content: reply.answer, backend: reply.ai_backend });
        } catch (err) {
          supportChat.turns.pop(); form.question.value = question;
          throw err;
        } finally { redraw(false); }
      },
    },
    mount: (main) => {
      const box = main.querySelector('form[data-form="support"] textarea');
      if (box) box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); box.form.requestSubmit(); } });
      redraw(false);
    },
  };
}

/* ------------------------------------------------------------------ policy assistant (FR-POL-07, POL-BR-30…35) */
const ASSISTANT_SUGGESTIONS = ['Is flood damage covered?', 'What is the deductible?',
  'What should I do after an accident?', 'Am I covered if the driver has no licence?'];
const WORDING_SCOPES = [['COMPREHENSIVE', 'Comprehensive policy wording'], ['THIRD_PARTY', 'Third-party policy wording']];
// The conversation lives only in this tab; recent turns are sent back with each question (the server keeps none).
const chat = { scopeKey: null, turns: [] };

function assistantTurn(t) {
  if (t.role === 'user') return html`<div class="msg user">${t.content}</div>`;
  const r = t.reply;
  return html`<div class="msg bot"><div class="msg-text">${r.answer}</div>
    ${r.citations.length ? html`<ul class="clauses">${r.citations.map((c) => html`
      <li class="${c.section === 'EXCLUSION' ? 'excluded' : ''}">
        <div class="clause-head"><span class="mono">${c.clause_id}</span>${badge(c.section)}<strong>${c.title}</strong></div>
        <p class="muted small">${c.excerpt}</p></li>`)}</ul>` : ''}
    <div class="msg-meta">Wording ${r.wording_version} · ${r.ai_backend} backend</div></div>`;
}
function assistantLog(pending) {
  if (!chat.turns.length && !pending) {
    return html`<div class="chat-intro"><strong>Ask me about your policy wording.</strong>
      <span class="muted small">I answer from the policy document and show the clauses I used. I can’t see your claims or decide them.</span>
      <div class="suggestions">${ASSISTANT_SUGGESTIONS.map((q) => html`<button type="button" class="chip" data-action="suggest" data-q="${q}">${q}</button>`)}</div></div>`;
  }
  return html`${chat.turns.map(assistantTurn)}${pending ? html`<div class="msg bot typing">Looking through the policy wording…</div>` : ''}`;
}

route('/assistant', { nav: 'assistant' }, async (params, query, alive) => {
  const policies = isCustomer() ? (await safe(api('policy', 'policies', { query: { limit: 50 } }), { items: [] })).items : [];
  let selected = query.policy ? policies.find((p) => p.id === query.policy) : null;
  if (query.policy && !selected) selected = await safe(api('policy', `policies/${query.policy}`), null);
  if (!alive()) return;
  const scope = query.policy ? { policy_id: query.policy }
    : query.type ? { policy_type: query.type }
      : policies.length ? { policy_id: policies[0].id } : { policy_type: 'COMPREHENSIVE' };
  const key = scope.policy_id ? `policy:${scope.policy_id}` : `type:${scope.policy_type}`;
  if (chat.scopeKey !== key) { chat.scopeKey = key; chat.turns = []; }
  const choices = [...policies];
  if (selected && !policies.some((p) => p.id === selected.id)) choices.unshift(selected);
  const redraw = (pending = false) => {
    const log = document.getElementById('chat-log');
    if (!log) return;
    log.innerHTML = htmlValue(assistantLog(pending));
    log.scrollTop = log.scrollHeight;
  };
  page({ title: 'Policy assistant', subtitle: 'Ask what a policy covers, excludes or requires. Answers quote the policy wording.' }, html`
    <section class="card panel chat">
      <div class="chat-top">
        <label class="field"><span>Answer from</span><select data-scope>
          ${choices.map((p) => html`<option value="policy:${p.id}" ${key === `policy:${p.id}` ? 'selected' : ''}>${p.policy_number} · ${fmt.label(p.policy_type)}</option>`)}
          ${WORDING_SCOPES.map(([v, label]) => html`<option value="type:${v}" ${key === `type:${v}` ? 'selected' : ''}>${label}</option>`)}
        </select></label>
        ${chat.turns.length ? html`<button type="button" class="btn btn-secondary btn-sm" data-action="clear-chat">New conversation</button>` : ''}
      </div>
      <div class="chat-log" id="chat-log" aria-live="polite">${assistantLog(false)}</div>
      <form data-form="ask" class="chat-form">
        <label class="field"><span class="sr-only">Your question</span>
          <textarea name="question" rows="2" required minlength="3" maxlength="500" placeholder="For example: is a cracked windscreen covered?"></textarea></label>
        <button class="btn btn-primary">${icon('chat')}Send</button>
      </form>
      <p class="muted small" style="margin:0">General guidance from the policy wording, not a claim decision. Only an adjuster can approve or reject a claim.</p>
    </section>`, {
    actions: {
      suggest: (el) => { const f = document.querySelector('form[data-form="ask"]'); f.question.value = el.dataset.q; f.requestSubmit(); },
      'clear-chat': () => { chat.turns = []; render(); },
    },
    forms: {
      ask: async (d, form) => {
        const question = d.question;
        const history = chat.turns.slice(-6).map((t) => ({ role: t.role, content: t.content.slice(0, 1000) }));
        chat.turns.push({ role: 'user', content: question });
        form.reset(); redraw(true);
        try {
          const reply = await api('policy', 'assistant/chat', { method: 'POST', json: { question, ...scope, history } });
          chat.turns.push({ role: 'assistant', content: reply.answer, reply });
        } catch (err) {
          chat.turns.pop(); form.question.value = question;
          throw err;
        } finally { redraw(false); }
      },
    },
    mount: (main) => {
      main.querySelector('[data-scope]').addEventListener('change', (e) => {
        const [kind, value] = e.target.value.split(':');
        location.hash = `#/assistant?${kind === 'policy' ? 'policy' : 'type'}=${encodeURIComponent(value)}`;
      });
      const box = main.querySelector('textarea[name="question"]');
      box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); box.form.requestSubmit(); } });
      redraw(false);
    },
  });
});

function coveragePanel(cv) {
  const rerun = html`<button class="btn btn-secondary btn-sm" data-action="recheck-coverage">${cv ? 'Re-run' : 'Run check'}</button>`;
  if (!cv) {
    return html`<article class="card panel"><div class="panel-header"><h2>Policy coverage</h2>${rerun}</div>
      <div class="callout">No coverage check is recorded for this claim yet. It runs when the claim is submitted; run it now to compare the claim with the policy wording.</div></article>`;
  }
  const excluded = new Set(cv.exclusions_triggered);
  return html`<article class="card panel" id="coverage"><div class="panel-header"><h2>Policy coverage</h2>${rerun}</div>
    <div class="coverage-verdict">${badge(cv.verdict)}<span class="muted small">${Math.round(cv.confidence * 100)}% confidence</span></div>
    <p class="small" style="margin:10px 0 0">${cv.rationale}</p>
    ${cv.cited_clauses.length ? html`<ul class="clauses">${cv.cited_clauses.map((cl) => html`
      <li class="${excluded.has(cl.clause_id) ? 'excluded' : ''}">
        <div class="clause-head"><span class="mono">${cl.clause_id}</span>${badge(cl.section)}<strong>${cl.title}</strong></div>
        <p class="muted small">${cl.excerpt}</p></li>`)}</ul>` : ''}
    ${cv.evidence.length ? html`<p class="small" style="margin:10px 0 0"><span class="muted">From the description:</span> ${cv.evidence.map((e) => html`<q>${e}</q>`).reduce((a, b) => html`${a}, ${b}`)}</p>` : ''}
    <p class="muted small" style="margin:12px 0 0">Wording ${cv.wording_version} · ${cv.retrieved_clause_ids.length} clauses retrieved · ${cv.ai_backend} backend · checked ${fmt.datetime(cv.assessed_at)}.
      Advisory only: read the cited clauses before deciding.</p></article>`;
}

function riskPanel(c, sv) {
  const assessed = sv.fraud_risk_score !== null && sv.fraud_risk_score !== undefined;
  return html`<article class="card panel"><div class="panel-header"><h2>Risk & AI triage</h2>
      ${assessed ? html`<a class="small" href="#/fraud/${c.id}">Fraud assessment →</a>` : ''}</div>
    ${assessed ? html`
      ${scoreBar(sv.fraud_risk_score)}
      <dl class="kv" style="margin-top:14px">
        <dt>Risk level</dt><dd>${badge(sv.fraud_risk_level)}</dd>
        <dt>Fraud review</dt><dd>${sv.fraud_review_outcome ? badge(sv.fraud_review_outcome) : sv.fraud_review_required ? badge('PENDING', 'Required') : 'Not required'}</dd>
        <dt>Flags</dt><dd>${sv.fraud_flags.length ? sv.fraud_flags.map(fmt.label).join(', ') : 'None'}</dd>
      </dl>` : html`<div class="callout">The fraud assessment hasn’t arrived yet. It runs automatically after submission.</div>`}
    <dl class="kv" style="margin-top:14px">
      <dt>AI confidence</dt><dd>${sv.ai_confidence !== null && sv.ai_confidence !== undefined ? Math.round(sv.ai_confidence * 100) + '%' : '—'}</dd>
      ${sv.ai_rationale ? html`<dt>AI rationale</dt><dd class="small">${sv.ai_rationale}</dd>` : ''}
      <dt>Sum insured</dt><dd>${fmt.money(sv.sum_insured)}</dd>
      <dt>Prior claims (12 m)</dt><dd>${sv.prior_claims_12m}</dd>
      <dt>Reported late</dt><dd>${sv.late_reported ? badge('MEDIUM', 'Yes') : 'No'}</dd>
      ${sv.policy_cancelled ? html`<dt>Policy</dt><dd>${badge('CANCELLED', 'Cancelled since')}</dd>` : ''}
      <dt>Adjuster</dt><dd class="mono">${sv.adjuster_id || 'Unassigned'}</dd>
    </dl>
    <p class="muted small" style="margin:12px 0 0">AI output is advisory. The adjuster makes the decision.</p></article>`;
}

function claimActions(c) {
  const transition = async (json, message) => {
    await api('claim', `claims/${c.id}/transitions`, { method: 'POST', json });
    closeDialog(); toast(message); render();
  };
  return {
    download: async (el) => {
      try {
        const res = await api('document', `documents/${el.dataset.id}/content`, { rawResponse: true });
        const url = URL.createObjectURL(await res.blob());
        const a = Object.assign(document.createElement('a'), { href: url, download: el.dataset.name || 'document' });
        document.body.append(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
      } catch (e) { toast(e.message, 'error'); }
    },
    verify: (el) => openDialog(html`
      <h2>Verify ${fmt.label(el.dataset.type)}</h2><p class="sub">Your decision overrides the automatic check and is recorded with your id.</p>
      <form data-form="verify"><div class="form-grid">
        <label class="field full"><span>Decision</span><select name="is_valid"><option value="true">Valid</option><option value="false">Invalid</option></select></label>
        <label class="field full"><span>Note</span><textarea name="note" required minlength="5" maxlength="500"></textarea></label></div>
        <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Cancel</button><button class="btn btn-primary">Save</button></div></form>`, {
      forms: {
        verify: async (d) => {
          await api('document', `documents/${el.dataset.id}/verification`, { method: 'POST', json: { is_valid: d.is_valid === 'true', note: d.note } });
          closeDialog(); toast('Verification saved.'); render();
        },
      },
    }),
    'recheck-coverage': async (el) => {
      el.disabled = true;
      try {
        const cv = await api('claim', `claims/${c.id}/coverage`, { method: 'POST' });
        toast(`Coverage check: ${fmt.label(cv.verdict).toLowerCase()}.`); render();
      } catch (e) { toast(e.message, 'error'); el.disabled = false; }
    },
    'start-review': async (el) => {
      el.disabled = true;
      try { await transition({ to_status: 'IN_REVIEW' }, 'Claim assigned to you and in review.'); } catch (e) { toast(e.message, 'error'); el.disabled = false; }
    },
    approve: () => openDialog(html`
      <h2>Approve ${c.claim_number}</h2><p class="sub">Claimed ${fmt.money(c.claim_amount)}. The approved amount can’t be higher.</p>
      <form data-form="approve"><div class="form-grid">
        <label class="field full"><span>Approved amount (₹)</span><input name="approved_amount" type="number" required min="0.01" step="0.01" max="${c.claim_amount}" value="${c.claim_amount}"></label>
        <label class="field full"><span>Note to the customer (optional)</span><textarea name="reason" maxlength="500"></textarea></label></div>
        <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Cancel</button><button class="btn btn-ok">Approve claim</button></div></form>`, {
      forms: { approve: (d) => transition({ to_status: 'APPROVED', approved_amount: Number(d.approved_amount).toFixed(2), reason: nullIfEmpty(d.reason) }, 'Claim approved.') },
    }),
    reject: () => openDialog(html`
      <h2>Reject ${c.claim_number}</h2><p class="sub">The reason is shown to the customer.</p>
      <form data-form="reject"><label class="field"><span>Reason</span><textarea name="reason" required minlength="5" maxlength="500"></textarea></label>
        <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Cancel</button><button class="btn btn-danger">Reject claim</button></div></form>`, {
      forms: { reject: (d) => transition({ to_status: 'REJECTED', reason: d.reason }, 'Claim rejected.') },
    }),
    'close-claim': () => openDialog(html`
      <h2>Close ${c.claim_number}</h2>
      <p class="sub">${c.status === 'APPROVED' ? `Record the payout reference for ${fmt.money(c.approved_amount)}.` : 'The claim will be archived as rejected.'}</p>
      <form data-form="close"><div class="form-grid">
        ${c.status === 'APPROVED' ? html`<label class="field full"><span>Settlement reference</span><input name="settlement_reference" required minlength="3" maxlength="50" placeholder="NEFT/UTR number"></label>` : ''}
        <label class="field full"><span>Note (optional)</span><input name="reason" maxlength="500"></label></div>
        <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Cancel</button><button class="btn btn-primary">Close claim</button></div></form>`, {
      forms: { close: (d) => transition({ to_status: 'CLOSED', settlement_reference: nullIfEmpty(d.settlement_reference), reason: nullIfEmpty(d.reason) }, 'Claim closed.') },
    }),
  };
}

/* ------------------------------------------------------------------ notifications */
route('/notifications', { nav: 'notifications', roles: ['CUSTOMER'] }, async (params, query, alive) => {
  const offset = offsetOf(query);
  const data = await api('notification', 'notifications', { query: { unread_only: query.unread_only, limit: 20, offset } });
  if (!alive()) return;
  page({
    title: 'Notifications',
    subtitle: data.unread_count ? `${data.unread_count} unread` : 'You’re all caught up.',
    actions: data.items.some((n) => !n.read) ? html`<button class="btn btn-secondary" data-action="read-all">Mark page as read</button>` : '',
  }, html`<article class="card panel">
      <div class="panel-header"><h2>Inbox</h2><div class="filters">
        <label class="check small"><input type="checkbox" data-filter="unread_only" ${query.unread_only === 'true' ? raw('checked') : ''}>Unread only</label></div></div>
      ${notificationList(data.items)}${pager(data.total, 20, offset)}</article>`, {
    mount: bindFilters,
    actions: {
      ...notificationActions,
      'read-all': async (el) => {
        el.disabled = true;
        await Promise.all(data.items.filter((n) => !n.read).map((n) => safe(api('notification', `notifications/${n.id}/read`, { method: 'POST' }))));
        render();
      },
    },
  });
});

/* ------------------------------------------------------------------ profile / account */
route('/profile', { nav: 'profile' }, async (params, query, alive) => {
  const me = isCustomer() ? await api('customer', 'customers/me') : null;
  if (!alive()) return;
  const passwordForm = html`<article class="card panel"><div class="panel-header"><h2>Change password</h2></div>
    <form data-form="password"><div class="form-grid">
      <label class="field full"><span>Current password</span><input name="current_password" type="password" required autocomplete="current-password"></label>
      <label class="field"><span>New password</span><input name="new_password" type="password" required minlength="10" autocomplete="new-password"></label>
      <label class="field"><span>Confirm new password</span><input name="confirm" type="password" required minlength="10" autocomplete="new-password"></label>
      <small class="full muted">10+ characters with upper case, lower case and a digit.</small></div>
      <div class="form-actions"><button class="btn btn-primary">Update password</button></div></form></article>`;
  const forms = {
    password: async (d, form) => {
      if (d.new_password !== d.confirm) throw new ApiError(422, { detail: 'The new passwords don’t match.' });
      await api('customer', 'customers/me/password', { method: 'POST', json: { current_password: d.current_password, new_password: d.new_password } });
      form.reset(); toast('Password updated.');
    },
    profile: async (d) => {
      const updated = await api('customer', 'customers/me', {
        method: 'PATCH',
        json: { full_name: d.full_name, phone: d.phone, address: { line1: d.line1, line2: nullIfEmpty(d.line2), city: d.city, state: d.state, pincode: d.pincode } },
      });
      session.name = updated.full_name; store.set('sureclaim.session', JSON.stringify(session));
      shellBuilt = false; toast('Profile saved.'); render();
    },
  };
  if (!me) {
    page({ title: 'Account', subtitle: 'Staff account settings.' }, html`<section class="grid-even">
      <article class="card panel"><div class="panel-header"><h2>Signed in as</h2></div><dl class="kv">
        <dt>Email</dt><dd>${session.email}</dd><dt>Role</dt><dd>${fmt.label(session.role)}</dd><dt>Account id</dt><dd class="mono">${session.accountId}</dd></dl></article>
      ${passwordForm}</section>`, { forms });
    return;
  }
  const a = me.address;
  page({
    title: 'Profile',
    subtitle: html`Customer since ${fmt.date(me.created_at)} · Identity ${badge(me.kyc_status, me.kyc_status === 'VERIFIED' ? 'Verified' : fmt.label(me.kyc_status))}`,
  }, html`<section class="grid-even">
    <article class="card panel"><div class="panel-header"><h2>Your details</h2></div>
      <form data-form="profile"><div class="form-grid">
        <label class="field full"><span>Full name</span><input name="full_name" required minlength="2" maxlength="100" value="${me.full_name}"
          ${me.kyc_status === 'VERIFIED' ? raw('readonly') : ''}>${me.kyc_status === 'VERIFIED' ? html`<small>Locked to your verified ID.</small>` : ''}</label>
        <label class="field"><span>Email</span><input value="${me.email}" disabled><small>Email can’t be changed.</small></label>
        <label class="field"><span>Mobile</span><input name="phone" required value="${me.phone}"></label>
        <label class="field"><span>Date of birth</span><input value="${fmt.date(me.date_of_birth)}" disabled></label>
        <label class="field full"><span>Address</span><input name="line1" required maxlength="200" value="${a.line1}"></label>
        <label class="field full"><input name="line2" maxlength="200" value="${a.line2 || ''}" placeholder="Area, landmark (optional)"></label>
        <label class="field"><span>City</span><input name="city" required maxlength="100" value="${a.city}"></label>
        <label class="field"><span>State</span><input name="state" required maxlength="100" value="${a.state}"></label>
        <label class="field"><span>PIN code</span><input name="pincode" required pattern="[1-9][0-9]{5}" value="${a.pincode}"></label>
      </div><div class="form-actions"><button class="btn btn-primary">Save changes</button></div></form></article>
    ${passwordForm}</section>`, { forms });
});

/* ------------------------------------------------------------------ fraud review (staff) */
route('/fraud', { nav: 'fraud', roles: STAFF }, async (params, query, alive) => {
  const offset = offsetOf(query);
  const reviewStatus = query.review_status || 'PENDING';
  const data = await api('fraud', 'fraud/assessments', { query: { review_status: reviewStatus === 'ALL' ? undefined : reviewStatus, risk_level: query.risk_level, limit: 20, offset } });
  if (!alive()) return;
  page({ title: 'Fraud review', subtitle: 'Highest risk first. Claims above the threshold can’t be approved until reviewed.' }, html`
    <article class="card panel">
      <div class="panel-header"><h2>${data.total} ${data.total === 1 ? 'assessment' : 'assessments'}</h2><div class="filters">
        <select data-filter="review_status" aria-label="Review status">${options(['PENDING', 'COMPLETED', 'NOT_REQUIRED', 'ALL'], reviewStatus, { ALL: 'All reviews' })}</select>
        ${filterSelect('risk_level', ['HIGH', 'MEDIUM', 'LOW'], query.risk_level, 'All risk levels')}</div></div>
      ${data.items.length ? html`<div class="table-wrap"><table><thead><tr><th>Claim</th><th style="width:180px">Risk score</th><th>Flags</th><th>Review</th><th>Assessed</th></tr></thead><tbody>
        ${data.items.map((a) => html`<tr class="clickable" data-href="#/fraud/${a.claim_id}">
          <td><a class="id-link" href="#/fraud/${a.claim_id}">${a.claim_number}</a><div class="muted small">v${a.assessment_version} · ${a.backend}</div></td>
          <td>${scoreBar(a.risk_score)}</td>
          <td class="small">${a.flags.map((f) => fmt.label(f.code)).join(', ') || '—'}</td>
          <td>${a.review ? badge(a.review.outcome) : badge(a.review_status)}</td>
          <td class="small">${fmt.ago(a.updated_at)}</td></tr>`)}</tbody></table></div>${pager(data.total, 20, offset)}`
        : emptyState('Nothing here.', reviewStatus === 'PENDING' ? 'No claims are waiting for a fraud decision.' : 'No assessments match these filters.')}
    </article>`, { mount: bindFilters });
});

route('/fraud/:claimId', { nav: 'fraud', roles: STAFF }, async ({ claimId }, query, alive) => {
  const a = await api('fraud', `fraud/assessments/${claimId}`);
  if (!alive()) return;
  const canReview = !(a.review_status === 'COMPLETED');
  page({
    title: `Fraud assessment · ${a.claim_number}`,
    subtitle: html`${badge(a.review_status)} &nbsp;Version ${a.assessment_version} · ${a.backend} · ${a.prompt_version}`,
    crumb: { href: '#/fraud', label: 'Fraud review' },
    actions: html`<a class="btn btn-secondary" href="#/claims/${a.claim_id}">${icon('claim')}Open claim</a>`,
  }, html`<section class="grid-2">
    <div class="stack">
      <article class="card panel"><div class="panel-header"><h2>Score</h2>${badge(a.risk_level)}</div>
        ${scoreBar(a.risk_score)}
        <p class="prose small" style="margin-top:12px">${a.rationale}</p>
        ${a.requires_manual_review ? html`<div class="callout warn" style="margin-top:12px">Manual review required before this claim can be approved.</div>` : ''}</article>
      <article class="card panel"><div class="panel-header"><h2>Flags</h2></div>
        ${a.flags.length ? a.flags.map((f) => html`<div class="flag"><strong>${fmt.label(f.code)}</strong><span class="muted">+${f.weight}</span><span class="muted small" style="grid-column:1/-1">${f.reason}</span></div>`)
          : emptyState('No flags raised.', '')}</article>
      <article class="card panel"><div class="panel-header"><h2>Assessment history</h2></div><div class="table-wrap"><table>
        <thead><tr><th>Version</th><th>Trigger</th><th class="num">Score</th><th>Flags</th><th>When</th></tr></thead><tbody>
        ${a.versions.map((v) => html`<tr><td>v${v.assessment_version}</td><td>${fmt.label(v.trigger)}</td><td class="num">${v.risk_score}</td>
          <td class="small">${v.flags.map(fmt.label).join(', ') || '—'}</td><td class="small">${fmt.datetime(v.assessed_at)}</td></tr>`)}</tbody></table></div></article>
    </div>
    <div class="stack">
      ${a.review ? html`<article class="card panel"><div class="panel-header"><h2>Review</h2>${badge(a.review.outcome)}</div><dl class="kv">
        <dt>Reviewer</dt><dd class="mono">${a.review.reviewer_id}</dd><dt>For version</dt><dd>v${a.review.assessment_version}</dd>
        <dt>When</dt><dd>${fmt.datetime(a.review.reviewed_at)}</dd><dt>Notes</dt><dd>${a.review.notes}</dd></dl>
        ${a.review_status === 'PENDING' ? html`<div class="callout warn" style="margin-top:12px">New evidence arrived after this review, so a fresh decision is needed.</div>` : ''}</article>` : ''}
      ${canReview ? html`<article class="card panel"><div class="panel-header"><h2>Record your decision</h2></div>
        <form data-form="review"><div class="form-grid">
          <label class="field full"><span>Outcome</span><select name="outcome"><option value="CLEARED">Cleared: no fraud found</option><option value="CONFIRMED_FRAUD">Confirmed fraud (final)</option></select></label>
          <label class="field full"><span>Notes</span><textarea name="notes" required minlength="5" maxlength="1000" placeholder="What did you check?"></textarea></label></div>
          <div class="form-actions"><button class="btn btn-primary">Submit review</button></div></form>
        <p class="muted small" style="margin:10px 0 0">Confirmed fraud is final: the claim can never be approved. The customer is not told about fraud reviews.</p></article>` : ''}
      <article class="card panel"><div class="panel-header"><h2>Claim</h2></div><dl class="kv">
        <dt>Claim id</dt><dd class="mono">${a.claim_id}</dd><dt>Customer</dt><dd class="mono">${a.customer_id}</dd>
        <dt>First assessed</dt><dd>${fmt.datetime(a.assessed_at)}</dd></dl></article>
    </div></section>`, {
    forms: {
      review: async (d) => {
        if (d.outcome === 'CONFIRMED_FRAUD' && !confirm('Confirming fraud is final. The claim can never be approved. Continue?')) return;
        await api('fraud', `fraud/assessments/${claimId}/review`, { method: 'POST', json: { outcome: d.outcome, notes: d.notes } });
        toast('Review recorded.'); render();
      },
    },
  });
});

/* ------------------------------------------------------------------ customers & staff (admin) */
route('/customers', { nav: 'customers', roles: ['ADMIN'] }, async (params, query, alive) => {
  const offset = offsetOf(query);
  const data = await api('customer', 'customers', { query: { status: query.status, limit: 20, offset } });
  if (!alive()) return;
  page({
    title: 'Customers & staff', subtitle: 'Customer accounts, and staff accounts for adjusters and admins.',
    actions: html`<button class="btn btn-primary" data-action="add-staff">${icon('plus')}Add staff member</button>`,
  }, html`<article class="card panel">
      <div class="panel-header"><h2>${data.total} ${data.total === 1 ? 'customer' : 'customers'}</h2>
        <div class="filters">${filterSelect('status', ['ACTIVE', 'DEACTIVATED'], query.status, 'All statuses')}</div></div>
      ${data.items.length ? html`<div class="table-wrap"><table><thead><tr><th>Name</th><th>Contact</th><th>City</th><th>Status</th><th>KYC</th><th>Joined</th><th></th></tr></thead><tbody>
        ${data.items.map((c) => html`<tr>
          <td><strong>${c.full_name}</strong><div class="muted small mono">${c.id}</div></td>
          <td>${c.email}<div class="muted small">${c.phone}</div></td>
          <td>${c.address.city}</td><td>${badge(c.status)}</td><td>${badge(c.kyc_status)}</td><td class="small">${fmt.date(c.created_at)}</td>
          <td class="num"><a class="btn btn-secondary btn-sm" href="#/claims?customer_id=${c.id}">Claims</a>
            ${c.status === 'ACTIVE' ? html`<button class="btn btn-danger btn-sm" data-action="deactivate" data-id="${c.id}" data-name="${c.full_name}">Deactivate</button>` : ''}</td>
        </tr>`)}</tbody></table></div>${pager(data.total, 20, offset)}`
        : emptyState('No customers yet.', 'Customers appear here after they register.')}
    </article>`, {
    mount: bindFilters,
    actions: {
      deactivate: (el) => openDialog(html`
        <h2>Deactivate ${el.dataset.name}?</h2><p class="sub">They won’t be able to sign in, buy policies or make claims. Their policies and claims are kept.</p>
        <div class="form-actions"><button class="btn btn-secondary" data-action="close-dialog">Cancel</button><button class="btn btn-danger" data-action="confirm">Deactivate</button></div>`, {
        actions: {
          confirm: async (btn) => {
            btn.disabled = true;
            try { await api('customer', `customers/${el.dataset.id}/deactivate`, { method: 'POST' }); closeDialog(); toast('Customer deactivated.'); render(); }
            catch (e) { toast(e.message, 'error'); btn.disabled = false; }
          },
        },
      }),
      'add-staff': () => openDialog(html`
        <h2>Add staff member</h2><p class="sub">They sign in with these details. Share the password securely.</p>
        <form data-form="staff"><div class="form-grid">
          <label class="field full"><span>Name</span><input name="display_name" required minlength="2" maxlength="100"></label>
          <label class="field full"><span>Work email</span><input name="email" type="email" required></label>
          <label class="field"><span>Role</span><select name="role"><option value="ADJUSTER">Adjuster</option><option value="ADMIN">Admin</option></select></label>
          <label class="field"><span>Temporary password</span><input name="password" type="password" required minlength="10" autocomplete="new-password"></label>
          <small class="full muted">10+ characters with upper case, lower case and a digit.</small></div>
          <div class="form-actions"><button type="button" class="btn btn-secondary" data-action="close-dialog">Cancel</button><button class="btn btn-primary">Create account</button></div></form>`, {
        forms: {
          staff: async (d) => {
            const staff = await api('customer', 'staff', { method: 'POST', json: d });
            closeDialog(); toast(`${fmt.label(staff.role)} account created for ${staff.email}.`);
          },
        },
      }),
    },
  });
});

/* ------------------------------------------------------------------ KYC (customer, FR-CUS-06) */
route('/kyc', { nav: 'kyc', roles: ['CUSTOMER'] }, async (params, query, alive) => {
  const [k, me] = await Promise.all([api('customer', 'customers/me/kyc'), api('customer', 'customers/me')]);
  if (!alive()) return;
  const verified = k.kyc_status === 'VERIFIED';
  const status = html`<article class="card panel"><div class="panel-header"><h2>Status</h2>${badge(k.kyc_status, verified ? 'Verified' : fmt.label(k.kyc_status))}</div>
    ${verified ? html`<dl class="kv"><dt>PAN</dt><dd class="mono">${k.pan_masked}</dd><dt>Aadhaar</dt><dd class="mono">${k.aadhaar_masked}</dd>
        <dt>Verified</dt><dd>${fmt.datetime(k.verified_at)}</dd></dl>
        <p class="muted small" style="margin:12px 0 0">You can buy policies and make claims. We keep only the last four characters of each number.</p>`
      : html`<p class="prose small">We verify your identity once before you buy a policy or make a claim, so cover and payouts go to the right person.</p>
        <ul class="small muted"><li>Your PAN and Aadhaar must be valid.</li><li>The name and date of birth must match your profile.</li>
          <li>We never store the full numbers: only the last four characters.</li></ul>
        ${k.kyc_status === 'FAILED' ? html`<div class="callout bad" style="margin-top:8px">Last attempt failed: ${k.failure_reasons.map(fmt.label).join(', ')}.</div>` : ''}`}
  </article>`;
  const form = verified ? '' : html`<article class="card panel"><div class="panel-header"><h2>Verify your identity</h2></div>
    <form data-form="kyc"><div class="form-grid">
      <label class="field"><span>PAN</span><input name="pan" required maxlength="12" placeholder="ABCPE1234F" autocomplete="off"
        pattern=" *[A-Za-z]{5} *[0-9]{4} *[A-Za-z] *" title="10 characters: 5 letters, 4 digits, 1 letter" style="text-transform:uppercase"></label>
      <label class="field"><span>Aadhaar number</span><input name="aadhaar_number" required maxlength="16" placeholder="1234 5678 9012" inputmode="numeric" autocomplete="off"
        pattern=" *[0-9]{4}[ -]?[0-9]{4}[ -]?[0-9]{4} *" title="12 digits"></label>
      <label class="field full"><span>Name as on your ID</span><input name="name_on_id" required minlength="2" maxlength="100" value="${me.full_name}">
        <small>Must match the name on your profile.</small></label>
      <label class="field"><span>Date of birth</span><input name="date_of_birth" type="date" required value="${me.date_of_birth}"></label>
    </div><div class="form-actions"><button class="btn btn-primary">Verify</button></div></form></article>`;
  page({ title: 'Identity (KYC)', subtitle: 'Needed once to buy a policy or make a claim.' },
    html`<section class="grid-even">${status}${form}</section>`, {
      forms: {
        kyc: async (d) => {
          await api('customer', 'customers/me/kyc', { method: 'POST', json: d });
          toast('Identity verified. You can now buy policies and make claims.');
          render();
        },
      },
    });
});

/* ------------------------------------------------------------------ access log (admin, SEC-12) */
const AUDITED_SERVICES = ['customer', 'policy', 'claim', 'document', 'fraud', 'notification'];
route('/access-log', { nav: 'access-log', roles: ['ADMIN'] }, async (params, query, alive) => {
  const offset = offsetOf(query);
  const service = AUDITED_SERVICES.includes(query.service) ? query.service : 'claim';
  const data = await api(service, 'access-log', {
    query: { action: query.action, actor_id: query.actor_id, resource_id: query.resource_id, limit: 50, offset },
  });
  if (!alive()) return;
  const rows = data.items.map((e) => html`<tr>
    <td class="small">${fmt.datetime(e.occurred_at)}</td>
    <td>${e.actor_id ? html`<span class="mono small">${e.actor_id}</span>` : html`<span class="muted small">anonymous</span>`}<div class="muted small">${e.actor_role || ''}</div></td>
    <td>${badge(e.action, fmt.label(e.action))}</td>
    <td class="small">${e.resource_type ? fmt.label(e.resource_type) : '—'}<div class="mono small muted">${e.resource_id || ''}</div></td>
    <td class="small mono">${e.method || ''} ${e.route || ''}${e.detail ? html`<div class="muted">${e.detail}</div>` : ''}</td>
    <td>${badge(e.outcome)}<div class="muted small">${e.status_code || ''}</div></td></tr>`);
  page({ title: 'Access log', subtitle: 'Who viewed or changed which record, and which records were sent to an AI model (SEC-12).' }, html`
    <article class="card panel">
      <div class="panel-header"><h2>${data.total} ${data.total === 1 ? 'entry' : 'entries'}</h2>
        <div class="filters">
          <select data-filter="service" aria-label="Service">${options(AUDITED_SERVICES, service, Object.fromEntries(AUDITED_SERVICES.map((s) => [s, fmt.label(s) + ' service'])))}</select>
          ${filterSelect('action', ['read', 'create', 'update', 'delete', 'ai_input'], query.action, 'All actions')}
        </div></div>
      <form data-form="search" class="filters" style="margin-bottom:12px">
        <input name="actor_id" placeholder="Actor id (e.g. ai:claim-decision)" value="${query.actor_id || ''}" style="max-width:260px">
        <input name="resource_id" placeholder="Record id" value="${query.resource_id || ''}" style="max-width:260px">
        <button class="btn btn-secondary btn-sm">Search</button></form>
      ${data.items.length ? html`<div class="table-wrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Record</th><th>Request</th><th>Outcome</th></tr></thead>
        <tbody>${rows}</tbody></table></div>${pager(data.total, 50, offset)}`
        : emptyState('No entries.', 'Nothing matches these filters yet.')}
    </article>`, {
    mount: bindFilters,
    forms: { search: async (d) => { location.hash = hrefWith({ actor_id: d.actor_id, resource_id: d.resource_id, offset: '' }); } },
  });
});

/* ------------------------------------------------------------------ platform health (staff) */
route('/health', { nav: 'health', roles: STAFF }, async (params, query, alive) => {
  const services = await platformStatus();
  if (!alive()) return;
  page({
    title: 'Platform health', subtitle: 'Live liveness checks of each microservice.',
    actions: html`<button class="btn btn-secondary" data-action="refresh">Refresh</button>`,
  }, html`<section class="grid-2">
      <article class="card panel"><div class="panel-header"><h2>Services</h2></div>${healthList(services)}</article>
      <article class="card panel"><div class="panel-header"><h2>API documentation</h2></div>
        <div class="list">${services.map((s) => html`<a class="list-item" style="color:inherit" href="http://127.0.0.1:${s.port}/docs" target="_blank" rel="noopener">
          <div class="li-icon">${icon('doc')}</div><div><div class="li-title">${s.name} service</div><div class="li-body">Swagger UI on port ${s.port}</div></div><div class="li-meta">↗</div></a>`)}</div>
      </article></section>`, { actions: { refresh: () => render() } });
});

render();
