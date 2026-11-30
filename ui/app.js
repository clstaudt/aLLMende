'use strict';

// The popover UI. All data comes from the main process through window.allmende
// (see electron/preload.js); the page itself has no access to Node or the network.

const api = window.allmende;
document.documentElement.dataset.platform = api.platform;

const $ = (id) => document.getElementById(id);
const ui = { state: null, app: {}, view: 'main', tab: 'pool', busy: false };

const STATUS_LABEL = {
  online: 'Available', busy: 'Busy', asleep: 'Asleep', standby: 'Standby', paused: 'Paused',
};

// Small line icons (24 × 24, stroked).
const ICONS = {
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  back: 'M15 18l-6-6 6-6',
  copy: 'M9 9h10v10H9zM5 15V5h10',
  check: 'M5 12.5l4.5 4.5L19 7',
  plus: 'M12 5v14M5 12h14',
};

function icon(name) {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(NS, 'path');
  path.setAttribute('d', ICONS[name]);
  path.setAttribute('fill', 'none');
  path.setAttribute('stroke', 'currentColor');
  path.setAttribute('stroke-width', '2');
  path.setAttribute('stroke-linecap', 'round');
  path.setAttribute('stroke-linejoin', 'round');
  svg.append(path);
  return svg;
}

// Build DOM nodes without innerHTML: h('div', { class: 'x', onclick }, 'text', child)
function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value == null || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? '' : value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    el.append(child instanceof Node ? child : String(child));
  }
  return el;
}

