/* Keenetic Swarm — клиентская часть (без внешних зависимостей). */

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

const state = {
  routers: [],
  wgServers: {},
  amneziaClients: [],
  amneziaPeerOptions: [],
  amneziaPeerServers: [],
  amneziaPeerOptionsErrors: [],
  amneziaPeerOptionsLoaded: false,
  amneziaPeerOptionsAutoRefreshed: false,
  awgServers: [],
  awgServerStates: {},
  groups: [],
  scheduledTasks: [],
  domainLists: [],
  domainListsDefaultsLoadedAt: '',
  domainListsSource: '',
  dohOptions: [],
  selectedWgRouter: null,
  selectedAmneziaRouter: null,
  selectedAwgServerId: null,
  selectedWgServerId: null,
  editingGroupId: null,
  editingRouterId: null,
  wgGeneratorOpen: false,
  wgCreateMode: 'generate',
  editingWgPeerId: null,
  currentWgServer: null,
  openDomainLists: new Set(),
};

let busy = false;
let qrData = null;

//------------------------------------Тема------------------------------------

const THEME_STORAGE_KEY = 'ks-theme';
const TAB_STORAGE_KEY = 'ks-active-tab';

function currentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
}

function updateThemeToggle() {
  const btn = $('#theme-toggle');
  if (!btn) return;
  const dark = currentTheme() === 'dark';
  const label = dark ? 'Включить дневную тему' : 'Включить ночную тему';
  btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
  btn.setAttribute('aria-label', label);
  btn.title = label;
}

function applyTheme(theme, persist = false) {
  document.documentElement.setAttribute('data-theme', theme);
  if (persist) {
    try { localStorage.setItem(THEME_STORAGE_KEY, theme); } catch (err) { /* localStorage недоступен */ }
  }
  updateThemeToggle();
}

function initTheme() {
  updateThemeToggle();
  const btn = $('#theme-toggle');
  if (btn) {
    btn.addEventListener('click', () => {
      applyTheme(currentTheme() === 'dark' ? 'light' : 'dark', true);
    });
  }
  // Если пользователь не выбрал тему вручную, следуем за системной.
  if (window.matchMedia) {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (event) => {
      let saved = null;
      try { saved = localStorage.getItem(THEME_STORAGE_KEY); } catch (err) { /* ignore */ }
      if (saved !== 'light' && saved !== 'dark') {
        applyTheme(event.matches ? 'dark' : 'light');
      }
    };
    if (media.addEventListener) media.addEventListener('change', onChange);
  }
}

//------------------------------------Уведомления------------------------------------

function showToast(message, type = 'ok', timeout = 6000) {
  const container = $('#toast-container');
  if (!container) return;
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  const text = document.createElement('span');
  text.textContent = message;
  toast.appendChild(text);
  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'toast-close';
  close.textContent = '\u00d7';
  close.setAttribute('aria-label', 'Закрыть уведомление');
  toast.appendChild(close);
  container.appendChild(toast);
  let removed = false;
  const remove = () => {
    if (removed) return;
    removed = true;
    toast.classList.add('hide');
    setTimeout(() => toast.remove(), 250);
  };
  close.addEventListener('click', remove);
  setTimeout(remove, timeout);
}

async function api(path, options = {}) {
  const opts = { ...options, headers: { ...(options.headers || {}) } };
  if (opts.body && typeof opts.body !== 'string') {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, opts);
  const contentType = resp.headers.get('content-type') || '';
  let payload = null;
  if (contentType.includes('application/json')) {
    payload = await resp.json();
  } else {
    payload = await resp.text();
  }
  if (!resp.ok) {
    const message = (payload && payload.error) || `HTTP ${resp.status}`;
    throw new Error(message);
  }
  return payload;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));
}

function formatDate(iso) {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('ru-RU');
}

function pad2(value) {
  return String(value).padStart(2, '0');
}

