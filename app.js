/* Keenetic Swarm — клиентская часть (без внешних зависимостей). */

const $ = (selector) => document.querySelector(selector);

const state = { routers: [], configs: [] };
let busy = false;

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

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} Б`;
  return `${(bytes / 1024).toFixed(1)} КБ`;
}

function setBusy(value) {
  busy = value;
  document.querySelectorAll('button[type="submit"]').forEach((btn) => {
    btn.disabled = value;
  });
  $('#load-interfaces').disabled = value;
}

function showError(message) {
  renderResult([{ router_name: 'Ошибка', ok: false, output: message }]);
}

function renderResult(results) {
  const container = $('#result-body');
  container.classList.remove('empty');
  container.innerHTML = '';
  for (const item of results) {
    const block = document.createElement('div');
    block.className = `result-item ${item.ok ? 'ok' : 'fail'}`;
    const title = document.createElement('div');
    title.className = 'title';
    title.textContent = `${item.router_name || item.router_ip || 'Результат'} — `;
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
    const actions = tr.querySelector('.actions');

    const ifaceBtn = document.createElement('button');
    ifaceBtn.type = 'button';
    ifaceBtn.className = 'secondary small';
    ifaceBtn.textContent = 'Интерфейсы';
    ifaceBtn.addEventListener('click', () => {
      $('#delete-target').value = router.id;
      loadInterfaces();
    });
    actions.appendChild(ifaceBtn);
    actions.appendChild(document.createTextNode(' '));

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'danger small';
    delBtn.textContent = 'Удалить';
    delBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить роутер ${router.name} (${router.ip})?`)) return;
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
    actions.appendChild(delBtn);
    tbody.appendChild(tr);
  }
}