function tokens(n) {
  if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace(/\.0$/, '')}M`;
  if (n >= 1e3) return `${Math.round(n / 1e3)}k`;
  return String(n);
}

let toastTimer = null;
function toast(message, detail) {
  const el = $('toast');
  el.replaceChildren(message, detail ? h('small', {}, detail) : '');
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2400);
}

async function copy(text, message) {
  await api.copy(text);
  toast(message);
}

// --- rendering -----------------------------------------------------------------

function render(payload) {
  if (!payload) return;
  ui.state = payload.state;
  ui.app = payload.app || {};
  const s = ui.state;
  document.body.dataset.state = s ? s.sharing.state : 'offline';

  if (!s) {
    $('pool-line').textContent = ui.app.coreRunning ? 'Starting…' : 'Not connected';
    $('offline-text').textContent = ui.app.coreRunning ? 'Starting…'
      : ui.app.coreError || 'The node did not start.';
    return;
  }

  const inf = s.pool.inference;
  $('pool-line').textContent = `${s.pool.name} · ${inf.available ? `${inf.machines} available` : 'none available'}`;
  document.body.dataset.pool = inf.available ? 'available' : 'unavailable';
  $('status-text').textContent = s.sharing.reason;
  $('settings-status').textContent = s.sharing.reason;
  if (!ui.busy) $('share-toggle').checked = s.sharing.enabled;
  $('machine-line').textContent = `${s.node.name} · ${s.node.spec}`;
  $('endpoint-url').textContent = s.endpoint.base_url;
  renderPanel();
  if (ui.view === 'settings' && !ui.filled) fillSettings();
}

function renderPanel() {
  const s = ui.state;
  if (!s) return;
  const views = { pool: renderPool, models: renderModels, fair: renderFair };
  $('panel').replaceChildren(views[ui.tab](s));
  for (const tab of document.querySelectorAll('.tabs button')) {
    tab.setAttribute('aria-selected', String(tab.dataset.tab === ui.tab));
  }
}

function renderPool(s) {
  return h('div', {},
    h('ul', { class: 'list' }, s.pool.members.map((m) => h('li', { class: 'row' },
      h('span', { class: `dot s-${m.status}` }),
      h('div', { class: 'row-main' },
        h('div', { class: 'row-title' },
          m.self ? m.machine : m.owner,
          m.self ? h('span', { class: 'you' }, 'you') : h('span', { class: 'row-meta' }, ` · ${m.machine}`)),
        h('div', { class: 'row-sub' }, m.spec)),
      h('span', { class: `badge s-${m.status}` }, STATUS_LABEL[m.status] || m.status)))));
}

function renderModels(s) {
  return h('div', {},
    h('p', { class: 'panel-note' }, 'Click to copy.'),
    h('ul', { class: 'list' }, s.pool.models.map((m) => h('li', {
      class: 'row clickable',
      title: 'Copy the model name',
      onclick: () => copy(m.id, `Copied ${m.id}`),
    },
    h('span', { class: `dot ${m.available ? 's-online' : 's-asleep'}` }),
    h('div', { class: 'row-main' },
      h('div', { class: 'row-title mono' }, m.id),
      ),
    h('span', { class: 'badge' }, m.available ? `× ${m.available}` : '—')))));
}

function renderFair(s) {
  const L = s.ledger;
  const fill = h('div', { class: 'meter-fill' });
  fill.style.width = `${Math.min(100, (L.used_tokens / L.allowance) * 100).toFixed(1)}%`;
  return h('div', {},
    h('div', { class: 'stats' },
      h('div', { class: 'stat served' },
        h('div', { class: 'stat-num' }, tokens(L.served_tokens)),
        h('div', { class: 'stat-label' }, 'given')),
      h('div', { class: 'stat used' },
        h('div', { class: 'stat-num' }, tokens(L.used_tokens)),
        h('div', { class: 'stat-label' }, 'taken'))),
    h('div', { class: 'meter' }, fill),
    h('div', { class: 'meter-caption' },
      `${tokens(L.used_tokens)} / ${tokens(L.allowance)} this week`),
    h('h4', {}, 'Rules'),
    h('div', { class: 'chips' }, s.pool.policies.map((p) => h('span', { class: 'chip rule' }, p.title))),
    h('p', { class: 'fine' }, s.pool.policy_note));
}

// --- settings ------------------------------------------------------------------

function fillSettings() {
  const s = ui.state;
  if (!s) return;
  ui.filled = true;
  const st = s.settings;
  $('demo-quiet').checked = st.demo_quiet_pool;
  for (const radio of document.querySelectorAll('input[name="schedule"]')) {
    radio.checked = radio.value === st.schedule;
  }
  $('hours-from').value = st.hours_from;
  $('hours-to').value = st.hours_to;
  $('hours-from').disabled = $('hours-to').disabled = st.schedule !== 'hours';
  $('require-ac').checked = st.require_ac;
  $('require-idle').checked = st.require_idle;
  $('idle-minutes').value = st.idle_minutes;
  $('idle-minutes').disabled = !st.require_idle;
  for (const b of $('max-parallel').querySelectorAll('button')) {
    b.setAttribute('aria-pressed', String(Number(b.dataset.value) === st.max_parallel));
  }
  $('model-checks').replaceChildren(...s.self_models.map((m) => h('label', { class: 'opt' },
    h('input', {
      type: 'checkbox',
      value: m,
      checked: st.shared_models.includes(m),
      onchange: saveModels,
    }),
    h('span', { class: 'mono' }, m))));
  $('login-group').hidden = !ui.app.loginItemSupported;
  $('login-item').checked = !!ui.app.openAtLogin;
  $('version').textContent = s.version;
}

let savedTimer = null;
async function save(patch) {
  render(await api.updateSettings(patch));
  fillSettings();
  $('saved').classList.add('show');
  clearTimeout(savedTimer);
  savedTimer = setTimeout(() => $('saved').classList.remove('show'), 1400);
}

function saveModels() {
  const models = [...$('model-checks').querySelectorAll('input:checked')].map((i) => i.value);
  save({ shared_models: models });
}

function setView(view) {
  ui.view = view;
  $('view-main').hidden = view !== 'main';
  $('view-settings').hidden = view !== 'settings';
  $('btn-settings').hidden = view === 'settings';
  if (view === 'settings') {
    ui.filled = false;
    fillSettings();
  }
}

// --- wiring --------------------------------------------------------------------

$('btn-settings').append(icon('settings'));
$('btn-back').append(icon('back'));
$('btn-invite').append(icon('plus'), 'Invite');
$('endpoint-hint').prepend(icon('copy'));

$('share-toggle').addEventListener('change', async (e) => {
  ui.busy = true;
  try {
    render(await api.setSharing(e.target.checked));
  } finally {
    ui.busy = false;
  }
});

$('endpoint').addEventListener('click', () => {
  if (ui.state) copy(ui.state.endpoint.base_url, 'Copied');
});

for (const tab of document.querySelectorAll('.tabs button')) {
  tab.addEventListener('click', () => {
    ui.tab = tab.dataset.tab;
    renderPanel();
  });
}

$('btn-settings').addEventListener('click', () => setView('settings'));
$('btn-back').addEventListener('click', () => setView('main'));

for (const radio of document.querySelectorAll('input[name="schedule"]')) {
  radio.addEventListener('change', () => save({ schedule: radio.value }));
}
$('hours-from').addEventListener('change', (e) => e.target.value && save({ hours_from: e.target.value }));
$('hours-to').addEventListener('change', (e) => e.target.value && save({ hours_to: e.target.value }));
$('require-ac').addEventListener('change', (e) => save({ require_ac: e.target.checked }));
$('require-idle').addEventListener('change', (e) => save({ require_idle: e.target.checked }));
$('idle-minutes').addEventListener('change', (e) => {
  const minutes = Math.min(120, Math.max(1, parseInt(e.target.value, 10) || 5));
  save({ idle_minutes: minutes });
});
for (const b of $('max-parallel').querySelectorAll('button')) {
  b.addEventListener('click', () => save({ max_parallel: Number(b.dataset.value) }));
}
$('demo-quiet').addEventListener('change', (e) => save({ demo_quiet_pool: e.target.checked }));
$('login-item').addEventListener('change', async (e) => {
  render(await api.setLoginItem(e.target.checked));
  fillSettings();
});

$('btn-invite').addEventListener('click', async () => {
  try {
    const invite = await api.createInvite();
    toast(`Invite copied · ${invite.valid_hours} h`, invite.link);
  } catch {
    toast('Not running');
  }
});
$('btn-quit').addEventListener('click', () => api.quit());
$('btn-restart').addEventListener('click', () => api.restartCore());

document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (ui.view === 'settings') setView('main');
  else api.hide();
});

api.onState(render);
api.onShowView(({ view, tab }) => {
  ui.tab = tab || ui.tab;
  setView(view || 'main');
  renderPanel();
});
api.getState().then(render);