function toLocalDatetimeValue(date) {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function defaultScheduleValue(offsetMinutes = 10) {
  return toLocalDatetimeValue(new Date(Date.now() + offsetMinutes * 60 * 1000));
}

async function scheduleOperation(action, payload, input, description) {
  const rawValue = input && input.value ? input.value : '';
  if (!rawValue) {
    showError('Укажите дату и время применения');
    return;
  }
  const when = new Date(rawValue);
  if (Number.isNaN(when.getTime())) {
    showError('Некорректная дата и время');
    return;
  }
  if (when.getTime() <= Date.now()) {
    showError('Дата и время применения должны быть в будущем');
    return;
  }
  if (description && !confirm(`${description}\nПрименить: ${when.toLocaleString('ru-RU')}?`)) return;
  try {
    setBusy(true);
    await api('/api/scheduled-tasks', {
      method: 'POST',
      body: {
        action,
        run_at: when.toISOString(),
        payload,
      },
    });
    await refresh();
    renderResult([{
      router_name: 'Расписание',
      ok: true,
      output: `Операция запланирована на ${when.toLocaleString('ru-RU')}.`,
    }]);
  } catch (err) {
    showError(err.message);
  } finally {
    setBusy(false);
  }
}

function createScheduleRow(labelText, buttonText, inputId = '') {
  const row = document.createElement('div');
  row.className = 'inline-form schedule-row';
  const label = document.createElement('label');
  label.textContent = labelText;
  const input = document.createElement('input');
  input.type = 'datetime-local';
  input.step = '60';
  input.value = defaultScheduleValue(10);
  input.min = toLocalDatetimeValue(new Date());
  if (inputId) input.id = inputId;
  label.appendChild(input);
  row.appendChild(label);
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'secondary';
  button.textContent = buttonText;
  row.appendChild(button);
  return { row, input, button };
}

function routerName(routerId) {
  const router = state.routers.find((r) => r.id === routerId);
  return router ? `${router.name} (${router.ip})` : 'роутер не найден';
}

function setBusy(value) {
  busy = value;
  applyBusyState();
}

function applyBusyState() {
  document.body.classList.toggle('busy', busy);
  $$('button').forEach((btn) => {
    if (btn.id === 'qr-close' || btn.classList.contains('toast-close')) return;
    btn.disabled = busy;
  });
}

function showError(message) {
  renderResult([{ router_name: 'Ошибка', ok: false, output: message }], false);
  showToast(message, 'err', 8000);
}

function createResultItem(item) {
  const block = document.createElement('div');
  block.className = `result-item ${item.ok ? 'ok' : 'fail'}`;
  const title = document.createElement('div');
  title.className = 'title';
  const label = item.router_name || item.router_ip || 'Результат';
  title.textContent = `${label}${item.router_ip && item.router_name ? ` (${item.router_ip})` : ''} — `;
  const status = document.createElement('span');
  status.className = 'status';
  status.textContent = item.ok ? 'успешно' : 'ошибка';
  title.appendChild(status);
  block.appendChild(title);
  if (item.output) {
    const pre = document.createElement('pre');
    pre.textContent = item.output;
    block.appendChild(pre);
  }
  return block;
}

function renderResult(results, notify = true) {
  const container = $('#result-body');
  container.classList.remove('empty');
  container.innerHTML = '';
  if (!results || results.length === 0) {
    container.classList.add('empty');
    container.textContent = 'Нет результата.';
    return;
  }
  for (const item of results) {
    container.appendChild(createResultItem(item));
  }
  if (notify) {
    const failed = results.filter((item) => !item.ok).length;
    if (failed === 0) {
      showToast(results.length > 1 ? `Операция выполнена успешно (${results.length})` : 'Операция выполнена успешно', 'ok');
    } else {
      showToast(`Операция завершена с ошибками: ${failed} из ${results.length}`, 'err', 8000);
    }
  }
}

function readFileText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

function splitClientConfigBlocks(text) {
  const normalized = String(text || '').replace(/\r\n?/g, '\n');
  const starts = [];
  const re = /^\s*\[interface\]\s*$/gim;
  let match;
  while ((match = re.exec(normalized)) !== null) starts.push(match.index);
  if (starts.length === 0) return normalized.trim() ? [normalized.trim()] : [];
  const blocks = [];
  for (let i = 0; i < starts.length; i += 1) {
    const start = i === 0 ? 0 : starts[i];
    const end = i + 1 < starts.length ? starts[i + 1] : normalized.length;
    const block = normalized.slice(start, end).trim();
    if (block) blocks.push(block);
  }
  return blocks;
}

function downloadBlob(content, filename, type = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function downloadFromApi(path, fallbackName) {
  const resp = await fetch(path);
  if (!resp.ok) {
    const contentType = resp.headers.get('content-type') || '';
    let message = `HTTP ${resp.status}`;
    if (contentType.includes('application/json')) {
      const payload = await resp.json();
      if (payload && payload.error) message = payload.error;
    }
    throw new Error(message);
  }
  const blob = await resp.blob();
  let filename = fallbackName;
  const disposition = resp.headers.get('content-disposition') || '';
  const match = disposition.match(/filename="?([^";]+)"?/i);
  if (match) filename = match[1];
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

//------------------------------------Вкладки------------------------------------

function switchTab(tabName) {
  $$('.tab-button').forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  $$('.tab-panel').forEach((panel) => {
    panel.classList.toggle('hidden', panel.id !== `tab-${tabName}`);
  });
  try { localStorage.setItem(TAB_STORAGE_KEY, tabName); } catch (err) { /* localStorage недоступен */ }
  const activeBtn = $(`.tab-button[data-tab="${tabName}"]`);
  if (activeBtn && activeBtn.scrollIntoView) {
    activeBtn.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  if (tabName === 'amnezia') {
    ensureAmneziaPeerOptions();
  }
}

function restoreActiveTab() {
  let saved = null;
  try { saved = localStorage.getItem(TAB_STORAGE_KEY); } catch (err) { /* ignore */ }
  if (saved && $(`.tab-button[data-tab="${saved}"]`)) {
    switchTab(saved);
  }
}

//------------------------------------Роутеры------------------------------------

function renderFirmwareCell(cell, router) {
  cell.innerHTML = '';
  const version = router.firmware_version || '';
  if (!version) {
    cell.textContent = 'неизвестна';
    return;
  }
  const code = document.createElement('code');
  code.textContent = version;
  if (router.firmware_checked_at) {
    code.title = `Проверено: ${formatDate(router.firmware_checked_at)}`;
  }
  cell.appendChild(code);
  cell.appendChild(document.createTextNode(' '));
  const badge = document.createElement('span');
  if (router.firmware_supported === false) {
    badge.className = 'badge err';
    badge.textContent = 'ниже 5.2';
  } else if (router.firmware_supported === true) {
    badge.className = 'badge ok';
    badge.textContent = '>= 5.2';
  } else {
    badge.className = 'badge';
    badge.textContent = 'версия не определена';
  }
  cell.appendChild(badge);
}

function resetRouterForm() {
  state.editingRouterId = null;
  const form = $('#router-form');
  if (form) form.reset();
  const password = $('#router-password');
  if (password) {
    password.required = true;
    password.placeholder = '';
  }
  const title = $('#router-form-title');
  if (title) title.textContent = 'Роутеры';
  const hint = $('#router-form-hint');
  if (hint) {
    hint.textContent = '';
    hint.classList.add('hidden');
  }
  const submit = $('#router-submit');
  if (submit) submit.textContent = 'Добавить роутер';
  const cancel = $('#router-cancel-edit');
  if (cancel) cancel.classList.add('hidden');
}

function startRouterEdit(router) {
  state.editingRouterId = router.id;
  $('#router-ip').value = router.ip || '';
  $('#router-name').value = router.name || '';
  $('#router-login').value = router.login || '';
  const password = $('#router-password');
  password.value = '';
  password.required = false;
  password.placeholder = 'оставьте пустым, чтобы не менять';
  const title = $('#router-form-title');
  if (title) title.textContent = 'Редактирование роутера';
  const hint = $('#router-form-hint');
  if (hint) {
    hint.textContent = `Изменение роутера ${router.name} (${router.ip}). Пароль можно не указывать, чтобы оставить текущий.`;
    hint.classList.remove('hidden');
  }
  const submit = $('#router-submit');
  if (submit) submit.textContent = 'Сохранить роутер';
  const cancel = $('#router-cancel-edit');
  if (cancel) cancel.classList.remove('hidden');
  $('#router-form').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

async function requestRouterFirmware(routerId) {
  const router = state.routers.find((r) => r.id === routerId);
  let result = null;
  try {
    setBusy(true);
    const data = await api(`/api/routers/${encodeURIComponent(routerId)}/firmware`, {
      method: 'POST',
    });
    if (data.router) {
      const idx = state.routers.findIndex((r) => r.id === routerId);
      if (idx >= 0) state.routers[idx] = data.router;
      else state.routers.push(data.router);
    }
    const version = data.firmware_version || 'не удалось определить';
    result = {
      router_name: `Роутер ${router ? router.name : routerId}`,
      ok: data.firmware_supported !== false,
      output: `Версия прошивки: ${version}${data.firmware_supported === false ? ' — ниже 5.2, установка конфигурации AmneziaWG запрещена' : ''}`,
    };
  } catch (err) {
    showError(err.message);
    return;
  } finally {
    setBusy(false);
  }
  renderRouters();
  renderAmneziaClients();
  renderResult([result]);
}

function renderRouters() {
  const tbody = $('#routers-table tbody');
  tbody.innerHTML = '';
  $('#routers-empty').classList.toggle('hidden', state.routers.length > 0);
  $('#routers-table').classList.toggle('hidden', state.routers.length === 0);

  for (const router of state.routers) {
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${escapeHtml(router.name)}</td>
      <td><code>${escapeHtml(router.ip)}</code></td>
      <td>${escapeHtml(router.login)}</td>
      <td>${escapeHtml(formatDate(router.created))}</td>
      <td class="firmware-cell"></td>
      <td class="actions"></td>`;
    renderFirmwareCell(tr.querySelector('.firmware-cell'), router);
    const actionsCell = tr.querySelector('.actions');
    const editBtn = document.createElement('button');
    editBtn.type = 'button';
    editBtn.className = 'small secondary';
    editBtn.textContent = 'Изменить';
    editBtn.addEventListener('click', () => startRouterEdit(router));
    actionsCell.appendChild(editBtn);

    const fwBtn = document.createElement('button');
    fwBtn.type = 'button';
    fwBtn.className = 'small';
    fwBtn.textContent = 'Запросить прошивку';
    fwBtn.addEventListener('click', () => requestRouterFirmware(router.id));
    actionsCell.appendChild(fwBtn);

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'danger small';
    delBtn.textContent = 'Удалить';
    delBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить роутер ${router.name} (${router.ip}) из приложения?`)) return;
      try {
        setBusy(true);
        await api(`/api/routers/${encodeURIComponent(router.id)}`, { method: 'DELETE' });
        if (state.editingRouterId === router.id) resetRouterForm();
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    actionsCell.appendChild(delBtn);
    tbody.appendChild(tr);
  }
}

//------------------------------------Чекбоксы------------------------------------

function renderRouterChecks(container, selectedIds = []) {
  const selected = new Set(selectedIds);
  container.innerHTML = '';
  if (state.routers.length === 0) {
    const p = document.createElement('p');
    p.className = 'hint';
    p.textContent = 'Нет добавленных роутеров.';
    container.appendChild(p);
    return;
  }
  for (const router of state.routers) {
    const label = document.createElement('label');
    label.className = 'checkbox-label';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = router.id;
    input.checked = selected.has(router.id);
    label.appendChild(input);
    label.appendChild(document.createTextNode(`${router.name} (${router.ip})`));
    container.appendChild(label);
  }
}

function selectedChecks(container) {
  return $$(`#${container} input[type="checkbox"]:checked`).map((input) => input.value);
}

function preserveCheckboxSelection(container, renderFn) {
  const selected = selectedChecks(container);
  renderFn(selected);
  return selected;
}

//------------------------------------WireGuard-серверы------------------------------------

function parseWgIpv4Network(cidr) {
  const match = String(cidr || '').trim().match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\/(\d{1,2})$/);
  if (!match) return null;
  const octets = match.slice(1, 5).map(Number);
  const prefix = Number(match[5]);
  if (octets.some((octet) => octet < 0 || octet > 255) || prefix < 0 || prefix > 32) return null;
  const ip = ((octets[0] << 24) | (octets[1] << 16) | (octets[2] << 8) | octets[3]) >>> 0;
  const mask = prefix === 0 ? 0 : (0xffffffff << (32 - prefix)) >>> 0;
  return { net: (ip & mask) >>> 0, mask: mask >>> 0, prefix };
}

function wgNetworksOverlap(left, right) {
  if (!left || !right) return false;
  const mask = left.prefix <= right.prefix ? left.mask : right.mask;
  return ((left.net & mask) >>> 0) === ((right.net & mask) >>> 0);
}

function nextWgDefaultAddress(servers) {
  const used = servers.map((item) => parseWgIpv4Network(item.address)).filter(Boolean);
  for (let octet = 8; octet <= 254; octet += 1) {
    const candidate = parseWgIpv4Network(`10.${octet}.0.1/24`);
    if (!used.some((network) => wgNetworksOverlap(network, candidate))) {
      return `10.${octet}.0.1/24`;
    }
  }
  return '10.8.0.1/24';
}

function resetWgGenerator(server) {
  const servers = selectedWgRouterServers();
  const usedPorts = new Set(servers.map((item) => Number(item.listen_port)));
  let port = 51820;
  while (usedPorts.has(port)) port += 1;
  $('#wg-gen-display-name').value = server?.display_name
    || (servers.length ? `WireGuard ${servers.length + 1}` : 'WireGuard');
  $('#wg-gen-address').value = server?.address || nextWgDefaultAddress(servers);
  $('#wg-gen-port').value = server?.listen_port || port;
  $('#wg-gen-endpoint').value = server?.endpoint || '';
  $('#wg-gen-allowed').value = server?.allowed_ips || '0.0.0.0/0';
}

function selectedWgRouterServers() {
  const raw = state.wgServers[state.selectedWgRouter];
  return Array.isArray(raw) ? raw : [];
}

function selectedWgServer() {
  const servers = selectedWgRouterServers();
  return servers.find((server) => server.id === state.selectedWgServerId) || null;
}

function resetWgPeerForm() {
  const form = $('#wg-peer-form');
  if (!form) return;
  state.editingWgPeerId = null;
  form.reset();
  $('#wg-peer-name').value = '';
  $('#wg-peer-allowed-ip').value = '';
  $('#wg-peer-keepalive').value = '25';
  $('#wg-peer-psk').checked = true;
  $('#wg-peer-submit').textContent = 'Добавить пира';
  $('#wg-peer-cancel').classList.add('hidden');
  $('#wg-peer-psk-label').textContent = 'PresharedKey (сгенерировать)';
  const hint = $('#wg-peer-edit-hint');
  if (hint) {
    hint.textContent = '';
    hint.classList.add('hidden');
  }
}

function startWgPeerEdit(peer) {
  state.editingWgPeerId = peer.id;
  $('#wg-peer-name').value = peer.name;
  $('#wg-peer-allowed-ip').value = peer.allowed_ip;
  $('#wg-peer-keepalive').value = peer.persistent_keepalive ?? 25;
  $('#wg-peer-psk').checked = Boolean(peer.has_preshared_key);
  $('#wg-peer-submit').textContent = 'Сохранить пира';
  $('#wg-peer-cancel').classList.remove('hidden');
  $('#wg-peer-psk-label').textContent = 'PresharedKey (если не было — будет сгенерирован)';
  const hint = $('#wg-peer-edit-hint');
  if (hint) {
    hint.textContent = `Редактирование пира «${peer.name}» (${peer.allowed_ip}).`;
    hint.classList.remove('hidden');
  }
  $('#wg-peer-form').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  $('#wg-peer-name').focus();
}

function resetWgImportForm() {
  $('#wg-import-display-name').value = '';
  $('#wg-import-endpoint').value = '';
  $('#wg-import-allowed').value = '0.0.0.0/0';
  $('#wg-import-text').value = '';
  $('#wg-import-file').value = '';
}

function updateWgGeneratorModeUI() {
  const importMode = state.wgCreateMode === 'import';
  const servers = selectedWgRouterServers();
  $('#wg-generate-form').classList.toggle('hidden', importMode);
  $('#wg-import-form').classList.toggle('hidden', !importMode);
  $('#wg-mode-generate').classList.toggle('active', !importMode);
  $('#wg-mode-import').classList.toggle('active', importMode);
  $('#wg-generator-title').textContent = importMode
    ? 'WireGuard-сервер из конфигурации'
    : (servers.length ? 'Новый WireGuard-сервер' : 'Генератор WireGuard-сервера');
  $('#wg-gen-submit').textContent = 'Создать сервер';
  $('#wg-gen-cancel').classList.toggle('hidden', servers.length === 0);
}

function openWgGenerator() {
  state.wgGeneratorOpen = true;
  state.currentWgServer = null;
  state.wgCreateMode = 'generate';
  resetWgGenerator(null);
  resetWgImportForm();
  resetWgPeerForm();
  renderWgTab();
  $('#wg-generator-wrap').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function closeWgGenerator() {
  state.wgGeneratorOpen = false;
  state.currentWgServer = null;
  state.wgCreateMode = 'generate';
  renderWgTab();
}

function renderWgTab() {
  const list = $('#wg-router-list');
  list.innerHTML = '';
  $('#wg-no-routers').classList.toggle('hidden', state.routers.length > 0);

  if (state.routers.length === 0) {
    $('#wg-panel').classList.add('hidden');
    return;
  }
  if (!state.selectedWgRouter || !state.routers.some((r) => r.id === state.selectedWgRouter)) {
    state.selectedWgRouter = state.routers[0].id;
    state.selectedWgServerId = null;
    state.wgGeneratorOpen = false;
    state.currentWgServer = null;
  }

  for (const router of state.routers) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `router-chip${router.id === state.selectedWgRouter ? ' active' : ''}`;
    btn.innerHTML = `<strong>${escapeHtml(router.name)}</strong><span>${escapeHtml(router.ip)}</span>`;
    btn.addEventListener('click', () => {
      if (state.selectedWgRouter !== router.id) {
        state.selectedWgRouter = router.id;
        state.selectedWgServerId = null;
        state.wgGeneratorOpen = false;
        state.currentWgServer = null;
        resetWgPeerForm();
        renderWgTab();
      }
    });
    list.appendChild(btn);
  }

  const router = state.routers.find((r) => r.id === state.selectedWgRouter);
  const servers = selectedWgRouterServers();
  if (state.selectedWgServerId && !servers.some((s) => s.id === state.selectedWgServerId)) {
    state.selectedWgServerId = null;
  }
  if (servers.length === 0) {
    state.selectedWgServerId = null;
    state.wgGeneratorOpen = true;
  } else if (!state.wgGeneratorOpen && !state.selectedWgServerId) {
    state.selectedWgServerId = servers[0].id;
  }
  const server = selectedWgServer();

  $('#wg-panel').classList.remove('hidden');
  $('#wg-selected-title').textContent = `WireGuard-серверы: ${router.name}`;
  $('#wg-selected-subtitle').textContent = `Роутер ${router.ip} · серверов: ${servers.length}`;

  const statusWrap = $('#wg-status-wrap');
  statusWrap.innerHTML = '';

  const listWrap = $('#wg-servers-list-wrap');
  const serverList = $('#wg-server-list');
  serverList.innerHTML = '';
  listWrap.classList.toggle('hidden', servers.length === 0);
  $('#wg-new-server').classList.toggle('hidden', state.wgGeneratorOpen || servers.length === 0);
  for (const item of servers) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `router-chip${item.id === state.selectedWgServerId && !state.wgGeneratorOpen ? ' active' : ''}`;
    const stateNote = item.dirty ? ' · не применён' : ` · применён ${formatDate(item.applied_at)}`;
    btn.innerHTML = `<strong>${escapeHtml(item.display_name)}</strong><span>${escapeHtml(item.address)} · порт ${escapeHtml(item.listen_port)} · пиров: ${item.peers.length}${escapeHtml(stateNote)}</span>`;
    btn.addEventListener('click', () => {
      state.selectedWgServerId = item.id;
      state.wgGeneratorOpen = false;
      state.currentWgServer = null;
      resetWgPeerForm();
      renderWgTab();
    });
    serverList.appendChild(btn);
  }

  if (state.wgGeneratorOpen || !server) {
    $('#wg-server-view').classList.add('hidden');
    $('#wg-generator-wrap').classList.remove('hidden');
    const generatorKey = `new:${state.selectedWgRouter}`;
    if (state.currentWgServer !== generatorKey) {
      state.wgCreateMode = 'generate';
      resetWgGenerator(null);
      resetWgImportForm();
      state.currentWgServer = generatorKey;
    }
    updateWgGeneratorModeUI();
    if (servers.length === 0) {
      const badge = document.createElement('span');
      badge.className = 'badge warn';
      badge.textContent = 'Серверов пока нет';
      statusWrap.appendChild(badge);
    }
    return;
  }

  $('#wg-generator-wrap').classList.add('hidden');
  $('#wg-server-view').classList.remove('hidden');
  if (server.dirty) {
    const badge = document.createElement('span');
    badge.className = 'badge warn';
    badge.textContent = 'Есть неприменённые изменения';
    statusWrap.appendChild(badge);
  } else {
    const badge = document.createElement('span');
    badge.className = 'badge ok';
    badge.textContent = `Применено: ${formatDate(server.applied_at)}`;
    statusWrap.appendChild(badge);
  }

  const wgScheduleInput = $('#wg-schedule-at');
  if (wgScheduleInput) {
    wgScheduleInput.min = toLocalDatetimeValue(new Date());
    if (!wgScheduleInput.value) wgScheduleInput.value = defaultScheduleValue(10);
  }
  $('#wg-public-key').textContent = server.public_key;
  $('#wg-meta').textContent = `Address: ${server.address}, порт: ${server.listen_port}, пиров: ${server.peers.length}, Endpoint: ${server.endpoint}, обновлён: ${formatDate(server.updated)}`;
  $('#wg-edit-display-name').value = server.display_name;
  $('#wg-edit-address').value = server.address;
  $('#wg-edit-port').value = server.listen_port;
  $('#wg-edit-endpoint').value = server.endpoint;
  $('#wg-edit-allowed').value = server.allowed_ips;

  renderWgPeers(server);
}

function renderWgPeers(server) {
  const tbody = $('#wg-peers-table tbody');
  tbody.innerHTML = '';
  const peers = server.peers || [];
  $('#wg-peers-empty').classList.toggle('hidden', peers.length > 0);
  $('#wg-peers-table').classList.toggle('hidden', peers.length === 0);
  const base = `/api/routers/${encodeURIComponent(server.router_id)}/wg-servers/${encodeURIComponent(server.id)}`;

  for (const peer of peers) {
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td><strong>${escapeHtml(peer.name)}</strong></td>
      <td><code>${escapeHtml(peer.allowed_ip)}</code></td>
      <td><code>${escapeHtml(peer.public_key)}</code></td>
      <td>${peer.has_preshared_key ? 'да' : 'нет'}</td>
      <td>${escapeHtml(peer.persistent_keepalive ?? 0)}</td>
      <td>${escapeHtml(formatDate(peer.created))}</td>
      <td class="actions"></td>`;
    const actions = tr.querySelector('.actions');

    if (peer.has_private_key !== false) {
      const qrBtn = document.createElement('button');
      qrBtn.type = 'button';
      qrBtn.className = 'secondary small';
      qrBtn.textContent = 'QR-код';
      qrBtn.addEventListener('click', async () => {
        try {
          setBusy(true);
          const text = await api(`${base}/peers/${encodeURIComponent(peer.id)}/config`);
          openQrCode(text, `${peer.name}`, server.display_name);
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      actions.appendChild(qrBtn);
      actions.appendChild(document.createTextNode(' '));

      const downloadBtn = document.createElement('button');
      downloadBtn.type = 'button';
      downloadBtn.className = 'secondary small';
      downloadBtn.textContent = 'Скачать .conf';
      downloadBtn.addEventListener('click', async () => {
        try {
          await downloadFromApi(
            `${base}/peers/${encodeURIComponent(peer.id)}/config`,
            `${peer.name}.conf`,
          );
        } catch (err) {
          showError(err.message);
        }
      });
      actions.appendChild(downloadBtn);
      actions.appendChild(document.createTextNode(' '));
    } else {
      const note = document.createElement('span');
      note.className = 'hint';
      note.textContent = 'Нет приватного ключа — добавьте конфиг клиента ниже';
      actions.appendChild(note);
      actions.appendChild(document.createTextNode(' '));
    }

    const editBtn = document.createElement('button');
    editBtn.type = 'button';
    editBtn.className = 'secondary small';
    editBtn.textContent = 'Изменить';
    editBtn.addEventListener('click', () => startWgPeerEdit(peer));
    actions.appendChild(editBtn);
    actions.appendChild(document.createTextNode(' '));

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'danger small';
    delBtn.textContent = 'Удалить';
    delBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить пира «${peer.name}» (${peer.allowed_ip})?`)) return;
      try {
        setBusy(true);
        await api(
          `${base}/peers/${encodeURIComponent(peer.id)}`,
          { method: 'DELETE' },
        );
        if (state.editingWgPeerId === peer.id) resetWgPeerForm();
        await refresh();
        renderResult([{
          router_name: `Пир ${peer.name}`,
          ok: true,
          output: 'Пир удалён локально. Нажмите «Применить на роутере», чтобы отправить изменения.',
        }]);
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    actions.appendChild(delBtn);
    tbody.appendChild(tr);
  }
}

