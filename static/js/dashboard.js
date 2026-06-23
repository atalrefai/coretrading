/* LLM Trading Dashboard — Professional UI */

const CONDITION_AR = {
  trending_up: 'اتجاه صاعد', trending_down: 'اتجاه هابط',
  ranging: 'سوق عرضي', volatile: 'تذبذب عالٍ',
};

let lastSignal = null;
let lastAccount = null;
let configRaw = {};
let analysisPolling = null;
let continuousAnalysis = false;
let continuousAtieAnalysis = false;
let lastAnalyzeStatus = null;
let atieWatchdogInterval = null;
let marketLiveInterval = null;
let monitorInterval = null;
let profitLiveInterval = null;
let chartLiveInterval = null;
let chartOverlays = [];
let chartLiveEnabled = true;
let chartViewport = null;
let overviewChartTf = null;
let overviewChartSymbol = null;
// علم: تحديث برمجي للمخطط جارٍ — لمنع أحداث Plotly التلقائية من اعتبارها تكبيراً يدوياً
let chartUpdating = false;

// ─── Footer Monitoring Console ─────────────────────────
const OPS_CAT_MAP = { ok: 'signal', err: 'error', info: 'information', warn: 'warning' };
let opsMessages = [];
let opsLastTs = '';
let opsPauseScroll = false;
let opsPollInterval = null;
let opsHistoryOpen = false;
function markChartUpdating(promise) {
  chartUpdating = true;
  const done = () => { setTimeout(() => { chartUpdating = false; }, 0); };
  if (promise?.then) promise.then(done, done);
  else done();
  return promise;
}

function switchToTab(tabId) {
  document.querySelectorAll('.tab-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === tabId);
  });
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  const panel = document.getElementById('tab-' + tabId);
  if (panel) panel.classList.add('active');
  if (tabId === 'analysis') refreshAnalysisView();
  if (tabId === 'intelligence') loadIntelligence();
  if (tabId === 'memory') loadMemory();
  if (tabId === 'overview') setTimeout(resizeChart, 100);
}

// ─── Tabs ───────────────────────────────────────────────
function initTabs() {
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      switchToTab(btn.dataset.tab);
      const tab = btn.dataset.tab;
      if (tab === 'config') loadConfig();
      if (tab === 'system') { loadSystemHealth(); loadProject(); }
      if (tab === 'backtests') loadBacktests();
      if (tab === 'positions') loadPositions();
      if (tab === 'transparency') loadTransparency();
      if (tab === 'market') loadMarket();
      if (tab === 'historical') loadHistoricalResults();
      if (tab === 'trading') loadTradingStatus();
      if (tab === 'gguf') loadGgufCatalog();
      if (tab === 'performance') loadPerformance();
      if (tab === 'memory') loadMemory();
    });
  });
}

// ─── Formatting ─────────────────────────────────────────
function fmt(n, digits = 2) {
  const num = Number(n);
  if (!Number.isFinite(num)) return '—';
  return num.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}
window.fmt = fmt;

// ─── API ────────────────────────────────────────────────
async function api(url, opts = {}) {
  const method = (opts.method || 'GET').toUpperCase();
  const headers = { ...(opts.headers || {}) };
  let body = opts.body;

  if (method === 'POST' || method === 'PUT' || method === 'PATCH') {
    if (!headers['Content-Type'] && !headers['content-type']) {
      headers['Content-Type'] = 'application/json';
    }
    if (body == null) body = '{}';
  }

  const res = await fetch(url, { ...opts, method, headers, body });
  const contentType = res.headers.get('content-type') || '';

  if (!contentType.includes('application/json')) {
    const text = await res.text();
    const hint = text.trim().toLowerCase().startsWith('<!doctype')
      ? ' — أعد تشغيل لوحة التحكم: python main.py --mode dashboard'
      : '';
    throw new Error(`استجابة غير JSON من الخادم (${res.status})${hint}`);
  }

  const data = await res.json();
  if (!res.ok) throw new Error(data.error || data.message || res.statusText);
  return data;
}

async function apiRaw(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json();
  return { ok: res.ok, status: res.status, data };
}

// ─── Toast + Ops Console ────────────────────────────────
function toast(msg, type = 'info') {
  const c = document.getElementById('toast-container');
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  c.appendChild(el);
  setTimeout(() => el.remove(), 3500);
  opsLogClient(msg, OPS_CAT_MAP[type] || 'information', 'toast');
}

function opsLogClient(message, category = 'information', source = 'dashboard', detail = null) {
  const entry = {
    id: 'c' + Date.now(),
    ts: new Date().toISOString(),
    category,
    source,
    message,
    detail: detail || {},
  };
  opsMessages.push(entry);
  if (opsMessages.length > 2000) opsMessages = opsMessages.slice(-2000);
  renderOpsConsoleLine(entry);
  apiRaw('/api/ops/log', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, category, source, detail }),
  }).catch(() => {});
}

function formatOpsTime(ts) {
  try {
    const d = new Date(ts);
    return d.toLocaleTimeString('ar-EG', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch (_) { return '—'; }
}

function syncOpsConsoleHeight() {
  const consoleEl = document.getElementById('ops-console');
  if (!consoleEl) return;
  let h = 168;
  if (consoleEl.classList.contains('collapsed')) h = 44;
  else if (consoleEl.classList.contains('history-open')) h = 360;
  document.documentElement.style.setProperty('--ops-console-h', `${h}px`);
}

function clearOpsPlaceholder(body) {
  body?.querySelector('.ops-placeholder')?.remove();
}

function renderOpsConsoleLine(entry) {
  const body = document.getElementById('ops-console-body');
  if (!body) return;
  clearOpsPlaceholder(body);
  const cat = entry.category || 'information';
  const filter = document.getElementById('ops-filter-category')?.value || 'all';
  const search = (document.getElementById('ops-search')?.value || '').toLowerCase();
  if (filter !== 'all' && cat !== filter) return;
  if (search && !entry.message.toLowerCase().includes(search) && !(entry.source || '').toLowerCase().includes(search)) return;

  const line = document.createElement('div');
  line.className = 'ops-line';
  line.dataset.id = entry.id;
  line.innerHTML = `
    <span class="ops-ts">${formatOpsTime(entry.ts)}</span>
    <span class="ops-cat ${cat}">${cat}</span>
    <span class="ops-msg">[${entry.source || '—'}] ${entry.message}</span>`;
  body.appendChild(line);
  while (body.children.length > 300) body.removeChild(body.firstChild);
  if (!opsPauseScroll) body.scrollTop = body.scrollHeight;
}

function renderOpsConsoleFromStore() {
  const body = document.getElementById('ops-console-body');
  if (!body) return;
  body.innerHTML = '';
  if (!opsMessages.length) {
    body.innerHTML = '<div class="ops-placeholder muted xs">لا توجد رسائل بعد — ستظهر الأحداث هنا تلقائياً</div>';
    return;
  }
  opsMessages.forEach(renderOpsConsoleLine);
}

async function pollOpsMessages() {
  try {
    const data = await api('/api/ops/messages?limit=200' + (opsLastTs ? '&since=' + encodeURIComponent(opsLastTs) : ''));
    const msgs = data.messages || [];
    msgs.forEach(m => {
      if (!opsMessages.find(x => x.id === m.id)) {
        opsMessages.push(m);
        renderOpsConsoleLine(m);
      }
    });
    if (msgs.length) opsLastTs = msgs[msgs.length - 1].ts;
  } catch (_) {}
}

async function loadOpsHistoryTab(tab) {
  const el = document.getElementById('ops-history-content');
  if (!el) return;
  el.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    if (tab === 'timeline') {
      const data = await api('/api/ops/timeline?limit=150');
      el.innerHTML = (data.timeline || []).map(e => `
        <div class="ops-line">
          <span class="ops-ts">${formatOpsTime(e.ts)}</span>
          <span class="ops-cat ${e.category || 'system'}">${e.event_type || e.category}</span>
          <span class="ops-msg">${e.message}</span>
        </div>`).join('') || '<p class="muted">لا أحداث</p>';
    } else if (tab === 'analyses') {
      const data = await api('/api/ops/analyses?limit=80');
      el.innerHTML = (data.analyses || []).map(a => `
        <div class="ops-line">
          <span class="ops-ts">${formatOpsTime(a.ts)}</span>
          <span class="ops-cat analysis">analysis</span>
          <span class="ops-msg">${a.mode}: ${a.summary?.signal || '—'} (${a.summary?.confidence ?? '—'}) — ${a.summary?.duration_ms || 0}ms</span>
        </div>`).join('') || '<p class="muted">لا تحليلات مسجّلة</p>';
    } else {
      const data = await api('/api/ops/messages?limit=200');
      opsMessages = data.messages || [];
      el.innerHTML = opsMessages.map(m => `
        <div class="ops-line">
          <span class="ops-ts">${formatOpsTime(m.ts)}</span>
          <span class="ops-cat ${m.category}">${m.category}</span>
          <span class="ops-msg">[${m.source}] ${m.message}</span>
        </div>`).join('') || '<p class="muted">السجل فارغ</p>';
    }
  } catch (e) {
    el.innerHTML = '<p class="negative">' + e.message + '</p>';
  }
}

function initOpsConsole() {
  const consoleEl = document.getElementById('ops-console');
  if (!consoleEl) return;

  const collapseBtn = document.getElementById('ops-console-collapse');
  collapseBtn?.addEventListener('click', () => {
    const collapsed = consoleEl.classList.toggle('collapsed');
    collapseBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    if (collapsed) consoleEl.classList.remove('history-open');
    syncOpsConsoleHeight();
  });

  document.getElementById('ops-filter-category')?.addEventListener('change', renderOpsConsoleFromStore);
  document.getElementById('ops-search')?.addEventListener('input', renderOpsConsoleFromStore);

  document.getElementById('ops-pause-scroll')?.addEventListener('change', (e) => {
    opsPauseScroll = e.target.checked;
  });

  document.getElementById('ops-btn-clear')?.addEventListener('click', async () => {
    if (!confirm('مسح سجل الرسائل؟')) return;
    await apiRaw('/api/ops/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    opsMessages = [];
    opsLastTs = '';
    renderOpsConsoleFromStore();
    toast('تم مسح السجل', 'info');
  });

  document.getElementById('ops-btn-export')?.addEventListener('click', async () => {
    try {
      const data = await api('/api/ops/export');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'ops-log-' + new Date().toISOString().slice(0, 19).replace(/:/g, '-') + '.json';
      a.click();
      toast('تم تصدير السجل', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  });

  document.getElementById('ops-btn-history')?.addEventListener('click', () => {
    const panel = document.getElementById('ops-history-panel');
    if (!panel) return;
    opsHistoryOpen = !opsHistoryOpen;
    consoleEl.classList.toggle('history-open', opsHistoryOpen);
    panel.style.display = opsHistoryOpen ? 'flex' : 'none';
    if (opsHistoryOpen) consoleEl.classList.remove('collapsed');
    syncOpsConsoleHeight();
    if (opsHistoryOpen) loadOpsHistoryTab('logs');
  });

  document.querySelectorAll('.ops-history-tab').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.ops-history-tab').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      loadOpsHistoryTab(btn.dataset.opsTab);
    });
  });

  opsPollInterval = setInterval(pollOpsMessages, 3000);
  pollOpsMessages();
  syncOpsConsoleHeight();
  opsLogClient('Footer Monitoring Console جاهز', 'system', 'console');
}

async function setContinuousReanalysis(enabled) {
  try {
    await apiRaw('/api/reanalysis/toggle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled, interval_sec: 30 }),
    });
  } catch (_) {}
}

// ─── GGUF Models ────────────────────────────────────────
async function loadGgufCatalog() {
  const listEl = document.getElementById('gguf-models-list');
  const devEl = document.getElementById('device-profile');
  listEl.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    const data = await api('/api/models/catalog');
    const d = data.device;
    devEl.innerHTML = `
      <div class="device-stat"><div class="val">${d.ram_gb} GB</div><div class="lbl">الذاكرة RAM</div></div>
      <div class="device-stat"><div class="val">${d.cpu_cores}</div><div class="lbl">أنوية CPU</div></div>
      <div class="device-stat"><div class="val">${d.vram_gb || '—'} GB</div><div class="lbl">VRAM ${d.gpu_name ? '('+d.gpu_name+')' : ''}</div></div>
      <div class="device-stat"><div class="val">${d.tier}</div><div class="lbl">فئة الجهاز</div></div>`;

    listEl.innerHTML = data.models.map(m => {
      const tags = [];
      if (m.recommended) tags.push('<span class="gguf-tag rec">موصى به</span>');
      if (m.installed) tags.push('<span class="gguf-tag ok">مثبت</span>');
      if (!m.compatible) tags.push('<span class="gguf-tag warn">ذاكرة غير كافية</span>');
      const cls = [m.recommended ? 'recommended' : '', !m.compatible ? 'incompatible' : ''].join(' ');
      let btn = '';
      if (m.installed) {
        btn = `<button class="btn btn-success btn-sm" onclick="activateModel('${m.filename}')">تفعيل</button>`;
      } else if (m.compatible) {
        btn = `<button class="btn btn-primary btn-sm" onclick="downloadModel('${m.id}')">تحميل</button>`;
      } else {
        btn = `<button class="btn btn-secondary btn-sm" disabled title="يتطلب ${m.min_ram_gb} GB RAM">تحميل</button>`;
      }
      return `<div class="gguf-model-card ${cls}">
        <div>
          <h4>${m.name} <span class="muted">(${m.quant})</span> ${tags.join('')}</h4>
          <p class="gguf-model-meta">${m.desc}</p>
          <p class="gguf-model-meta">الحجم: ~${m.size_gb} GB | الحد الأدنى RAM: ${m.min_ram_gb} GB</p>
        </div>
        <div>${btn}</div>
      </div>`;
    }).join('');
  } catch (e) {
    listEl.innerHTML = '<p class="negative">' + e.message + '</p>';
  }
}

