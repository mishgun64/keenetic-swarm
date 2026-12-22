/* Keenetic Swarm — клиентская часть (без внешних зависимостей). */

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

const state = {
  routers: [],
  wgServers: {},
  amneziaServers: [],
  awgServers: [],
  awgServerStates: {},
  groups: [],
  domainLists: [],
  domainListsDefaultsLoadedAt: '',
  domainListsSource: '',
  dohOptions: [],
  selectedWgRouter: null,
  selectedWgServerId: null,
  editingGroupId: null,
  wgGeneratorOpen: false,
  currentWgServer: null,
  amneziaSubtabs: {},
  openDomainLists: new Set(),
};

let busy = false;
let qrData = null;
let amneziaTextTarget = null;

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

function routerName(routerId) {
  const router = state.routers.find((r) => r.id === routerId);
  return router ? `${router.name} (${router.ip})` : 'роутер не найден';
}

function setBusy(value) {
  busy = value;
  applyBusyState();
}

function applyBusyState() {
  $$('button').forEach((btn) => {
    if (btn.id === 'qr-close' || btn.id === 'amnezia-text-close') return;
    btn.disabled = busy;
  });
}

function showError(message) {
  renderResult([{ router_name: 'Ошибка', ok: false, output: message }]);
}

function renderResult(results) {
  const container = $('#result-body');
  container.classList.remove('empty');
  container.innerHTML = '';
  if (!results || results.length === 0) {
    container.classList.add('empty');
    container.textContent = 'Нет результата.';
    return;
  }
  for (const item of results) {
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
    container.appendChild(block);
  }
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
}

//------------------------------------Роутеры------------------------------------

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
      <td class="actions"></td>`;
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'danger small';
    delBtn.textContent = 'Удалить';
    delBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить роутер ${router.name} (${router.ip}) из приложения?`)) return;
      try {
        setBusy(true);
        await api(`/api/routers/${encodeURIComponent(router.id)}`, { method: 'DELETE' });
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    tr.querySelector('.actions').appendChild(delBtn);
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
  $('#wg-gen-dns').value = server?.dns || '1.1.1.1';
  $('#wg-gen-allowed').value = server?.allowed_ips || '0.0.0.0/0, ::/0';
}

function selectedWgRouterServers() {
  const raw = state.wgServers[state.selectedWgRouter];
  return Array.isArray(raw) ? raw : [];
}

function selectedWgServer() {
  const servers = selectedWgRouterServers();
  return servers.find((server) => server.id === state.selectedWgServerId) || null;
}