function renderConfigs() {
  const tbody = $('#configs-table tbody');
  tbody.innerHTML = '';
  $('#configs-empty').classList.toggle('hidden', state.configs.length > 0);
  $('#configs-table').classList.toggle('hidden', state.configs.length === 0);

  for (const config of state.configs) {
    const tr = document.createElement('tr');
    const endpoints = (config.endpoints || []).join(', ') || '—';
    tr.innerHTML = `
      <td><strong>${escapeHtml(config.name)}</strong></td>
      <td><code>${escapeHtml(config.address || '—')}</code></td>
      <td><code>${escapeHtml(config.public_key || '—')}</code></td>
      <td><code>${escapeHtml(endpoints)}</code></td>
      <td>${escapeHtml(formatSize(config.size))}</td>
      <td>${escapeHtml(formatDate(config.modified))}</td>
      <td class="actions"></td>`;
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'danger small';
    delBtn.textContent = 'Удалить';
    delBtn.addEventListener('click', async () => {
      if (!confirm(`Удалить WireGuard-конфиг «${config.name}»?`)) return;
      try {
        setBusy(true);
        await api(`/api/configs/${encodeURIComponent(config.name)}`, { method: 'DELETE' });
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

function fillSelect(select, options, keepValue = true) {
  const previous = keepValue ? select.value : '';
  select.innerHTML = '';
  for (const [value, label] of options) {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = label;
    select.appendChild(option);
  }
  if (previous && [...select.options].some((o) => o.value === previous)) {
    select.value = previous;
  }
}

function renderControls() {
  const routerOptions = state.routers.map((r) => [r.id, `${r.name} (${r.ip})`]);
  const targets = [['all', 'Все роутеры']].concat(routerOptions);
  fillSelect($('#add-target'), targets);
  fillSelect($('#delete-target'), targets);

  const configOptions = state.configs.map((c) => [c.name, `${c.name} (${c.address || 'без адреса'})`]);
  if (configOptions.length === 0) configOptions.push(['', '— нет конфигов —']);
  fillSelect($('#add-config'), configOptions);
}

async function refresh() {
  const data = await api('/api/state');
  state.routers = data.routers || [];
  state.configs = data.configs || [];
  renderRouters();
  renderConfigs();
  renderControls();
}

async function loadInterfaces() {
  const target = $('#delete-target').value;
  const outputWrap = $('#interfaces-output-wrap');
  const datalist = $('#interfaces-list');
  datalist.innerHTML = '';
  if (!target || target === 'all') {
    showError('Выберите конкретный роутер, чтобы получить список его интерфейсов');
    return;
  }
  try {
    setBusy(true);
    const data = await api(`/api/routers/${encodeURIComponent(target)}/interfaces?type=Wireguard`);
    for (const id of data.interfaces || []) {
      const option = document.createElement('option');
      option.value = id;
      datalist.appendChild(option);
    }
    if (data.interfaces && data.interfaces.length > 0 && !$('#delete-interface').value) {
      $('#delete-interface').value = data.interfaces[0];
    }
    $('#interfaces-output').textContent = data.output || '(пусто)';
    outputWrap.classList.remove('hidden');
    if (!data.ok) {
      renderResult([{ router_name: 'show-interfaces', ok: false, output: data.output }]);
    }
  } catch (err) {
    showError(err.message);
  } finally {
    setBusy(false);
  }
}

function bindForms() {
  $('#router-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      ip: $('#router-ip').value,
      name: $('#router-name').value,
      login: $('#router-login').value,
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

  $('#config-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const fileInput = $('#config-file');
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    try {
      setBusy(true);
      const content = await file.text();
      const name = $('#config-name').value.trim() || file.name.replace(/\.conf$/i, '');
      await api('/api/configs', { method: 'POST', body: { name, content } });
      event.target.reset();
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  $('#generate-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      name: $('#gen-name').value.trim(),
      address: $('#gen-address').value.trim(),
      dns: $('#gen-dns').value.trim(),
      peer_public_key: $('#gen-peer-public-key').value.trim(),
      preshared_key: $('#gen-preshared-key').value.trim(),
      endpoint: $('#gen-endpoint').value.trim(),
      allowed_ips: $('#gen-allowed-ips').value.trim(),
      persistent_keepalive: $('#gen-keepalive').value.trim(),
    };
    try {
      setBusy(true);
      const data = await api('/api/configs/generate', { method: 'POST', body: payload });
      const cfg = data.config || {};
      renderResult([{
        router_name: `Конфиг ${cfg.name}`,
        ok: true,
        output: `Сохранён ${cfg.filename} (${formatSize(cfg.size || 0)}).\n`
          + `PublicKey клиента для [Peer] на VPN-сервере: ${cfg.public_key || '—'}`,
      }]);
      $('#gen-name').value = '';
      await refresh();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  $('#add-wg-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      router: $('#add-target').value,
      config: $('#add-config').value,
      interface_name: $('#add-interface-name').value.trim(),
    };
    if (!payload.config) {
      showError('Сначала загрузите WireGuard-конфиг');
      return;
    }
    const targetLabel = $('#add-target').selectedOptions[0]?.textContent || payload.router;
    if (!confirm(`Добавить WireGuard-подключение «${payload.config}» на: ${targetLabel}?`)) return;
    try {
      setBusy(true);
      const data = await api('/api/actions/add-wg', { method: 'POST', body: payload });
      renderResult(data.results || []);
      if (data.ok && $('#add-config').value) {
        // список интерфейсов мог измениться
        $('#interfaces-list').innerHTML = '';
      }
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  $('#delete-wg-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      router: $('#delete-target').value,
      interface_id: $('#delete-interface').value.trim(),
    };
    const targetLabel = $('#delete-target').selectedOptions[0]?.textContent || payload.router;
    if (!confirm(`Удалить WireGuard-интерфейс ${payload.interface_id} на: ${targetLabel}?`)) return;
    try {
      setBusy(true);
      const data = await api('/api/actions/delete-wg', { method: 'POST', body: payload });
      renderResult(data.results || []);
      $('#interfaces-list').innerHTML = '';
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  });

  $('#load-interfaces').addEventListener('click', loadInterfaces);

  $('#delete-target').addEventListener('change', () => {
    $('#interfaces-list').innerHTML = '';
    $('#interfaces-output-wrap').classList.add('hidden');
  });
}

async function init() {
  bindForms();
  try {
    await refresh();
  } catch (err) {
    showError(err.message);
  }
}

init();