function openQrCode(text, peerName, serverName) {
  qrData = { text, peerName, serverName };
  const canvas = $('#qr-canvas');
  const ctx = canvas.getContext('2d');
  try {
    const qr = qrcode(0, 'M');
    qr.addData(text, 'Byte');
    qr.make();
    const count = qr.getModuleCount();
    const margin = 4;
    const scale = 8;
    const size = (count + margin * 2) * scale;
    canvas.width = size;
    canvas.height = size;
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, size, size);
    ctx.fillStyle = '#000000';
    for (let row = 0; row < count; row += 1) {
      for (let col = 0; col < count; col += 1) {
        if (qr.isDark(row, col)) {
          ctx.fillRect((col + margin) * scale, (row + margin) * scale, scale, scale);
        }
      }
    }
  } catch (err) {
    showError(`Не удалось сгенерировать QR-код: ${err.message}`);
    return;
  }
  $('#qr-modal-title').textContent = `QR-код: ${peerName}`;
  $('#qr-peer-name').textContent = `Подключение к серверу ${serverName}`;
  $('#qr-config-text').textContent = text;
  $('#qr-modal').classList.remove('hidden');
}

function closeQrCode() {
  $('#qr-modal').classList.add('hidden');
}

//------------------------------------Списки доменов------------------------------------