async function downloadModel(modelId) {
  try {
    const r = await apiRaw('/api/models/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_id: modelId }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    document.getElementById('download-progress-panel').style.display = 'block';
    pollModelDownload();
  } catch (e) { toast(e.message, 'err'); }
}

async function pollModelDownload() {
  try {
    const st = await api('/api/models/download/status');
    const panel = document.getElementById('download-progress-panel');
    if (st.active || st.progress > 0) panel.style.display = 'block';
    document.getElementById('model-download-fill').style.width = (st.progress || 0) + '%';
    document.getElementById('model-download-msg').textContent =
      st.message + (st.total_mb ? ` (${st.downloaded_mb || 0} / ${st.total_mb} MB)` : '');
    if (st.error) toast(st.error, 'err');
    if (st.active) {
      setTimeout(pollModelDownload, 1500);
    } else if (st.progress === 100) {
      toast('اكتمل تحميل النموذج', 'ok');
      loadGgufCatalog();
      loadStatus();
    }
  } catch (e) { /* ignore */ }
}

async function activateModel(filename) {
  try {
    const r = await apiRaw('/api/models/activate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    loadStatus();
  } catch (e) { toast(e.message, 'err'); }
}

// ─── Live feeds ─────────────────────────────────────────
function updateLiveProfitUI(account, positionsProfit) {
  if (!account) return;
  const merged = { ...(lastAccount || {}), ...account };
  updateNavbarAccount(merged);

  const posTotal = document.getElementById('positions-total-profit');
  if (posTotal != null && positionsProfit != null) {
    posTotal.textContent = '$' + fmt(positionsProfit);
    posTotal.className = 'stat-value sm ' + (positionsProfit >= 0 ? 'positive' : 'negative');
  }
}

async function pollLiveAccount() {
  try {
    const data = await api('/api/live/account');
    if (!data.connected || !data.account) return;
    updateLiveProfitUI(data.account, data.positions_profit);
  } catch (_) { /* ignore — التحديث الحي مستقل */ }
}

function updateChartFromLive(data) {
  if (!data?.tick) return;

  const price = data.price ?? data.tick.bid;
  const priceEl = document.getElementById('ov-price');
  if (priceEl) priceEl.textContent = Number(price).toFixed(2);
  const spreadEl = document.getElementById('ov-spread');
  if (spreadEl) {
    spreadEl.textContent = 'Bid: ' + data.tick.bid.toFixed(2) + ' | Ask: ' + data.tick.ask.toFixed(2);
  }

  const summaryPrice = document.querySelector('#market-summary-row .accent-gold .stat-value');
  if (summaryPrice) summaryPrice.textContent = Number(price).toFixed(2);

  const el = document.getElementById('price-chart');
  const candle = data.latest_candle;
  if (!el?.data?.length || !candle || !window.Plotly) return;

  const trace = el.data[0];
  const dates = trace.x;
  if (!dates?.length) return;

  const lastIdx = dates.length - 1;
  const lastDate = String(dates[lastIdx]);
  const candleDate = String(candle.datetime);

  if (candleDate === lastDate || candle.time === trace._lastBarTime) {
    trace._lastBarTime = candle.time;
    const opens = trace.open.slice();
    const highs = trace.high.slice();
    const lows = trace.low.slice();
    const closes = trace.close.slice();
    opens[lastIdx] = candle.open;
    highs[lastIdx] = candle.high;
    lows[lastIdx] = candle.low;
    closes[lastIdx] = candle.close;
    markChartUpdating(
      Plotly.restyle(el, { open: [opens], high: [highs], low: [lows], close: [closes] }, [0])
        .then(() => { if (chartViewport?.locked) applyChartViewport(el); })
    );
    return;
  }

  if (data.new_bar) {
    trace._lastBarTime = candle.time;
    markChartUpdating(
      Plotly.extendTraces(el, {
        x: [[candleDate]],
        open: [[candle.open]],
        high: [[candle.high]],
        low: [[candle.low]],
        close: [[candle.close]],
      }, [0], 320).then(() => {
        // بدون تكبير يدوي: أبقِ المخطط على المدى الكامل بدل التكبير على آخر الشموع
        if (chartViewport?.locked) return applyChartViewport(el);
        return Plotly.relayout(el, { 'xaxis.autorange': true, 'yaxis.autorange': true });
      })
    );
  }
}

async function pollLiveChart() {
  if (!chartLiveEnabled) return;
  try {
    const tf = getOverviewChartTf();
    const data = await api('/api/live/chart?timeframe=' + encodeURIComponent(tf));
    if (!data.connected) return;
    updateChartFromLive(data);
  } catch (_) { /* ignore */ }
}

function getOverviewChartTf() {
  return overviewChartTf || configRaw?.trading?.timeframe || 'H1';
}

function setChartTfActive(tf) {
  document.querySelectorAll('.chart-tf-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tf === tf);
  });
}

function initChartTimeframeSelector() {
  const group = document.getElementById('chart-tf-group');
  if (!group) return;
  group.addEventListener('click', (e) => {
    const btn = e.target.closest('.chart-tf-btn');
    if (!btn?.dataset.tf) return;
    const tf = btn.dataset.tf;
    if (tf === getOverviewChartTf()) return;
    overviewChartTf = tf;
    setChartTfActive(tf);
    loadMarket(true);
  });
  bindClick('btn-chart-refresh', () => loadMarket(true));
}

function clearOverviewLayoutStorage() {
  try {
    localStorage.removeItem('dashboard.overview.layout.v1');
    localStorage.removeItem('dashboard.overview.layout.v2');
  } catch (_) { /* ignore */ }
}

function startLiveFeeds() {
  if (profitLiveInterval) clearInterval(profitLiveInterval);
  if (chartLiveInterval) clearInterval(chartLiveInterval);

  profitLiveInterval = setInterval(pollLiveAccount, 1000);
  chartLiveInterval = setInterval(pollLiveChart, 1000);

  pollLiveAccount();
  pollLiveChart();
}

function stopLiveFeeds() {
  if (profitLiveInterval) clearInterval(profitLiveInterval);
  if (chartLiveInterval) clearInterval(chartLiveInterval);
  profitLiveInterval = null;
  chartLiveInterval = null;
}

// ─── Status & Account Bar ───────────────────────────────
function updateNavbarAccount(account) {
  if (account) {
    lastAccount = account;
    const profitEl = document.getElementById('ov-profit');
    if (profitEl) {
      profitEl.textContent = (account.profit >= 0 ? '+' : '') + '$' + fmt(account.profit);
      profitEl.className = 'stat-value ' + (account.profit >= 0 ? 'positive' : 'negative');
    }
    const marginEl = document.getElementById('ov-margin');
    if (marginEl) marginEl.textContent = 'Margin: $' + fmt(account.margin);
  }
  updateAccountBar(account);
}

function setElText(id, text) {
  const el = document.getElementById(id);
  if (el) el.textContent = text;
}

function updateAccountBar(account) {
  const statusEl = document.getElementById('sidebar-mt5-status');
  if (!statusEl) return;

  if (account) {
    statusEl.textContent = 'متصل';
    statusEl.className = 'ab-status connected';
    setElText('sb-balance', '$' + fmt(account.balance));
    setElText('sb-equity', '$' + fmt(account.equity));
    const profit = account.profit ?? 0;
    const profitEl = document.getElementById('sb-profit');
    if (profitEl) {
      profitEl.textContent = (profit >= 0 ? '+' : '') + '$' + fmt(profit);
      profitEl.className = 'val ' + (profit >= 0 ? 'positive' : 'negative');
    }
    setElText('sb-login', account.login != null ? String(account.login) : '—');
    setElText('sb-server', account.server || '—');
    setElText('sb-margin', '$' + fmt(account.margin));
    setElText('sb-free-margin', '$' + fmt(account.free_margin));
    setElText('sb-leverage', account.leverage != null ? '1:' + account.leverage : '—');
    setElText('sb-currency', account.currency || '—');
  } else {
    statusEl.textContent = 'غير متصل';
    statusEl.className = 'ab-status';
    ['sb-balance','sb-equity','sb-profit','sb-login','sb-server','sb-margin','sb-free-margin','sb-leverage','sb-currency']
      .forEach(id => setElText(id, '—'));
    const profitEl = document.getElementById('sb-profit');
    if (profitEl) profitEl.className = 'val';
    const balanceEl = document.getElementById('sb-balance');
    if (balanceEl) balanceEl.className = 'val gold';
  }
}

async function loadStatus(connect = false) {
  try {
    const q = connect ? '?connect=1' : '';
    const s = await api('/api/status' + q);

    // تحديث تفاصيل الحساب أولاً — حتى لو فشل تحديث الشارات لاحقاً
    updateNavbarAccount(s.mt5_connected && s.account ? s.account : null);

    const mt5Badge = document.getElementById('badge-mt5');
    if (mt5Badge) {
      mt5Badge.textContent = s.mt5_connected ? 'MT5 ✓' : 'MT5 ✗';
      mt5Badge.className = 'badge ' + (s.mt5_connected ? 'ok' : 'err');
    }

    const modelBadge = document.getElementById('badge-model');
    if (modelBadge) {
      if (s.model_loaded) { modelBadge.textContent = 'Model ✓'; modelBadge.className = 'badge ok'; }
      else if (s.model_exists) { modelBadge.textContent = 'Model ○'; modelBadge.className = 'badge warn'; }
      else { modelBadge.textContent = 'Model ✗'; modelBadge.className = 'badge err'; }
    }

    const botBadge = document.getElementById('badge-bot');
    if (botBadge) {
      if (s.trading_bot?.running) {
        botBadge.textContent = 'Bot: ' + (s.trading_bot.mode || 'on');
        botBadge.className = 'badge ok';
      } else {
        botBadge.textContent = 'Bot: off';
        botBadge.className = 'badge info';
      }
    }

    setElText('nav-symbol', s.symbol + ' / ' + s.timeframe);
    setElText('chart-symbol', s.symbol);
    overviewChartSymbol = s.symbol;
    if (!overviewChartTf) {
      overviewChartTf = s.timeframe || 'H1';
      setChartTfActive(overviewChartTf);
    }
    updateBotUI(s.trading_bot);
    updateBacktestProgress(s.backtest_job);
    return s;
  } catch (e) { console.error('Status:', e); }
}

// ─── Market ─────────────────────────────────────────────
async function loadMarket(includeChart = true) {
  const tableEl = document.getElementById('candles-table');
  if (tableEl) tableEl.innerHTML = '<div class="loading"><div class="spinner"></div> جاري التحميل...</div>';
  const tf = getOverviewChartTf();
  const symbol = overviewChartSymbol || configRaw?.trading?.symbol || '';
  const qs = new URLSearchParams({ bars: '500', timeframe: tf });
  if (symbol) qs.set('symbol', symbol);
  try {
    const data = await api('/api/market?' + qs.toString());
    if (!chartLiveEnabled || includeChart) {
      const priceEl = document.getElementById('ov-price');
      if (priceEl) priceEl.textContent = data.latest.close.toFixed(2);
      const spreadEl = document.getElementById('ov-spread');
      if (spreadEl) spreadEl.textContent = 'Bid: ' + data.tick.bid.toFixed(2) + ' | Ask: ' + data.tick.ask.toFixed(2);
    }
    const condEl = document.getElementById('ov-condition');
    if (condEl) condEl.textContent = CONDITION_AR[data.market_condition] || data.market_condition;
    const sessEl = document.getElementById('chart-session');
    if (sessEl && data.session) sessEl.textContent = data.session;
    if (data.symbol) {
      overviewChartSymbol = data.symbol;
      setElText('chart-symbol', data.symbol);
    }
    if (data.timeframe) {
      overviewChartTf = data.timeframe;
      setChartTfActive(data.timeframe);
    }
    if (data.next_event) {
      const evEl = document.getElementById('ov-event');
      if (evEl) evEl.textContent = data.next_event.event + ' (' + data.next_event.minutes_until + 'm)';
    }
    try {
      const mtf = await api('/api/mtf/analysis');
      const mtfEl = document.getElementById('ov-mtf');
      if (mtfEl) mtfEl.textContent = (mtf.confluence_score || 0) + '% — ' + (mtf.recommended_action || '');
    } catch (_) {}
    if (includeChart) {
      renderChart(data.candles, [...(data.market_levels || []), ...chartOverlays]);
    }
    renderMarketSummary(data);
    loadOverviewEquity();
    renderIndicatorPanel(data.indicator_panel || []);
    if (tableEl) {
      renderCandlesTable(data.table);
    }
  } catch (e) {
    if (includeChart) renderChart([]);
    if (tableEl) tableEl.innerHTML = '<p class="negative" style="padding:1rem">⚠️ ' + e.message + '</p>';
  }
}

function renderMarketSummary(data) {
  const el = document.getElementById('market-summary-row');
  if (!el) return;
  el.innerHTML = `
    <div class="stat-card"><div class="stat-label">الرمز</div><div class="stat-value sm">${data.symbol}</div></div>
    <div class="stat-card accent-gold"><div class="stat-label">السعر</div><div class="stat-value">${data.latest.close.toFixed(2)}</div></div>
    <div class="stat-card"><div class="stat-label">الشموع</div><div class="stat-value sm">${data.candle_count}</div></div>
    <div class="stat-card"><div class="stat-label">حالة السوق</div><div class="stat-value sm">${CONDITION_AR[data.market_condition] || data.market_condition}</div></div>`;
}

function updateIndicatorSignalsPopup(panel) {
  const sellEl = document.getElementById('isp-sell-count');
  const buyEl = document.getElementById('isp-buy-count');
  const waitEl = document.getElementById('isp-wait-count');
  const totalEl = document.getElementById('isp-total');
  if (!sellEl || !buyEl || !waitEl) return;

  if (!panel?.length) {
    sellEl.textContent = '—';
    buyEl.textContent = '—';
    waitEl.textContent = '—';
    if (totalEl) totalEl.textContent = 'لا توجد بيانات مؤشرات';
    return;
  }

  let sell = 0, buy = 0, wait = 0;
  panel.forEach(ind => {
    if (ind.signal === 'SELL') sell++;
    else if (ind.signal === 'BUY') buy++;
    else wait++;
  });

  sellEl.textContent = sell;
  buyEl.textContent = buy;
  waitEl.textContent = wait;
  if (totalEl) totalEl.textContent = `إجمالي المؤشرات: ${panel.length}`;
}

function renderIndicatorPanel(panel) {
  updateIndicatorSignalsPopup(panel);
  const el = document.getElementById('indicators-panel');
  if (!el) return;
  if (!panel.length) { el.innerHTML = '<p class="muted">لا توجد مؤشرات</p>'; return; }
  el.innerHTML = panel.map(ind => `
    <div class="indicator-card signal-${ind.signal_color}">
      <div class="indicator-card-header">
        <span class="indicator-name">${ind.name}</span>
        <span class="signal-badge ${ind.signal_color}">${ind.signal}</span>
      </div>
      <div class="indicator-value">${ind.value}</div>
      <p class="indicator-ai">${ind.ai_explanation}</p>
    </div>`).join('');
}

function resizeChart() {
  const el = document.getElementById('price-chart');
  if (el && el.data && window.Plotly) {
    markChartUpdating(Plotly.Plots.resize(el));
    if (chartViewport?.locked) applyChartViewport(el);
  }
}

function captureChartViewport(el) {
  const chartEl = el || document.getElementById('price-chart');
  if (!chartEl?.layout || !chartEl?.data?.length) return;

  const dates = chartEl.data[0].x;
  const xRange = chartEl.layout.xaxis?.range;
  if (!dates?.length || !xRange || xRange.length !== 2) return;

  let startIdx = dates.findIndex(d => String(d) === String(xRange[0]));
  let endIdx = dates.findIndex(d => String(d) === String(xRange[1]));
  if (startIdx < 0) startIdx = 0;
  if (endIdx < 0) endIdx = dates.length - 1;
  if (startIdx > endIdx) [startIdx, endIdx] = [endIdx, startIdx];

  const yRange = chartEl.layout.yaxis?.range;
  chartViewport = {
    locked: true,
    xStart: startIdx,
    xEnd: endIdx,
    yRange: yRange?.length === 2 ? [Number(yRange[0]), Number(yRange[1])] : null,
  };
}

function applyChartViewport(el) {
  const chartEl = el || document.getElementById('price-chart');
  if (!chartViewport?.locked || !chartEl?.data?.length || !window.Plotly) return;

  const dates = chartEl.data[0].x;
  if (!dates?.length) return;

  let startIdx = Math.max(0, Math.min(chartViewport.xStart, dates.length - 1));
  let endIdx = Math.max(0, Math.min(chartViewport.xEnd, dates.length - 1));
  if (startIdx > endIdx) [startIdx, endIdx] = [endIdx, startIdx];

  const relayout = {
    'xaxis.range': [String(dates[startIdx]), String(dates[endIdx])],
    'xaxis.autorange': false,
  };
  if (chartViewport.yRange) {
    relayout['yaxis.range'] = chartViewport.yRange;
    relayout['yaxis.autorange'] = false;
  }
  return markChartUpdating(Plotly.relayout(chartEl, relayout));
}

function onChartRelayout(ev) {
  if (chartUpdating) return;  // تجاهل أحداث التحديث الحي البرمجية — التكبير اليدوي فقط يُحفظ
  const el = document.getElementById('price-chart');
  if (!el) return;

  if (ev['xaxis.autorange'] === true || ev['yaxis.autorange'] === true) {
    chartViewport = null;
    return;
  }

  const hasXRange = ev['xaxis.range'] || ev['xaxis.range[0]'] !== undefined;
  const hasYRange = ev['yaxis.range'] || ev['yaxis.range[0]'] !== undefined;
  if (hasXRange || hasYRange) captureChartViewport(el);
}

function bindChartViewportListeners(el) {
  if (!el || !window.Plotly) return;
  el.removeAllListeners?.('plotly_relayout');
  el.removeAllListeners?.('plotly_doubleclick');
  el.on('plotly_relayout', onChartRelayout);
  el.on('plotly_doubleclick', () => { chartViewport = null; });
}

function renderChart(candles, overlays = []) {
  const el = document.getElementById('price-chart');
  if (!el) return;

  if (!candles?.length) {
    el.innerHTML = '<div class="chart-placeholder"><div><p>لا توجد بيانات للمخطط</p><p class="muted xs" style="margin-top:.5rem">اتصل بـ MT5 ثم اضغط تحديث</p></div></div>';
    chartViewport = null;
    return;
  }

  if (el.layout && el.data?.length) captureChartViewport(el);
  el.innerHTML = '';
  const dates = candles.map(c => c.datetime || c.index);
  const lastCandle = candles[candles.length - 1];

  const traces = [
    {
      x: dates, open: candles.map(c => +c.open), high: candles.map(c => +c.high),
      low: candles.map(c => +c.low), close: candles.map(c => +c.close),
      type: 'candlestick', name: 'OHLC',
      increasing: { line: { color: '#22c55e', width: 1.5 }, fillcolor: 'rgba(34,197,94,.85)' },
      decreasing: { line: { color: '#ef4444', width: 1.5 }, fillcolor: 'rgba(239,68,68,.85)' },
      _lastBarTime: lastCandle?.time || null,
    },
  ];

  const addLine = (key, name, color, dash) => {
    const y = candles.map(c => c[key] != null ? +c[key] : null);
    if (y.some(v => v != null)) {
      traces.push({ x: dates, y, name, type: 'scatter', mode: 'lines', line: { color, width: 2, dash }, connectgaps: true });
    }
  };
  addLine('EMA_9', 'EMA 9', '#3b82f6', 'dot');
  addLine('EMA_21', 'EMA 21', '#a78bfa', 'dot');
  addLine('EMA_50', 'EMA 50', '#f59e0b', 'dash');
  addLine('BB_Upper', 'BB Upper', 'rgba(139,156,179,0.5)', 'dot');
  addLine('BB_Lower', 'BB Lower', 'rgba(139,156,179,0.5)', 'dot');

  const shapes = [];
  const annotations = [];
  overlays.forEach(ov => {
    if (ov.type === 'signal') {
      annotations.push({
        x: ov.datetime, y: ov.price, text: ov.label, showarrow: true,
        arrowcolor: ov.color, font: { color: ov.color, size: 13 },
        ax: 0, ay: ov.signal === 'BUY' ? 50 : -50,
      });
    } else if (ov.price) {
      shapes.push({
        type: 'line', xref: 'paper', x0: 0, x1: 1,
        yref: 'y', y0: ov.price, y1: ov.price,
        line: { color: ov.color, width: 1.5, dash: 'dash' },
      });
      annotations.push({
        xref: 'paper', x: 1, y: ov.price, text: ov.label,
        showarrow: false, font: { color: ov.color, size: 12 }, xanchor: 'left',
      });
    }
  });

  Plotly.newPlot(el, traces, {
    paper_bgcolor: 'transparent', plot_bgcolor: 'rgba(15,20,28,.35)',
    font: { color: '#a8b8cc', family: 'Segoe UI', size: 13 },
    margin: { t: 36, r: 72, b: 56, l: 68 },
    xaxis: {
      gridcolor: '#3a4555', gridwidth: 1,
      rangeslider: { visible: false }, type: 'category',
      tickfont: { size: 12, color: '#9aacbf' },
      showspikes: true, spikemode: 'across', spikecolor: '#5a6a7d',
    },
    yaxis: {
      gridcolor: '#3a4555', gridwidth: 1,
      tickformat: '.2f', fixedrange: false,
      tickfont: { size: 12, color: '#9aacbf' },
      showspikes: true, spikemode: 'across', spikecolor: '#5a6a7d',
    },
    legend: { orientation: 'h', y: 1.06, x: 0, font: { size: 12 } },
    hovermode: 'x unified',
    hoverlabel: { font: { size: 13, family: 'Segoe UI' }, bgcolor: '#1a2332', bordercolor: '#3a4555' },
    shapes, annotations,
    dragmode: 'zoom',
  }, { responsive: true, displayModeBar: true, modeBarButtonsToRemove: ['lasso2d', 'select2d'] })
    .then(() => {
      bindChartViewportListeners(el);
      if (chartViewport?.locked) applyChartViewport(el);
      setTimeout(() => markChartUpdating(Plotly.Plots.resize(el)), 150);
    });
}

function renderIndicators(ind) {
  const grid = document.getElementById('indicators-grid');
  if (!ind) return;
  const labels = { RSI:'RSI', MACD:'MACD', MACD_Hist:'MACD Hist', ATR:'ATR', EMA_9:'EMA 9', EMA_21:'EMA 21', EMA_50:'EMA 50', BB_Pos:'BB', Stoch_K:'Stoch', Volume_Ratio:'Vol', Support:'دعم', Resistance:'مقاومة' };
  grid.innerHTML = Object.entries(ind).map(([k,v]) =>
    `<div class="indicator-item"><div class="name">${labels[k]||k}</div><div class="value">${typeof v==='number'?v.toFixed(2):v}</div></div>`
  ).join('');
}

function renderCandlesTable(rows) {
  if (!rows?.length) return;
  const cols = Object.keys(rows[0]);
  document.getElementById('candles-table').innerHTML = `<table>
    <thead><tr>${cols.map(c=>`<th>${c}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r=>`<tr>${cols.map(c=>`<td>${typeof r[c]==='number'?r[c].toFixed(2):r[c]}</td>`).join('')}</tr>`).join('')}
    </tbody></table>`;
}

// ─── Analysis ─────────────────────────────────────────
function updateContinuousRunBadges(st = lastAnalyzeStatus) {
  if (st) lastAnalyzeStatus = st;

  const analyzeBadge = document.getElementById('badge-analyze-run');
  const atieBadge = document.getElementById('badge-atie-run');
  if (!analyzeBadge || !atieBadge) return;

  const busy = !!(st?.running || st?.explanation_loading);
  const mode = st?.mode || 'full';
  const analyzeBusy = busy && mode !== 'atie';
  const atieBusy = busy && mode === 'atie';
  const analyzeErr = continuousAnalysis && st?.error && !busy && mode !== 'atie';
  const atieErr = continuousAtieAnalysis && st?.error && !busy && mode === 'atie';

  if (analyzeBusy) {
    analyzeBadge.textContent = 'Analyze: ●';
    analyzeBadge.className = 'badge badge-click ok';
    analyzeBadge.title = 'تحليل السوق قيد التشغيل — انقر لفتح التبويب';
  } else if (analyzeErr) {
    analyzeBadge.textContent = 'Analyze: ✗';
    analyzeBadge.className = 'badge badge-click err';
    analyzeBadge.title = 'فشل التحليل — انقر لإعادة التشغيل';
  } else if (continuousAnalysis) {
    analyzeBadge.textContent = 'Analyze: ↻';
    analyzeBadge.className = 'badge badge-click warn';
    analyzeBadge.title = 'تشغيل مستمر مفعّل — انقر لبدء دورة جديدة';
  } else {
    analyzeBadge.textContent = 'Analyze: off';
    analyzeBadge.className = 'badge badge-click info';
    analyzeBadge.title = 'تشغيل مستمر متوقف — انقر للتفعيل';
  }

  if (atieBusy) {
    atieBadge.textContent = 'ATIE: ●';
    atieBadge.className = 'badge badge-click ok';
    atieBadge.title = 'تحليل ATIE قيد التشغيل — انقر لفتح التبويب';
  } else if (continuousAtieAnalysis) {
    atieBadge.textContent = atieErr ? 'ATIE: ↻' : 'ATIE: ✓';
    atieBadge.className = 'badge badge-click ok';
    atieBadge.title = atieErr
      ? 'خطأ مؤقت — إعادة المحاولة تلقائياً'
      : 'ATIE يعمل بشكل مستمر — انقر لفتح التبويب';
  } else {
    atieBadge.textContent = 'ATIE: off';
    atieBadge.className = 'badge badge-click info';
    atieBadge.title = 'ATIE متوقف — انقر للتحقق والتشغيل المستمر';
  }
}

function handleAnalyzeRunBadgeClick() {
  const busy = !!(lastAnalyzeStatus?.running || lastAnalyzeStatus?.explanation_loading);
  const analyzeBusy = busy && (lastAnalyzeStatus?.mode || 'full') !== 'atie';

  if (!continuousAnalysis) {
    toggleContinuousAnalysis();
    return;
  }
  if (analyzeBusy) {
    switchToTab('analysis');
    return;
  }
  runAnalysis(false, true);
}

async function checkAtieReady() {
  const [intel, sys] = await Promise.all([
    api('/api/intelligence/status'),
    api('/api/status?connect=1').catch(() => api('/api/status')),
  ]);
  if (!intel.enabled) {
    return { ok: false, reason: 'محرك ATIE معطّل في الإعدادات' };
  }
  if (!sys.mt5_connected) {
    return { ok: false, reason: 'MT5 غير متصل — اتصل أولاً ثم أعد المحاولة' };
  }
  return { ok: true };
}

function startAtieContinuousWatchdog() {
  if (atieWatchdogInterval) return;
  atieWatchdogInterval = setInterval(async () => {
    if (!continuousAtieAnalysis) {
      stopAtieContinuousWatchdog();
      return;
    }
    const busy = !!(lastAnalyzeStatus?.running || lastAnalyzeStatus?.explanation_loading);
    if (!busy && !analysisPolling) {
      try {
        const health = await checkAtieReady();
        if (health.ok) runAtieAnalysis(true);
      } catch (_) { /* retry on next tick */ }
    }
  }, 20000);
}

function stopAtieContinuousWatchdog() {
  if (atieWatchdogInterval) {
    clearInterval(atieWatchdogInterval);
    atieWatchdogInterval = null;
  }
}

async function enableAtieContinuous(silent = false) {
  const badge = document.getElementById('badge-atie-run');
  if (badge && !continuousAtieAnalysis) {
    badge.textContent = 'ATIE: ...';
    badge.className = 'badge badge-click warn';
  }
  try {
    const health = await checkAtieReady();
    if (!health.ok) {
      if (!silent) toast(health.reason, 'err');
      updateContinuousRunBadges();
      return false;
    }
  } catch (e) {
    if (!silent) toast('فشل التحقق من ATIE: ' + e.message, 'err');
    updateContinuousRunBadges();
    return false;
  }

  if (continuousAnalysis) {
    toggleContinuousAnalysisUI(true);
    setContinuousReanalysis(true);
  }
  continuousAtieAnalysis = true;
  toggleContinuousAtieAnalysisUI(true);
  startAtieContinuousWatchdog();
  if (!silent) toast('ATIE + التحليل المتوازي — تشغيل مستمر', 'ok');
  if (continuousAnalysis) {
    runAnalysis(true);
  } else {
    runAtieAnalysis(true);
  }
  return true;
}

async function handleAtieRunBadgeClick() {
  const busy = !!(lastAnalyzeStatus?.running || lastAnalyzeStatus?.explanation_loading);
  const atieBusy = busy && lastAnalyzeStatus?.mode === 'atie';

  if (continuousAtieAnalysis) {
    if (atieBusy) switchToTab('intelligence');
    else runAtieAnalysis(true);
    return;
  }
  await enableAtieContinuous(false);
}

async function refreshAnalysisView() {
  try {
    const st = await api('/api/analyze/status');
    lastAnalyzeStatus = st;
    updateContinuousRunBadges(st);
    renderAnalysisWorkflow(st);
    renderAtieWorkflow(st);
    renderLiveDecisionsBar(st);
    if (st.signal) renderAnalysisResult(st);
    else if (st.price_projection) renderPriceProjection(st);
    else if (st.running) pollAnalysis();
  } catch (_) {
    updateContinuousRunBadges();
  }
}

async function runAnalysis(silent = false, stayOnTab = false) {
  try {
    const st = await api('/api/analyze/status');
    if (st.running || st.explanation_loading) {
      if (!silent) toast('تحليل قيد التشغيل بالفعل', 'info');
      if (!stayOnTab) switchToTab('analysis');
      pollAnalysis();
      return;
    }
  } catch (_) {}

  if (!stayOnTab && !silent) switchToTab('analysis');

  const btn = document.getElementById('btn-analyze');
  const btnOv = document.getElementById('btn-analyze-overview');
  if (btn) btn.textContent = 'جاري التحليل...';
  if (btnOv) btnOv.textContent = 'جاري التحليل...';

  try {
    const r = await apiRaw('/api/analyze/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (r.status === 409) {
      if (!silent) toast(r.data.message || 'تحليل قيد التشغيل', 'info');
      pollAnalysis();
      return;
    }
    if (!r.ok) throw new Error(r.data.message || r.data.error);
    if (!silent) toast('بدأ التحليل', 'info');
    pollAnalysis();
  } catch (e) {
    if (!silent) toast('خطأ: ' + e.message, 'err');
    if (btn) btn.textContent = 'تحليل فوري';
    if (btnOv) btnOv.textContent = 'تحليل فوري';
  }
}

async function runAtieAnalysis(silent = false) {
  if (!silent) switchToTab('intelligence');
  try {
    const st = await api('/api/analyze/status');
    if (st.running || st.explanation_loading) {
      if (!silent) toast('تحليل ATIE قيد التشغيل بالفعل', 'info');
      pollAnalysis();
      return;
    }
  } catch (_) {}

  const btn = document.getElementById('btn-atie-analyze');
  if (btn) btn.textContent = 'جاري التحليل...';

  try {
    const r = await apiRaw('/api/analyze/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: 'atie' }),
    });
    if (r.status === 409) {
      if (!silent) toast(r.data.message || 'تحليل قيد التشغيل', 'info');
      pollAnalysis();
      return;
    }
    if (!r.ok) throw new Error(r.data.message || r.data.error);
    if (!silent) toast('بدأ تحليل ATIE', 'info');
    pollAnalysis();
  } catch (e) {
    if (!silent) toast('خطأ: ' + e.message, 'err');
    if (btn) btn.textContent = 'تحليل ATIE';
    if (continuousAtieAnalysis) {
      setTimeout(() => runAtieAnalysis(true), 5000);
    }
  }
}

function toggleContinuousAnalysis() {
  continuousAnalysis = !continuousAnalysis;
  toggleContinuousAnalysisUI(continuousAnalysis);
  if (continuousAnalysis) {
    setContinuousReanalysis(true);
    toast('التشغيل المستمر مفعّل — مراقبة البيانات وإعادة التحليل', 'info');
    runAnalysis(true);
  } else if (!continuousAtieAnalysis) {
    setContinuousReanalysis(false);
    toast('تم إيقاف التحليل المستمر', 'info');
  } else {
    toast('تحليل السوق مستمر — ATIE لا يزال نشطاً', 'info');
  }
}

function toggleContinuousAtieAnalysis() {
  if (continuousAtieAnalysis) {
    continuousAtieAnalysis = false;
    toggleContinuousAtieAnalysisUI(false);
    stopAtieContinuousWatchdog();
    if (!continuousAnalysis) setContinuousReanalysis(false);
    toast('تم إيقاف العمل المستمر', 'info');
    return;
  }
  enableAtieContinuous(false);
}

function pollAnalysis() {
  if (analysisPolling) clearInterval(analysisPolling);
  analysisPolling = setInterval(async () => {
    try {
      const st = await api('/api/analyze/status');
      lastAnalyzeStatus = st;
      updateContinuousRunBadges(st);
      renderAnalysisWorkflow(st);
      renderAtieWorkflow(st);
      renderLiveDecisionsBar(st);
      if (st.atie_report?.enabled) renderAtieReport(st.atie_report);
      if (st.signal) renderAnalysisResult(st);

      if (st.running && st.current_stage_label) {
        const stageKey = st.current_stage + (st.current_atie_stage || '');
        if (pollAnalysis._lastStage !== stageKey) {
          pollAnalysis._lastStage = stageKey;
          opsLogClient(
            `${st.parallel_status?.llm === 'running' ? 'LLM ' : ''}${st.parallel_status?.atie === 'running' ? 'ATIE ' : ''}${st.current_stage_label}`,
            'analysis', 'pipeline'
          );
        }
      }

      const stillBusy = st.running || st.explanation_loading;
      if (!stillBusy) {
        clearInterval(analysisPolling);
        analysisPolling = null;
        const btn = document.getElementById('btn-analyze');
        const btnOv = document.getElementById('btn-analyze-overview');
        const btnAtie = document.getElementById('btn-atie-analyze');
        if (btn) btn.textContent = 'تحليل فوري';
        if (btnOv) btnOv.textContent = 'تحليل فوري';
        if (btnAtie) btnAtie.textContent = 'تحليل ATIE';
        if (st.error) {
          toast('خطأ: ' + st.error, 'err');
          const isAtieRun = st.mode === 'atie';
          if (continuousAnalysis && !isAtieRun) {
            continuousAnalysis = false;
            toggleContinuousAnalysisUI(false);
          }
          if (continuousAtieAnalysis && isAtieRun) {
            setTimeout(() => runAtieAnalysis(true), 3000);
          }
          return;
        }

        const atieComplete = st.mode === 'atie' && st.atie_report?.enabled;
        if (atieComplete) {
          loadMarket();
          loadStatus();
          if (continuousAtieAnalysis) {
            const action = st.atie_report['12_trading_decision']?.action || 'HOLD';
            const conf = ((st.atie_report['10_confidence_score']?.overall || 0) * 100).toFixed(0);
            toast(`ATIE — ${action} (${conf}%) — إعادة التحليل...`, 'info');
          } else if (!st.signal) {
            const action = st.atie_report['12_trading_decision']?.action || 'HOLD';
            const conf = ((st.atie_report['10_confidence_score']?.overall || 0) * 100).toFixed(0);
            toast(`اكتمل تحليل ATIE — ${action} (${conf}%)`, 'ok');
          }
        }

        const silentCycle = continuousAnalysis || continuousAtieAnalysis;

        if (st.signal) {
          lastSignal = st.signal;
          const tr = st.trade_result;
          if (!silentCycle) {
            if (tr?.success) {
              toast(`تم فتح صفقة ${st.signal.signal}${tr.dry_run ? ' (تجريبي)' : ''}`, 'ok');
            } else if (tr && !tr.success) {
              toast(`إشارة ${st.signal.signal} — لم تُنفَّذ: ${tr.reason}`, 'warn');
            } else if (st.signal.signal === 'HOLD') {
              toast('اكتمل التحليل — انتظار: ' + (st.signal.reason || 'لا إشارة واضحة'), 'info');
            } else {
              toast('اكتمل التحليل — ' + st.signal.signal, 'ok');
            }
          }
          if (!atieComplete) {
            loadMarket();
            loadStatus();
          }
        }

        if (continuousAtieAnalysis || continuousAnalysis) {
          const delay = 1500;
          const parallelMode = continuousAnalysis && continuousAtieAnalysis;
          if (parallelMode || continuousAnalysis) {
            if (!silentCycle && st.signal) {
              opsLogClient(
                `Signal Updated — ${st.signal.signal} (${st.signal.confidence})`,
                'signal', 'fusion'
              );
            }
            setTimeout(() => runAnalysis(true), delay);
          } else if (continuousAtieAnalysis) {
            setTimeout(() => runAtieAnalysis(true), delay);
          }
        }
      }
    } catch (e) { /* ignore */ }
  }, 800);
}

function toggleContinuousAnalysisUI(on) {
  const btn = document.getElementById('btn-continuous-analysis');
  if (!btn) return;
  continuousAnalysis = !!on;
  btn.dataset.active = on ? 'true' : 'false';
  btn.classList.toggle('btn-toggle-on', on);
  btn.classList.toggle('btn-secondary', !on);
  btn.textContent = on ? 'إيقاف التحليل المستمر' : 'تحليل مستمر';
  updateContinuousRunBadges();
}

function toggleContinuousAtieAnalysisUI(on) {
  const btn = document.getElementById('btn-atie-continuous');
  if (!btn) return;
  continuousAtieAnalysis = !!on;
  btn.dataset.active = on ? 'true' : 'false';
  btn.classList.toggle('btn-toggle-on', on);
  btn.classList.toggle('btn-secondary', !on);
  btn.textContent = on ? 'إيقاف العمل المستمر' : 'عمل مستمر';
  if (on) startAtieContinuousWatchdog();
  else stopAtieContinuousWatchdog();
  updateContinuousRunBadges();
}

function formatStageDuration(s) {
  if (s.duration_label) return s.duration_label;
  if (s.duration_ms != null) return s.duration_ms + 'ms';
  if (s.status === 'active') return 'جاري...';
  return '';
}

function renderWorkflowPanel(st, prefix) {
  const fill = document.getElementById(prefix + '-progress-fill');
  const label = document.getElementById(prefix + '-progress-label');
  const stagesEl = document.getElementById(prefix + '-stages');
  if (!fill || !label || !stagesEl) return;

  fill.style.width = (st.progress || 0) + '%';
  const total = st.total_duration_ms ? ` | الإجمالي: ${(st.total_duration_ms / 1000).toFixed(1)}s` : '';
  label.textContent = st.current_stage_label
    ? `${st.current_stage_label} (${st.progress || 0}%)${total}`
    : (st.running ? 'جاري التحليل...' : '—');

  if (st.stages?.length) {
    stagesEl.innerHTML = st.stages.map(s => `
      <div class="workflow-stage ${s.status}">
        <span class="stage-icon">${s.status === 'done' ? '✓' : s.status === 'active' ? '●' : s.status === 'error' ? '✗' : '○'}</span>
        <div class="stage-body">
          <div class="stage-row"><strong>${s.label}</strong><span class="stage-duration">${formatStageDuration(s)}</span></div>
          <p class="muted xs">${s.detail}</p>
        </div>
      </div>`).join('');
  }
}

function renderAnalysisWorkflow(st) {
  renderWorkflowPanel(st, 'analysis');

  if (st.prompt_preview) {
    document.getElementById('prompt-preview').textContent = st.prompt_preview;
  }

  if (st.data_sources?.length) {
    document.getElementById('analysis-data-sources').innerHTML = st.data_sources.map(d => `
      <div class="info-item"><strong>${d.name}</strong><p class="muted xs">${d.symbol || ''} ${d.timeframe || ''} ${d.bars ? d.bars + ' شمعة' : ''}</p></div>`).join('');
  }

  if (st.reasoning_steps?.length || st.model_understanding?.reasoning_steps) {
    const steps = st.reasoning_steps?.length ? st.reasoning_steps : st.model_understanding?.reasoning_steps || [];
    document.getElementById('analysis-reasoning').innerHTML = steps.map(s => `
      <div class="reasoning-item"><strong>${s.step}</strong><p class="muted xs">${s.detail}</p></div>`).join('');
  }
}

function renderAtieWorkflow(st) {
  const wf = {
    progress: st.atie_progress ?? st.progress ?? 0,
    current_stage_label: st.current_atie_stage_label || st.current_stage_label,
    total_duration_ms: st.total_duration_ms,
    running: st.running,
    stages: (st.atie_stages && st.atie_stages.length) ? st.atie_stages : st.stages,
  };
  renderWorkflowPanel(wf, 'atie');
}

function getLlmSignal(st) {
  if (st?.llm_signal?.signal) return st.llm_signal;
  const sig = st?.signal;
  if (!sig) return null;
  try {
    const raw = typeof sig.raw_response === 'string' ? JSON.parse(sig.raw_response) : null;
    if (raw?.signal) {
      return { signal: raw.signal, confidence: raw.confidence };
    }
  } catch (_) {}
  if (sig.atie_decision && sig.signal !== sig.atie_decision) {
    return { signal: sig.signal, confidence: sig.confidence };
  }
  return { signal: sig.signal, confidence: sig.confidence };
}

function getAtieSignal(st) {
  const sig = st?.signal;
  const report = st?.atie_report || sig?._atie_report;
  if (!report?.enabled && !sig?.atie_decision) return null;
  const exec = report?.['1_executive_summary'] || {};
  const decision = report?.['12_trading_decision'] || {};
  const action = sig?.atie_decision || exec.action || decision.action || 'HOLD';
  const conf = sig?.atie_confidence ?? exec.confidence ?? report?.['10_confidence_score']?.overall ?? 0;
  return { signal: action, confidence: conf };
}

function normalizeConfidence10(conf) {
  const n = Number(conf);
  if (!Number.isFinite(n)) return 0;
  return n > 10 ? n / 10 : n;
}

const SIGNAL_BILINGUAL = {
  BUY: { ar: 'شراء', en: 'BUY' },
  SELL: { ar: 'بيع', en: 'SELL' },
  HOLD: { ar: 'انتظار', en: 'HOLD' },
};

function setBilingualSignalLabel(parentEl, sig) {
  if (!parentEl) return;
  const bi = sig
    ? (SIGNAL_BILINGUAL[sig] || { ar: sig, en: sig })
    : { ar: '—', en: '—' };
  const labelEl = parentEl.querySelector('.signal-label');
  const arEl = parentEl.querySelector('.sig-ar') || labelEl?.querySelector('.sig-ar');
  const enEl = parentEl.querySelector('.sig-en') || labelEl?.querySelector('.sig-en');
  if (arEl && enEl) {
    arEl.textContent = bi.ar;
    enEl.textContent = bi.en;
  } else if (labelEl) {
    labelEl.textContent = `${bi.ar} / ${bi.en}`;
  }
}

function renderLiveDecisionsBar(st) {
  const dot = document.getElementById('ldb-live-dot');
  const llm = st ? getLlmSignal(st) : null;
  const atie = st ? getAtieSignal(st) : null;
  const running = !!(st?.running || st?.explanation_loading);

  if (dot) {
    dot.classList.toggle('running', running);
    dot.classList.toggle('active', !running && !!(llm || atie));
  }

  const setSignal = (prefix, decision, scale) => {
    const sigEl = document.getElementById(`${prefix}-signal`);
    const confEl = document.getElementById(`${prefix}-conf`);
    if (!sigEl) return;

    if (running) {
      sigEl.className = 'ldb-signal hold';
      sigEl.querySelector('.sig-ar').textContent = 'جاري التحليل';
      sigEl.querySelector('.sig-en').textContent = 'ANALYZING';
      if (confEl) confEl.textContent = '…';
      return;
    }

    if (!decision?.signal) {
      sigEl.className = 'ldb-signal hold';
      sigEl.querySelector('.sig-ar').textContent = '—';
      sigEl.querySelector('.sig-en').textContent = '—';
      if (confEl) confEl.textContent = '—';
      return;
    }

    const sig = decision.signal || 'HOLD';
    const bi = SIGNAL_BILINGUAL[sig] || { ar: sig, en: sig };
    sigEl.className = 'ldb-signal ' + sig.toLowerCase();
    sigEl.querySelector('.sig-ar').textContent = bi.ar;
    sigEl.querySelector('.sig-en').textContent = bi.en;

    if (confEl) {
      const confRaw = Number(decision.confidence);
      confEl.textContent = scale === 1
        ? `${(confRaw * 100).toFixed(0)}%`
        : `${normalizeConfidence10(confRaw).toFixed(1)}/10`;
    }
  };

  setSignal('ldb-market', llm, 10);
  setSignal('ldb-atie', atie, 1);
}

function renderDecisionBox(decision, elementId, { scale = 10 } = {}) {
  const el = document.getElementById(elementId);
  if (!el) return;
  if (!decision?.signal) {
    el.className = 'signal-box hold compact';
    setBilingualSignalLabel(el, null);
    const fill = el.querySelector('.confidence-fill');
    if (fill) fill.style.width = '0%';
    const confEl = el.querySelector('.decision-confidence');
    if (confEl) confEl.textContent = 'الثقة: —';
    return;
  }
  const sig = decision.signal || 'HOLD';
  el.className = 'signal-box ' + sig.toLowerCase() + ' compact';
  setBilingualSignalLabel(el, sig);
  const confRaw = Number(decision.confidence);
  const confPct = scale === 1
    ? Math.min(100, Math.max(0, confRaw * 100))
    : Math.min(100, Math.max(0, normalizeConfidence10(confRaw) * 10));
  const confLabel = scale === 1
    ? `${(confRaw * 100).toFixed(0)}%`
    : `${normalizeConfidence10(confRaw).toFixed(1)}/10`;
  const fill = el.querySelector('.confidence-fill');
  if (fill) fill.style.width = confPct + '%';
  const confEl = el.querySelector('.decision-confidence');
  if (confEl) confEl.textContent = `الثقة: ${confLabel}`;
}

function renderOverviewDecisions(st) {
  const wrap = document.getElementById('overview-decisions');
  const conflictEl = document.getElementById('overview-decision-conflict');
  if (!wrap) return;

  const llm = getLlmSignal(st);
  const atie = getAtieSignal(st);
  if (!llm && !atie) {
    wrap.style.display = 'none';
    if (conflictEl) conflictEl.style.display = 'none';
    return;
  }

  wrap.style.display = 'grid';
  renderDecisionBox(llm, 'overview-market-signal', { scale: 10 });
  renderDecisionBox(atie, 'overview-atie-signal', { scale: 1 });

  if (conflictEl) {
    const llmAction = llm?.signal;
    const atieAction = atie?.signal;
    const hasConflict = st?.signal?.atie_conflict
      || (llmAction && atieAction && llmAction !== atieAction && llmAction !== 'HOLD' && atieAction !== 'HOLD');
    conflictEl.style.borderColor = '';
    conflictEl.style.background = '';
    conflictEl.style.color = '';
    if (hasConflict) {
      conflictEl.style.display = 'block';
      conflictEl.style.borderColor = 'rgba(234,179,8,.35)';
      conflictEl.style.background = 'rgba(234,179,8,.08)';
      conflictEl.style.color = '#fbbf24';
      conflictEl.textContent = '⚠ تعارض بين قرار تحليل السوق وقرار ATIE — يُنصح بالحذر قبل التنفيذ';
    } else if (st?.signal?.atie_boost) {
      conflictEl.style.display = 'block';
      conflictEl.style.borderColor = 'rgba(34,197,94,.35)';
      conflictEl.style.background = 'rgba(34,197,94,.08)';
      conflictEl.style.color = '#4ade80';
      conflictEl.textContent = '✓ اتفاق بين تحليل السوق وATIE — تأكيد مزدوج';
    } else {
      conflictEl.style.display = 'none';
    }
  }
}

function renderAnalyzeSummary(st) {
  const sig = st?.signal;
  if (!sig) return;

  const extracted = st.extracted_info || {};
  const symbol = extracted.symbol || document.getElementById('chart-symbol')?.textContent || '—';
  const condition = st.market_condition || '—';
  const llm = getLlmSignal(st);
  const atie = getAtieSignal(st);
  const formatDecision = (decision, scale) => {
    if (!decision?.signal) return '—';
    const bi = SIGNAL_BILINGUAL[decision.signal] || { ar: decision.signal, en: decision.signal };
    const conf = scale === 1
      ? `${(Number(decision.confidence) * 100).toFixed(0)}%`
      : `${normalizeConfidence10(decision.confidence).toFixed(1)}/10`;
    return `${bi.ar} / ${bi.en} (${conf})`;
  };
  const infMs = sig.inference_ms ? `${sig.inference_ms}ms` : '—';
  const totalMs = st.total_duration_ms ? `${(st.total_duration_ms / 1000).toFixed(1)}s` : '';

  const rows = [
    ['الرمز', symbol],
    ['حالة السوق', condition],
    ['قرار تحليل السوق', llm ? formatDecision(llm, 10) : '—'],
    ['قرار ATIE', atie ? formatDecision(atie, 1) : '—'],
    ['وقف الخسارة', sig.stop_loss ?? '—'],
    ['جني الأرباح', sig.take_profit ?? '—'],
    ['وقت الاستدلال', infMs + (totalMs ? ` | المسار: ${totalMs}` : '')],
    ['السبب', sig.reason || '—'],
  ];

  const metricRows = rows.slice(0, -1);
  const reasonRow = rows[rows.length - 1];
  const rowHtml = ([label, value]) => `
    <div class="analyze-summary-row">
      <div class="label">${label}</div>
      <div class="value">${value}</div>
    </div>`;

  const html = `
    <div class="analyze-summary-metrics">${metricRows.map(rowHtml).join('')}</div>
    <div class="analyze-summary-row wide">
      <div class="label">${reasonRow[0]}</div>
      <div class="value">${reasonRow[1]}</div>
    </div>`;

  const targets = ['analyze-summary', 'overview-analyze-summary'];
  targets.forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.remove('empty');
    el.innerHTML = html;
  });

  const panel = document.getElementById('analyze-summary-panel');
  if (panel) panel.style.display = 'block';

  const ovCond = document.getElementById('ov-condition');
  if (ovCond && condition !== '—') ovCond.textContent = condition;
}

function renderPriceProjection(st) {
  const proj = st?.price_projection;
  const panel = document.getElementById('overview-projection-panel');
  if (!panel) return;
  if (!proj?.enabled) {
    panel.style.display = 'none';
    return;
  }
  panel.style.display = 'block';

  const summaryEl = document.getElementById('overview-projection-summary');
  if (summaryEl) {
    const tf = proj.chart_data?.timeframe || '';
    summaryEl.innerHTML = `
      <div class="projection-chart-legend">
        <span class="projection-legend-item"><span class="projection-legend-swatch hist"></span> آخر 20 شمعة فعلية</span>
        <span class="projection-legend-item"><span class="projection-legend-swatch pred"></span> 3 شموع متوقعة</span>
      </div>
      <span>السعر الحالي: <strong>${proj.current_price}</strong></span>
      <span class="muted xs" style="margin-right:1rem"> | الإطار: ${tf || '—'} | الثقة: <strong>${proj.confidence_score}%</strong></span>`;
  }

  renderProjectionChart(proj);

  const candlesEl = document.getElementById('overview-projection-candles');
  if (candlesEl && proj.candles?.length) {
    candlesEl.innerHTML = proj.candles.map(c => {
      const dirCls = c.direction_en === 'Bullish' ? 'bullish' : c.direction_en === 'Bearish' ? 'bearish' : 'neutral';
      return `
        <div class="projection-candle-card">
          <div class="pc-label">${c.label} <span class="muted xs">${c.label_en}</span></div>
          <div class="pc-direction ${dirCls}">${c.direction} / ${c.direction_en}</div>
          <div class="projection-ohlc">
            <span>فتح</span><span>${c.open}</span>
            <span>إغلاق</span><span>${c.close}</span>
            <span>أعلى</span><span>${c.high}</span>
            <span>أدنى</span><span>${c.low}</span>
          </div>
          <div class="muted xs" style="margin-top:.35rem">الثقة: ${c.confidence}%</div>
          <div class="projection-conf-bar"><div class="projection-conf-fill" style="width:${c.confidence}%"></div></div>
        </div>`;
    }).join('');
  }

  const scenEl = document.getElementById('overview-projection-scenarios');
  if (scenEl) {
    const exp = proj.expected_scenario || {};
    const alt = proj.alternative_scenario || {};
    scenEl.innerHTML = `
      <div class="projection-scenario-card">
        <h4>Expected Scenario — السيناريو الأكثر احتمالاً</h4>
        <p>${exp.headline || '—'}</p>
        <p class="muted xs">${exp.headline_en || ''}</p>
        <p class="muted xs">الثقة: ${exp.confidence ?? proj.confidence_score}%</p>
      </div>
      <div class="projection-scenario-card">
        <h4>Alternative Scenario — السيناريو البديل</h4>
        <p>${alt.headline || '—'}</p>
        <p class="muted xs">${alt.headline_en || ''}</p>
        <p class="muted xs">الثقة: ${alt.confidence ?? '—'}%</p>
      </div>`;
  }

  const explEl = document.getElementById('overview-projection-explanation');
  if (explEl) {
    const factors = (proj.factors_used || []).join(' • ');
    explEl.innerHTML = `<strong>Prediction Explanation:</strong> ${proj.prediction_explanation || '—'}<br><span class="muted">العوامل: ${factors}</span>`;
  }
}

async function renderProjectionChart(proj) {
  const wrap = document.getElementById('overview-projection-chart');
  if (!wrap) return;

  let chartData = proj.chart_data;
  if (!chartData?.historical?.length) {
    try {
      const resp = await api('/api/projection/chart');
      chartData = resp.chart_data;
    } catch (e) {
      wrap.innerHTML = '<div class="chart-placeholder">تعذر تحميل بيانات المخطط: ' + e.message + '</div>';
      return;
    }
  }

  const hist = chartData.historical || [];
  const pred = chartData.projected || [];
  if (!hist.length) {
    wrap.innerHTML = '<div class="chart-placeholder">لا توجد شموع كافية للمخطط</div>';
    return;
  }

  if (typeof Plotly === 'undefined') {
    wrap.innerHTML = '<div class="chart-placeholder">Plotly غير محمّل</div>';
    return;
  }

  wrap.innerHTML = '';

  const histX = hist.map(c => String(c.datetime));
  const predX = pred.map(c => String(c.datetime));

  const traces = [
    {
      x: histX,
      open: hist.map(c => +c.open),
      high: hist.map(c => +c.high),
      low: hist.map(c => +c.low),
      close: hist.map(c => +c.close),
      type: 'candlestick',
      name: 'فعلي (20)',
      increasing: { line: { color: '#22c55e', width: 1.5 }, fillcolor: 'rgba(34,197,94,.85)' },
      decreasing: { line: { color: '#ef4444', width: 1.5 }, fillcolor: 'rgba(239,68,68,.85)' },
    },
  ];

  if (pred.length) {
    traces.push({
      x: predX,
      open: pred.map(c => +c.open),
      high: pred.map(c => +c.high),
      low: pred.map(c => +c.low),
      close: pred.map(c => +c.close),
      type: 'candlestick',
      name: 'متوقع (3)',
      increasing: { line: { color: '#d4af37', width: 2 }, fillcolor: 'rgba(212,175,55,.6)' },
      decreasing: { line: { color: '#b8941f', width: 2 }, fillcolor: 'rgba(184,148,31,.5)' },
    });
  }

  const allLows = [...hist, ...pred].map(c => +c.low);
  const allHighs = [...hist, ...pred].map(c => +c.high);
  const yPad = (Math.max(...allHighs) - Math.min(...allLows)) * 0.08 || 1;

  const shapes = [];
  const annotations = [];
  const sep = chartData.separator_label ? String(chartData.separator_label) : (hist.length ? histX[histX.length - 1] : null);

  if (sep && pred.length) {
    shapes.push({
      type: 'line',
      x0: sep,
      x1: sep,
      y0: 0,
      y1: 1,
      yref: 'paper',
      line: { color: 'rgba(212,175,55,.65)', width: 2, dash: 'dot' },
    });
    annotations.push({
      x: sep,
      y: 1.04,
      yref: 'paper',
      text: '← فعلي | متوقع →',
      showarrow: false,
      font: { color: '#d4af37', size: 11 },
      xanchor: 'center',
    });
    pred.forEach((c, i) => {
      annotations.push({
        x: String(c.datetime),
        y: +c.high + yPad * 0.15,
        text: (c.confidence ?? proj.candles?.[i]?.confidence ?? '') + '%',
        showarrow: false,
        font: { color: '#d4af37', size: 10 },
        yanchor: 'bottom',
      });
    });
  }

  Plotly.newPlot(wrap, traces, {
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    font: { color: '#a8b8cc', family: 'Segoe UI', size: 12 },
    margin: { t: 36, r: 40, b: 52, l: 56 },
    xaxis: {
      gridcolor: '#3a4555',
      rangeslider: { visible: false },
      type: 'category',
      tickfont: { size: 10, color: '#9aacbf' },
      tickangle: -35,
    },
    yaxis: {
      gridcolor: '#3a4555',
      tickformat: '.2f',
      tickfont: { size: 11, color: '#9aacbf' },
    },
    shapes,
    annotations,
    legend: { orientation: 'h', y: 1.18, x: 0, font: { size: 11 } },
    showlegend: true,
  }, { responsive: true, displayModeBar: false });

  window.addEventListener('resize', () => {
    if (wrap && wrap.data) Plotly.Plots.resize(wrap);
  }, { once: true });
}

function renderAnalysisResult(st) {
  const sig = st.signal;
  if (!sig) return;
  const display = st.signal_display || {};
  const conf10 = display.confidence_10 ?? (sig.confidence > 10 ? sig.confidence / 10 : sig.confidence);

  renderSignal(sig, 'analysis-signal');
  renderOverviewDecisions(st);
  renderPriceProjection(st);
  document.getElementById('analysis-confidence').textContent =
    `الثقة: ${conf10}/10 — ${display.confidence_label || ''}`;

  const fill = document.querySelector('#analysis-signal .confidence-fill');
  if (fill) fill.style.width = Math.min(100, conf10 * 10) + '%';

  const explainEl = document.getElementById('analysis-explanation');
  if (explainEl) {
    const text = st.signal_explanation || display.summary || sig.reason || '—';
    explainEl.innerHTML = st.explanation_loading
      ? `<p>${text}</p><p class="muted xs"><span class="spinner-inline"></span> جاري توليد شرح إضافي من النموذج...</p>`
      : `<p>${text.replace(/\n/g, '<br>')}</p>`;
  }

  const cardsEl = document.getElementById('analysis-signal-cards');
  if (cardsEl && display.cards) {
    let html = display.cards.map(c => `
      <div class="signal-card tone-${c.tone}">
        <div class="signal-card-title">${c.title}</div>
        <div class="signal-card-value">${c.value}</div>
        <div class="signal-card-detail muted xs">${c.detail}</div>
      </div>`).join('');
    if (display.levels?.length) {
      html += '<div class="signal-levels">' + display.levels.map(l =>
        `<div class="level-row"><span>${l.label}</span><strong>${l.value}</strong></div>`
      ).join('') + '</div>';
    }
    if (display.meta?.length) {
      html += '<div class="signal-meta">' + display.meta.map(m =>
        `<span class="meta-chip">${m.label}: ${m.value}</span>`
      ).join('') + '</div>';
    }
    cardsEl.innerHTML = html;
  }

  const rawEl = document.getElementById('analysis-raw');
  const timeEl = document.getElementById('analysis-time');
  if (rawEl) {
    try {
      rawEl.textContent = JSON.stringify(sig, null, 2);
    } catch (_) {
      rawEl.textContent = sig.raw_response || '';
    }
  }
  if (timeEl) {
    const parts = [];
    if (sig.inference_ms) parts.push(`استدلال النموذج: ${(sig.inference_ms / 1000).toFixed(1)}s`);
    if (st.total_duration_ms) parts.push(`المسار الكامل: ${(st.total_duration_ms / 1000).toFixed(1)}s`);
    timeEl.textContent = parts.join(' | ') || '—';
  }

  if (st.decision_logic?.length) {
    document.getElementById('analysis-decision-logic').innerHTML = st.decision_logic.map(d => `
      <div class="decision-item"><span>${d.rule}</span><strong>${d.value}</strong></div>`).join('');
  }

  const tradeEl = document.getElementById('analysis-trade-result');
  if (tradeEl) {
    const tr = st.trade_result;
    if (tr) {
      tradeEl.style.display = 'block';
      if (tr.success) {
        tradeEl.className = 'trade-result-box form-status show ok';
        tradeEl.textContent = tr.dry_run
          ? `تم فتح صفقة تجريبية: ${tr.signal?.signal || ''} — تذكرة ${tr.ticket || '—'}`
          : `تم فتح الصفقة: ${tr.signal?.signal || ''} — تذكرة ${tr.ticket || '—'}`;
      } else {
        tradeEl.className = 'trade-result-box form-status show err';
        tradeEl.textContent = `لم تُفتح صفقة: ${tr.reason || 'سبب غير معروف'}`;
      }
    } else {
      tradeEl.style.display = 'none';
    }
  }

  if (st.chart_overlays?.length) chartOverlays = st.chart_overlays;
  if (st.atie_report) renderAtieReport(st.atie_report);
  renderAnalyzeSummary(st);
  renderLiveDecisionsBar(st);
}

function initAtieTabs() {
  const root = document.getElementById('atie-panel');
  if (!root) return;
  root.querySelectorAll('.atie-tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.atieTab;
      root.querySelectorAll('.atie-tab-btn').forEach(b => b.classList.remove('active'));
      root.querySelectorAll('.atie-tab-content').forEach(c => c.classList.remove('active'));
      btn.classList.add('active');
      const el = document.getElementById('atie-tab-' + tab);
      if (el) el.classList.add('active');
    });
  });
}

// ─── Pattern Detail Drawer ───────────────────────────────
let lastAtieReport = null;
let patternKnowledgeCache = [];

function escHtml(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
}

function resolvePatternFromElement(el) {
  const id = el.dataset.patternId;
  if (id) {
    const byId = patternKnowledgeCache.find(p => p.id === id);
    if (byId) return byId;
  }
  const idx = el.dataset.patternIdx;
  if (idx != null && idx !== '') {
    const byIdx = patternKnowledgeCache[Number(idx)];
    if (byIdx) return byIdx;
  }
  return { name: el.dataset.patternName, id: id || undefined };
}

function findPatternInPools(pools, { id, hash, name }) {
  for (const pool of pools) {
    const list = pool || [];
    if (id) {
      const byId = list.find(p => p.id === id);
      if (byId) return byId;
    }
  }
  for (const pool of pools) {
    const list = pool || [];
    if (hash) {
      const byHash = list.find(p => p.hash === hash);
      if (byHash) return byHash;
    }
  }
  if (name) {
    for (const pool of pools) {
      const byName = (pool || []).find(p => p.name === name);
      if (byName) return byName;
    }
  }
  return null;
}

function getPatternLookupPools() {
  const pools = [];
  if (lastAtieReport) {
    const discoveries = lastAtieReport['8_ai_discoveries'] || {};
    pools.push(
      discoveries.discovered_patterns,
      lastAtieReport['7_ai_discovered_patterns'],
      lastAtieReport['6_pattern_recognition']?.discovered_patterns,
      lastAtieReport['6_pattern_recognition']?.similar_historical,
      lastAtieReport['9_learned_knowledge']?.store_status?.top_patterns,
    );
  }
  pools.push(patternKnowledgeCache);
  return pools;
}

function findPatternData(nameOrPattern) {
  const isObj = typeof nameOrPattern === 'object' && nameOrPattern !== null;
  const id = isObj ? nameOrPattern.id : undefined;
  const hash = isObj ? nameOrPattern.hash : undefined;
  const name = typeof nameOrPattern === 'string' ? nameOrPattern : nameOrPattern?.name;
  const pools = getPatternLookupPools();

  const found = findPatternInPools(pools, { id, hash, name });
  if (found) return found;

  if (isObj && (nameOrPattern.features || nameOrPattern.confidence != null)) {
    return nameOrPattern;
  }
  return isObj ? nameOrPattern : { name };
}

function buildPatternCandleSequence(pattern) {
  if (pattern.candle_sequence?.length) return [...pattern.candle_sequence];
  if (pattern.sequence?.length) return [...pattern.sequence];

  const f = pattern.features || {};
  const candles = [];
  const bull = f.consecutive_bull || 0;
  const bear = f.consecutive_bear || 0;
  for (let i = 0; i < bull; i++) candles.push('صاعد');
  for (let i = 0; i < bear; i++) candles.push('هابط');
  if (!candles.length) {
    if (f.trend > 0) candles.push('صاعد');
    else if (f.trend < 0) candles.push('هابط');
    else candles.push('محايد');
  }
  if (candles.length) return candles;

  const candle = lastAtieReport?.['3_candle_intelligence'] || {};
  const seq = candle.sequence || [];
  return seq.length ? [...seq] : ['محايد'];
}

function candleTypeClass(type) {
  if (!type) return 'neutral';
  if (type.includes('صاعد') || type.toUpperCase() === 'BULLISH') return 'bull';
  if (type.includes('هابط') || type.toUpperCase() === 'BEARISH') return 'bear';
  return 'neutral';
}

function renderCandleDiagram(sequence) {
  const n = sequence.length;
  const w = Math.max(280, n * 44 + 40);
  const h = 140;
  const padX = 20;
  const padY = 16;
  const slot = (w - padX * 2) / n;
  const bodyH = 36;
  const wickH = 18;

  const candles = sequence.map((type, i) => {
    const cx = padX + slot * i + slot / 2;
    const isBull = candleTypeClass(type) === 'bull';
    const isBear = candleTypeClass(type) === 'bear';
    const color = isBull ? '#22c55e' : isBear ? '#ef4444' : '#94a3b8';
    const bodyY = isBull ? h - padY - bodyH - 8 : padY + wickH + 4;
    const wickTop = padY + 4;
    const wickBot = h - padY - 4;
    return `
      <g>
        <line x1="${cx}" y1="${wickTop}" x2="${cx}" y2="${wickBot}" stroke="${color}" stroke-width="2"/>
        <rect x="${cx - 10}" y="${bodyY}" width="20" height="${bodyH}" fill="${color}" rx="2"/>
        <text x="${cx}" y="${h - 2}" text-anchor="middle" fill="#64748b" font-size="9">${i + 1}</text>
      </g>`;
  }).join('');

  return `<div class="pattern-candle-diagram">
    <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg">
      ${candles}
    </svg>
  </div>`;
}

function buildPatternDescription(pattern, sequence) {
  const f = pattern.features || {};
  const dirAr = { BUY: 'صاعد (شراء)', SELL: 'هابط (بيع)', HOLD: 'محايد', NEUTRAL: 'محايد' };
  const direction = dirAr[pattern.direction] || pattern.direction || '—';
  const known = pattern.is_known ? 'نمط معروف في قاعدة المعرفة' : 'نمط مكتشف ذاتياً بواسطة الذكاء التحليلي';
  const bullCount = sequence.filter(t => candleTypeClass(t) === 'bull').length;
  const bearCount = sequence.filter(t => candleTypeClass(t) === 'bear').length;

  let desc = `النمط «${pattern.name}» يمثل ${known}. `;
  desc += `الاتجاه المتوقع: ${direction}. `;
  if (f.rsi != null) desc += `مؤشر RSI عند ${f.rsi} يدل على ${f.rsi > 60 ? 'قوة شرائية' : f.rsi < 40 ? 'ضغط بيعي' : 'توازن نسبي'}. `;
  if (f.momentum != null) desc += `الزخم ${f.momentum > 0 ? 'إيجابي' : f.momentum < 0 ? 'سلبي' : 'محايد'} (${f.momentum}). `;
  if (f.volatility != null) desc += `التذبذب ${f.volatility > 0.08 ? 'مرتفع' : 'معتدل'}. `;
  desc += `يتكوّن من ${sequence.length} شمعة: ${bullCount} صاعدة و${bearCount} هابطة.`;

  const exec = lastAtieReport?.['1_executive_summary'] || {};
  const behavioral = lastAtieReport?.['5_behavioral_analysis'] || {};
  const marketCtx = exec.market_condition || behavioral.market_behavior || '';
  if (marketCtx) desc += ` ظروف السوق الحالية: ${marketCtx}.`;

  return desc;
}

function openPatternDrawer(nameOrPattern) {
  const pattern = findPatternData(nameOrPattern);
  const sequence = buildPatternCandleSequence(pattern);
  const dirAr = { BUY: 'صاعد', SELL: 'هابط', HOLD: 'محايد', NEUTRAL: 'محايد' };

  const title = document.getElementById('pattern-drawer-title');
  const body = document.getElementById('pattern-drawer-body');
  const overlay = document.getElementById('pattern-drawer-overlay');
  const drawer = document.getElementById('pattern-drawer');
  if (!body || !drawer) return;

  if (title) title.textContent = pattern.name || 'تفاصيل النمط';

  const chips = sequence.map((t, i) =>
    `<span class="pattern-candle-chip ${candleTypeClass(t)}">${i + 1}. ${t}</span>`
  ).join('');

  const exec = lastAtieReport?.['1_executive_summary'] || {};
  const behavioral = lastAtieReport?.['5_behavioral_analysis'] || {};

  const f = pattern.features || {};
  const featuresHtml = Object.keys(f).length ? `
    <div class="pattern-detail-section">
      <h4>خصائص النمط</h4>
      <div class="pattern-meta-grid">
        ${Object.entries(f).map(([k, v]) =>
          `<div class="pattern-meta-item"><div class="label">${escHtml(k)}</div><div class="value">${escHtml(String(v))}</div></div>`
        ).join('')}
      </div>
    </div>` : '';

  body.innerHTML = `
    <div class="pattern-detail-section">
      <h4>الوصف التفصيلي</h4>
      <p class="pattern-detail-text">${escHtml(buildPatternDescription(pattern, sequence))}</p>
    </div>
    <div class="pattern-detail-section">
      <h4>تفاصيل الشموع</h4>
      <p class="pattern-detail-text xs muted">عدد الشموع: <strong>${sequence.length}</strong> — الترتيب من الأقدم (يسار) إلى الأحدث (يمين)</p>
      <div class="pattern-candle-list">${chips}</div>
    </div>
    <div class="pattern-detail-section">
      <h4>الشكل التوضيحي</h4>
      ${renderCandleDiagram(sequence)}
    </div>
    <div class="pattern-detail-section">
      <h4>معلومات إضافية</h4>
      <div class="pattern-meta-grid">
        <div class="pattern-meta-item"><div class="label">نسبة الثقة</div><div class="value">${((pattern.confidence || 0) * 100).toFixed(0)}%</div></div>
        <div class="pattern-meta-item"><div class="label">معدل النجاح</div><div class="value">${((pattern.success_rate || 0) * 100).toFixed(0)}%</div></div>
        <div class="pattern-meta-item"><div class="label">الاتجاه</div><div class="value">${dirAr[pattern.direction] || pattern.direction || '—'}</div></div>
        <div class="pattern-meta-item"><div class="label">مرات الظهور</div><div class="value">${pattern.occurrences || pattern.historical_count || 1}</div></div>
        <div class="pattern-meta-item"><div class="label">النوع</div><div class="value">${pattern.is_known ? 'معروف' : 'مكتشف ذاتياً'}</div></div>
        <div class="pattern-meta-item"><div class="label">حالة السوق</div><div class="value xs">${escHtml(exec.market_condition || behavioral.market_behavior || '—')}</div></div>
      </div>
    </div>
    ${featuresHtml}`;

  overlay?.classList.add('open');
  drawer.classList.add('open');
  drawer.setAttribute('aria-hidden', 'false');
}

function closePatternDrawer() {
  document.getElementById('pattern-drawer-overlay')?.classList.remove('open');
  const drawer = document.getElementById('pattern-drawer');
  drawer?.classList.remove('open');
  drawer?.setAttribute('aria-hidden', 'true');
}

function handlePatternClick(e) {
  const el = e.target.closest('.pattern-clickable');
  if (!el) return;
  e.preventDefault();
  e.stopPropagation();
  openPatternDrawer(resolvePatternFromElement(el));
}

function handlePatternKeydown(e) {
  if (e.key !== 'Enter' && e.key !== ' ') return;
  const el = e.target.closest('.pattern-clickable');
  if (!el) return;
  e.preventDefault();
  openPatternDrawer(resolvePatternFromElement(el));
}

function initPatternDrawer() {
  document.addEventListener('click', handlePatternClick);
  document.addEventListener('keydown', handlePatternKeydown);
  document.getElementById('pattern-drawer-close')?.addEventListener('click', closePatternDrawer);
  document.getElementById('pattern-drawer-overlay')?.addEventListener('click', closePatternDrawer);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && document.getElementById('pattern-drawer')?.classList.contains('open')) {
      closePatternDrawer();
    }
  });
}

function renderAtieReport(report) {
  const panel = document.getElementById('atie-panel');
  const empty = document.getElementById('atie-empty-state');
  if (!panel || !report?.enabled) {
    if (panel) panel.style.display = 'none';
    if (empty) empty.style.display = 'block';
    if (!report?.enabled) lastAtieReport = null;
    return;
  }
  lastAtieReport = report;
  if (empty) empty.style.display = 'none';
  panel.style.display = 'block';

  const conf = report['10_confidence_score'] || {};
  const badge = document.getElementById('atie-confidence-badge');
  if (badge) badge.textContent = `ثقة ATIE: ${((conf.overall || 0) * 100).toFixed(0)}% — ${conf.label || ''}`;

  const exec = report['1_executive_summary'] || {};
  const execEl = document.getElementById('atie-executive');
  if (execEl) {
    const actionAr = { BUY: 'شراء', SELL: 'بيع', HOLD: 'انتظار' };
    execEl.innerHTML = `
      <h3>${exec.headline || '—'}</h3>
      <p class="muted xs">حالة السوق: ${exec.market_condition || '—'}</p>
      <ul class="atie-points">${(exec.key_points || []).map(p => `<li>${p}</li>`).join('')}</ul>`;
  }

  const discoveries = report['8_ai_discoveries'] || {};
  const discEl = document.getElementById('atie-tab-discoveries');
  if (discEl) {
    const understood = discoveries.what_understood || {};
    const concluded = discoveries.what_concluded || {};
    const patterns = discoveries.discovered_patterns || [];
    const knowledge = discoveries.new_knowledge || {};
    discEl.innerHTML = `
      <div class="atie-section">
        <div class="atie-section-title">ماذا فهم النظام؟</div>
        <div class="atie-grid">
          <div class="atie-card"><div class="atie-card-label">قراءة السوق</div>
            ${(understood.market_reading || []).map(r => `<div class="atie-card-value xs">${r}</div>`).join('')}</div>
          <div class="atie-card"><div class="atie-card-label">أهم الأحداث</div>
            ${(understood.key_events || []).map(e => `<div class="atie-card-value xs">${e}</div>`).join('') || '<div class="muted xs">لا أحداث حاسمة</div>'}</div>
          <div class="atie-card"><div class="atie-card-label">المتغيرات المؤثرة</div>
            ${(understood.key_variables || []).map(v => `<div class="atie-card-value xs">${v}</div>`).join('')}</div>
        </div>
      </div>
      <div class="atie-section">
        <div class="atie-section-title">ماذا استنتج؟</div>
        <div class="atie-grid">
          <div class="atie-card"><div class="atie-card-label">الاتجاه المتوقع</div>
            <div class="atie-card-value">${concluded.expected_direction || '—'}</div></div>
          <div class="atie-card"><div class="atie-card-label">السيناريو الأكثر احتمالاً</div>
            <div class="atie-card-value xs">${concluded.most_likely_scenario || '—'}</div></div>
          <div class="atie-card"><div class="atie-card-label">نسبة الثقة</div>
            <div class="atie-card-value">${((concluded.confidence || 0) * 100).toFixed(0)}%</div></div>
        </div>
        ${(concluded.alternative_scenarios || []).map(s => `
          <div class="atie-scenario"><strong>${s.scenario}</strong> — احتمال ${((s.probability || 0) * 100).toFixed(0)}%
            <span class="muted xs"> | محفّز: ${s.trigger || ''}</span></div>`).join('')}
        <div class="atie-section-title" style="margin-top:.75rem">الأسباب العلمية</div>
        ${(concluded.scientific_reasons || []).map(r => `<div class="reasoning-item"><p class="xs">${r}</p></div>`).join('')}
      </div>
      <div class="atie-section">
        <div class="atie-section-title">الأنماط المكتشفة</div>
        ${patterns.length ? patterns.map(p => `
          <div class="atie-pattern-row pattern-clickable" data-pattern-name="${escHtml(p.name)}"${p.id ? ` data-pattern-id="${escHtml(p.id)}"` : ''} role="button" tabindex="0">
            <div class="pattern-name">${p.name}
              <span class="${p.is_known ? 'atie-pattern-known' : 'atie-pattern-discovered'}">
                (${p.is_known ? 'معروف' : 'مكتشف ذاتياً'})</span></div>
            <div class="pattern-meta">
              ثقة ${((p.confidence || 0) * 100).toFixed(0)}% | نجاح ${((p.success_rate || 0) * 100).toFixed(0)}%
              | ظهور ${p.occurrences || p.historical_count || 1}x | اتجاه ${p.direction || '—'}
            </div>
            <div class="pattern-hint">انقر لعرض التفاصيل ←</div>
          </div>`).join('') : '<p class="muted xs">لم يُكتشف أنماط جديدة في هذه الجلسة</p>'}
      </div>
      <div class="atie-section">
        <div class="atie-section-title">المعرفة الجديدة المكتسبة</div>
        <div class="atie-grid">
          ${(knowledge.new_patterns || []).map(p => `<div class="atie-card pattern-clickable" data-pattern-name="${escHtml(p)}" role="button" tabindex="0"><div class="atie-card-label">نمط جديد</div><div class="atie-card-value xs">${p}</div><div class="pattern-hint">انقر للتفاصيل</div></div>`).join('')}
          ${(knowledge.new_relations || []).map(r => `<div class="atie-card"><div class="atie-card-label">علاقة جديدة</div><div class="atie-card-value xs">${r}</div></div>`).join('')}
          ${(knowledge.rules || []).map(r => `<div class="atie-card"><div class="atie-card-label">قاعدة متعلّمة</div><div class="atie-card-value xs">${r.rule || r}</div></div>`).join('')}
        </div>
      </div>`;
  }

  renderAtieSection('atie-tab-candle', report['3_candle_intelligence'], [
    ['الشمعة الحالية', v => v.current_candle?.type],
    ['قوة المشترين', v => v.current_candle ? (v.current_candle.buyer_strength * 100).toFixed(0) + '%' : '—'],
    ['قوة البائعين', v => v.current_candle ? (v.current_candle.seller_strength * 100).toFixed(0) + '%' : '—'],
    ['منطقة الرفض', v => v.current_candle?.rejection_zone],
    ['تغير السلوك', v => v.behavior_shift],
    ['الأنماط المعروفة', v => (v.known_patterns || []).join(', ') || 'لا يوجد'],
    ['التكوينات', v => (v.formations || []).join(', ') || 'لا يوجد'],
    ['الملخص', v => v.summary],
  ]);

  renderAtieSection('atie-tab-statistical', report['4_statistical_analysis'], [
    ['استمرار الاتجاه', v => ((v.trend_continuation_probability || 0) * 100).toFixed(0) + '%'],
    ['احتمال الانعكاس', v => ((v.reversal_probability || 0) * 100).toFixed(0) + '%'],
    ['تحقق الهدف', v => ((v.target_hit_probability || 0) * 100).toFixed(0) + '%'],
    ['ضرب وقف الخسارة', v => ((v.stop_loss_hit_probability || 0) * 100).toFixed(0) + '%'],
    ['نسبة المخاطرة/العائد', v => v.risk_reward_ratio],
    ['الانحراف المعياري', v => v.standard_deviation],
    ['التذبذب vs التاريخ', v => v.volatility_vs_history + 'x'],
    ['قوة الحركة', v => v.move_strength_vs_history?.label],
  ]);

  renderAtieSection('atie-tab-behavioral', report['5_behavioral_analysis'], [
    ['سلوك السوق', v => v.market_behavior],
    ['سلوك المشترين', v => v.buyer_behavior],
    ['سلوك البائعين', v => v.seller_behavior],
    ['مرحلة الزخم', v => v.momentum_changes],
    ['التجميع/التصريف', v => v.accumulation_phase],
    ['ذعر/طمع', v => v.fear_greed_zones?.zone],
    ['انتقال الاتجاه', v => v.trend_transition],
  ]);

  const structural = report['2_market_structure'] || {};
  const structEl = document.getElementById('atie-tab-structural');
  if (structEl) {
    structEl.innerHTML = `
      <div class="atie-grid">
        <div class="atie-card"><div class="atie-card-label">هيكل السوق</div><div class="atie-card-value xs">${structural.market_structure || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">BOS</div><div class="atie-card-value xs">${structural.break_of_structure?.type || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">CHoCH</div><div class="atie-card-value xs">${structural.change_of_character?.type || '—'}</div></div>
      </div>
      <div class="atie-section-title" style="margin-top:1rem">Order Blocks</div>
      ${(structural.order_blocks || []).map(ob => `<div class="atie-pattern-row"><div class="pattern-name">${ob.type}</div><div class="pattern-meta">${ob.zone?.join(' — ')}</div></div>`).join('') || '<p class="muted xs">لا يوجد</p>'}
      <div class="atie-section-title" style="margin-top:1rem">Fair Value Gaps</div>
      ${(structural.fair_value_gaps || []).map(f => `<div class="atie-pattern-row"><div class="pattern-name">${f.type}</div><div class="pattern-meta">${f.zone?.join(' — ')}</div></div>`).join('') || '<p class="muted xs">لا يوجد</p>'}
      <div class="atie-section-title" style="margin-top:1rem">مناطق السيولة</div>
      ${(structural.liquidity_zones || []).map(l => `<div class="atie-pattern-row"><div class="pattern-name">${l.type}</div><div class="pattern-meta">${l.price}</div></div>`).join('') || '<p class="muted xs">لا يوجد</p>'}`;
  }

  const patterns = report['6_pattern_recognition'] || {};
  const patEl = document.getElementById('atie-tab-patterns');
  if (patEl) {
    patEl.innerHTML = `
      <div class="atie-section-title">أنماط نشطة</div>
      ${(patterns.active_patterns || []).map(p => `<div class="atie-pattern-row"><div class="pattern-name">${p}</div></div>`).join('') || '<p class="muted xs">لا يوجد</p>'}
      <div class="atie-section-title" style="margin-top:1rem">أنماط مكتشفة بالذكاء</div>
      ${(patterns.discovered_patterns || []).map(p => `
        <div class="atie-pattern-row pattern-clickable" data-pattern-name="${escHtml(p.name)}"${p.id ? ` data-pattern-id="${escHtml(p.id)}"` : ''} role="button" tabindex="0">
          <div class="pattern-name">${p.name}</div>
          <div class="pattern-meta">نجاح ${((p.success_rate || 0) * 100).toFixed(0)}% | ثقة ${((p.confidence || 0) * 100).toFixed(0)}% | ${p.direction}</div>
          <div class="pattern-hint">انقر لعرض التفاصيل ←</div>
        </div>`).join('') || '<p class="muted xs">لا يوجد</p>'}`;
  }

  const decision = report['12_trading_decision'] || {};
  const risk = report['11_risk_assessment'] || {};
  const mgmt = report['14_trade_management_plan'] || {};
  const reasons = report['15_reasons_behind_decision'] || [];
  const decEl = document.getElementById('atie-tab-decision');
  if (decEl) {
    const riskClass = risk.risk_level === 'عالي' ? 'atie-risk-high' : risk.risk_level === 'متوسط' ? 'atie-risk-medium' : 'atie-risk-low';
    decEl.innerHTML = `
      <div class="atie-grid">
        <div class="atie-card"><div class="atie-card-label">قرار التداول</div><div class="atie-card-value">${decision.action || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">نوع الدخول</div><div class="atie-card-value">${decision.entry_type || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">مستوى المخاطر</div><div class="atie-card-value ${riskClass}">${risk.risk_level || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">RR</div><div class="atie-card-value">${risk.risk_reward_ratio || '—'}</div></div>
      </div>
      <div class="atie-section-title" style="margin-top:1rem">خطة إدارة الصفقة</div>
      <div class="atie-grid">
        <div class="atie-card"><div class="atie-card-label">الدخول</div><div class="atie-card-value">${mgmt.entry || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">وقف الخسارة</div><div class="atie-card-value">${mgmt.stop_loss || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">TP1</div><div class="atie-card-value">${mgmt.take_profit_1 || '—'}</div></div>
        <div class="atie-card"><div class="atie-card-label">TP2</div><div class="atie-card-value">${mgmt.take_profit_2 || '—'}</div></div>
      </div>
      <div class="atie-section-title" style="margin-top:1rem">أسباب القرار</div>
      ${reasons.map(r => `<div class="reasoning-item"><strong>${r.source}</strong><p class="xs">${r.reason}</p></div>`).join('')}`;
  }

  const learning = report['16_learning_updates'] || {};
  const learnEl = document.getElementById('atie-tab-learning');
  if (learnEl) {
    const ks = learning.knowledge_store || {};
    const weights = learning.current_weights || {};
    learnEl.innerHTML = `
      <div class="atie-grid">
        <div class="atie-card"><div class="atie-card-label">أنماط مخزّنة</div><div class="atie-card-value">${ks.total_patterns || 0}</div></div>
        <div class="atie-card"><div class="atie-card-label">أنماط مُتحقَّق منها</div><div class="atie-card-value">${ks.validated_patterns || 0}</div></div>
        <div class="atie-card"><div class="atie-card-label">قواعد متعلّمة</div><div class="atie-card-value">${ks.learned_rules || 0}</div></div>
      </div>
      <div class="atie-section-title" style="margin-top:1rem">أوزان الطبقات التحليلية</div>
      <div class="atie-grid">
        ${Object.entries(weights).map(([k, v]) => `<div class="atie-card"><div class="atie-card-label">${k}</div><div class="atie-card-value">${(v * 100).toFixed(0)}%</div></div>`).join('')}
      </div>
      <p class="muted xs" style="margin-top:1rem">${learning.message || ''}</p>`;
  }
}

function renderAtieSection(elId, data, fields) {
  const el = document.getElementById(elId);
  if (!el || !data) return;
  el.innerHTML = `<div class="atie-grid">${fields.map(([label, getter]) => {
    const val = getter(data);
    return `<div class="atie-card"><div class="atie-card-label">${label}</div><div class="atie-card-value xs">${val ?? '—'}</div></div>`;
  }).join('')}</div>`;
}

function renderSignal(signal, id) {
  const el = document.getElementById(id);
  if (!el || !signal) return;
  const sig = signal.signal || 'HOLD';
  const ar = { BUY: 'شراء', SELL: 'بيع', HOLD: 'انتظار' };
  el.className = 'signal-box ' + sig.toLowerCase();
  const labelEl = el.querySelector('.signal-label');
  if (labelEl) labelEl.textContent = ar[sig] || sig;
}

// ─── Intelligence / ATIE Tab ────────────────────────────
async function loadIntelligence() {
  try {
    let analyzeSt = null;
    try {
      analyzeSt = await api('/api/analyze/status');
      renderAtieWorkflow(analyzeSt);
      if (analyzeSt.running || analyzeSt.explanation_loading) pollAnalysis();
    } catch (_) {}

    const [status, knowledge] = await Promise.all([
      api('/api/intelligence/status'),
      api('/api/intelligence/knowledge'),
    ]);
    if (status.last_atie_report?.enabled) {
      lastAtieReport = status.last_atie_report;
    }
    const k = status.knowledge || {};
    const statsEl = document.getElementById('intelligence-stats');
    if (statsEl) {
      statsEl.innerHTML = `
        <div class="stat-card"><div class="stat-label">الحالة</div><div class="stat-value xs">${status.enabled ? 'مفعّل' : 'معطّل'}</div></div>
        <div class="stat-card"><div class="stat-label">أنماط مخزّنة</div><div class="stat-value">${k.total_patterns || 0}</div></div>
        <div class="stat-card"><div class="stat-label">أنماط مُتحقَّق منها</div><div class="stat-value">${k.validated_patterns || 0}</div></div>
        <div class="stat-card"><div class="stat-label">قواعد متعلّمة</div><div class="stat-value">${k.learned_rules || 0}</div></div>
        <div class="stat-card"><div class="stat-label">صفقات مُتعلَّم منها</div><div class="stat-value">${k.stats?.total_trades_learned || 0}</div></div>
        <div class="stat-card"><div class="stat-label">التداول</div><div class="stat-value xs ${status.trading_allowed ? 'positive' : 'negative'}">${status.trading_allowed ? 'مسموح' : 'موقوف'}</div>
          ${status.pause_reason ? `<p class="muted xs">${status.pause_reason}</p>` : ''}</div>`;
    }
    const weightsEl = document.getElementById('intelligence-weights');
    if (weightsEl && k.layer_weights) {
      weightsEl.innerHTML = Object.entries(k.layer_weights).map(([name, w]) =>
        `<div class="atie-card"><div class="atie-card-label">${name}</div><div class="atie-card-value">${(w * 100).toFixed(0)}%</div></div>`
      ).join('');
    }
    const patEl = document.getElementById('intelligence-patterns');
    const patterns = knowledge.patterns || k.top_patterns || [];
    patternKnowledgeCache = patterns;
    if (patEl) {
      patEl.innerHTML = patterns.length ? patterns.map((p, idx) => `
        <div class="atie-pattern-row pattern-clickable" data-pattern-idx="${idx}" data-pattern-name="${escHtml(p.name)}"${p.id ? ` data-pattern-id="${escHtml(p.id)}"` : ''} role="button" tabindex="0">
          <div class="pattern-name">${p.name} <span class="${p.is_known ? 'atie-pattern-known' : 'atie-pattern-discovered'}">(${p.is_known ? 'معروف' : 'مكتشف'})</span></div>
          <div class="pattern-meta">ثقة ${((p.confidence || 0) * 100).toFixed(0)}% | نجاح ${((p.success_rate || 0) * 100).toFixed(0)}% | ${p.occurrences || 1}x | ${p.direction || '—'}</div>
          <div class="pattern-hint">انقر لعرض التفاصيل ←</div>
        </div>`).join('') : '<p class="muted xs">لا أنماط بعد — شغّل تحليلاً لبدء التعلم</p>';
    }
    const rulesEl = document.getElementById('intelligence-rules');
    const rules = knowledge.rules || [];
    if (rulesEl) {
      rulesEl.innerHTML = rules.length ? rules.map(r =>
        `<div class="reasoning-item"><strong>${r.rule}</strong><p class="muted xs">مصدر: ${r.source} | ثقة ${((r.confidence || 0) * 100).toFixed(0)}%</p></div>`
      ).join('') : '<p class="muted xs">لا قواعد متعلّمة بعد</p>';
    }
    if (status.last_atie_report?.enabled) {
      renderAtieReport(status.last_atie_report);
    } else if (analyzeSt?.atie_report?.enabled) {
      renderAtieReport(analyzeSt.atie_report);
    } else {
      renderAtieReport(null);
    }
  } catch (e) {
    toast('فشل تحميل بيانات ATIE: ' + e.message, 'err');
  }
}

// ─── Historical Analysis ────────────────────────────────
async function runHistoricalAnalysis() {
  const btn = document.getElementById('btn-run-historical');
  btn.disabled = true;
  try {
    const r = await apiRaw('/api/historical/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    document.getElementById('historical-progress-panel').style.display = 'block';
    pollHistorical();
  } catch (e) { toast(e.message, 'err'); }
  finally { btn.disabled = false; }
}

async function pollHistorical() {
  try {
    const st = await api('/api/historical/status');
    const panel = document.getElementById('historical-progress-panel');
    if (st.running || st.progress > 0) panel.style.display = 'block';
    document.getElementById('historical-progress-fill').style.width = (st.progress || 0) + '%';
    document.getElementById('historical-progress-msg').textContent = st.message || '—';
    if (st.running) setTimeout(pollHistorical, 2000);
    else if (st.progress === 100) { toast('اكتمل التحليل التاريخي', 'ok'); loadHistoricalResults(); }
  } catch (e) { /* ignore */ }
}

async function loadHistoricalResults() {
  try {
    const data = await api('/api/historical/results');
    const st = await api('/api/historical/status');
    const merged = { ...data, progress: st.progress, running: st.running };
    renderHistoricalUI(merged);
  } catch (e) { console.error(e); }
}

function renderHistoricalUI(data) {
  const learned = document.getElementById('historical-learned');
  const understood = document.getElementById('historical-understood');
  if (learned) learned.innerHTML = (data.learned || []).map(l => `<li>${l}</li>`).join('') || '<li class="muted">—</li>';
  if (understood) understood.innerHTML = (data.understood || []).map(u => `<li>${u}</li>`).join('') || '<li class="muted">—</li>';

  const periodsEl = document.getElementById('historical-periods');
  if (periodsEl && data.periods) {
    periodsEl.innerHTML = Object.values(data.periods).map(p => `
      <div class="stat-card"><div class="stat-label">${p.label}</div>
        <div class="stat-value sm">${p.bars} شمعة</div>
        <div class="stat-sub">عائد ${p.return_pct}% | ${p.trend}</div></div>`).join('');
  }

  document.getElementById('historical-patterns').innerHTML = (data.patterns || []).map(p => `
    <div class="pattern-card"><strong>${p.name}</strong><p class="muted xs">${p.description}</p>
      <span class="signal-badge neutral">ثقة ${Math.round((p.confidence||0)*100)}%</span></div>`).join('') || '<p class="muted">—</p>';

  document.getElementById('historical-scenarios').innerHTML = (data.scenarios || []).map(s => `
    <div class="pattern-card"><strong>${s.name}</strong><p class="muted xs">${s.description} — ${s.occurrences} مرة</p></div>`).join('') || '<p class="muted">—</p>';

  document.getElementById('historical-relationships').innerHTML = (data.relationships || []).map(r => `
    <div class="pattern-card"><strong>${r.indicator}</strong><p class="muted xs">ارتباط ${r.correlation_with_5bar_return} (${r.strength})</p></div>`).join('') || '<p class="muted">—</p>';

  document.getElementById('historical-opportunities').innerHTML = (data.opportunities || []).map(o => `
    <div class="pattern-card signal-${o.confidence > 0.6 ? 'green' : 'neutral'}"><strong>${o.title}</strong><p class="muted xs">${o.description}</p></div>`).join('') || '<p class="muted">—</p>';

  if (data.report_text) document.getElementById('historical-report').textContent = data.report_text;
  if (data.chart_data?.candles?.length) renderHistoricalChart(data.chart_data.candles);
}

function renderHistoricalChart(candles) {
  const el = document.getElementById('historical-chart');
  if (!el || !candles.length) return;
  const dates = candles.map(c => c.datetime);
  Plotly.newPlot(el, [{
    x: dates, open: candles.map(c => c.open), high: candles.map(c => c.high),
    low: candles.map(c => c.low), close: candles.map(c => c.close),
    type: 'candlestick', increasing: { line: { color: '#22c55e' } }, decreasing: { line: { color: '#ef4444' } },
  }], {
    paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
    font: { color: '#8b9cb3' }, margin: { t: 24, r: 20, b: 48, l: 56 },
    xaxis: { gridcolor: '#2a3340', type: 'category' },
    yaxis: { gridcolor: '#2a3340' },
    dragmode: 'zoom',
  }, { responsive: true, displayModeBar: true });
}

// ─── Model Live Monitor ─────────────────────────────────
async function loadMonitor() {
  try {
    const m = await api('/api/monitor');
    document.getElementById('mon-model-status').textContent = m.model?.status_label || '—';
    document.getElementById('mon-cpu').textContent = m.resources?.cpu_pct + '%';
    document.getElementById('mon-ram').textContent = m.resources?.ram_used_gb + '/' + m.resources?.ram_total_gb + ' GB';
    document.getElementById('mon-gpu').textContent = m.resources?.gpu?.available
      ? m.resources.gpu.utilization_pct + '%' : 'N/A';
    document.getElementById('mon-cpu-bar').style.width = (m.resources?.cpu_pct || 0) + '%';
    document.getElementById('mon-ram-bar').style.width = (m.resources?.ram_pct || 0) + '%';
    document.getElementById('mon-gpu-bar').style.width = (m.resources?.gpu?.utilization_pct || 0) + '%';
    document.getElementById('mon-requests').textContent = m.requests?.active || 0;
    document.getElementById('mon-latency').textContent = (m.requests?.avg_latency_ms || 0) + 'ms';
    document.getElementById('mon-tokens').textContent = m.tokens?.total || 0;
    document.getElementById('mon-kb').textContent = (m.memory?.knowledge_base_kb || 0) + ' KB / ' + (m.memory?.patterns_count || 0) + ' نمط';
    document.getElementById('mon-learning').textContent = m.learning_status || 'idle';
    document.getElementById('mon-kpis').innerHTML = `
      <div class="kpi-mini"><span>متوسط الاستدلال</span><strong>${m.kpis?.avg_inference_ms || 0}ms</strong></div>
      <div class="kpi-mini"><span>إجمالي الاستدعاءات</span><strong>${m.kpis?.total_inferences || 0}</strong></div>`;
    document.getElementById('mon-logs').textContent = (m.logs || []).join('\n') || '(لا سجلات)';
    const pulse = document.getElementById('monitor-pulse');
    if (pulse) pulse.className = 'monitor-pulse ' + (m.model?.status === 'loaded' ? 'active' : '');
  } catch (e) { /* ignore */ }
}

// ─── Positions ──────────────────────────────────────────
async function loadPositions() {
  const el = document.getElementById('positions-table');
  el.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    const data = await api('/api/positions');
    document.getElementById('positions-count').textContent = '(' + data.count + ')';
    const profitEl = document.getElementById('positions-total-profit');
    profitEl.textContent = '$' + fmt(data.total_profit || 0);
    profitEl.className = 'stat-value sm ' + ((data.total_profit||0) >= 0 ? 'positive' : 'negative');

    if (!data.positions.length) {
      el.innerHTML = '<p class="muted" style="padding:1rem">لا توجد صفقات مفتوحة</p>';
      return;
    }
    const cols = ['ticket','symbol','type','volume','price_open','sl','tp','profit','time'];
    el.innerHTML = `<table>
      <thead><tr>${cols.map(c=>`<th>${c}</th>`).join('')}<th>إجراء</th></tr></thead>
      <tbody>${data.positions.map(p=>`<tr>
        ${cols.map(c=>{
          let v = p[c];
          if (c==='type') v = v===0?'BUY':'SELL';
          if (c==='profit') return `<td class="${v>=0?'positive':'negative'}">${v?.toFixed(2)}</td>`;
          return `<td>${v}</td>`;
        }).join('')}
        <td>
          <button class="btn btn-sm btn-secondary" onclick="modifyPosition(${p.ticket}, ${p.sl}, ${p.tp})">تعديل</button>
          <button class="btn btn-sm btn-danger" onclick="closePosition(${p.ticket})">إغلاق</button>
        </td>
      </tr>`).join('')}
      </tbody></table>`;
  } catch (e) { el.innerHTML = '<p class="negative" style="padding:1rem">' + e.message + '</p>'; }
}

async function closePosition(ticket) {
  if (!confirm('إغلاق الصفقة ' + ticket + '؟')) return;
  try {
    const r = await apiRaw('/api/positions/close', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ticket}) });
    if (!r.ok) throw new Error(r.data.message);
    toast('تم إغلاق الصفقة', 'ok');
    loadPositions(); loadStatus();
  } catch (e) { toast(e.message, 'err'); }
}

async function closePositionsFilter(filter) {
  const labels = { all: 'جميع الصفقات', winners: 'الصفقات الرابحة', losers: 'الصفقات الخاسرة' };
  if (!confirm('إغلاق ' + (labels[filter] || filter) + '؟')) return;
  try {
    const r = await apiRaw('/api/positions/close', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filter }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    loadPositions();
    loadStatus();
  } catch (e) { toast(e.message, 'err'); }
}

async function closeAllPositions() {
  return closePositionsFilter('all');
}

async function modifyPosition(ticket, curSl, curTp) {
  const sl = prompt('وقف الخسارة الجديد (SL) — اتركه فارغاً لعدم التغيير:', curSl || '');
  if (sl === null) return;
  const tp = prompt('جني الأرباح الجديد (TP) — اتركه فارغاً لعدم التغيير:', curTp || '');
  if (tp === null) return;
  try {
    const r = await apiRaw('/api/positions/modify', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticket, sl: sl === '' ? null : Number(sl), tp: tp === '' ? null : Number(tp) }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast('تم تعديل الصفقة ' + ticket, 'ok');
    loadPositions();
  } catch (e) { toast(e.message, 'err'); }
}

async function openManualTrade(side) {
  const vol = document.getElementById('mo-volume').value;
  const sl = document.getElementById('mo-sl').value;
  const tp = document.getElementById('mo-tp').value;
  const label = side === 'BUY' ? 'شراء' : 'بيع';
  if (!confirm('فتح صفقة ' + label + ' فعلية على MT5؟')) return;
  try {
    const r = await apiRaw('/api/positions/open', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        side,
        volume: vol === '' ? null : Number(vol),
        sl: sl === '' ? null : Number(sl),
        tp: tp === '' ? null : Number(tp),
      }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast('تم فتح صفقة ' + label + ' (تذكرة ' + r.data.ticket + ')', 'ok');
    document.getElementById('mo-volume').value = '';
    document.getElementById('mo-sl').value = '';
    document.getElementById('mo-tp').value = '';
    loadPositions(); loadStatus();
  } catch (e) { toast(e.message, 'err'); }
}

// ─── Transparency / الشفافية والشرح ─────────────────────
function _kv(label, val) {
  if (val === null || val === undefined || val === '') return '';
  return `<div class="kv-row"><span class="muted">${label}:</span> <strong>${val}</strong></div>`;
}

async function loadTransparency() {
  const elL = document.getElementById('xai-learned');
  const elU = document.getElementById('xai-understood');
  const elW = document.getElementById('xai-why');
  const elQ = document.getElementById('xai-quant');
  try {
    const d = await api('/api/transparency');

    // 1) ماذا تعلّم
    const L = d.what_learned || {};
    const ks = L.knowledge_stats || {};
    let lh = '';
    lh += _kv('إجمالي التحليلات', ks.total_analyses ?? '—');
    lh += _kv('أنماط مكتشفة', ks.patterns_discovered ?? '—');
    lh += _kv('صفقات تعلّم منها', ks.total_trades_learned ?? '—');
    if ((L.recently_learned_rules || []).length) {
      lh += '<div style="margin-top:.6rem"><span class="muted">قواعد تعلّمها مؤخراً:</span><ul>' +
        L.recently_learned_rules.slice(0, 6).map(r => `<li>${r}</li>`).join('') + '</ul></div>';
    }
    if ((L.discovered_patterns || []).length) {
      lh += '<div style="margin-top:.6rem"><span class="muted">أنماط:</span><ul>' +
        L.discovered_patterns.slice(0, 6).map(p =>
          `<li>${p.name} — نجاح ${Math.round((p.success_rate || 0) * 100)}% (${p.occurrences || 0}×)</li>`).join('') + '</ul></div>';
    }
    try {
      const sl = await api('/api/learning/status');
      lh += '<div style="margin-top:.6rem;padding-top:.6rem;border-top:1px solid rgba(255,255,255,.08)">';
      lh += '<strong>🔄 التعلّم الذاتي</strong>';
      lh += _kv('دقّة التوقّعات', Math.round((sl.accuracy || 0) * 100) + '% (' + (sl.resolved || 0) + ' محسوم)');
      lh += _kv('قيد التقييم', sl.unresolved ?? '—');
      lh += '<button class="btn btn-sm btn-secondary" style="margin-top:.4rem" onclick="runSelfLearning()">مراجعة الآن</button>';
      lh += '</div>';
    } catch (_) {}
    elL.innerHTML = lh || '<p class="muted">لا بيانات بعد</p>';

    // 2) ماذا فهم
    const U = d.what_understood || {};
    let uh = '';
    uh += _kv('حالة السوق', U.market_condition);
    uh += _kv('الجلسة', U.session);
    if (U.regime) uh += _kv('نظام السوق', U.regime.regime + ' (Hurst ' + U.regime.hurst + ')');
    if (U.volatility) uh += _kv('التذبذب', U.volatility.vol_regime + ' (نسبة ' + U.volatility.vol_ratio_recent + ')');
    if (U.candles) uh += _kv('قراءة الشموع', (U.candles.bias || '') + ' ' + (U.candles.reading || ''));
    if (U.news_direction) uh += _kv('اتجاه الأخبار', (U.news_direction.label || U.news_direction.direction || '—') + ' (ثقة ' + (U.news_direction.confidence ?? '—') + ')');
    if (U.conditional_probabilities) {
      const cp = U.conditional_probabilities;
      const rows = Object.keys(cp).slice(0, 5).map(k => `<li>${k}: صعود ${Math.round(cp[k].p_up * 100)}% (n=${cp[k].n})</li>`).join('');
      if (rows) uh += '<div style="margin-top:.6rem"><span class="muted">احتمالات شرطية:</span><ul>' + rows + '</ul></div>';
    }
    elU.innerHTML = uh || '<p class="muted">لا بيانات بعد</p>';

    // 3) لماذا القرار
    const W = d.why_decision || {};
    let wh = '';
    wh += _kv('الإشارة النهائية', W.final_signal);
    wh += _kv('الثقة', W.confidence);
    wh += _kv('الاتجاه الكمّي', W.quant_direction);
    if (W.final_probability != null) wh += _kv('الاحتمال المرجّح', Math.round(W.final_probability * 100) + '%');
    if (W.signal_quality) wh += _kv('جودة الإشارة', W.signal_quality.score + '/100 (' + W.signal_quality.grade + ')');
    if ((W.factor_contributions || []).length) {
      wh += '<div style="margin-top:.6rem"><span class="muted">مساهمة كل عامل:</span>';
      wh += W.factor_contributions.map(f => {
        const pct = f.contribution_pct || 0;
        return `<div class="bar-row"><span>${f.factor}</span><div class="bar"><div class="bar-fill" style="width:${pct}%"></div></div><span>${pct}%</span></div>`;
      }).join('');
      wh += '</div>';
    }
    const ff = W.fusion_flags || {};
    const flags = [];
    if (ff.atie_boost) flags.push('تأكيد ATIE');
    if (ff.atie_override) flags.push('تجاوز ATIE');
    if (ff.atie_conflict) flags.push('تعارض ATIE/LLM');
    if (flags.length) wh += _kv('حالة الدمج', flags.join(' · '));
    elW.innerHTML = wh || '<p class="muted">شغّل تحليلاً لعرض أسباب القرار</p>';

    // 4) التحليل الكمّي
    renderQuant(elQ, await api('/api/quant/analysis'));
  } catch (e) {
    [elL, elU, elW, elQ].forEach(el => { if (el) el.innerHTML = '<p class="negative">' + e.message + '</p>'; });
  }
}

async function runSelfLearning() {
  try {
    const r = await apiRaw('/api/learning/review', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok) throw new Error(r.data.message || r.data.error || 'خطأ');
    const d = r.data;
    toast('تعلّم ذاتي: حُسِم ' + (d.resolved || 0) + ' توقّع' + (d.batch_accuracy != null ? ' — دقّة ' + Math.round(d.batch_accuracy * 100) + '%' : ''), 'ok');
    loadTransparency();
  } catch (e) { toast(e.message, 'err'); }
}

function renderQuant(el, q) {
  if (!el) return;
  if (!q || !q.enabled) { el.innerHTML = '<p class="muted">' + ((q && q.reason) || 'لا يوجد تحليل كمّي بعد') + '</p>'; return; }
  let h = '<div class="grid-3" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:.8rem">';
  const b = q.bayesian || {}, mc = q.monte_carlo || {}, rr = q.risk_reward || {}, sq = q.signal_quality || {}, sig = q.significance || {};
  h += `<div class="stat-card"><div class="muted">بايزي — احتمال الصعود</div><div class="stat-value">${Math.round((b.posterior_up || 0.5) * 100)}%</div><div class="muted sm">قبلي ${Math.round((b.prior_up || 0.5) * 100)}%</div></div>`;
  if (mc.enabled) h += `<div class="stat-card"><div class="muted">مونت كارلو</div><div class="stat-value">${Math.round((mc.p_tp_before_sl || 0) * 100)}%</div><div class="muted sm">P(TP قبل SL) · EV ${mc.expected_value_R}R</div></div>`;
  h += `<div class="stat-card"><div class="muted">جودة الإشارة</div><div class="stat-value">${sq.score || '—'}</div><div class="muted sm">${sq.grade || ''}</div></div>`;
  if (rr.available) h += `<div class="stat-card"><div class="muted">Kelly / RR</div><div class="stat-value">${(rr.kelly_fraction*100||0).toFixed(1)}%</div><div class="muted sm">RR ${rr.current_rr} · ${rr.verdict}</div></div>`;
  if (sig.available) h += `<div class="stat-card"><div class="muted">دلالة الأداء</div><div class="stat-value">${Math.round((sig.win_rate||0)*100)}%</div><div class="muted sm">n=${sig.n} · p=${sig.p_value} ${sig.better_than_random ? '✓' : ''}</div></div>`;
  h += '</div>';
  if (q.summary) h += `<p style="margin-top:.8rem">${q.summary}</p>`;
  if (q.regime) h += `<p class="muted sm">${q.regime.tradability}</p>`;
  el.innerHTML = h;
}

// ─── Backtests ──────────────────────────────────────────
async function loadBacktests() {
  const el = document.getElementById('backtests-list');
  el.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    const data = await api('/api/backtests');
    if (!data.results.length) {
      el.innerHTML = '<div class="glass-panel"><p class="muted">لا توجد نتائج — شغّل Backtest من الزر أعلاه</p></div>';
      return;
    }
    el.innerHTML = data.results.map(r => `
      <div class="glass-panel backtest-card">
        <div class="panel-title">${r.filename}
          ${r.html_report ? `<a class="btn btn-xs btn-secondary" href="/api/backtests/reports/${r.html_report}" target="_blank" style="margin-right:.5rem" onclick="event.stopPropagation()">تقرير HTML</a>` : ''}
        </div>
        <div class="grid grid-4" onclick="loadBacktestTrades('${r.filename}')">
          <div><span class="muted xs">نسبة الربح</span><br><strong class="positive">${r['نسبة الربح %']||'—'}</strong></div>
          <div><span class="muted xs">العائد</span><br><strong>${r['العائد الكلي %']||'—'}</strong></div>
          <div><span class="muted xs">Drawdown</span><br><strong class="negative">${r['أقصى تراجع %']||'—'}</strong></div>
          <div><span class="muted xs">الصفقات</span><br><strong>${r['إجمالي الصفقات']||'—'}</strong></div>
        </div>
      </div>`).join('');
  } catch (e) { el.innerHTML = '<p class="negative">' + e.message + '</p>'; }
}

async function loadBacktestTrades(filename) {
  const card = document.getElementById('backtest-trades-card');
  const el = document.getElementById('backtest-trades-table');
  card.style.display = 'block';
  el.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    const data = await api('/api/backtests/' + filename);
    const trades = data.trades || [];
    if (!trades.length) { el.innerHTML = '<p class="muted">لا توجد صفقات</p>'; return; }
    const cols = ['time','signal','confidence','entry','sl','tp','pnl','result'];
    el.innerHTML = `<table><thead><tr>${cols.map(c=>`<th>${c}</th>`).join('')}</tr></thead>
      <tbody>${trades.slice(0,80).map(t=>`<tr>${cols.map(c=>{
        if (c==='pnl') return `<td class="${t[c]>=0?'positive':'negative'}">${t[c]?.toFixed(2)}</td>`;
        if (c==='result') return `<td class="${t[c]==='win'?'positive':'negative'}">${t[c]}</td>`;
        return `<td>${t[c]}</td>`;
      }).join('')}</tr>`).join('')}</tbody></table>`;
  } catch (e) { el.innerHTML = '<p class="negative">' + e.message + '</p>'; }
}

async function runBacktest(walkForward = false) {
  const btn = walkForward ? document.getElementById('btn-run-walkforward') : document.getElementById('btn-run-backtest');
  btn.disabled = true;
  try {
    const r = await apiRaw('/api/backtests/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ walk_forward: !!walkForward }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    document.getElementById('backtest-progress-panel').style.display = 'block';
    pollBacktest();
  } catch (e) { toast(e.message, 'err'); }
  finally { btn.disabled = false; }
}

function updateBacktestProgress(job) {
  if (!job) return;
  const panel = document.getElementById('backtest-progress-panel');
  if (job.running || job.progress > 0) panel.style.display = 'block';
  document.getElementById('backtest-progress-fill').style.width = (job.progress || 0) + '%';
  document.getElementById('backtest-progress-msg').textContent = job.message || '—';
  if (job.error) document.getElementById('backtest-progress-msg').textContent = 'خطأ: ' + job.error;
  if (!job.running && job.progress === 100) {
    toast('اكتمل Backtest', 'ok');
    loadBacktests();
  }
}

async function pollBacktest() {
  try {
    const job = await api('/api/backtests/status');
    updateBacktestProgress(job);
    if (job.running) setTimeout(pollBacktest, 2000);
  } catch (e) { /* ignore */ }
}

// ─── Trading Bot ────────────────────────────────────────
function updateBotUI(bot) {
  if (!bot) return;
  const card = document.getElementById('bot-status-card');
  const dot = card.querySelector('.bot-status-dot');
  const label = document.getElementById('bot-status-label');
  const mode = document.getElementById('bot-status-mode');
  const errEl = document.getElementById('bot-error');

  if (bot.running) {
    dot.className = 'bot-status-dot running';
    label.textContent = 'يعمل';
    mode.textContent = 'الوضع: ' + (bot.mode === 'live' ? 'حقيقي ⚠️' : 'تجريبي (Demo)');
  } else {
    dot.className = 'bot-status-dot stopped';
    label.textContent = 'متوقف';
    mode.textContent = '—';
  }
  document.getElementById('bot-cycles').textContent = bot.cycles || 0;
  document.getElementById('bot-last-cycle').textContent = bot.last_cycle_at ? new Date(bot.last_cycle_at).toLocaleTimeString('ar') : '—';
  document.getElementById('bot-last-signal').textContent = bot.last_signal?.signal || '—';

  const tradeResEl = document.getElementById('bot-trade-result');
  if (tradeResEl) {
    const tr = bot.last_trade_result;
    if (tr && bot.last_signal?.signal && bot.last_signal.signal !== 'HOLD') {
      tradeResEl.style.display = 'block';
      if (tr.success) {
        tradeResEl.className = 'form-status show ok';
        tradeResEl.textContent = tr.dry_run
          ? `آخر تنفيذ تجريبي: ${tr.signal?.signal || ''} — تذكرة ${tr.ticket || '—'}`
          : `آخر تنفيذ: ${tr.signal?.signal || ''} — تذكرة ${tr.ticket || '—'}`;
      } else {
        tradeResEl.className = 'form-status show err';
        tradeResEl.textContent = `تجاهل الإشارة: ${tr.reason || '—'}`;
      }
    } else {
      tradeResEl.style.display = 'none';
    }
  }

  if (bot.last_error) {
    errEl.style.display = 'block';
    errEl.textContent = bot.last_error;
  } else {
    errEl.style.display = 'none';
  }

  updateAutoTradeToggle(bot.running, bot.mode);
}

function updateAutoTradeToggle(running, mode) {
  const btns = [
    document.getElementById('btn-toggle-auto-trade'),
    document.getElementById('btn-toggle-auto-trade-tab'),
  ];
  btns.forEach(btn => {
    if (!btn) return;
    btn.dataset.running = running ? 'true' : 'false';
    if (running) {
      btn.textContent = 'تعطيل التداول الآلي';
      btn.className = 'btn btn-toggle btn-toggle-on';
    } else {
      btn.textContent = 'تفعيل التداول الآلي';
      btn.className = 'btn btn-toggle btn-toggle-off';
    }
  });
}

async function toggleAutoTrade() {
  const btn = document.getElementById('btn-toggle-auto-trade');
  const running = btn?.dataset.running === 'true';
  btn.disabled = true;
  if (document.getElementById('btn-toggle-auto-trade-tab')) {
    document.getElementById('btn-toggle-auto-trade-tab').disabled = true;
  }
  try {
    if (running) {
      await stopBot();
    } else {
      await startBot('demo');
    }
  } finally {
    btn.disabled = false;
    if (document.getElementById('btn-toggle-auto-trade-tab')) {
      document.getElementById('btn-toggle-auto-trade-tab').disabled = false;
    }
  }
}

async function loadTradingStatus() {
  try {
    const bot = await api('/api/trading/status');
    updateBotUI(bot);
  } catch (e) { /* ignore */ }
}

async function startBot(mode) {
  if (mode === 'live' && !confirm('⚠️ أنت على وشك تشغيل التداول الحقيقي. هل أنت متأكد؟')) return;
  try {
    const body = { mode, confirm: mode === 'live' };
    const r = await apiRaw('/api/trading/start', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    loadStatus(); loadTradingStatus();
  } catch (e) { toast(e.message, 'err'); }
}

async function stopBot() {
  try {
    const r = await api('/api/trading/stop', { method:'POST' });
    toast(r.message, 'ok');
    loadStatus(); loadTradingStatus();
  } catch (e) { toast(e.message, 'err'); }
}

// ─── Config ─────────────────────────────────────────────
async function loadConfig() {
  try {
    configRaw = await api('/api/config');
    document.getElementById('config-editor').value = JSON.stringify(configRaw, null, 2);
  } catch (e) { document.getElementById('config-editor').value = e.message; }
}

async function saveConfig() {
  const el = document.getElementById('config-save-status');
  try {
    const parsed = JSON.parse(document.getElementById('config-editor').value);
    const r = await apiRaw('/api/config', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(parsed) });
    if (!r.ok) throw new Error(r.data.message);
    el.className = 'form-status show ok';
    el.textContent = r.data.message;
    toast('تم حفظ الإعدادات', 'ok');
    configRaw = parsed;
  } catch (e) {
    el.className = 'form-status show err';
    el.textContent = e.message;
    toast(e.message, 'err');
  }
}

// ─── System Health ──────────────────────────────────────
async function loadSystemHealth() {
  const grid = document.getElementById('system-health-grid');
  grid.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    const data = await api('/api/system/health');
    grid.innerHTML = data.checks.map(c => `
      <div class="health-card ${c.status}">
        <h4>${c.title}</h4>
        <p>${c.detail}</p>
      </div>`).join('');
  } catch (e) { grid.innerHTML = '<p class="negative">' + e.message + '</p>'; }
}

async function loadProject() {
  try {
    const data = await api('/api/project');
    document.getElementById('modules-list').innerHTML = data.modules.map(m => `
      <div class="module-item">
        <span class="dot ${m.exists?'ok':'err'}"></span>
        <span class="module-layer">${m.layer}</span>
        <span class="module-file">${m.file}</span>
        <span class="module-desc">${m.desc}</span>
      </div>`).join('');
  } catch (e) { document.getElementById('modules-list').innerHTML = '<p>' + e.message + '</p>'; }
}

// ─── Logs ───────────────────────────────────────────────
async function loadLogs(type) {
  const el = document.getElementById('log-viewer');
  el.textContent = 'جاري التحميل...';
  try {
    const data = await api('/api/logs?type=' + type);
    el.textContent = data.lines.length ? data.lines.join('') : '(السجل فارغ)';
    el.scrollTop = el.scrollHeight;
  } catch (e) { el.textContent = e.message; }
}

// ─── Connect MT5 ────────────────────────────────────────
async function connectMT5() {
  const btn = document.getElementById('btn-connect');
  btn.disabled = true; btn.textContent = 'جاري الاتصال...';
  try {
    const res = await api('/api/connect', { method:'POST' });
    toast(res.message, 'ok');
    await loadStatus(true);
    await loadMarket();
    startLiveFeeds();
  } catch (e) { toast('فشل: ' + e.message, 'err'); }
  finally { btn.disabled = false; btn.textContent = 'اتصال MT5'; }
}

// ─── MT5 Drawer ─────────────────────────────────────────
const mt5Drawer = document.getElementById('mt5-drawer');
const mt5Overlay = document.getElementById('mt5-drawer-overlay');
const mt5FormStatus = document.getElementById('mt5-form-status');

function showMt5Status(msg, type='info') {
  if (!mt5FormStatus) { toast(msg, type === 'err' ? 'err' : 'info'); return; }
  mt5FormStatus.textContent = msg;
  mt5FormStatus.className = 'form-status show ' + type;
}

function openMt5Drawer() {
  if (!mt5Drawer || !mt5Overlay) {
    toast('تعذر فتح نافذة الإعدادات', 'err');
    return;
  }
  mt5Drawer.classList.add('open');
  mt5Overlay.classList.add('open');
  mt5Drawer.setAttribute('aria-hidden', 'false');
  document.body.style.overflow = 'hidden';
  loadMt5Settings();
  setTimeout(() => {
    const login = document.getElementById('mt5-login');
    if (login) login.focus();
  }, 200);
}

function setMt5PasswordUi(saved) {
  const savedEl = document.getElementById('mt5-password-saved');
  const inputWrap = document.getElementById('mt5-password-input-wrap');
  const hint = document.getElementById('mt5-password-hint');
  const pwd = document.getElementById('mt5-password');
  if (!savedEl || !inputWrap) return;
  if (saved) {
    savedEl.classList.remove('hidden');
    inputWrap.style.display = 'none';
    if (hint) hint.textContent = 'لن تحتاج لإدخالها في كل مرة — اضغط «تغيير» فقط عند تعديلها';
    if (pwd) pwd.value = '';
  } else {
    savedEl.classList.add('hidden');
    inputWrap.style.display = '';
    if (hint) hint.textContent = 'أدخل كلمة مرور الحساب';
  }
}

function showMt5PasswordInput() {
  setMt5PasswordUi(false);
  const pwd = document.getElementById('mt5-password');
  if (pwd) pwd.focus();
}

function closeMt5Drawer() {
  if (!mt5Drawer || !mt5Overlay) return;
  mt5Drawer.classList.remove('open');
  mt5Overlay.classList.remove('open');
  mt5Drawer.setAttribute('aria-hidden', 'true');
  document.body.style.overflow = '';
  if (mt5FormStatus) mt5FormStatus.className = 'form-status';
}

function togglePasswordVisibility() {
  const input = document.getElementById('mt5-password');
  const btn = document.getElementById('btn-toggle-password');
  if (!input) return;
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  if (btn) btn.textContent = show ? '🙈' : '👁';
}

async function loadMt5Settings() {
  try {
    const s = await api('/api/mt5/settings');
    document.getElementById('mt5-login').value = s.login || '';
    document.getElementById('mt5-server').value = s.server || '';
    document.getElementById('mt5-symbol').value = s.symbol || 'XAUUSD';
    const tfEl = document.getElementById('mt5-timeframe');
    if (tfEl && s.timeframe) tfEl.value = s.timeframe;
    document.getElementById('mt5-password').value = '';
    setMt5PasswordUi(!!s.password_saved);
  } catch (e) { showMt5Status(e.message, 'err'); }
}

function getMt5FormData() {
  return {
    login: document.getElementById('mt5-login').value.trim(),
    server: document.getElementById('mt5-server').value.trim(),
    symbol: document.getElementById('mt5-symbol').value.trim().toUpperCase(),
    timeframe: document.getElementById('mt5-timeframe')?.value || 'H1',
    password: document.getElementById('mt5-password').value,
  };
}

async function saveMt5Settings() {
  const btn = document.getElementById('btn-mt5-save');
  if (!btn) return;
  const data = getMt5FormData();
  if (!data.login) { showMt5Status('رقم الحساب مطلوب', 'err'); return; }
  if (!data.server) { showMt5Status('اسم السيرفر مطلوب', 'err'); return; }
  if (!data.symbol) { showMt5Status('رمز التداول مطلوب', 'err'); return; }
  btn.disabled = true;
  try {
    const r = await apiRaw('/api/mt5/settings', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(data) });
    if (!r.ok) throw new Error(r.data.message);
    showMt5Status(r.data.message, 'ok');
    toast(r.data.message, 'ok');
    overviewChartTf = data.timeframe;
    setChartTfActive(overviewChartTf);
    await loadConfig();
    await loadStatus();
    setTimeout(closeMt5Drawer, 800);
  } catch (e) { showMt5Status(e.message, 'err'); toast(e.message, 'err'); }
  finally { btn.disabled = false; }
}

async function testMt5Connection() {
  const btn = document.getElementById('btn-mt5-test');
  btn.disabled = true;
  showMt5Status('جاري التحقق...', 'info');
  try {
    const r = await apiRaw('/api/mt5/test', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(getMt5FormData()) });
    if (!r.ok) throw new Error(r.data.message);
    const acc = r.data.account;
    const symInfo = r.data.symbol_valid
      ? ` | الرمز ${r.data.symbol} متاح`
      : ` | ${r.data.symbol_message || ''}`;
    showMt5Status(`${r.data.message} — ${acc.login} | $${fmt(acc.balance)}${symInfo}`, r.data.symbol_valid === false ? 'err' : 'ok');
    await loadStatus(); await loadMarket();
  } catch (e) { showMt5Status(e.message, 'err'); }
  finally { btn.disabled = false; }
}

// ─── Init ───────────────────────────────────────────────
function bindClick(id, handler) {
  const el = document.getElementById(id);
  if (el) el.addEventListener('click', handler);
  else console.warn('عنصر غير موجود:', id);
}

async function loadOverviewEquity() {
  try {
    const data = await api('/api/performance/report');
    const eq = data.equity_curve || [];
    const el = document.getElementById('overview-equity-chart');
    if (!el) return;

    let noteEl = document.getElementById('overview-equity-note');
    if (!noteEl) {
      noteEl = document.createElement('p');
      noteEl.id = 'overview-equity-note';
      noteEl.className = 'muted xs';
      noteEl.style.marginTop = '.35rem';
      el.parentNode.appendChild(noteEl);
    }
    noteEl.textContent = data.equity_note || '';

    if (typeof Plotly === 'undefined') {
      el.innerHTML = '<p class="muted xs">تعذّر تحميل مكتبة الرسم</p>';
      return;
    }

    const y = eq.length ? eq : [0, 0];
    Plotly.newPlot(el, [{ y, type: 'scatter', fill: 'tozeroy', line: { color: '#3b82f6', width: 1.5 } }],
      { paper_bgcolor: 'transparent', plot_bgcolor: 'transparent', font: { color: '#94a3b8', size: 10 },
        margin: { t: 10, b: 30, l: 40, r: 10 }, xaxis: { showgrid: false }, yaxis: { gridcolor: '#1e293b' },
        annotations: eq.length ? [] : [{
          text: 'لا توجد صفقات مغلقة بعد', showarrow: false,
          font: { color: '#64748b', size: 11 }, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5,
        }] },
      { displayModeBar: false });
  } catch (e) {
    const el = document.getElementById('overview-equity-chart');
    if (el) el.innerHTML = '<p class="muted xs">تعذّر تحميل منحنى الأداء</p>';
  }
}

// ─── Performance & Memory ───────────────────────────────
async function loadPerformance() {
  const statsEl = document.getElementById('perf-stats-row');
  const tradesEl = document.getElementById('perf-trades-table');
  try {
    const data = await api('/api/performance/report');
    const st = data.stats || {};
    const sessWr = data.session_win_rates || st.session_win_rates || {};
    const bestSess = Object.entries(sessWr).sort((a, b) => b[1] - a[1])[0];
    statsEl.innerHTML = `
      <div class="stat-card"><div class="stat-label">Win Rate</div><div class="stat-value">${(st.win_rate||0).toFixed(1)}%</div></div>
      <div class="stat-card"><div class="stat-label">Profit Factor</div><div class="stat-value">${st.profit_factor||0}</div></div>
      <div class="stat-card"><div class="stat-label">صفقات</div><div class="stat-value">${st.total_trades||0}</div></div>
      <div class="stat-card"><div class="stat-label">أفضل جلسة</div><div class="stat-value sm">${bestSess ? bestSess[0] + ' ' + bestSess[1] + '%' : '—'}</div></div>`;
    const eq = data.equity_curve || [];
    if (typeof Plotly !== 'undefined') {
      const y = eq.length ? eq : [0, 0];
      Plotly.newPlot('equity-chart', [{ y, type: 'scatter', fill: 'tozeroy', line: { color: '#22c55e' } }],
        { paper_bgcolor: 'transparent', plot_bgcolor: 'transparent', font: { color: '#94a3b8' }, margin: { t: 20 } });
    }
    const hist = data.profit_histogram || {};
    const histLabels = Object.keys(hist);
    const histVals = Object.values(hist);
    if (histLabels.length && typeof Plotly !== 'undefined') {
      Plotly.newPlot('profit-histogram', [{
        x: histLabels, y: histVals, type: 'bar',
        marker: { color: histLabels.map((_, i) => i < 3 ? '#ef4444' : '#22c55e') },
      }], { paper_bgcolor: 'transparent', plot_bgcolor: 'transparent', font: { color: '#94a3b8' }, margin: { t: 20 } });
    }
    const sessLabels = Object.keys(sessWr);
    const sessVals = Object.values(sessWr);
    if (sessLabels.length && typeof Plotly !== 'undefined') {
      Plotly.newPlot('session-win-chart', [{
        x: sessLabels, y: sessVals, type: 'bar', marker: { color: '#a78bfa' },
      }], { paper_bgcolor: 'transparent', plot_bgcolor: 'transparent', font: { color: '#94a3b8' }, margin: { t: 20 } });
    }
    const hourHist = data.hour_histogram || {};
    const hours = Object.keys(hourHist).map(Number).sort((a, b) => a - b);
    if (hours.length && typeof Plotly !== 'undefined') {
      Plotly.newPlot('hour-win-chart', [{
        x: hours.map(h => h + ':00'), y: hours.map(h => hourHist[h] ?? hourHist[String(h)] ?? 0), type: 'bar', marker: { color: '#3b82f6' },
      }], { paper_bgcolor: 'transparent', plot_bgcolor: 'transparent', font: { color: '#94a3b8' }, margin: { t: 20 } });
    }
    const trades = data.recent_trades || [];
    tradesEl.innerHTML = trades.length ? `<table><tr><th>الوقت</th><th>إشارة</th><th>النتيجة</th><th>الربح</th></tr>
      ${trades.map(t => `<tr><td>${(t.timestamp||'').slice(0,16)}</td><td>${t.signal}</td><td>${t.outcome}</td><td>${(t.profit_money||0).toFixed(2)}</td></tr>`).join('')}</table>`
      : '<p class="muted">لا توجد صفقات مسجّلة بعد</p>';
  } catch (e) {
    statsEl.innerHTML = '<p class="negative">' + e.message + '</p>';
  }
}

async function loadMemory() {
  try {
    const [overview, tg] = await Promise.all([
      api('/api/memory/overview?limit=30'),
      api('/api/config/telegram'),
    ]);
    renderMemoryBarStats(overview);

    const tm = overview.trade_memory || {};
    const ak = overview.adaptive_knowledge || {};
    const akStatus = ak.status || {};
    const akStats = akStatus.stats || {};

    const lessonsEl = document.getElementById('memory-lessons');
    if (lessonsEl) lessonsEl.textContent = tm.lessons || 'لا توجد دروس بعد — تُستخرج تلقائياً بعد إغلاق الصفقات';

    const learnEl = document.getElementById('memory-learning-status');
    if (learnEl) {
      const weights = akStatus.layer_weights || {};
      learnEl.innerHTML = `
        <div class="atie-card"><div class="atie-card-label">الحالة</div><div class="atie-card-value xs">${akStats.total_analyses ? 'نشط' : 'في الانتظار'}</div></div>
        <div class="atie-card"><div class="atie-card-label">توقعات متتبَّعة</div><div class="atie-card-value">${akStatus.predictions_tracked || 0}</div></div>
        <div class="atie-card"><div class="atie-card-label">علاقات سلوكية</div><div class="atie-card-value">${akStatus.behavioral_relations || 0}</div></div>
        <div class="atie-card"><div class="atie-card-label">علاقات إحصائية</div><div class="atie-card-value">${akStatus.statistical_relations || 0}</div></div>
        ${Object.entries(weights).map(([k, v]) =>
          `<div class="atie-card"><div class="atie-card-label">${k}</div><div class="atie-card-value">${(v * 100).toFixed(0)}%</div></div>`
        ).join('')}`;
    }

    const patterns = ak.patterns || [];
    const patEl = document.getElementById('memory-patterns');
    if (patEl) {
      patEl.innerHTML = patterns.length ? patterns.map(p => `
        <div class="atie-pattern-row">
          <div class="pattern-name">${p.name} <span class="${p.is_known ? 'atie-pattern-known' : 'atie-pattern-discovered'}">(${p.is_known ? 'معروف' : 'مكتشف'})</span></div>
          <div class="pattern-meta">${p.direction || '—'} | ثقة ${((p.confidence || 0) * 100).toFixed(0)}% | ${p.occurrences || 1}x | نجاح ${((p.success_rate || 0) * 100).toFixed(0)}%</div>
        </div>`).join('') : '<p class="muted xs">لا أنماط بعد — شغّل تحليلاً من صفحة تحليل السوق</p>';
    }

    const rules = ak.rules || [];
    const rulesEl = document.getElementById('memory-rules');
    if (rulesEl) {
      rulesEl.innerHTML = rules.length ? rules.map(r =>
        `<div class="reasoning-item"><strong>${r.rule}</strong><p class="muted xs">مصدر: ${r.source || '—'} | ثقة ${((r.confidence || 0) * 100).toFixed(0)}%</p></div>`
      ).join('') : '<p class="muted xs">لا قواعد بعد — تُنشأ بعد إغلاق الصفقات وتأكيد الأنماط</p>';
    }

    const openTrades = tm.open_trades || [];
    const openEl = document.getElementById('memory-open-trades');
    if (openEl) {
      openEl.innerHTML = openTrades.length
        ? `<table><tr><th>Ticket</th><th>إشارة</th><th>دخول</th><th>SL</th><th>جلسة</th></tr>
          ${openTrades.map(t => `<tr><td>${t.ticket}</td><td>${t.signal}</td><td>${(t.entry_price||0).toFixed(2)}</td><td>${(t.sl||0).toFixed(2)}</td><td>${t.session||'—'}</td></tr>`).join('')}</table>`
        : '<p class="muted xs">لا صفقات مفتوحة مسجّلة — تُسجَّل عند فتح صفقة عبر البوت</p>';
    }

    document.getElementById('tg-enabled').checked = !!tg.enabled;
    document.getElementById('tg-chat').value = tg.telegram_chat_id || '';
    const list = tm.trades || [];
    document.getElementById('memory-trades-table').innerHTML = list.length
      ? `<table><tr><th>Ticket</th><th>إشارة</th><th>نتيجة</th><th>جلسة</th><th>ربح</th></tr>
        ${list.map(t => `<tr><td>${t.ticket}</td><td>${t.signal}</td><td>${t.outcome}</td><td>${t.session||'—'}</td><td>${(t.profit_money||0).toFixed(2)}</td></tr>`).join('')}</table>`
      : '<p class="muted">لا صفقات مغلقة بعد — ستُملأ تلقائياً عند إغلاق الصفقات عبر التداول الآلي</p>';
  } catch (e) {
    const barEl = document.getElementById('memory-bar-stats');
    if (barEl) barEl.innerHTML = `<span class="muted xs">${e.message}</span>`;
    toast('فشل تحميل الذاكرة: ' + e.message, 'err');
  }
}

function renderMemoryBarStats(overview) {
  const barEl = document.getElementById('memory-bar-stats');
  if (!barEl) return;

  const tm = overview.trade_memory || {};
  const ak = overview.adaptive_knowledge || {};
  const akStatus = ak.status || {};
  const akStats = akStatus.stats || {};
  const tmStats = tm.stats || {};
  const lastUpdate = (akStats.last_update || '—').slice(0, 16).replace('T', ' ');
  const winRate = tmStats.win_rate != null ? tmStats.win_rate.toFixed(1) + '%' : '—';
  const learningState = akStats.total_analyses ? 'نشط' : 'انتظار';

  const items = [
    { lbl: 'تحليلات ATIE', val: akStats.total_analyses || 0 },
    { lbl: 'أنماط مخزّنة', val: akStatus.total_patterns || 0, cls: 'accent-purple' },
    { lbl: 'مُتحقَّق منها', val: akStatus.validated_patterns || 0 },
    { lbl: 'صفقات مغلقة', val: tmStats.total_trades || 0 },
    { lbl: 'Win Rate', val: winRate, cls: 'accent-green' },
    { lbl: 'تعلّم من صفقات', val: akStats.total_trades_learned || 0 },
    { lbl: 'قواعد متعلّمة', val: akStatus.learned_rules || 0 },
    { lbl: 'التعلم الذاتي', val: learningState },
    { lbl: 'آخر تحديث', val: lastUpdate },
  ];

  barEl.innerHTML = items.map(({ lbl, val, cls }) =>
    `<div class="mlb-stat${cls ? ' ' + cls : ''}"><span class="lbl">${lbl}</span><span class="val">${val}</span></div>`
  ).join('');
}

async function loadMemoryBar() {
  const barEl = document.getElementById('memory-bar-stats');
  if (!barEl) return;
  try {
    const overview = await api('/api/memory/overview?limit=5');
    renderMemoryBarStats(overview);
  } catch (e) {
    barEl.innerHTML = `<span class="muted xs">${e.message}</span>`;
  }
}

async function saveTelegram() {
  try {
    await api('/api/config/telegram', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        enabled: document.getElementById('tg-enabled').checked,
        telegram_token: document.getElementById('tg-token').value,
        telegram_chat_id: document.getElementById('tg-chat').value,
      }),
    });
    toast('تم حفظ إعدادات Telegram', 'ok');
  } catch (e) { toast(e.message, 'err'); }
}

// ─── News Intelligence Sidebar (دائمة — إظهار/إخفاء) ─────
const NEWS_PANEL_STORAGE_KEY = 'newsPanelVisible';
let newsPolling = null;
let lastNewsStatus = null;

function updateNewsRunBadge(st = lastNewsStatus) {
  if (st) lastNewsStatus = st;
  const badge = document.getElementById('badge-news-run');
  if (!badge || !st) return;

  const active = !!st.scheduler_active;
  const busy = !!st.running;
  const hasError = !!st.error && !busy;

  if (busy) {
    badge.textContent = 'News: ●';
    badge.className = 'badge badge-click ok';
    badge.title = 'تحليل الأخبار قيد التشغيل — انقر لإيقاف المجدول';
    badge.dataset.active = active ? 'true' : 'false';
  } else if (active && hasError) {
    badge.textContent = 'News: ✗';
    badge.className = 'badge badge-click err';
    badge.title = `خطأ: ${st.error} — انقر لإيقاف المجدول`;
    badge.dataset.active = 'true';
  } else if (active) {
    badge.textContent = 'News: ✓';
    badge.className = 'badge badge-click ok';
    badge.title = 'التحليل الدوري نشط — انقر لإيقافه';
    badge.dataset.active = 'true';
  } else {
    badge.textContent = 'News: off';
    badge.className = 'badge badge-click err';
    badge.title = 'تحليل الأخبار لا يعمل — انقر لتشغيل التحليل الدوري';
    badge.dataset.active = 'false';
  }
}

async function handleNewsRunBadgeClick() {
  const active = document.getElementById('badge-news-run')?.dataset.active === 'true';
  try {
    const endpoint = active ? '/api/news/scheduler/stop' : '/api/news/scheduler/start';
    const res = await api(endpoint, { method: 'POST' });
    toast(res.message, res.success ? 'ok' : 'err');
    await loadNewsPanel(false);
  } catch (e) {
    toast(e.message, 'err');
  }
}

function isNewsPanelVisible() {
  const shell = document.getElementById('app-shell');
  return shell ? !shell.classList.contains('news-panel-collapsed') : true;
}

function updateNewsToggleButton(visible) {
  const btn = document.getElementById('btn-news-panel');
  if (!btn) return;
  btn.dataset.visible = visible ? 'true' : 'false';
  btn.textContent = visible ? 'إخفاء الأخبار' : 'إظهار الأخبار';
  btn.title = visible ? 'إخفاء لوحة الأخبار' : 'إظهار لوحة الأخبار';
}

function setNewsPanelVisible(visible, persist = true) {
  const shell = document.getElementById('app-shell');
  if (!shell) return;
  shell.classList.toggle('news-panel-collapsed', !visible);
  updateNewsToggleButton(visible);
  if (persist) {
    try { localStorage.setItem(NEWS_PANEL_STORAGE_KEY, visible ? '1' : '0'); } catch (_) { /* ignore */ }
  }
  if (visible) loadNewsPanel(false);
  setTimeout(resizeChart, 120);
}

function toggleNewsPanel() {
  setNewsPanelVisible(!isNewsPanelVisible());
}

function hideNewsPanel() {
  setNewsPanelVisible(false);
}

function restoreNewsPanelPreference() {
  let visible = true;
  try {
    const stored = localStorage.getItem(NEWS_PANEL_STORAGE_KEY);
    if (stored === '0') visible = false;
  } catch (_) { /* ignore */ }
  setNewsPanelVisible(visible, false);
}

function renderNewsAnalysis(st) {
  const card = document.getElementById('news-prediction-card');
  const analysis = st.analysis;
  const dirEl = document.getElementById('news-direction');
  const labelEl = document.getElementById('news-direction-label');
  const confEl = document.getElementById('news-confidence');
  const horizonEl = document.getElementById('news-horizon');
  const priceEl = document.getElementById('news-gold-price');
  const summaryEl = document.getElementById('news-summary');
  const progressWrap = document.getElementById('news-progress-wrap');
  const progressFill = document.getElementById('news-progress-fill');
  const progressLabel = document.getElementById('news-progress-label');

  card?.classList.remove('direction-up', 'direction-down', 'direction-neutral');

  if (st.running) {
    progressWrap.style.display = 'block';
    progressFill.style.width = `${st.progress || 0}%`;
    progressLabel.textContent = st.current_stage || 'جاري التحليل...';
    dirEl.textContent = '⏳';
    labelEl.textContent = 'جاري تحليل الأخبار...';
    return;
  }
  progressWrap.style.display = 'none';

  if (!analysis) {
    dirEl.textContent = '—';
    labelEl.textContent = 'في انتظار التحليل...';
    confEl.textContent = '—';
    priceEl.textContent = st.gold_price ? fmt(st.gold_price) : '—';
    summaryEl.textContent = st.error || 'اضغط «تحليل الآن» أو انتظر التحليل الدوري.';
    return;
  }

  const dir = analysis.direction || 'NEUTRAL';
  const icon = analysis.direction_icon || (dir === 'UP' ? '📈' : dir === 'DOWN' ? '📉' : '➡️');
  dirEl.textContent = icon;
  labelEl.textContent = `توقع ${analysis.direction_label || dir} — ${analysis.horizon_hours || 10} ساعات`;
  confEl.textContent = analysis.confidence ?? '—';
  horizonEl.textContent = analysis.horizon_hours || 10;
  priceEl.textContent = analysis.gold_price ? fmt(analysis.gold_price) : '—';
  summaryEl.textContent = analysis.summary || '—';
  card?.classList.add(
    dir === 'UP' ? 'direction-up' : dir === 'DOWN' ? 'direction-down' : 'direction-neutral',
  );

  const factorsEl = document.getElementById('news-key-factors');
  const factors = analysis.key_factors || [];
  factorsEl.innerHTML = factors.length
    ? factors.map(f => `<li>${f}</li>`).join('')
    : '<li class="muted">لا عوامل محددة</li>';

  const impactsEl = document.getElementById('news-impacts-list');
  const impacts = analysis.news_impacts || [];
  impactsEl.innerHTML = impacts.length
    ? impacts.map(i => {
        const imp = (i.impact || '').toLowerCase();
        const cls = imp.includes('إيجاب') || imp.includes('positive') ? 'positive'
          : imp.includes('سلب') || imp.includes('negative') ? 'negative' : 'neutral';
        return `<div class="news-impact-item">
          <strong>${i.headline || '—'}</strong>
          <span class="impact-badge ${cls}">${i.impact || '—'}</span>
          <div class="muted xs">${i.reason || ''}</div>
        </div>`;
      }).join('')
    : '<p class="muted xs">—</p>';
}

function renderNewsSources(sources) {
  const el = document.getElementById('news-sources-list');
  const countEl = document.getElementById('news-sources-count');
  if (!el) return;
  const connected = (sources || []).filter(s => s.connected).length;
  countEl.textContent = `(${connected}/${sources?.length || 0} متصل)`;
  el.innerHTML = (sources || []).map(s => `
    <div class="news-source-row">
      <span>${s.name} <span class="muted xs">${s.category === 'political' ? 'سياسي' : 'اقتصادي'}</span></span>
      <span class="src-status ${s.connected ? 'ok' : 'err'}">${s.connected ? '✓ متصل' : '✗ غير متصل'}</span>
    </div>
  `).join('') || '<p class="muted xs">—</p>';
}

function renderNewsItems(items) {
  const el = document.getElementById('news-items-list');
  if (!el) return;
  el.innerHTML = (items || []).slice(0, 12).map(item => `
    <div class="news-item-row">
      <div>${item.title || '—'}</div>
      <div class="item-meta">${item.source_name || ''} · صلة: ${item.relevance_score ?? '—'}</div>
    </div>
  `).join('') || '<p class="muted xs">لا أخبار</p>';
}

function renderNewsKnowledge(kb) {
  if (!kb) return;
  const st = kb.status || {};
  document.getElementById('news-kb-analyses').textContent = st.total_analyses || 0;
  document.getElementById('news-kb-rules').textContent = st.learned_rules || 0;
  const acc = st.accuracy_rate;
  document.getElementById('news-kb-accuracy').textContent =
    acc > 0 ? `${(acc * 100).toFixed(0)}%` : '—';

  const rulesEl = document.getElementById('news-learned-rules');
  const rules = kb.rules || [];
  rulesEl.innerHTML = rules.length
    ? rules.map(r => `<div class="news-rule-row">${r.rule || '—'} <span class="muted xs">(${r.gold_direction || '—'}, ${((r.confidence || 0) * 100).toFixed(0)}%)</span></div>`).join('')
    : '<p class="muted xs">لم تُبنَ قواعد بعد — ستُضاف تلقائياً مع كل تحليل</p>';

  const predsEl = document.getElementById('news-predictions-list');
  const preds = kb.predictions || [];
  predsEl.innerHTML = preds.length
    ? preds.map(p => {
        let cls = 'pending';
        let badge = '⏳ قيد الانتظار';
        if (p.validated) {
          cls = p.was_correct ? 'correct' : 'wrong';
          badge = p.was_correct ? '✓ صحيح' : '✗ خاطئ';
        }
        const icon = p.direction === 'UP' ? '📈' : p.direction === 'DOWN' ? '📉' : '➡️';
        return `<div class="news-pred-row ${cls}">
          ${icon} ${p.direction} — ثقة ${p.confidence}/10 — ${badge}
          <div class="muted xs">${(p.predicted_at || '').slice(0, 16)}</div>
        </div>`;
      }).join('')
    : '<p class="muted xs">—</p>';
}

async function loadNewsPanel(showToastOnError = true) {
  try {
    const [st, kb] = await Promise.all([
      api('/api/news/status'),
      api('/api/news/knowledge'),
    ]);
    lastNewsStatus = st;
    updateNewsRunBadge(st);
    renderNewsAnalysis(st);
    renderNewsSources(st.sources_status);
    renderNewsItems(st.news_items);
    renderNewsKnowledge(kb);

    const schedEl = document.getElementById('news-scheduler-status');
    const schedBtn = document.getElementById('btn-news-scheduler-toggle');
    const active = st.scheduler_active;
    schedEl.textContent = active
      ? `المجدول: نشط — التالي ${(st.next_run_at || '').slice(11, 16) || '—'}`
      : 'المجدول: متوقف';
    if (schedBtn) {
      schedBtn.dataset.active = active ? 'true' : 'false';
      schedBtn.textContent = active ? 'إيقاف الدوري' : 'تشغيل دوري (10 د)';
      schedBtn.classList.toggle('btn-danger', active);
      schedBtn.classList.toggle('btn-secondary', !active);
    }
    const nextRun = document.getElementById('news-next-run');
    if (nextRun) nextRun.textContent = (st.next_run_at || st.last_run_at || '—').slice(11, 16);
  } catch (e) {
    if (showToastOnError) toast(e.message, 'err');
  }
}

async function runNewsAnalysis() {
  try {
    await api('/api/news/analyze', { method: 'POST' });
    toast('بدأ تحليل الأخبار...', 'info');
    const poll = setInterval(async () => {
      const st = await api('/api/news/status');
      renderNewsAnalysis(st);
      if (!st.running) {
        clearInterval(poll);
        loadNewsPanel(false);
        if (st.analysis) toast(`توقع: ${st.analysis.direction_label} ${st.analysis.direction_icon}`, 'ok');
        else if (st.error) toast(st.error, 'err');
      }
    }, 2000);
  } catch (e) { toast(e.message, 'err'); }
}

async function toggleNewsScheduler() {
  const btn = document.getElementById('btn-news-scheduler-toggle');
  const active = btn?.dataset.active === 'true';
  try {
    const endpoint = active ? '/api/news/scheduler/stop' : '/api/news/scheduler/start';
    const res = await api(endpoint, { method: 'POST' });
    toast(res.message, 'ok');
    loadNewsPanel(false);
  } catch (e) { toast(e.message, 'err'); }
}

function initNewsPanel() {
  restoreNewsPanelPreference();
  bindClick('btn-news-panel', toggleNewsPanel);
  bindClick('news-panel-hide', hideNewsPanel);
  bindClick('btn-news-analyze-now', runNewsAnalysis);
  bindClick('btn-news-scheduler-toggle', toggleNewsScheduler);
  loadNewsPanel(false);
  if (!newsPolling) {
    newsPolling = setInterval(() => loadNewsPanel(false), 15000);
  }
}

bindClick('btn-refresh-intelligence', loadIntelligence);
bindClick('btn-atie-analyze', () => runAtieAnalysis(false));
bindClick('btn-atie-continuous', toggleContinuousAtieAnalysis);
bindClick('btn-connect', connectMT5);
bindClick('btn-connect-bar', connectMT5);
bindClick('btn-mt5-settings-bar', openMt5Drawer);
bindClick('btn-analyze', () => runAnalysis(false));
bindClick('btn-analyze-overview', () => runAnalysis(false));
bindClick('btn-auto-analysis', () => runAnalysis(false));
bindClick('btn-continuous-analysis', toggleContinuousAnalysis);
bindClick('badge-analyze-run', handleAnalyzeRunBadgeClick);
bindClick('badge-atie-run', handleAtieRunBadgeClick);
bindClick('btn-run-historical', runHistoricalAnalysis);
bindClick('btn-refresh-all', async () => { await loadStatus(true); await loadMarket(); });
bindClick('btn-mt5-settings', openMt5Drawer);
bindClick('btn-mt5-drawer-close', closeMt5Drawer);
bindClick('btn-toggle-password', togglePasswordVisibility);
bindClick('btn-change-password', showMt5PasswordInput);
bindClick('btn-mt5-save', saveMt5Settings);
bindClick('btn-mt5-test', testMt5Connection);
bindClick('btn-save-config', saveConfig);
bindClick('btn-run-backtest', () => runBacktest(false));
bindClick('btn-run-walkforward', () => runBacktest(true));
bindClick('btn-toggle-auto-trade', toggleAutoTrade);
bindClick('btn-toggle-auto-trade-tab', toggleAutoTrade);
bindClick('btn-start-live', () => startBot('live'));
bindClick('mlb-details-btn', () => switchToTab('memory'));
bindClick('mlb-title', () => switchToTab('memory'));

function initDashboard() {
  initTabs();
  initAtieTabs();
  initPatternDrawer();
  initNewsPanel();
  initChartTimeframeSelector();
  clearOverviewLayoutStorage();

  const mt5OverlayEl = document.getElementById('mt5-drawer-overlay');
  if (mt5OverlayEl) mt5OverlayEl.addEventListener('click', closeMt5Drawer);
  if (mt5Drawer) mt5Drawer.addEventListener('click', (e) => e.stopPropagation());

  const mt5Form = document.getElementById('mt5-settings-form');
  if (mt5Form) {
    mt5Form.addEventListener('submit', (e) => {
      e.preventDefault();
      saveMt5Settings();
    });
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && mt5Drawer?.classList.contains('open')) closeMt5Drawer();
  });

  loadStatus(true);
  loadConfig();
  loadSystemHealth();
  loadProject();
  loadMarket();
  loadMonitor();
  refreshAnalysisView();
  loadIntelligence();
  loadMemoryBar();
  startLiveFeeds();
  initOpsConsole();

  setInterval(() => loadStatus(), 30000);
  setInterval(() => loadMemoryBar(), 30000);
  setInterval(async () => {
    if (continuousAnalysis || continuousAtieAnalysis || lastAnalyzeStatus?.running) return;
    try {
      const st = await api('/api/analyze/status');
      if (st?.signal || st?.running) {
        lastAnalyzeStatus = st;
        renderLiveDecisionsBar(st);
      }
    } catch (_) {}
  }, 15000);
  setInterval(() => loadMonitor(), 5000);
  setInterval(() => {
    const live = document.getElementById('market-live-toggle');
    if (live?.checked && document.getElementById('tab-market')?.classList.contains('active')) loadMarket(false);
  }, 15000);
  setInterval(() => {
    const tradingTab = document.getElementById('tab-trading');
    if (tradingTab?.classList.contains('active')) loadTradingStatus();
  }, 10000);
  // تحديث تلقائي لجدول الصفقات أثناء فتح التبويب (إصلاح P3)
  setInterval(() => {
    const posTab = document.getElementById('tab-positions');
    if (posTab?.classList.contains('active')) loadPositions();
  }, 7000);
  window.addEventListener('resize', resizeChart);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initDashboard);
} else {
  initDashboard();
}