function openWgGenerator() {
  state.wgGeneratorOpen = true;
  state.currentWgServer = null;
  resetWgGenerator(null);
  renderWgTab();
  $('#wg-generator-wrap').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function closeWgGenerator() {
  state.wgGeneratorOpen = false;
  state.currentWgServer = null;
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
      renderWgTab();
    });
    serverList.appendChild(btn);
  }

  if (state.wgGeneratorOpen || !server) {
    $('#wg-server-view').classList.add('hidden');
    $('#wg-generator-wrap').classList.remove('hidden');
    $('#wg-generator-title').textContent = servers.length
      ? 'Новый WireGuard-сервер'
      : 'Генератор WireGuard-сервера';
    $('#wg-gen-submit').textContent = 'Создать сервер';
    $('#wg-gen-cancel').classList.toggle('hidden', servers.length === 0);
    const generatorKey = `new:${state.selectedWgRouter}`;
    if (state.currentWgServer !== generatorKey) {
      resetWgGenerator(null);
      state.currentWgServer = generatorKey;
    }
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

  $('#wg-public-key').textContent = server.public_key;
  $('#wg-meta').textContent = `Address: ${server.address}, порт: ${server.listen_port}, пиров: ${server.peers.length}, Endpoint: ${server.endpoint}, обновлён: ${formatDate(server.updated)}`;
  $('#wg-edit-display-name').value = server.display_name;
  $('#wg-edit-address').value = server.address;
  $('#wg-edit-port').value = server.listen_port;
  $('#wg-edit-endpoint').value = server.endpoint;
  $('#wg-edit-dns').value = server.dns || '';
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

function renderAmneziaCreateRouters() {
  const container = $('#amnezia-create-routers');
  preserveCheckboxSelection('amnezia-create-routers', (selected) => {
    renderRouterChecks(container, selected);
  });
  $('#amnezia-no-routers').classList.toggle('hidden', state.routers.length > 0);
}

function renderAmneziaDomainListsPanel(server, container) {
  container.innerHTML = '';
  const hint = document.createElement('p');
  hint.className = 'hint';
  hint.textContent =
    'Списки доменов редактируются и добавляются во вкладке «Списки доменов». ' +
    'Здесь для каждого роутера отметьте галочками списки, DNS-маршруты которых нужно ' +
    'применить через интерфейс AmneziaWG. Выбор сохраняется локально, а на роутер ' +
    'маршруты отправляются только по кнопке «Применить маршруты».';
  container.appendChild(hint);

  if (state.domainLists.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = 'Списки доменов не загружены. Добавьте или восстановите их во вкладке «Списки доменов».';
    container.appendChild(empty);
  }

  if (!server.routers || server.routers.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = 'Сначала назначьте роутеры этому серверу AmneziaWG.';
    container.appendChild(empty);
    return;
  }

  for (const assignment of server.routers) {
    const excluded = new Set(assignment.excluded_domain_lists || []);
    const block = document.createElement('div');
    block.className = 'domain-route-block';

    const head = document.createElement('div');
    head.className = 'section-head';
    const headText = document.createElement('div');
    const title = document.createElement('h3');
    title.textContent = routerName(assignment.router_id);
    headText.appendChild(title);
    const meta = document.createElement('p');
    meta.className = 'hint';
    const ifaceText = assignment.interface_id
      ? `интерфейс ${assignment.interface_id}`
      : 'интерфейс ещё не применён';
    const appliedText = assignment.domain_routes_applied_at
      ? ` · маршруты применены: ${formatDate(assignment.domain_routes_applied_at)}`
      : ' · маршруты ещё не применялись';
    meta.textContent = `${ifaceText}${appliedText}`;
    headText.appendChild(meta);
    head.appendChild(headText);

    const badge = document.createElement('span');
    badge.className = `badge ${assignment.domain_routes_dirty ? 'warn' : 'ok'}`;
    badge.textContent = assignment.domain_routes_dirty ? 'Не применено' : 'Применено';
    head.appendChild(badge);
    block.appendChild(head);

    if (state.domainLists.length > 0) {
      const grid = document.createElement('div');
      grid.className = 'checkbox-grid';
      for (const list of state.domainLists) {
        const label = document.createElement('label');
        label.className = 'checkbox-label';
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.value = list.id;
        input.checked = !excluded.has(list.id);
        input.addEventListener('change', async () => {
          const selectedIds = Array.from(grid.querySelectorAll('input[type="checkbox"]:checked'))
            .map((item) => item.value);
          try {
            setBusy(true);
            const data = await api(
              `/api/amnezia/servers/${encodeURIComponent(server.id)}/routers/${encodeURIComponent(assignment.router_id)}/domain-lists`,
              { method: 'POST', body: { list_ids: selectedIds } },
            );
            const idx = state.amneziaServers.findIndex((item) => item.id === server.id);
            if (idx >= 0 && data.server) state.amneziaServers[idx] = data.server;
            renderAmnezia();
          } catch (err) {
            showError(err.message);
            renderAmnezia();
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
        grid.appendChild(label);
      }
      block.appendChild(grid);
    }

    const actions = document.createElement('div');
    actions.className = 'actions-row';
    const applyBtn = document.createElement('button');
    applyBtn.type = 'button';
    applyBtn.className = 'primary-action';
    applyBtn.textContent = 'Применить маршруты';
    applyBtn.addEventListener('click', async () => {
      const selectedIds = Array.from(block.querySelectorAll('input[type="checkbox"]:checked'))
        .map((item) => item.value);
      if (!confirm(
        `Применить DNS-маршруты по выбранным спискам доменов на роутере ${routerName(assignment.router_id)} ` +
        `через интерфейс AmneziaWG сервера «${server.name}»?`,
      )) return;
      try {
        setBusy(true);
        const data = await api(
          `/api/amnezia/servers/${encodeURIComponent(server.id)}/routers/${encodeURIComponent(assignment.router_id)}/domain-routes`,
          { method: 'POST', body: { list_ids: selectedIds } },
        );
        renderResult(data.results || []);
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    actions.appendChild(applyBtn);
    block.appendChild(actions);
    container.appendChild(block);
  }
}

function renderAmnezia() {
  renderAmneziaCreateRouters();
  const list = $('#amnezia-list');
  list.innerHTML = '';
  if (state.amneziaServers.length === 0) {
    const p = document.createElement('section');
    p.className = 'card';
    p.innerHTML = '<p class="empty">Серверы AmneziaWG 3.1 ещё не добавлены.</p>';
    list.appendChild(p);
    return;
  }

  for (const server of state.amneziaServers) {
    const card = document.createElement('section');
    card.className = 'card amnezia-card';
    const header = document.createElement('div');
    header.className = 'section-head';
    header.innerHTML = `
      <div>
        <h2>${escapeHtml(server.name)}</h2>
        <p class="hint">Имя подключения и имя пира на роутерах: <strong>${escapeHtml(server.name)}</strong></p>
      </div>`;
    const headerRight = document.createElement('div');
    headerRight.className = 'toggle-wrap';

    const badge = document.createElement('span');
    badge.className = `badge ${server.enabled ? 'ok' : ''}`;
    badge.textContent = server.enabled ? 'Включён' : 'Выключен';
    headerRight.appendChild(badge);

    const toggleLabel = document.createElement('label');
    toggleLabel.className = 'switch';
    toggleLabel.title = server.enabled ? 'Деактивировать подключение на роутерах' : 'Активировать подключение на роутерах';
    const toggle = document.createElement('input');
    toggle.type = 'checkbox';
    toggle.checked = server.enabled;
    toggle.addEventListener('change', async () => {
      const next = toggle.checked;
      const actionText = next ? 'включить' : 'деактивировать';
      if (!confirm(`Вы точно хотите ${actionText} подключение AmneziaWG «${server.name}» на назначенных роутерах?`)) {
        toggle.checked = !next;
        return;
      }
      try {
        setBusy(true);
        const data = await api(`/api/amnezia/servers/${encodeURIComponent(server.id)}/toggle`, {
          method: 'POST',
          body: { enabled: next },
        });
        renderResult(data.results || []);
        await refresh();
      } catch (err) {
        showError(err.message);
        toggle.checked = !next;
      } finally {
        setBusy(false);
      }
    });
    const slider = document.createElement('span');
    slider.className = 'slider';
    toggleLabel.appendChild(toggle);
    toggleLabel.appendChild(slider);
    headerRight.appendChild(toggleLabel);

    const delServerBtn = document.createElement('button');
    delServerBtn.type = 'button';
    delServerBtn.className = 'danger small';
    delServerBtn.textContent = 'Удалить сервер';
    delServerBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить сервер AmneziaWG «${server.name}» и его конфиги?`)) return;
      try {
        setBusy(true);
        const data = await api(`/api/amnezia/servers/${encodeURIComponent(server.id)}`, { method: 'DELETE' });
        renderResult(data.results || []);
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    headerRight.appendChild(delServerBtn);
    header.appendChild(headerRight);
    card.appendChild(header);

    const activeSubtab = state.amneziaSubtabs[server.id] || 'settings';
    const subtabs = document.createElement('div');
    subtabs.className = 'subtabs';
    for (const [key, label] of [['settings', 'Настройки'], ['domain-lists', 'Списки доменов']]) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `subtab-button${activeSubtab === key ? ' active' : ''}`;
      btn.textContent = label;
      btn.addEventListener('click', () => {
        state.amneziaSubtabs[server.id] = key;
        renderAmnezia();
      });
      subtabs.appendChild(btn);
    }
    card.appendChild(subtabs);

    const settingsPanel = document.createElement('div');
    settingsPanel.className = `subtab-panel${activeSubtab === 'settings' ? '' : ' hidden'}`;
    const domainsPanel = document.createElement('div');
    domainsPanel.className = `subtab-panel${activeSubtab === 'domain-lists' ? '' : ' hidden'}`;

    const assignedIds = (server.routers || []).map((r) => r.router_id);
    const tableWrap = document.createElement('div');
    tableWrap.className = 'table-wrap';
    const table = document.createElement('table');
    table.innerHTML = `
      <thead>
        <tr><th>Роутер</th><th>Файл конфигурации</th><th>Загрузить .conf</th><th>Интерфейс</th><th></th></tr>
      </thead>
      <tbody></tbody>`;
    const tbody = table.querySelector('tbody');

    if ((server.routers || []).length === 0) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="5"><span class="empty">Роутеры не назначены.</span></td>';
      tbody.appendChild(tr);
    }

    for (const assignment of server.routers || []) {
      const tr = document.createElement('tr');
      tr.dataset.routerId = assignment.router_id;
      tr.innerHTML = `
        <td>${escapeHtml(routerName(assignment.router_id))}</td>
        <td>${assignment.config_uploaded
          ? `<strong>${escapeHtml(assignment.config_filename || 'загружен')}</strong><br><span class="hint">${escapeHtml(formatDate(assignment.uploaded_at))}</span>`
          : '<span class="badge warn">не загружен</span>'}</td>
        <td><input type="file" accept=".conf,text/plain"></td>
        <td>${assignment.interface_id
          ? `<code>${escapeHtml(assignment.interface_id)}</code><br><span class="hint">${escapeHtml(formatDate(assignment.applied_at))}${server.enabled ? '' : ' · деактивирован'}</span>`
          : '—'}</td>
        <td class="actions"></td>`;

      const pasteBtn = document.createElement('button');
      pasteBtn.type = 'button';
      pasteBtn.className = 'secondary small';
      pasteBtn.textContent = 'Вставить текст';
      pasteBtn.addEventListener('click', () => {
        openAmneziaTextModal(server, assignment);
      });

      const uploadBtn = document.createElement('button');
      uploadBtn.type = 'button';
      uploadBtn.className = 'secondary small';
      uploadBtn.textContent = 'Загрузить';
      uploadBtn.addEventListener('click', async () => {
        const fileInput = tr.querySelector('input[type="file"]');
        const file = fileInput.files && fileInput.files[0];
        if (!file) {
          showError('Выберите файл конфигурации AmneziaWG (.conf)');
          return;
        }
        try {
          setBusy(true);
          const content = await file.text();
          const data = await api(
            `/api/amnezia/servers/${encodeURIComponent(server.id)}/routers/${encodeURIComponent(assignment.router_id)}/config`,
            { method: 'POST', body: { content, filename: file.name } },
          );
          if (data.results && data.results.length > 0) {
            renderResult(data.results);
          } else {
            renderResult([{
              router_name: `Сервер ${server.name}`,
              ok: true,
              output: `Конфиг ${file.name} загружен для роутера ${routerName(assignment.router_id)}.`,
            }]);
          }
          await refresh();
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      const removeRouterBtn = document.createElement('button');
      removeRouterBtn.type = 'button';
      removeRouterBtn.className = 'danger small';
      removeRouterBtn.textContent = 'Убрать';
      removeRouterBtn.addEventListener('click', async () => {
        if (!confirm(`Убрать роутер ${routerName(assignment.router_id)} из сервера «${server.name}»?`)) return;
        try {
          setBusy(true);
          const data = await api(
            `/api/amnezia/servers/${encodeURIComponent(server.id)}/routers/${encodeURIComponent(assignment.router_id)}`,
            { method: 'DELETE' },
          );
          if (data.results && data.results.length > 0) renderResult(data.results);
          await refresh();
        } catch (err) {
          showError(err.message);
        } finally {
          setBusy(false);
        }
      });
      const actions = tr.querySelector('.actions');
      actions.appendChild(uploadBtn);
      actions.appendChild(document.createTextNode(' '));
      actions.appendChild(pasteBtn);
      actions.appendChild(document.createTextNode(' '));
      actions.appendChild(removeRouterBtn);
      tbody.appendChild(tr);
    }

    tableWrap.appendChild(table);
    settingsPanel.appendChild(tableWrap);

    const addRow = document.createElement('div');
    addRow.className = 'grid-form add-router-row';
    const select = document.createElement('select');
    const available = state.routers.filter((r) => !assignedIds.includes(r.id));
    for (const r of available) {
      const opt = document.createElement('option');
      opt.value = r.id;
      opt.textContent = `${r.name} (${r.ip})`;
      select.appendChild(opt);
    }
    if (available.length === 0) {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = '— все роутеры уже назначены —';
      select.appendChild(opt);
    }
    const addBtn = document.createElement('button');
    addBtn.type = 'button';
    addBtn.className = 'secondary';
    addBtn.textContent = 'Добавить роутер';
    addBtn.disabled = available.length === 0;
    addBtn.addEventListener('click', async () => {
      if (!select.value) return;
      try {
        setBusy(true);
        await api(`/api/amnezia/servers/${encodeURIComponent(server.id)}/routers`, {
          method: 'POST',
          body: { router_id: select.value },
        });
        await refresh();
      } catch (err) {
        showError(err.message);
      } finally {
        setBusy(false);
      }
    });
    addRow.appendChild(select);
    addRow.appendChild(addBtn);
    settingsPanel.appendChild(addRow);

    renderAmneziaDomainListsPanel(server, domainsPanel);
    card.appendChild(settingsPanel);
    card.appendChild(domainsPanel);
    list.appendChild(card);
  }
}

function openAmneziaTextModal(server, assignment) {
  amneziaTextTarget = { server, routerId: assignment.router_id };
  $('#amnezia-text-modal-hint').textContent =
    `Сервер «${server.name}», роутер «${routerName(assignment.router_id)}». ` +
    `Конфигурация будет сохранена как ${server.name}.conf.`;
  const textarea = $('#amnezia-config-text');
  textarea.value = '';
  $('#amnezia-text-modal').classList.remove('hidden');
  textarea.focus();
}

function closeAmneziaTextModal() {
  amneziaTextTarget = null;
  $('#amnezia-config-text').value = '';
  $('#amnezia-text-modal').classList.add('hidden');
}

async function submitAmneziaTextConfig() {
  if (!amneziaTextTarget) return;
  const { server, routerId } = amneziaTextTarget;
  const content = $('#amnezia-config-text').value;
  if (!content.trim()) {
    showError('Вставьте текст конфигурации AmneziaWG (.conf)');
    return;
  }
  const filename = `${server.name}.conf`.slice(0, 128);
  try {
    setBusy(true);
    const data = await api(
      `/api/amnezia/servers/${encodeURIComponent(server.id)}/routers/${encodeURIComponent(routerId)}/config`,
      { method: 'POST', body: { content, filename } },
    );
    closeAmneziaTextModal();
    if (data.results && data.results.length > 0) {
      renderResult(data.results);
    } else {
      renderResult([{
        router_name: `Сервер ${server.name}`,
        ok: true,
        output: `Конфиг ${filename} загружен для роутера ${routerName(routerId)}.`,
      }]);
    }
    await refresh();
  } catch (err) {
    showError(err.message);
  } finally {
    setBusy(false);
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
  renderAwgServers();
}

async function runAwgServerAction(server, action, payload, label, reloadStatus = true) {
  try {
    setBusy(true);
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
  if (state.awgServers.length === 0) {
    const p = document.createElement('section');
    p.className = 'card';
    p.innerHTML = '<p class="empty">Удалённые VPN-серверы AmneziaWG 3.1 ещё не добавлены.</p>';
    list.appendChild(p);
    return;
  }
  for (const server of state.awgServers) {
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
  state.amneziaServers = data.amnezia_servers || [];
  state.awgServers = data.awg_servers || [];
  state.groups = data.groups || [];
  state.domainLists = data.domain_lists || [];
  state.domainListsDefaultsLoadedAt = data.domain_lists_defaults_loaded_at || '';
  state.domainListsSource = data.domain_lists_source || '';
  state.dohOptions = data.doh_options || [];

  if (state.selectedWgRouter && !state.routers.some((r) => r.id === state.selectedWgRouter)) {
    state.selectedWgRouter = null;
  }
  if (state.editingGroupId && !state.groups.some((g) => g.id === state.editingGroupId)) {
    state.editingGroupId = null;
  }

  renderRouters();
  renderWgTab();
  renderDomainLists();
  renderAmnezia();
  renderAwgServers();
  renderGroups();
  applyBusyState();
}

function bindForms() {
  $$('.tab-button').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  // Роутер
  $('#router-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      ip: $('#router-ip').value.trim(),
      name: $('#router-name').value.trim(),
      login: $('#router-login').value.trim(),
      password: $('#router-password').value,
    };
    try {
      setBusy(true);
      await api('/api/routers', { method: 'POST', body: payload });
      event.target.reset();
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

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
      dns: $('#wg-gen-dns').value.trim(),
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
      dns: $('#wg-edit-dns').value.trim(),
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

  // Добавить пира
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
    try {
      setBusy(true);
      const data = await api(
        `/api/routers/${encodeURIComponent(routerId)}/wg-servers/${encodeURIComponent(server.id)}/peers`,
        { method: 'POST', body: payload },
      );
      event.target.reset();
      await refresh();
      renderResult([{
        router_name: `Пир ${data.peer?.name || payload.name}`,
        ok: true,
        output: `Пир добавлен: AllowedIP ${data.peer?.allowed_ip || '—'}, PublicKey ${data.peer?.public_key || '—'}. Не забудьте нажать «Применить на роутере».`,
      }]);
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  // Модалка вставки текста конфигурации AmneziaWG
  $('#amnezia-text-close').addEventListener('click', closeAmneziaTextModal);
  $('#amnezia-text-submit').addEventListener('click', submitAmneziaTextConfig);
  $('#amnezia-text-modal').addEventListener('click', (event) => {
    if (event.target === $('#amnezia-text-modal')) closeAmneziaTextModal();
  });

  // QR-модалка
  $('#qr-close').addEventListener('click', closeQrCode);
  $('#qr-modal').addEventListener('click', (event) => {
    if (event.target === $('#qr-modal')) closeQrCode();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (!$('#amnezia-text-modal').classList.contains('hidden')) {
      closeAmneziaTextModal();
    } else if (!$('#qr-modal').classList.contains('hidden')) {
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

  // Сервер AmneziaWG 3.1: добавить удалённый VPN-сервер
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

  // AmneziaWG: добавить сервер
  $('#amnezia-create-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const routerIds = selectedChecks('amnezia-create-routers');
    const payload = {
      name: $('#amnezia-name').value.trim(),
      router_ids: routerIds,
    };
    try {
      setBusy(true);
      await api('/api/amnezia/servers', { method: 'POST', body: payload });
      event.target.reset();
      renderRouterChecks($('#amnezia-create-routers'), []);
      await refresh();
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
  bindForms();
  try {
    await refresh();
  } catch (err) {
    showError(err.message);
  }
  applyBusyState();
}

init();