function createDomainListCard(list) {
  const details = document.createElement('details');
  details.className = 'card domain-list-item';
  details.dataset.listId = list.id;
  if (state.openDomainLists.has(list.id)) details.open = true;
  details.addEventListener('toggle', () => {
    if (details.open) state.openDomainLists.add(list.id);
    else state.openDomainLists.delete(list.id);
  });

  const summary = document.createElement('summary');
  const desc = list.description && list.description !== list.name
    ? ` (${list.description})`
    : '';
  summary.innerHTML = `<strong>${escapeHtml(list.name)}</strong>${escapeHtml(desc)} ` +
    `<span class="hint">— записей: ${Number(list.count) || 0}${list.is_default ? ' · список по умолчанию' : ' · свой список'}</span>`;
  details.appendChild(summary);

  const editor = document.createElement('div');
  editor.className = 'domain-list-editor';

  const fields = document.createElement('div');
  fields.className = 'grid-form';
  const nameLabel = document.createElement('label');
  nameLabel.textContent = 'Название списка';
  const nameInput = document.createElement('input');
  nameInput.value = list.name;
  nameInput.required = true;
  nameInput.autocomplete = 'off';
  nameLabel.appendChild(nameInput);
  const descLabel = document.createElement('label');
  descLabel.textContent = 'Описание (для object-group на роутере)';
  const descInput = document.createElement('input');
  descInput.value = list.description || '';
  descInput.autocomplete = 'off';
  descLabel.appendChild(descInput);
  fields.appendChild(nameLabel);
  fields.appendChild(descLabel);
  editor.appendChild(fields);

  const domainsLabel = document.createElement('label');
  domainsLabel.textContent = 'Домены, IP-адреса или подсети (по одному на строку; # — комментарий)';
  const textarea = document.createElement('textarea');
  textarea.value = (list.domains || []).join('\n');
  textarea.spellcheck = false;
  domainsLabel.appendChild(textarea);
  editor.appendChild(domainsLabel);

  const actions = document.createElement('div');
  actions.className = 'actions-row';

  const saveBtn = document.createElement('button');
  saveBtn.type = 'button';
  saveBtn.textContent = 'Сохранить список';
  saveBtn.addEventListener('click', async () => {
    try {
      setBusy(true);
      const payload = {
        name: nameInput.value.trim(),
        description: descInput.value.trim(),
        domains: textarea.value,
      };
      const data = await api(`/api/domain-lists/${encodeURIComponent(list.id)}`, {
        method: 'POST',
        body: payload,
      });
      renderResult([{
        router_name: `Список доменов «${data.list?.name || payload.name}»`,
        ok: true,
        output: `Сохранено записей: ${data.list?.count ?? 0}. Примените маршруты на роутерах во вкладке AmneziaWG.`,
      }]);
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });
  actions.appendChild(saveBtn);

  const deleteBtn = document.createElement('button');
  deleteBtn.type = 'button';
  deleteBtn.className = 'danger';
  deleteBtn.textContent = 'Удалить список';
  deleteBtn.addEventListener('click', async () => {
    if (!confirm(`Удалить список доменов «${list.name}»? Маршруты этого списка исчезнут с роутеров после применения маршрутов.`)) return;
    try {
      setBusy(true);
      await api(`/api/domain-lists/${encodeURIComponent(list.id)}`, { method: 'DELETE' });
      state.openDomainLists.delete(list.id);
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });
  actions.appendChild(deleteBtn);
  editor.appendChild(actions);
  details.appendChild(editor);
  return details;
}

function renderDomainLists() {
  const meta = $('#domain-lists-meta');
  if (meta) {
    const parts = [];
    if (state.domainListsSource) parts.push(`Источник по умолчанию: ${state.domainListsSource}`);
    if (state.domainListsDefaultsLoadedAt) {
      parts.push(`Загружены: ${formatDate(state.domainListsDefaultsLoadedAt)}`);
    }
    meta.textContent = parts.join(' · ');
  }
  const container = $('#domain-lists-container');
  if (!container) return;
  container.innerHTML = '';
  if (state.domainLists.length === 0) {
    const card = document.createElement('section');
    card.className = 'card';
    card.innerHTML = '<p class="empty">Списки доменов не загружены. Нажмите «Восстановить по умолчанию», чтобы скачать их из GitHub.</p>';
    container.appendChild(card);
    return;
  }

  for (const list of state.domainLists) {
    container.appendChild(createDomainListCard(list));
  }
}

//------------------------------------AmneziaWG 3.1------------------------------------

function amneziaClientProfile(routerId) {
  return state.amneziaClients.find((item) => item.router_id === routerId) || null;
}

function setAmneziaClientProfile(profile) {
  if (!profile) return;
  const idx = state.amneziaClients.findIndex((item) => item.router_id === profile.router_id);
  if (idx >= 0) state.amneziaClients[idx] = profile;
  else state.amneziaClients.push(profile);
}

function amneziaPeerKey(option) {
  return `${option.server_id}::${option.client_name}`;
}

function findAmneziaSelectedPeer(profile) {
  if (!profile) return null;
  if (profile.remote_server_id && profile.client_name) {
    const byId = state.amneziaPeerOptions.find(
      (item) => item.server_id === profile.remote_server_id && item.client_name === profile.client_name,
    );
    if (byId) return byId;
  }
  if (profile.remote_server_name && profile.client_name) {
    return state.amneziaPeerOptions.find(
      (item) => item.server_name === profile.remote_server_name && item.client_name === profile.client_name,
    ) || null;
  }
  return null;
}

function renderAmneziaPeersMeta() {
  const meta = $('#amnezia-peers-meta');
  if (!meta) return;
  if (state.amneziaPeerOptions.length > 0) {
    const times = state.amneziaPeerServers
      .map((item) => item.clients_cached_at)
      .filter(Boolean)
      .sort();
    const latest = times.length ? formatDate(times[times.length - 1]) : '';
    meta.textContent = `Доступно конфигов пиров: ${state.amneziaPeerOptions.length}${latest ? ` · кэш от ${latest}` : ''}${(state.amneziaPeerOptionsErrors || []).length ? ` · ошибок обновления: ${state.amneziaPeerOptionsErrors.length}` : ''}`;
  } else if (state.awgServers.length === 0) {
    meta.textContent = 'Сначала добавьте VPN-сервер во вкладке «Серверы AmneziaWG 3.1».';
  } else {
    meta.textContent = 'Список пиров ещё не загружен. Нажмите «Обновить список пиров».';
  }
}

async function loadAmneziaPeerOptions(refresh = false) {
  const data = refresh
    ? await api('/api/amnezia/peer-options/refresh', { method: 'POST' })
    : await api('/api/amnezia/peer-options');
  state.amneziaPeerOptions = data.options || [];
  state.amneziaPeerServers = data.servers || [];
  state.amneziaPeerOptionsErrors = data.errors || [];
  state.amneziaPeerOptionsLoaded = true;
  renderAmneziaClients();
  if (refresh && state.amneziaPeerOptionsErrors.length > 0) {
    renderResult(state.amneziaPeerOptionsErrors.map((err) => ({
      router_name: `VPN-сервер «${err.server_name || err.server_id}»`,
      ok: false,
      output: err.error,
    })));
  }
}

async function ensureAmneziaPeerOptions() {
  try {
    await loadAmneziaPeerOptions(false);
    if (
      state.amneziaPeerOptions.length === 0
      && state.awgServers.length > 0
      && !state.amneziaPeerOptionsAutoRefreshed
    ) {
      state.amneziaPeerOptionsAutoRefreshed = true;
      await loadAmneziaPeerOptions(true);
    }
  } catch (err) {
    showError(err.message);
  }
}

function renderAmneziaClients() {
  renderAmneziaPeersMeta();
  const list = $('#amnezia-clients-list');
  if (!list) return;
  list.innerHTML = '';
  $('#amnezia-no-routers').classList.toggle('hidden', state.routers.length > 0);
  const picker = $('#amnezia-router-list');
  if (state.routers.length === 0) {
    if (picker) {
      picker.classList.add('hidden');
      picker.innerHTML = '';
    }
    return;
  }

  if (!state.selectedAmneziaRouter || !state.routers.some((r) => r.id === state.selectedAmneziaRouter)) {
    state.selectedAmneziaRouter = state.routers[0].id;
  }
  if (picker) {
    picker.classList.remove('hidden');
    picker.innerHTML = '';
    for (const router of state.routers) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `router-chip${router.id === state.selectedAmneziaRouter ? ' active' : ''}`;
      btn.innerHTML = `<strong>${escapeHtml(router.name)}</strong><span>${escapeHtml(router.ip)}</span>`;
      btn.addEventListener('click', () => {
        if (state.selectedAmneziaRouter !== router.id) {
          state.selectedAmneziaRouter = router.id;
          renderAmneziaClients();
        }
      });
      picker.appendChild(btn);
    }
  }

  for (const router of state.routers) {
    if (router.id !== state.selectedAmneziaRouter) continue;
    const profile = amneziaClientProfile(router.id) || {
      router_id: router.id,
      router_name: router.name,
      router_ip: router.ip,
      enabled: false,
      active_config: 'primary',
      configs: {
        primary: {
          slot: 'primary',
          remote_server_id: '',
          remote_server_name: '',
          client_name: '',
          connection_name: '',
          config_uploaded: false,
          config_filename: '',
          uploaded_at: '',
          interface_id: '',
          applied_at: '',
          config_dirty: false,
        },
        backup: {
          slot: 'backup',
          remote_server_id: '',
          remote_server_name: '',
          client_name: '',
          connection_name: '',
          config_uploaded: false,
          config_filename: '',
          uploaded_at: '',
          interface_id: '',
          applied_at: '',
          config_dirty: false,
        },
      },
      remote_server_id: '',
      remote_server_name: '',
      client_name: '',
      connection_name: '',
      config_uploaded: false,
      config_filename: '',
      uploaded_at: '',
      interface_id: '',
      applied_at: '',
      excluded_domain_lists: [],
      domain_list_overrides: {},
      domain_routes_applied_at: '',
      domain_routes_dirty: false,
    };
    const card = document.createElement('section');
    card.className = 'card amnezia-card';

    const firmwareVersion = router.firmware_version || '';
    const firmwareCheckedAt = router.firmware_checked_at || '';
    const firmwareUnknown = !firmwareVersion && !!firmwareCheckedAt;
    const firmwareBlocked = router.firmware_supported === false;

    const header = document.createElement('div');
    header.className = 'section-head';
    const titleWrap = document.createElement('div');
    const activeSlot = profile.active_config === 'backup' ? 'backup' : 'primary';
    const activeSlotLabel = activeSlot === 'backup' ? 'резервный' : 'основной';
    const connectionText = profile.connection_name
      ? ` · подключение: <strong>${escapeHtml(profile.connection_name)}</strong> · активный конфиг: ${activeSlotLabel}`
      : ` · активный конфиг: ${activeSlotLabel}`;
    const fwHint = firmwareVersion
      ? ` · прошивка <strong>${escapeHtml(firmwareVersion)}</strong>${firmwareBlocked ? ' <span class="badge err">ниже 5.2</span>' : ''}`
      : (firmwareUnknown ? ' · прошивка не определена' : ' · прошивка не проверена');
    titleWrap.innerHTML = `<h2>${escapeHtml(router.name)}</h2><p class="hint"><code>${escapeHtml(router.ip)}</code>${connectionText}${fwHint}</p>`;
    header.appendChild(titleWrap);

    const headerRight = document.createElement('div');
    headerRight.className = 'toggle-wrap';
    const fwRequestBtn = document.createElement('button');
    fwRequestBtn.type = 'button';
    fwRequestBtn.className = 'small';
    fwRequestBtn.textContent = 'Запросить прошивку';
    fwRequestBtn.title = 'Запросить у роутера текущую версию прошивки';
    fwRequestBtn.addEventListener('click', () => requestRouterFirmware(router.id));
    headerRight.appendChild(fwRequestBtn);
    const badge = document.createElement('span');
    badge.className = `badge ${profile.enabled ? 'ok' : ''}`;
    badge.textContent = profile.enabled ? 'Включён' : 'Выключен';
    headerRight.appendChild(badge);

    const toggleLabel = document.createElement('label');
    toggleLabel.className = 'switch';
    toggleLabel.title = profile.enabled
      ? 'Деактивировать подключение на роутере'
      : 'Активировать подключение на роутере';
    const toggle = document.createElement('input');
    toggle.type = 'checkbox';
    toggle.checked = Boolean(profile.enabled);
    toggle.disabled = (firmwareBlocked && !profile.enabled)
      || (!profile.config_uploaded && !profile.enabled);
    if (firmwareBlocked) {
      toggleLabel.title = profile.enabled
        ? 'Деактивировать подключение на роутере'
        : 'Прошивка роутера ниже 5.2 — установка конфигурации AmneziaWG запрещена';
    }
    toggle.addEventListener('change', async () => {
      const next = toggle.checked;
      const actionText = next ? 'включить' : 'деактивировать';
      if (!confirm(`${actionText[0].toUpperCase()}${actionText.slice(1)} подключение AmneziaWG на роутере ${router.name} (${router.ip})?`)) {
        toggle.checked = !next;
        return;
      }
      try {
        setBusy(true);
        const data = await api(`/api/amnezia/clients/${encodeURIComponent(router.id)}/toggle`, {
          method: 'POST',
          body: { enabled: next },
        });
        if (data.profile) setAmneziaClientProfile(data.profile);
        renderAmneziaClients();
        renderResult(data.results || []);
      } catch (err) {
        toggle.checked = !next;
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    const slider = document.createElement('span');
    slider.className = 'slider';
    toggleLabel.appendChild(toggle);
    toggleLabel.appendChild(slider);
    headerRight.appendChild(toggleLabel);
    header.appendChild(headerRight);
    card.appendChild(header);

    if (firmwareBlocked) {
      const warn = document.createElement('p');
      warn.className = 'hint';
      warn.style.color = 'var(--err)';
      warn.textContent = `Прошивка роутера ${firmwareVersion} ниже 5.2 — установка конфигурации AmneziaWG запрещена. Обновите прошивку роутера.`;
      card.appendChild(warn);
    }

    // Конфиги пира: основной и резервный
    const configBlock = document.createElement('div');
    configBlock.className = 'domain-route-block';
    const configHead = document.createElement('div');
    configHead.className = 'section-head';
    const configHeadText = document.createElement('div');
    const configTitle = document.createElement('h3');
    configTitle.textContent = 'Конфиги AmneziaWG 3.1: основной и резервный';
    configHeadText.appendChild(configTitle);
    const configHeadHint = document.createElement('p');
    configHeadHint.className = 'hint';
    configHeadHint.textContent = `Активный конфиг: ${activeSlotLabel}. При переключении выбранный конфиг применяется на роутере, а списки доменов заново применяются через его интерфейс.`;
    configHeadText.appendChild(configHeadHint);
    configHead.appendChild(configHeadText);

    const targetSlot = activeSlot === 'primary' ? 'backup' : 'primary';
    const targetSlotLabel = targetSlot === 'backup' ? 'резервный' : 'основной';
    const targetConfig = (profile.configs && profile.configs[targetSlot]) || {};
    const switchBtn = document.createElement('button');
    switchBtn.type = 'button';
    switchBtn.className = 'secondary';
    switchBtn.textContent = targetSlot === 'backup'
      ? 'Переключить на резервный конфиг'
      : 'Переключить обратно на основной конфиг';
    switchBtn.disabled = firmwareBlocked || !targetConfig.config_uploaded;
    if (firmwareBlocked) {
      switchBtn.title = 'Прошивка роутера ниже 5.2 — установка конфигурации AmneziaWG запрещена';
    } else if (!targetConfig.config_uploaded) {
      switchBtn.title = `Сначала задайте ${targetSlotLabel} конфиг`;
    }
    switchBtn.addEventListener('click', async () => {
      if (!confirm(`Переключить роутер ${router.name} (${router.ip}) на ${targetSlotLabel} конфиг и применить списки доменов?`)) return;
      try {
        setBusy(true);
        const data = await api(`/api/amnezia/clients/${encodeURIComponent(router.id)}/switch`, {
          method: 'POST',
          body: { slot: targetSlot },
        });
        if (data.profile) setAmneziaClientProfile(data.profile);
        renderAmneziaClients();
        renderResult(data.results || []);
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    configHead.appendChild(switchBtn);
    configBlock.appendChild(configHead);

    const switchSchedule = createScheduleRow(
      `Отложенное переключение на ${targetSlotLabel} конфиг`,
      'Запланировать переключение',
    );
    switchSchedule.button.disabled = firmwareBlocked || !targetConfig.config_uploaded;
    if (firmwareBlocked) {
      switchSchedule.button.title = 'Прошивка роутера ниже 5.2 — установка конфигурации AmneziaWG запрещена';
    } else if (!targetConfig.config_uploaded) {
      switchSchedule.button.title = `Сначала задайте ${targetSlotLabel} конфиг`;
    }
    switchSchedule.button.addEventListener('click', () => {
      scheduleOperation(
        'amnezia_client_switch',
        { router_id: router.id, slot: targetSlot },
        switchSchedule.input,
        `Переключить роутер ${router.name} (${router.ip}) на ${targetSlotLabel} конфиг и применить списки доменов`,
      );
    });
    configBlock.appendChild(switchSchedule.row);

    const slotDefs = [
      { key: 'primary', label: 'Основной конфиг' },
      { key: 'backup', label: 'Резервный конфиг' },
    ];
    for (const slotDef of slotDefs) {
      const cfg = (profile.configs && profile.configs[slotDef.key]) || {};
      const slotBlock = document.createElement('div');
      slotBlock.className = `config-slot${slotDef.key === activeSlot ? ' active' : ''}`;

      const slotHead = document.createElement('div');
      slotHead.className = 'section-head';
      const slotTitle = document.createElement('h4');
      slotTitle.textContent = slotDef.label;
      slotHead.appendChild(slotTitle);
      const slotBadges = document.createElement('div');
      slotBadges.className = 'actions-row';
      if (slotDef.key === activeSlot) {
        const activeBadge = document.createElement('span');
        activeBadge.className = 'badge ok';
        activeBadge.textContent = 'Активный';
        slotBadges.appendChild(activeBadge);
      }
      if (cfg.config_dirty) {
        const dirtyBadge = document.createElement('span');
        dirtyBadge.className = 'badge warn';
        dirtyBadge.textContent = 'Требует применения';
        slotBadges.appendChild(dirtyBadge);
      }
      slotHead.appendChild(slotBadges);
      slotBlock.appendChild(slotHead);

      const selectRow = document.createElement('div');
      selectRow.className = 'inline-form';
      const selectLabel = document.createElement('label');
      selectLabel.textContent = `${slotDef.label}: сервер AmneziaWG 3.1 → клиент (пир)`;
      const select = document.createElement('select');
      const placeholder = document.createElement('option');
      placeholder.value = '';
      placeholder.textContent = state.awgServers.length === 0
        ? '— сначала добавьте сервер AmneziaWG 3.1 —'
        : (state.amneziaPeerOptions.length === 0
          ? '— список пиров не загружен —'
          : '— выберите конфиг пира —');
      select.appendChild(placeholder);
      for (const serverInfo of state.amneziaPeerServers) {
        if (!serverInfo.clients || serverInfo.clients.length === 0) continue;
        const group = document.createElement('optgroup');
        group.label = serverInfo.name;
        for (const option of serverInfo.clients) {
          const opt = document.createElement('option');
          opt.value = amneziaPeerKey(option);
          const parts = [option.client_name];
          if (option.ip) parts.push(option.ip);
          if (option.status) parts.push(option.status);
          opt.textContent = parts.join(' · ');
          group.appendChild(opt);
        }
        select.appendChild(group);
      }
      const selectedOption = findAmneziaSelectedPeer(cfg);
      if (selectedOption) {
        select.value = amneziaPeerKey(selectedOption);
      } else if (cfg.remote_server_name || cfg.client_name) {
        const legacy = document.createElement('option');
        legacy.value = '__current__';
        legacy.textContent = `${cfg.remote_server_name || 'сервер'} / ${cfg.client_name || cfg.config_filename || 'конфиг'} (текущий)`;
        select.appendChild(legacy);
        select.value = '__current__';
      }
      selectLabel.appendChild(select);
      selectRow.appendChild(selectLabel);

      const applyConfigBtn = document.createElement('button');
      applyConfigBtn.type = 'button';
      applyConfigBtn.className = slotDef.key === activeSlot ? 'primary-action' : 'secondary';
      applyConfigBtn.textContent = 'Выбрать конфиг и применить';
      applyConfigBtn.disabled = firmwareBlocked || state.amneziaPeerOptions.length === 0;
      applyConfigBtn.addEventListener('click', async () => {
        const value = select.value;
        if (!value || value === '__current__') {
          showError('Выберите конфиг пира из списка');
          return;
        }
        const sep = value.indexOf('::');
        const serverId = value.slice(0, sep);
        const clientName = value.slice(sep + 2);
        try {
          setBusy(true);
          const data = await api(`/api/amnezia/clients/${encodeURIComponent(router.id)}/peer`, {
            method: 'POST',
            body: { server_id: serverId, client_name: clientName, slot: slotDef.key },
          });
          if (data.profile) setAmneziaClientProfile(data.profile);
          renderAmneziaClients();
          if (Array.isArray(data.results) && data.results.length > 0) {
            renderResult(data.results);
          } else {
            renderResult([{
              router_name: `Роутер ${router.name}`,
              ok: true,
              output: `Выбран ${slotDef.label.toLowerCase()} ${clientName} (${cfg.remote_server_name || serverId}).`,
            }]);
          }
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      selectRow.appendChild(applyConfigBtn);
      slotBlock.appendChild(selectRow);

      const configInfo = document.createElement('p');
      configInfo.className = 'hint';
      if (cfg.config_uploaded) {
        const applied = cfg.config_dirty
          ? ' · требует применения при включении'
          : (cfg.applied_at ? ` · применён: ${formatDate(cfg.applied_at)}` : '');
        const iface = cfg.interface_id ? ` · интерфейс <code>${escapeHtml(cfg.interface_id)}</code>` : '';
        configInfo.innerHTML = `Выбран: <strong>${escapeHtml(cfg.remote_server_name || '—')} / ${escapeHtml(cfg.client_name || '—')}</strong> · файл <code>${escapeHtml(cfg.config_filename || 'config.conf')}</code> · загружен: ${escapeHtml(formatDate(cfg.uploaded_at))}${iface}${applied}`;
      } else {
        configInfo.textContent = `${slotDef.label} ещё не выбран.`;
      }
      slotBlock.appendChild(configInfo);
      configBlock.appendChild(slotBlock);
    }

    const configsList = Object.values(profile.configs || {});
    const hasAnyConfig = configsList.some((cfg) => cfg && (cfg.config_uploaded || cfg.remote_server_name || cfg.client_name));
    if (hasAnyConfig) {
      const removeRow = document.createElement('div');
      removeRow.className = 'actions-row';
      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'danger small';
      removeBtn.textContent = 'Убрать подключение';
      removeBtn.addEventListener('click', async () => {
        if (!confirm(`Удалить подключение AmneziaWG с роутера ${router.name} (${router.ip}) и его интерфейс на роутере?`)) return;
        try {
          setBusy(true);
          const data = await api(`/api/amnezia/clients/${encodeURIComponent(router.id)}`, { method: 'DELETE' });
          await refresh();
          if (Array.isArray(data.results) && data.results.length > 0) renderResult(data.results);
          else renderResult([{ router_name: `Роутер ${router.name}`, ok: true, output: 'Подключение удалено.' }]);
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      removeRow.appendChild(removeBtn);
      configBlock.appendChild(removeRow);
    }
    card.appendChild(configBlock);

    // Списки доменов для роутера
    const domainBlock = document.createElement('div');
    domainBlock.className = 'domain-route-block';
    const domainHead = document.createElement('div');
    domainHead.className = 'section-head';
    const domainHeadText = document.createElement('div');
    const domainTitle = document.createElement('h3');
    domainTitle.textContent = 'Списки доменов для этого роутера';
    domainHeadText.appendChild(domainTitle);
    const domainMeta = document.createElement('p');
    domainMeta.className = 'hint';
    const appliedText = profile.domain_routes_applied_at
      ? ` · маршруты применены: ${formatDate(profile.domain_routes_applied_at)}`
      : ' · маршруты ещё не применялись';
    domainMeta.textContent = `DNS-маршруты через интерфейс AmneziaWG${profile.interface_id ? ` (${profile.interface_id})` : ''}${appliedText}`;
    domainHeadText.appendChild(domainMeta);
    domainHead.appendChild(domainHeadText);
    const domainBadge = document.createElement('span');
    domainBadge.className = `badge ${profile.domain_routes_dirty ? 'warn' : (profile.domain_routes_applied_at ? 'ok' : '')}`;
    domainBadge.textContent = profile.domain_routes_dirty
      ? 'Не применено'
      : (profile.domain_routes_applied_at ? 'Применено' : 'Не применено');
    domainHead.appendChild(domainBadge);
    domainBlock.appendChild(domainHead);

    const excluded = new Set(profile.excluded_domain_lists || []);
    let domainGrid = null;
    if (state.domainLists.length === 0) {
      const empty = document.createElement('p');
      empty.className = 'empty';
      empty.textContent = 'Списки доменов не загружены. Добавьте или восстановите их во вкладке «Списки доменов».';
      domainBlock.appendChild(empty);
    } else {
      domainGrid = document.createElement('div');
      domainGrid.className = 'checkbox-grid';
      for (const list of state.domainLists) {
        const label = document.createElement('label');
        label.className = 'checkbox-label';
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.value = list.id;
        input.checked = !excluded.has(list.id);
        input.addEventListener('change', async () => {
          const selectedIds = Array.from(
            domainGrid.querySelectorAll('input[type="checkbox"]:checked'),
          ).map((item) => item.value);
          try {
            setBusy(true);
            const data = await api(
              `/api/amnezia/clients/${encodeURIComponent(router.id)}/domain-lists`,
              { method: 'POST', body: { list_ids: selectedIds } },
            );
            if (data.profile) setAmneziaClientProfile(data.profile);
            renderAmneziaClients();
          } catch (err) {
            showError(err.message);
            renderAmneziaClients();
          } finally {
            setBusy(false);
          }
        });
        label.appendChild(input);
        const desc = list.description && list.description !== list.name
          ? ` (${list.description})`
          : '';
        label.appendChild(document.createTextNode(
          `${list.name}${desc} — записей: ${Number(list.count) || (list.domains || []).length}`,
        ));
        domainGrid.appendChild(label);
      }
      domainBlock.appendChild(domainGrid);
    }

    const domainActions = document.createElement('div');
    domainActions.className = 'actions-row';
    const applyRoutesBtn = document.createElement('button');
    applyRoutesBtn.type = 'button';
    applyRoutesBtn.className = 'primary-action';
    applyRoutesBtn.textContent = 'Применить маршруты';
    applyRoutesBtn.addEventListener('click', async () => {
      const selectedIds = domainGrid
        ? Array.from(domainGrid.querySelectorAll('input[type="checkbox"]:checked')).map((item) => item.value)
        : [];
      if (!confirm(`Применить DNS-маршруты по выбранным спискам доменов на роутере ${router.name} (${router.ip}) через интерфейс AmneziaWG?`)) return;
      try {
        setBusy(true);
        const data = await api(
          `/api/amnezia/clients/${encodeURIComponent(router.id)}/domain-routes`,
          { method: 'POST', body: { list_ids: selectedIds } },
        );
        if (data.profile) setAmneziaClientProfile(data.profile);
        renderAmneziaClients();
        renderResult(data.results || []);
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    domainActions.appendChild(applyRoutesBtn);
    domainBlock.appendChild(domainActions);

    const routesSchedule = createScheduleRow(
      'Отложенное применение маршрутов: дата и время',
      'Запланировать маршруты',
    );
    routesSchedule.button.addEventListener('click', () => {
      const selectedIds = domainGrid
        ? Array.from(domainGrid.querySelectorAll('input[type="checkbox"]:checked')).map((item) => item.value)
        : [];
      scheduleOperation(
        'amnezia_client_routes',
        { router_id: router.id, list_ids: selectedIds },
        routesSchedule.input,
        `Применить DNS-маршруты по выбранным спискам на роутере ${router.name} (${router.ip})`,
      );
    });
    domainBlock.appendChild(routesSchedule.row);
    card.appendChild(domainBlock);

    list.appendChild(card);
  }
}

//------------------------------------Серверы AmneziaWG 3.1 (удалённые VPN-серверы)------------------------------------

function formatBytes(value) {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = bytes;
  let idx = 0;
  while (size >= 1024 && idx < units.length - 1) {
    size /= 1024;
    idx += 1;
  }
  return `${size.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

function formatEpoch(value) {
  const num = Number(value || 0);
  if (!Number.isFinite(num) || num <= 0) return '—';
  return new Date(num * 1000).toLocaleString('ru-RU');
}

function createStatusItem(label, value) {
  const item = document.createElement('div');
  item.className = 'status-item';
  const labelEl = document.createElement('span');
  labelEl.className = 'label';
  labelEl.textContent = label;
  const valueEl = document.createElement('span');
  valueEl.className = 'value';
  valueEl.textContent = value || '—';
  item.appendChild(labelEl);
  item.appendChild(valueEl);
  return item;
}

function awgActionResultOutput(data) {
  const payload = data && data.result ? data.result : data;
  if (!payload) return '';
  const inner = payload.result !== undefined ? payload.result : payload;
  const lines = [];
  if (data && data.message) lines.push(data.message);
  if (typeof inner === 'string') {
    lines.push(inner);
  } else if (inner && typeof inner === 'object') {
    lines.push(JSON.stringify(inner, null, 2));
  }
  if (payload.stderr && String(payload.stderr).trim()) {
    lines.push(String(payload.stderr).trim());
  }
  return lines.join('\n');
}

async function loadAwgServerStatus(serverId) {
  const data = await api(`/api/awg-servers/${encodeURIComponent(serverId)}/status`);
  const idx = state.awgServers.findIndex((item) => item.id === serverId);
  if (idx >= 0 && data.server) state.awgServers[idx] = data.server;
  state.awgServerStates[serverId] = data.state || {};
  state.amneziaPeerOptionsLoaded = false;
  state.amneziaPeerOptionsAutoRefreshed = false;
  renderAwgServers();
}

async function runAwgServerAction(server, action, payload, label, reloadStatus = true) {
  try {
    setBusy(true);
    state.amneziaPeerOptionsLoaded = false;
    state.amneziaPeerOptionsAutoRefreshed = false;
    const options = { method: 'POST' };
    if (payload && typeof payload === 'object' && Object.keys(payload).length > 0) {
      options.body = payload;
    }
    const data = await api(`/api/awg-servers/${encodeURIComponent(server.id)}/${action}`, options);
    if (reloadStatus) {
      await loadAwgServerStatus(server.id);
    } else {
      await refresh();
    }
    renderResult([{
      router_name: `${server.name}: ${label}`,
      ok: true,
      output: awgActionResultOutput(data) || 'Выполнено.',
    }]);
  } catch (err) {
    showError(err.message);
  } finally {
    setBusy(false);
  }
}

function renderAwgServerStatusPanel(server, statusData) {
  const wrap = document.createElement('div');
  const check = statusData.check || {};
  const iface = statusData.interface || {};
  const checkIface = check.interface || {};
  const checkPort = check.port || {};
  const checkService = check.service || {};
  const checkModule = check.module || {};
  const blockRu = check.block_ru || {};

  if ((statusData.warnings || []).length > 0) {
    const ul = document.createElement('ul');
    ul.className = 'warning-list';
    for (const warning of statusData.warnings) {
      const li = document.createElement('li');
      li.textContent = warning;
      ul.appendChild(li);
    }
    wrap.appendChild(ul);
  }

  const grid = document.createElement('div');
  grid.className = 'status-grid';
  const address = iface.address || (checkIface.addresses || []).join(', ');
  const listenPort = iface.listen_port || checkPort.number;
  grid.appendChild(createStatusItem(
    'Сервис',
    checkService.active === true ? 'awg-quick@awg0 активен' : (checkService.active === false ? 'не активен' : '—'),
  ));
  grid.appendChild(createStatusItem(
    'Протокол / модуль',
    `${check.protocol || '—'}${checkModule.version ? ` · модуль ${checkModule.version}` : ''}`,
  ));
  grid.appendChild(createStatusItem(
    'Интерфейс',
    `${address || '—'}${iface.mtu || checkIface.mtu ? ` · MTU ${iface.mtu || checkIface.mtu}` : ''}`,
  ));
  grid.appendChild(createStatusItem(
    'Порт',
    `${listenPort || '—'} / udp${checkPort.listening ? ' · слушает' : ''}`,
  ));
  grid.appendChild(createStatusItem(
    'Клиентов',
    String((statusData.clients || []).length || (check.clients || {}).total || 0),
  ));
  grid.appendChild(createStatusItem(
    'Скрипт / бэкенд',
    `manage ${statusData.manage_version || check.script_version || '—'} · backend ${statusData.agent_version || '—'}`,
  ));
  grid.appendChild(createStatusItem('Endpoint', check.endpoint || '—'));
  grid.appendChild(createStatusItem('Exit IP', check.exit_ip || '—'));
  grid.appendChild(createStatusItem('Block RU', blockRu.enabled ? 'включён' : 'выключен'));
  grid.appendChild(createStatusItem('Хост', statusData.hostname || '—'));
  wrap.appendChild(grid);

  const actions = document.createElement('div');
  actions.className = 'actions-row';
  const restartBtn = document.createElement('button');
  restartBtn.type = 'button';
  restartBtn.className = 'secondary';
  restartBtn.textContent = 'Перезапустить awg-quick@awg0';
  restartBtn.addEventListener('click', async () => {
    if (!confirm(`Перезапустить сервис AmneziaWG на «${server.name}»?`)) return;
    await runAwgServerAction(server, 'restart', {}, 'Перезапуск сервиса');
  });
  actions.appendChild(restartBtn);

  const backupBtn = document.createElement('button');
  backupBtn.type = 'button';
  backupBtn.className = 'secondary';
  backupBtn.textContent = 'Создать бэкап';
  backupBtn.addEventListener('click', async () => {
    await runAwgServerAction(server, 'backup', {}, 'Резервное копирование');
  });
  actions.appendChild(backupBtn);
  wrap.appendChild(actions);

  // block-ru
  const blockForm = document.createElement('div');
  blockForm.className = 'inline-form';
  const blockLabel = document.createElement('label');
  blockLabel.textContent = 'Block RU (запрет российских адресов)';
  const blockSelect = document.createElement('select');
  for (const [value, text] of [['on', 'Включить'], ['off', 'Выключить'], ['update', 'Обновить список'], ['status', 'Показать состояние']]) {
    const opt = document.createElement('option');
    opt.value = value;
    opt.textContent = text;
    blockSelect.appendChild(opt);
  }
  blockSelect.value = blockRu.enabled ? 'off' : 'on';
  blockLabel.appendChild(blockSelect);
  const blockBtn = document.createElement('button');
  blockBtn.type = 'button';
  blockBtn.className = 'secondary';
  blockBtn.textContent = 'Применить';
  blockBtn.addEventListener('click', async () => {
    await runAwgServerAction(server, 'block-ru', { action: blockSelect.value }, `block-ru ${blockSelect.value}`);
  });
  blockForm.appendChild(blockLabel);
  blockForm.appendChild(blockBtn);
  wrap.appendChild(blockForm);

  // port
  const portForm = document.createElement('div');
  portForm.className = 'inline-form';
  const portLabel = document.createElement('label');
  portLabel.textContent = 'Сменить UDP-порт (перевыпустит клиентов)';
  const portInput = document.createElement('input');
  portInput.type = 'number';
  portInput.min = '1';
  portInput.max = '65535';
  portInput.value = listenPort || '';
  portLabel.appendChild(portInput);
  const portBtn = document.createElement('button');
  portBtn.type = 'button';
  portBtn.className = 'secondary';
  portBtn.textContent = 'Сменить порт';
  portBtn.addEventListener('click', async () => {
    const portValue = Number(portInput.value);
    if (!Number.isInteger(portValue) || portValue < 1 || portValue > 65535) {
      showError('Укажите корректный UDP-порт 1–65535');
      return;
    }
    if (!confirm(`Сменить UDP-порт на ${portValue}? Клиенты будут перевыпущены.`)) return;
    await runAwgServerAction(server, 'port', { port: portValue }, `Смена порта на ${portValue}`);
  });
  portForm.appendChild(portLabel);
  portForm.appendChild(portBtn);
  wrap.appendChild(portForm);

  // exit-ip
  const exitForm = document.createElement('div');
  exitForm.className = 'inline-form';
  const exitLabel = document.createElement('label');
  exitLabel.textContent = 'Адрес выхода (IPv4 или off)';
  const exitInput = document.createElement('input');
  exitInput.placeholder = 'off';
  exitInput.value = check.exit_ip || '';
  exitLabel.appendChild(exitInput);
  const exitBtn = document.createElement('button');
  exitBtn.type = 'button';
  exitBtn.className = 'secondary';
  exitBtn.textContent = 'Применить exit-ip';
  exitBtn.addEventListener('click', async () => {
    const value = exitInput.value.trim();
    if (!value) {
      showError('Укажите IPv4-адрес выхода или off');
      return;
    }
    await runAwgServerAction(server, 'exit-ip', { value }, `exit-ip ${value}`);
  });
  exitForm.appendChild(exitLabel);
  exitForm.appendChild(exitBtn);
  wrap.appendChild(exitForm);

  // Клиенты
  const clientsTitle = document.createElement('h3');
  clientsTitle.textContent = 'Клиенты (manage_amneziawg.sh)';
  wrap.appendChild(clientsTitle);

  const addForm = document.createElement('form');
  addForm.className = 'grid-form';
  addForm.innerHTML = `
    <label>Имя клиента
      <input name="name" placeholder="router-home" required autocomplete="off">
    </label>
    <label>Срок (необязательно)
      <input name="expires" placeholder="7d" autocomplete="off">
    </label>
    <label>AllowedIPs клиента (необязательно)
      <input name="allowed_ips" placeholder="0.0.0.0/0, ::/0" autocomplete="off">
    </label>
    <label class="checkbox-label">
      <input name="no_psk" type="checkbox">
      Без PresharedKey
    </label>
    <button type="submit">Добавить клиента</button>`;
  addForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = new FormData(addForm);
    const payload = {
      name: String(form.get('name') || '').trim(),
      expires: String(form.get('expires') || '').trim(),
      allowed_ips: String(form.get('allowed_ips') || '').trim(),
    };
    if (form.get('no_psk')) payload.psk = false;
    await runAwgServerAction(server, 'clients', payload, `Добавление клиента ${payload.name}`);
  });
  wrap.appendChild(addForm);

  const clients = statusData.clients || [];
  if (clients.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = 'Клиентов пока нет.';
    wrap.appendChild(empty);
  } else {
    const tableWrap = document.createElement('div');
    tableWrap.className = 'table-wrap';
    const table = document.createElement('table');
    table.innerHTML = `
      <thead>
        <tr><th>Имя</th><th>IP</th><th>Статус</th><th>Трафик</th><th>Handshake</th><th>Срок</th><th></th></tr>
      </thead>
      <tbody></tbody>`;
    const tbody = table.querySelector('tbody');
    for (const client of clients) {
      const tr = document.createElement('tr');
      const nameTd = document.createElement('td');
      nameTd.className = 'client-name-cell';
      nameTd.innerHTML = `<code>${escapeHtml(client.name)}</code>`;
      tr.appendChild(nameTd);
      tr.appendChild(Object.assign(document.createElement('td'), { textContent: client.ip || '—' }));
      const statusTd = document.createElement('td');
      const statusBadge = document.createElement('span');
      const code = String(client.status_code || '');
      statusBadge.className = `badge ${code === 'recent' || code === 'active' ? 'ok' : ''}`;
      statusBadge.textContent = client.status || code || '—';
      statusTd.appendChild(statusBadge);
      tr.appendChild(statusTd);
      tr.appendChild(Object.assign(document.createElement('td'), {
        textContent: `↓ ${formatBytes(client.rx)} / ↑ ${formatBytes(client.tx)}`,
      }));
      tr.appendChild(Object.assign(document.createElement('td'), {
        textContent: formatEpoch(client.last_handshake),
      }));
      tr.appendChild(Object.assign(document.createElement('td'), {
        textContent: client.expires_at ? formatEpoch(client.expires_at) : 'бессрочно',
      }));
      const actionsTd = document.createElement('td');
      actionsTd.className = 'actions';

      const qrBtn = document.createElement('button');
      qrBtn.type = 'button';
      qrBtn.className = 'secondary small';
      qrBtn.textContent = 'Конфиг / QR';
      qrBtn.addEventListener('click', async () => {
        try {
          setBusy(true);
          const content = await api(`/api/awg-servers/${encodeURIComponent(server.id)}/clients/${encodeURIComponent(client.name)}/config`);
          openQrCode(String(content), client.name, server.name);
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      actionsTd.appendChild(qrBtn);
      actionsTd.appendChild(document.createTextNode(' '));

      const regenBtn = document.createElement('button');
      regenBtn.type = 'button';
      regenBtn.className = 'secondary small';
      regenBtn.textContent = 'Regen';
      regenBtn.addEventListener('click', async () => {
        await runAwgServerAction(
          server,
          `clients/${encodeURIComponent(client.name)}/regen`,
          {},
          `Перегенерация клиента ${client.name}`,
        );
      });
      actionsTd.appendChild(regenBtn);
      actionsTd.appendChild(document.createTextNode(' '));

      const expiryBtn = document.createElement('button');
      expiryBtn.type = 'button';
      expiryBtn.className = 'secondary small';
      expiryBtn.textContent = 'Срок';
      expiryBtn.addEventListener('click', async () => {
        const duration = prompt(
          `Срок действия для «${client.name}» (1h, 12h, 1d, 7d, 30d, 4w). Пустое значение — снять срок.`,
          '7d',
        );
        if (duration === null) return;
        const trimmed = duration.trim();
        await runAwgServerAction(
          server,
          `clients/${encodeURIComponent(client.name)}/expiry`,
          trimmed ? { action: 'set', duration: trimmed } : { action: 'clear' },
          `Изменение срока клиента ${client.name}`,
        );
      });
      actionsTd.appendChild(expiryBtn);
      actionsTd.appendChild(document.createTextNode(' '));

      const renameBtn = document.createElement('button');
      renameBtn.type = 'button';
      renameBtn.className = 'secondary small';
      renameBtn.textContent = 'Переименовать';
      renameBtn.addEventListener('click', async () => {
        const newName = prompt(`Новое имя для клиента «${client.name}»:`, client.name);
        if (!newName || newName.trim() === client.name) return;
        await runAwgServerAction(
          server,
          `clients/${encodeURIComponent(client.name)}/rename`,
          { new_name: newName.trim() },
          `Переименование клиента ${client.name}`,
        );
      });
      actionsTd.appendChild(renameBtn);
      actionsTd.appendChild(document.createTextNode(' '));

      const dnsRemoveBtn = document.createElement('button');
      dnsRemoveBtn.type = 'button';
      dnsRemoveBtn.className = 'secondary small';
      dnsRemoveBtn.textContent = 'Удалить DNS';
      dnsRemoveBtn.addEventListener('click', async () => {
        if (!confirm(`Удалить параметр DNS из конфига клиента «${client.name}»?`)) return;
        await runAwgServerAction(
          server,
          `clients/${encodeURIComponent(client.name)}/dns-remove`,
          {},
          `Удаление DNS клиента ${client.name}`,
        );
      });
      actionsTd.appendChild(dnsRemoveBtn);
      actionsTd.appendChild(document.createTextNode(' '));

      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'danger small';
      removeBtn.textContent = 'Удалить';
      removeBtn.addEventListener('click', async () => {
        if (!confirm(`Удалить клиента «${client.name}» с VPN-сервера «${server.name}»?`)) return;
        try {
          setBusy(true);
          const data = await api(
            `/api/awg-servers/${encodeURIComponent(server.id)}/clients/${encodeURIComponent(client.name)}`,
            { method: 'DELETE' },
          );
          await loadAwgServerStatus(server.id);
          renderResult([{
            router_name: `${server.name}: удаление клиента ${client.name}`,
            ok: true,
            output: awgActionResultOutput(data) || 'Клиент удалён.',
          }]);
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      actionsTd.appendChild(removeBtn);
      tr.appendChild(actionsTd);
      tbody.appendChild(tr);
    }
    tableWrap.appendChild(table);
    wrap.appendChild(tableWrap);
  }

  // Пиры и AllowedIPs в awg0.conf
  const peersTitle = document.createElement('h3');
  peersTitle.textContent = 'Пиры в awg0.conf — редактирование AllowedIPs';
  wrap.appendChild(peersTitle);
  const peersHint = document.createElement('p');
  peersHint.className = 'hint';
  peersHint.textContent = 'Изменения вносятся напрямую в /etc/amnezia/amneziawg/awg0.conf и применяются к интерфейсу awg0 через awg syncconf.';
  wrap.appendChild(peersHint);
  const peers = statusData.peers || [];
  if (peers.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = 'Пиров в awg0.conf нет.';
    wrap.appendChild(empty);
  } else {
    const peersWrap = document.createElement('div');
    peersWrap.className = 'table-wrap';
    const peersTable = document.createElement('table');
    peersTable.innerHTML = `
      <thead>
        <tr><th>Пир</th><th>PublicKey</th><th>AllowedIPs</th><th></th></tr>
      </thead>
      <tbody></tbody>`;
    const peersBody = peersTable.querySelector('tbody');
    for (const peer of peers) {
      const tr = document.createElement('tr');
      const nameTd = document.createElement('td');
      nameTd.innerHTML = `<code>${escapeHtml(peer.display_name || peer.name || 'пир')}</code>`;
      tr.appendChild(nameTd);
      const keyTd = document.createElement('td');
      const keyCode = document.createElement('code');
      keyCode.title = peer.public_key || '';
      keyCode.textContent = peer.public_key ? `${peer.public_key.slice(0, 18)}…` : '—';
      keyTd.appendChild(keyCode);
      tr.appendChild(keyTd);
      const allowedTd = document.createElement('td');
      const allowedInput = document.createElement('input');
      allowedInput.className = 'allowed-ips-input';
      allowedInput.value = peer.allowed_ips || '';
      allowedInput.placeholder = '10.9.8.2/32';
      allowedTd.appendChild(allowedInput);
      tr.appendChild(allowedTd);
      const saveTd = document.createElement('td');
      const saveBtn = document.createElement('button');
      saveBtn.type = 'button';
      saveBtn.className = 'primary-action small';
      saveBtn.textContent = 'Сохранить AllowedIPs';
      saveBtn.addEventListener('click', async () => {
        if (!allowedInput.value.trim()) {
          showError('Укажите AllowedIPs пира');
          return;
        }
        await runAwgServerAction(
          server,
          'peers/allowed-ips',
          {
            peer_name: peer.name || '',
            peer_public_key: peer.public_key || '',
            allowed_ips: allowedInput.value.trim(),
          },
          `AllowedIPs пира ${peer.display_name || peer.name || peer.public_key}`,
        );
      });
      saveTd.appendChild(saveBtn);
      tr.appendChild(saveTd);
      peersBody.appendChild(tr);
    }
    peersWrap.appendChild(peersTable);
    wrap.appendChild(peersWrap);
  }

  return wrap;
}

function renderAwgServers() {
  const list = $('#awg-servers-list');
  if (!list) return;
  list.innerHTML = '';
  const picker = $('#awg-server-picker');
  if (picker) picker.innerHTML = '';
  if (state.awgServers.length === 0) {
    if (picker) picker.classList.add('hidden');
    const p = document.createElement('section');
    p.className = 'card';
    p.innerHTML = '<p class="empty">Удалённые VPN-серверы AmneziaWG 3.1 ещё не добавлены.</p>';
    list.appendChild(p);
    return;
  }
  if (picker) picker.classList.remove('hidden');
  if (!state.selectedAwgServerId || !state.awgServers.some((s) => s.id === state.selectedAwgServerId)) {
    state.selectedAwgServerId = state.awgServers[0].id;
  }
  if (picker) {
    for (const item of state.awgServers) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `router-chip${item.id === state.selectedAwgServerId ? ' active' : ''}`;
      btn.innerHTML = `<strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.host)}:${escapeHtml(String(item.port))}</span>`;
      btn.addEventListener('click', () => {
        if (state.selectedAwgServerId !== item.id) {
          state.selectedAwgServerId = item.id;
          renderAwgServers();
        }
      });
      picker.appendChild(btn);
    }
  }
  for (const server of state.awgServers) {
    if (server.id !== state.selectedAwgServerId) continue;
    const card = document.createElement('section');
    card.className = 'card';
    const header = document.createElement('div');
    header.className = 'section-head';
    const titleWrap = document.createElement('div');
    titleWrap.innerHTML = `
      <h2>${escapeHtml(server.name)}</h2>
      <p class="hint"><code>${escapeHtml(server.username)}@${escapeHtml(server.host)}:${escapeHtml(String(server.port))}</code> · SSH: ${server.auth_type === 'key' ? 'ключ' : 'пароль'}${server.backend_version ? ` · бэкенд v${escapeHtml(server.backend_version)}` : ''}${server.last_status_at ? ` · состояние: ${escapeHtml(formatDate(server.last_status_at))}` : ''}</p>`;
    header.appendChild(titleWrap);
    const headerActions = document.createElement('div');
    headerActions.className = 'actions-row';

    const statusBtn = document.createElement('button');
    statusBtn.type = 'button';
    statusBtn.className = 'primary-action';
    statusBtn.textContent = 'Обновить состояние';
    statusBtn.addEventListener('click', async () => {
      try {
        setBusy(true);
        await loadAwgServerStatus(server.id);
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    headerActions.appendChild(statusBtn);

    const installBtn = document.createElement('button');
    installBtn.type = 'button';
    installBtn.className = 'secondary';
    installBtn.textContent = 'Проверить / обновить бэкенд';
    installBtn.addEventListener('click', async () => {
      await runAwgServerAction(server, 'install', {}, 'Установка/проверка бэкенда', false);
    });
    headerActions.appendChild(installBtn);

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'danger small';
    deleteBtn.textContent = 'Удалить сервер';
    deleteBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить VPN-сервер «${server.name}» (${server.host}) из приложения? Бэкенд на самом сервере останется.`)) return;
      try {
        setBusy(true);
        await api(`/api/awg-servers/${encodeURIComponent(server.id)}`, { method: 'DELETE' });
        delete state.awgServerStates[server.id];
        if (state.selectedAwgServerId === server.id) state.selectedAwgServerId = null;
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    headerActions.appendChild(deleteBtn);
    header.appendChild(headerActions);
    card.appendChild(header);

    const statusData = state.awgServerStates[server.id];
    if (!statusData) {
      const hint = document.createElement('p');
      hint.className = 'hint';
      hint.textContent = 'Нажмите «Обновить состояние», чтобы получить данные с VPN-сервера.';
      card.appendChild(hint);
    } else {
      card.appendChild(renderAwgServerStatusPanel(server, statusData));
    }
    list.appendChild(card);
  }
}

//------------------------------------Группы роутеров------------------------------------

function renderGroupDoh(selectedUrls = null) {
  const container = $('#group-doh');
  const current = selectedUrls !== null
    ? selectedUrls
    : $$('#group-doh input[type="checkbox"]:checked').map((i) => i.value);
  const selected = new Set(current);
  container.innerHTML = '';
  for (const option of state.dohOptions) {
    const label = document.createElement('label');
    label.className = 'checkbox-label';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = option.url;
    input.checked = selected.has(option.url);
    label.appendChild(input);
    label.appendChild(document.createTextNode(`${option.label} — ${option.url}`));
    container.appendChild(label);
  }
}

function renderGroupForm() {
  const container = $('#group-routers');
  const editing = state.editingGroupId
    ? state.groups.find((g) => g.id === state.editingGroupId)
    : null;

  if (editing) {
    $('#group-form-title').textContent = `Редактирование группы «${editing.name}»`;
    $('#group-submit').textContent = 'Сохранить изменения';
    $('#group-cancel').classList.remove('hidden');
    $('#group-name').value = editing.name;
    renderRouterChecks(container, editing.router_ids);
    $('#group-disable-ipv6').checked = Boolean(editing.settings.disable_ipv6);
    $('#group-ignore-isp-dns').checked = Boolean(editing.settings.ignore_isp_dns);
    renderGroupDoh(editing.settings.doh_servers || []);
  } else {
    $('#group-form-title').textContent = 'Новая группа роутеров';
    $('#group-submit').textContent = 'Создать группу';
    $('#group-cancel').classList.add('hidden');
    preserveCheckboxSelection('group-routers', (selected) => {
      renderRouterChecks(container, selected);
    });
    renderGroupDoh(null);
  }
  $('#group-no-routers').classList.toggle('hidden', state.routers.length > 0);
}

function resetGroupForm() {
  state.editingGroupId = null;
  $('#group-name').value = '';
  $('#group-disable-ipv6').checked = false;
  $('#group-ignore-isp-dns').checked = false;
  renderRouterChecks($('#group-routers'), []);
  renderGroupDoh([]);
  $('#group-form-title').textContent = 'Новая группа роутеров';
  $('#group-submit').textContent = 'Создать группу';
  $('#group-cancel').classList.add('hidden');
}

function renderGroups() {
  renderGroupForm();
  const list = $('#groups-list');
  list.innerHTML = '';
  if (state.groups.length === 0) {
    const p = document.createElement('section');
    p.className = 'card';
    p.innerHTML = '<p class="empty">Группы роутеров ещё не созданы.</p>';
    list.appendChild(p);
    return;
  }
  for (const group of state.groups) {
    const card = document.createElement('section');
    card.className = 'card';
    const dohLabels = (group.settings.doh_servers || []).map((url) => {
      const option = state.dohOptions.find((o) => o.url === url);
      return option ? option.label : url;
    });
    const routerLabels = group.router_ids.map(routerName);
    const parts = [];
    if (group.settings.disable_ipv6) parts.push('IPv6 отключён');
    if (group.settings.ignore_isp_dns) parts.push('DNS провайдера игнорируется');
    if ((group.settings.doh_servers || []).length > 0) {
      parts.push(`DoH: ${dohLabels.join(', ')}`);
    } else {
      parts.push('DoH: не выбраны (все удаляются)');
    }
    card.innerHTML = `
      <div class="section-head">
        <div>
          <h2>${escapeHtml(group.name)}</h2>
          <p class="hint">Роутеры: ${escapeHtml(routerLabels.join(', ') || '—')}</p>
        </div>
        <div class="badge-wrap"></div>
      </div>
      <p class="hint">Настройки: ${escapeHtml(parts.join(' · '))}</p>
      <p class="hint">${group.dirty
        ? 'Есть неприменённые изменения или настройки ещё не применялись.'
        : `Применено: ${formatDate(group.applied_at)}`}</p>
      <div class="actions-row"></div>`;

    const badgeWrap = card.querySelector('.badge-wrap');
    const badge = document.createElement('span');
    badge.className = `badge ${group.dirty ? 'warn' : 'ok'}`;
    badge.textContent = group.dirty ? 'Не применено' : 'Применено';
    badgeWrap.appendChild(badge);

    const actions = card.querySelector('.actions-row');

    const editBtn = document.createElement('button');
    editBtn.type = 'button';
    editBtn.className = 'secondary';
    editBtn.textContent = 'Редактировать';
    editBtn.addEventListener('click', () => {
      state.editingGroupId = group.id;
      renderGroups();
      switchTab('groups');
      const form = $('#group-form');
      form.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    actions.appendChild(editBtn);

    const applyBtn = document.createElement('button');
    applyBtn.type = 'button';
    applyBtn.textContent = 'Применить';
    applyBtn.addEventListener('click', async () => {
      if (!confirm(`Применить общие настройки группы «${group.name}» к роутерам (${routerLabels.join(', ')})?`)) return;
      try {
        setBusy(true);
        const data = await api(`/api/groups/${encodeURIComponent(group.id)}/apply`, { method: 'POST' });
        renderResult(data.results || []);
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    actions.appendChild(applyBtn);

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'danger';
    delBtn.textContent = 'Удалить';
    delBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить группу «${group.name}»?`)) return;
      try {
        setBusy(true);
        await api(`/api/groups/${encodeURIComponent(group.id)}`, { method: 'DELETE' });
        if (state.editingGroupId === group.id) state.editingGroupId = null;
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    actions.appendChild(delBtn);

    const groupSchedule = createScheduleRow(
      'Отложенное применение: дата и время',
      'Запланировать применение',
    );
    groupSchedule.button.addEventListener('click', () => {
      scheduleOperation(
        'group_apply',
        { group_id: group.id },
        groupSchedule.input,
        `Применить общие настройки группы «${group.name}» к роутерам (${routerLabels.join(', ')})`,
      );
    });
    card.appendChild(groupSchedule.row);
    list.appendChild(card);
  }
}

//------------------------------------Расписание------------------------------------

function renderScheduledTasks() {
  const list = $('#scheduled-tasks-list');
  if (!list) return;
  list.innerHTML = '';
  const tasks = state.scheduledTasks || [];
  if (tasks.length === 0) {
    const card = document.createElement('section');
    card.className = 'card';
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = 'Отложенных задач нет.';
    card.appendChild(empty);
    list.appendChild(card);
    return;
  }
  const statusLabels = {
    pending: 'Ожидает',
    running: 'Выполняется',
    done: 'Выполнено',
    failed: 'Ошибка',
    cancelled: 'Отменено',
  };
  const statusClasses = {
    pending: 'warn',
    running: 'warn',
    done: 'ok',
    failed: 'err',
    cancelled: '',
  };
  for (const task of tasks) {
    const card = document.createElement('section');
    card.className = 'card';
    const head = document.createElement('div');
    head.className = 'section-head';
    const textWrap = document.createElement('div');
    const title = document.createElement('h3');
    title.style.margin = '0';
    title.textContent = task.label || task.action;
    textWrap.appendChild(title);
    const meta = document.createElement('p');
    meta.className = 'hint';
    const metaParts = [`Запланировано на: ${formatDate(task.run_at)}`];
    if (task.created) metaParts.push(`создано: ${formatDate(task.created)}`);
    if (task.started_at) metaParts.push(`начато: ${formatDate(task.started_at)}`);
    if (task.finished_at) metaParts.push(`завершено: ${formatDate(task.finished_at)}`);
    meta.textContent = metaParts.join(' · ');
    textWrap.appendChild(meta);
    head.appendChild(textWrap);
    const badgeWrap = document.createElement('div');
    badgeWrap.className = 'actions-row';
    const badge = document.createElement('span');
    badge.className = `badge ${statusClasses[task.status] || ''}`;
    badge.textContent = statusLabels[task.status] || task.status;
    badgeWrap.appendChild(badge);
    if (task.status === 'pending' || task.status === 'running') {
      const cancelBtn = document.createElement('button');
      cancelBtn.type = 'button';
      cancelBtn.className = task.status === 'pending' ? 'secondary small' : 'secondary small';
      cancelBtn.textContent = task.status === 'pending' ? 'Отменить' : 'Выполняется…';
      cancelBtn.disabled = task.status === 'running';
      cancelBtn.addEventListener('click', async () => {
        if (!confirm(`Отменить отложенную задачу «${task.label}»?`)) return;
        try {
          setBusy(true);
          await api(`/api/scheduled-tasks/${encodeURIComponent(task.id)}`, { method: 'DELETE' });
          await refresh();
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      badgeWrap.appendChild(cancelBtn);
    } else {
      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'secondary small';
      removeBtn.textContent = 'Убрать';
      removeBtn.addEventListener('click', async () => {
        try {
          setBusy(true);
          await api(`/api/scheduled-tasks/${encodeURIComponent(task.id)}`, { method: 'DELETE' });
          await refresh();
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      badgeWrap.appendChild(removeBtn);
    }
    head.appendChild(badgeWrap);
    card.appendChild(head);
    if (task.error) {
      const error = document.createElement('p');
      error.className = 'hint';
      error.textContent = `Ошибка: ${task.error}`;
      card.appendChild(error);
    }
    if (Array.isArray(task.results) && task.results.length > 0) {
      for (const item of task.results) {
        card.appendChild(createResultItem(item));
      }
    }
    list.appendChild(card);
  }
}

//------------------------------------Обновление и формы------------------------------------

async function refresh() {
  const data = await api('/api/state');
  if (data.version) {
    $('#app-version').textContent = `v${data.version}`;
  }
  state.routers = data.routers || [];
  state.wgServers = data.wg_servers || {};
  state.amneziaClients = data.amnezia_clients || [];
  state.awgServers = data.awg_servers || [];
  state.groups = data.groups || [];
  state.scheduledTasks = data.scheduled_tasks || [];
  state.domainLists = data.domain_lists || [];
  state.domainListsDefaultsLoadedAt = data.domain_lists_defaults_loaded_at || '';
  state.domainListsSource = data.domain_lists_source || '';
  state.dohOptions = data.doh_options || [];

  if (state.selectedWgRouter && !state.routers.some((r) => r.id === state.selectedWgRouter)) {
    state.selectedWgRouter = null;
  }
  if (state.selectedAmneziaRouter && !state.routers.some((r) => r.id === state.selectedAmneziaRouter)) {
    state.selectedAmneziaRouter = null;
  }
  if (state.editingRouterId && !state.routers.some((r) => r.id === state.editingRouterId)) {
    resetRouterForm();
  }
  if (state.editingGroupId && !state.groups.some((g) => g.id === state.editingGroupId)) {
    state.editingGroupId = null;
  }

  renderRouters();
  renderWgTab();
  renderDomainLists();
  renderAmneziaClients();
  renderAwgServers();
  renderGroups();
  renderScheduledTasks();
  applyBusyState();
}

function bindForms() {
  $$('.tab-button').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  // Роутер
  $('#router-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const editingId = state.editingRouterId;
    const payload = {
      ip: $('#router-ip').value.trim(),
      name: $('#router-name').value.trim(),
      login: $('#router-login').value.trim(),
      password: $('#router-password').value,
    };
    try {
      setBusy(true);
      if (editingId) {
        await api(`/api/routers/${encodeURIComponent(editingId)}`, { method: 'POST', body: payload });
      } else {
        await api('/api/routers', { method: 'POST', body: payload });
      }
      resetRouterForm();
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });
  $('#router-cancel-edit').addEventListener('click', () => resetRouterForm());

  // Генератор WireGuard-сервера
  $('#wg-generate-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const routerId = state.selectedWgRouter;
    if (!routerId) {
      showError('Сначала выберите роутер');
      return;
    }
    const payload = {
      display_name: $('#wg-gen-display-name').value.trim(),
      address: $('#wg-gen-address').value.trim(),
      listen_port: $('#wg-gen-port').value.trim(),
      endpoint: $('#wg-gen-endpoint').value.trim(),
      allowed_ips: $('#wg-gen-allowed').value.trim(),
    };
    try {
      setBusy(true);
      const data = await api(`/api/routers/${encodeURIComponent(routerId)}/wg-servers/generate`, {
        method: 'POST',
        body: payload,
      });
      state.selectedWgServerId = data.server?.id || null;
      state.wgGeneratorOpen = false;
      state.currentWgServer = null;
      await refresh();
      renderResult([{
        router_name: `Сервер «${data.server?.display_name || payload.display_name}» (${routerName(routerId)})`,
        ok: true,
        output: 'Сервер создан локально. Добавьте пиров и нажмите «Применить на роутере», чтобы отправить настройки на роутер.',
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Режим создания WireGuard-сервера: генератор / из конфигурации
  $('#wg-mode-generate').addEventListener('click', () => {
    state.wgCreateMode = 'generate';
    updateWgGeneratorModeUI();
  });
  $('#wg-mode-import').addEventListener('click', () => {
    state.wgCreateMode = 'import';
    updateWgGeneratorModeUI();
  });

  // Чтение выбранного файла конфигурации в поле текста
  $('#wg-import-file').addEventListener('change', async (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    if (file.size > 256 * 1024) {
      showError('Файл конфигурации больше 256 КБ');
      event.target.value = '';
      return;
    }
    try {
      $('#wg-import-text').value = await readFileText(file);
      const nameInput = $('#wg-import-display-name');
      if (!nameInput.value.trim()) {
        const stem = file.name.replace(/\.conf$/i, '').trim();
        if (stem) nameInput.value = stem.slice(0, 80);
      }
    } catch (err) {
      showError('Не удалось прочитать файл конфигурации');
    }
  });

  // Добавление конфигураций клиентов (одной или нескольких)
  $('#wg-client-configs-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const routerId = state.selectedWgRouter;
    const server = selectedWgServer();
    if (!routerId || !server) return;
    const fileInput = $('#wg-client-configs-files');
    const files = Array.from(fileInput.files || []);
    const configs = [];
    try {
      for (const file of files) {
        if (file.size > 256 * 1024) {
          showError(`Файл ${file.name} больше 256 КБ`);
          return;
        }
        configs.push({ content: await readFileText(file), filename: file.name });
      }
    } catch (err) {
      showError('Не удалось прочитать файлы конфигураций');
      return;
    }
    const pasted = $('#wg-client-configs-text').value;
    if (pasted.trim()) {
      for (const block of splitClientConfigBlocks(pasted)) {
        configs.push({ content: block, filename: '' });
      }
    }
    if (configs.length === 0) {
      showError('Выберите файлы конфигураций клиентов или вставьте текст .conf');
      return;
    }
    try {
      setBusy(true);
      const data = await api(
        `/api/routers/${encodeURIComponent(routerId)}/wg-servers/${encodeURIComponent(server.id)}/peer-configs`,
        { method: 'POST', body: { configs } },
      );
      $('#wg-client-configs-text').value = '';
      fileInput.value = '';
      await refresh();
      const lines = (data.results || []).map((item) => {
        const action = item.action === 'added' ? 'добавлен' : 'обновлён';
        const source = item.filename ? ` из ${item.filename}` : '';
        return `Пир «${item.peer_name}» (${item.allowed_ip}) ${action}${source}.`;
      });
      renderResult([{
        router_name: `Сервер «${server.display_name}» (${routerName(routerId)})`,
        ok: true,
        output: `${lines.join('\n')}\nПриватные ключи сохранены локально. Нажмите «Применить на роутере», если добавлялись новые пиры.`,
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Создание WireGuard-сервера из конфигурации (.conf)
  $('#wg-import-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const routerId = state.selectedWgRouter;
    if (!routerId) {
      showError('Сначала выберите роутер');
      return;
    }
    const content = $('#wg-import-text').value;
    if (!content.trim()) {
      showError('Загрузите файл конфигурации или вставьте текст .conf');
      return;
    }
    const fileInput = $('#wg-import-file');
    const filename = fileInput.files && fileInput.files[0] ? fileInput.files[0].name : '';
    const payload = {
      display_name: $('#wg-import-display-name').value.trim(),
      endpoint: $('#wg-import-endpoint').value.trim(),
      allowed_ips: $('#wg-import-allowed').value.trim(),
      content,
      filename,
    };
    try {
      setBusy(true);
      const data = await api(`/api/routers/${encodeURIComponent(routerId)}/wg-servers/import`, {
        method: 'POST',
        body: payload,
      });
      state.selectedWgServerId = data.server?.id || null;
      state.wgGeneratorOpen = false;
      state.currentWgServer = null;
      state.wgCreateMode = 'generate';
      await refresh();
      renderResult([{
        router_name: `Сервер «${data.server?.display_name || payload.display_name || 'WireGuard'}» (${routerName(routerId)})`,
        ok: true,
        output: `Сервер создан из конфигурации локально (пиров: ${data.server?.peers?.length || 0}). Проверьте настройки и нажмите «Применить на роутере», чтобы отправить их на роутер.`,
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Настройки сервера (локально)
  $('#wg-settings-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const routerId = state.selectedWgRouter;
    const server = selectedWgServer();
    if (!routerId || !server) return;
    const payload = {
      display_name: $('#wg-edit-display-name').value.trim(),
      address: $('#wg-edit-address').value.trim(),
      listen_port: $('#wg-edit-port').value.trim(),
      endpoint: $('#wg-edit-endpoint').value.trim(),
      allowed_ips: $('#wg-edit-allowed').value.trim(),
    };
    try {
      setBusy(true);
      await api(
        `/api/routers/${encodeURIComponent(routerId)}/wg-servers/${encodeURIComponent(server.id)}/settings`,
        { method: 'POST', body: payload },
      );
      await refresh();
      renderResult([{
        router_name: `Сервер «${payload.display_name}» (${routerName(routerId)})`,
        ok: true,
        output: 'Настройки сохранены локально. Нажмите «Применить на роутере», чтобы отправить изменения.',
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Применить сервер на роутере
  $('#wg-apply-btn').addEventListener('click', async () => {
    const routerId = state.selectedWgRouter;
    const server = selectedWgServer();
    if (!routerId || !server) return;
    if (!confirm(`Применить настройки WireGuard-сервера «${server.display_name}» на роутере ${routerName(routerId)}?`)) return;
    try {
      setBusy(true);
      const data = await api(
        `/api/routers/${encodeURIComponent(routerId)}/wg-servers/${encodeURIComponent(server.id)}/apply`,
        { method: 'POST' },
      );
      renderResult(data.results || []);
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  $('#wg-schedule-btn').addEventListener('click', () => {
    const routerId = state.selectedWgRouter;
    const server = selectedWgServer();
    if (!routerId || !server) return;
    scheduleOperation(
      'wg_apply',
      { router_id: routerId, server_id: server.id },
      $('#wg-schedule-at'),
      `Применить настройки WireGuard-сервера «${server.display_name}» на роутере ${routerName(routerId)}`,
    );
  });

  $('#wg-download-server').addEventListener('click', async () => {
    const routerId = state.selectedWgRouter;
    const server = selectedWgServer();
    if (!routerId || !server) return;
    try {
      await downloadFromApi(
        `/api/routers/${encodeURIComponent(routerId)}/wg-servers/${encodeURIComponent(server.id)}/config`,
        `${server.config_filename || 'wg-server.conf'}`,
      );
    } catch (err) {
      showError(err.message);
    }
  });

  $('#wg-new-server').addEventListener('click', openWgGenerator);
  $('#wg-toggle-generator').addEventListener('click', openWgGenerator);
  $('#wg-gen-cancel').addEventListener('click', closeWgGenerator);

  $('#wg-delete-server').addEventListener('click', async () => {
    const routerId = state.selectedWgRouter;
    const server = selectedWgServer();
    if (!routerId || !server) return;
    if (!confirm(`Удалить WireGuard-сервер «${server.display_name}» для роутера ${routerName(routerId)} и его интерфейс на роутере?`)) return;
    try {
      setBusy(true);
      const data = await api(
        `/api/routers/${encodeURIComponent(routerId)}/wg-servers/${encodeURIComponent(server.id)}`,
        { method: 'DELETE' },
      );
      state.selectedWgServerId = null;
      state.wgGeneratorOpen = false;
      state.currentWgServer = null;
      await refresh();
      renderResult([{
        router_name: `Сервер «${server.display_name}» (${routerName(routerId)})`,
        ok: true,
        output: data.output || 'Сервер удалён.',
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Добавить или изменить пира
  $('#wg-peer-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const routerId = state.selectedWgRouter;
    const server = selectedWgServer();
    if (!routerId || !server) return;
    const payload = {
      name: $('#wg-peer-name').value.trim(),
      allowed_ip: $('#wg-peer-allowed-ip').value.trim(),
      persistent_keepalive: $('#wg-peer-keepalive').value.trim(),
      use_preshared_key: $('#wg-peer-psk').checked,
    };
    const editingPeerId = state.editingWgPeerId;
    try {
      setBusy(true);
      const base = `/api/routers/${encodeURIComponent(routerId)}/wg-servers/${encodeURIComponent(server.id)}/peers`;
      if (editingPeerId) {
        const data = await api(
          `${base}/${encodeURIComponent(editingPeerId)}/settings`,
          { method: 'POST', body: payload },
        );
        resetWgPeerForm();
        await refresh();
        renderResult([{
          router_name: `Пир ${data.peer?.name || payload.name}`,
          ok: true,
          output: `Пир обновлён: AllowedIP ${data.peer?.allowed_ip || '—'}, PublicKey ${data.peer?.public_key || '—'}. Не забудьте нажать «Применить на роутере».`,
        }]);
      } else {
        const data = await api(base, { method: 'POST', body: payload });
        resetWgPeerForm();
        await refresh();
        renderResult([{
          router_name: `Пир ${data.peer?.name || payload.name}`,
          ok: true,
          output: `Пир добавлен: AllowedIP ${data.peer?.allowed_ip || '—'}, PublicKey ${data.peer?.public_key || '—'}. Не забудьте нажать «Применить на роутере».`,
        }]);
      }
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  $('#wg-peer-cancel').addEventListener('click', resetWgPeerForm);

  // Клиенты AmneziaWG: обновить список пиров
  $('#amnezia-peers-refresh').addEventListener('click', async () => {
    try {
      setBusy(true);
      await loadAmneziaPeerOptions(true);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // QR-модалка
  $('#qr-close').addEventListener('click', closeQrCode);
  $('#qr-modal').addEventListener('click', (event) => {
    if (event.target === $('#qr-modal')) closeQrCode();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (!$('#qr-modal').classList.contains('hidden')) {
      closeQrCode();
    }
  });
  $('#qr-download').addEventListener('click', () => {
    if (!qrData) return;
    const filename = `${String(qrData.peerName || 'peer').replace(/[^A-Za-z0-9._-]+/g, '_')}.conf`;
    downloadBlob(qrData.text, filename);
  });

  // Списки доменов: создать
  $('#domain-list-create-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      name: $('#domain-list-new-name').value.trim(),
      description: $('#domain-list-new-description').value.trim(),
      domains: $('#domain-list-new-domains').value,
    };
    if (!payload.domains.trim()) {
      showError('Введите хотя бы один домен, IP-адрес или подсеть');
      return;
    }
    try {
      setBusy(true);
      const data = await api('/api/domain-lists', { method: 'POST', body: payload });
      event.target.reset();
      renderResult([{
        router_name: `Список доменов «${data.list?.name || payload.name}»`,
        ok: true,
        output: `Добавлен список, записей: ${data.list?.count ?? 0}.`,
      }]);
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Списки доменов: восстановить по умолчанию
  $('#domain-lists-restore').addEventListener('click', async () => {
    if (!confirm('Восстановить списки доменов по умолчанию из GitHub? Все изменения и добавленные списки будут заменены.')) return;
    try {
      setBusy(true);
      const data = await api('/api/domain-lists/restore-defaults', { method: 'POST' });
      state.openDomainLists.clear();
      await refresh();
      renderResult([{
        router_name: 'Списки доменов',
        ok: true,
        output: `Загружено списков по умолчанию: ${(data.lists || []).length}. Не забудьте применить маршруты на роутерах.`,
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Серверы AmneziaWG 3.1: добавить удалённый VPN-сервер
  $('#awg-server-create-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const keyValue = $('#awg-server-key').value.trim();
    const payload = {
      name: $('#awg-server-name').value.trim(),
      host: $('#awg-server-host').value.trim(),
      port: Number($('#awg-server-port').value) || 22,
      username: $('#awg-server-user').value.trim() || 'root',
    };
    if (keyValue) {
      payload.private_key = keyValue;
    } else {
      payload.password = $('#awg-server-password').value;
    }
    try {
      setBusy(true);
      const data = await api('/api/awg-servers', { method: 'POST', body: payload });
      event.target.reset();
      $('#awg-server-user').value = 'root';
      $('#awg-server-port').value = '22';
      state.amneziaPeerOptionsLoaded = false;
      state.amneziaPeerOptionsAutoRefreshed = false;
      await refresh();
      renderResult([{
        router_name: `VPN-сервер «${data.server?.name || payload.name}»`,
        ok: true,
        output: `Бэкенд установлен и проверен: ${JSON.stringify(data.probe || {}, null, 2)}`,
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Группы: сохранить
  $('#group-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      name: $('#group-name').value.trim(),
      router_ids: selectedChecks('group-routers'),
      settings: {
        disable_ipv6: $('#group-disable-ipv6').checked,
        ignore_isp_dns: $('#group-ignore-isp-dns').checked,
        doh_servers: selectedChecks('group-doh'),
      },
    };
    try {
      setBusy(true);
      if (state.editingGroupId) {
        await api(`/api/groups/${encodeURIComponent(state.editingGroupId)}`, {
          method: 'POST',
          body: payload,
        });
        state.editingGroupId = null;
      } else {
        await api('/api/groups', { method: 'POST', body: payload });
      }
      $('#group-name').value = '';
      $('#group-disable-ipv6').checked = false;
      $('#group-ignore-isp-dns').checked = false;
      renderRouterChecks($('#group-routers'), []);
      renderGroupDoh([]);
      state.editingGroupId = null;
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  $('#group-cancel').addEventListener('click', () => {
    resetGroupForm();
  });
}

async function init() {
  initTheme();
  bindForms();
  restoreActiveTab();
  try {
    await refresh();
  } catch (err) {
    showError(err.message);
  }
  applyBusyState();

  setInterval(async () => {
    if (document.hidden || busy) return;
    try {
      const previous = new Map((state.scheduledTasks || []).map((task) => [task.id, task.status]));
      const data = await api('/api/scheduled-tasks');
      const tasks = data.tasks || [];
      const statusChanged = tasks.some((task) => previous.has(task.id) && previous.get(task.id) !== task.status);
      state.scheduledTasks = tasks;
      if (statusChanged) {
        await refresh();
      } else {
        renderScheduledTasks();
      }
    } catch (err) {
      // Фоновое обновление расписания не должно мешать работе интерфейса.
    }
  }, 10000);
}

init();
