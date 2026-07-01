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
const workflowScrollKeys = {};
let lastRenderedAtieReportKey = '';

function setNavRailTip(el, text) {
  if (!el || text == null) return;
  const tip = String(text);
  el.title = tip;
  el.setAttribute('aria-label', tip);
  const tipEl = el.querySelector('.nav-rail-tip');
  if (tipEl) tipEl.textContent = tip;
}

function setNavRailState(el, stateClass, tip) {
  if (!el) return;
  const classes = [el.tagName === 'BUTTON' ? 'nav-rail-btn' : 'nav-rail-status'];
  if (el.id === 'btn-auto-analysis') classes.push('nav-rail-btn-primary');
  if (stateClass) classes.push(...String(stateClass).split(/\s+/).filter(Boolean));
  el.className = classes.join(' ');
  setNavRailTip(el, tip);
}

function atieReportFingerprint(report) {
  if (!report?.enabled) return '';
  return JSON.stringify({
    id: report.prediction_id || '',
    action: report['12_trading_decision']?.action || '',
    conf: report['10_confidence_score']?.overall ?? '',
    headline: report['1_executive_summary']?.headline || '',
  });
}

function scrollWorkflowStageIntoView(stagesEl, currentEl) {
  if (!stagesEl || !currentEl || stagesEl.scrollHeight <= stagesEl.clientHeight) return;
  const elTop = currentEl.offsetTop;
  const elBottom = elTop + currentEl.offsetHeight;
  const viewTop = stagesEl.scrollTop;
  const viewBottom = viewTop + stagesEl.clientHeight;
  if (elTop < viewTop || elBottom > viewBottom) {
    stagesEl.scrollTo({
      top: Math.max(0, elTop - (stagesEl.clientHeight - currentEl.offsetHeight) / 2),
      behavior: 'smooth',
    });
  }
}
let marketLiveInterval = null;
let monitorInterval = null;
let dashboardIntervals = [];
let dashboardShuttingDown = false;
let profitLiveInterval = null;
let chartLiveInterval = null;
let chartOverlays = [];
let chartLiveEnabled = true;
let chartViewport = null;
let overviewChartTf = 'M5';
let overviewChartSymbol = null;

const CHART_BARS_PER_DAY = {
  M1: 1440, M5: 288, M15: 96, M30: 48, H1: 24, H4: 6, D1: 1, W1: 1,
};

/** ألوان وعناوين دعم/مقاومة — حسب المصدر */
const SR_OVERLAY_STYLES = {
  market: {
    name: 'سوق',
    support: { color: '#14b8a6' },
    resistance: { color: '#e879f9' },
  },
  vision: {
    name: 'رؤية',
    support: { color: '#22c55e' },
    resistance: { color: '#ef4444' },
  },
  analysis: {
    name: 'تحليل',
    support: { color: '#3b82f6' },
    resistance: { color: '#f97316' },
  },
};

function chartOverlaysFromApi(data) {
  if (data?.overlays?.length) return data.overlays;
  return [...(data?.market_levels || []), ...(chartOverlays || [])];
}

function syncChartOverlaysFromApi(data) {
  const all = chartOverlaysFromApi(data);
  chartOverlays = all.filter(o => o.source !== 'market');
  return all;
}

function srOverlayLabel(side, sourceName, touches = null) {
  const word = side === 'resistance' ? 'مقاومة' : 'دعم';
  let label = `${word} ${sourceName}`;
  if (touches != null) label += ` (${touches})`;
  return label;
}

const SR_SOURCE_PRICE_SHIFT = { market: 0, analysis: 1, vision: 2 };
const SR_SOURCE_PRICE_SHIFT_PCT = 0.00012;

function adjustSrOverlayPrice(ov) {
  if (ov.type !== 'support' && ov.type !== 'resistance') return ov;
  const shift = SR_SOURCE_PRICE_SHIFT[ov.source] ?? 0;
  if (!shift) return ov;
  const price = +ov.price;
  if (!Number.isFinite(price)) return ov;
  const delta = price * SR_SOURCE_PRICE_SHIFT_PCT * shift;
  const adjusted = ov.type === 'support' ? price - delta : price + delta;
  return { ...ov, price: adjusted };
}

function _srOverlaySide(ov) {
  if (ov.type === 'resistance') return 'resistance';
  if (ov.type === 'support') return 'support';
  const lbl = String(ov.label || '');
  if (/مقاومة|مقاوم/i.test(lbl)) return 'resistance';
  if (/دعم/i.test(lbl)) return 'support';
  const low = lbl.toLowerCase();
  if (low.includes('resist')) return 'resistance';
  if (low.includes('support')) return 'support';
  return 'support';
}

function normalizeChartOverlays(overlays = []) {
  const out = [];
  for (const ov of overlays || []) {
    const side = _srOverlaySide(ov);
    if (!['support', 'resistance'].includes(ov.type) && ov.type !== 'level') {
      out.push(ov);
      continue;
    }
    const source = ov.source || (ov.type === 'level' ? 'market' : 'analysis');
    const srcSty = SR_OVERLAY_STYLES[source] || SR_OVERLAY_STYLES.market;
    const sty = srcSty[side] || srcSty.support;
    const sourceName = ov.source_label || srcSty.name || source;
    const touchMatch = String(ov.label || '').match(/\((\d+)\)/);
    const touches = touchMatch ? +touchMatch[1] : null;
    const label = srOverlayLabel(side, sourceName, touches);
    out.push(adjustSrOverlayPrice({
      ...ov,
      type: side,
      source,
      color: sty.color,
      label,
      source_label: sourceName,
    }));
  }
  return out;
}

function chartBarsForOneDay(tf) {
  const bpd = CHART_BARS_PER_DAY[String(tf || '').toUpperCase()] ?? 24;
  return Math.max(1, Math.ceil(bpd));
}
// علم: تحديث برمجي للمخطط جارٍ — لمنع أحداث Plotly التلقائية من اعتبارها تكبيراً يدوياً
let chartUpdating = false;

// ─── Footer Monitoring Console ─────────────────────────
const OPS_CAT_MAP = { ok: 'signal', err: 'error', info: 'information', warn: 'warning' };
let opsMessages = [];
let opsLastTs = '';
let opsPauseScroll = false;
let opsPollInterval = null;
let opsHistoryOpen = false;

// ─── System Status Bar (فوق Footer Monitoring Console) ───
const SSB_RETRY_COOLDOWN_MS = 30000;
const SSB_POLL_MS = 10000;
let ssbRetryCounts = {};
let ssbRestarting = {};
let ssbLastAttempt = {};
let ssbPollInterval = null;

function _ssbChipClass(svc) {
  if (ssbRestarting[svc.id]) return 'restarting';
  if (!svc.expected) return 'off';
  if (svc.running) return 'ok';
  return 'err';
}

function renderSystemStatusBar(data) {
  const track = document.getElementById('ssb-track');
  const summaryText = document.getElementById('ssb-summary-text');
  const pulse = document.getElementById('ssb-pulse');
  if (!track || !summaryText) return;

  const services = data?.services || [];
  const stopped = services.filter(s => s.expected && !s.running);

  if (!services.length) {
    summaryText.textContent = 'جاري فحص النظام...';
    if (pulse) pulse.className = 'ssb-pulse';
    track.innerHTML = '';
    return;
  }

  if (stopped.length === 0) {
    summaryText.textContent = 'النظام سليم — جميع الخدمات تعمل';
    if (pulse) pulse.className = 'ssb-pulse ok';
  } else {
    summaryText.textContent = `${stopped.length} خدمة متوقفة — إعادة تشغيل تلقائي`;
    if (pulse) pulse.className = 'ssb-pulse err';
  }

  track.innerHTML = services.map(svc => {
    const cls = _ssbChipClass(svc);
    const retries = ssbRetryCounts[svc.id] || 0;
    let retryHtml = '';
    if (svc.expected && !svc.running && retries > 0) {
      retryHtml = `<span class="ssb-retry" title="محاولات إعادة التشغيل">↻${retries}</span>`;
    } else if (ssbRestarting[svc.id]) {
      retryHtml = `<span class="ssb-retry">↻…</span>`;
    }
    const title = `${svc.detail || ''}${retries ? ` | محاولات: ${retries}` : ''}`;
    return `<span class="ssb-chip ${cls}" role="listitem" title="${title.replace(/"/g, '&quot;')}">
      <span class="ssb-dot"></span>
      <span class="ssb-label">${svc.label}</span>
      ${retryHtml}
    </span>`;
  }).join('');
}

async function autoRestartStoppedServices(services) {
  const now = Date.now();
  for (const svc of services) {
    if (!svc.expected || svc.running || !svc.restartable) continue;
    if (ssbRestarting[svc.id]) continue;
    const last = ssbLastAttempt[svc.id] || 0;
    if (now - last < SSB_RETRY_COOLDOWN_MS) continue;

    ssbRestarting[svc.id] = true;
    ssbLastAttempt[svc.id] = now;
    const attempt = (ssbRetryCounts[svc.id] || 0) + 1;
    ssbRetryCounts[svc.id] = attempt;
    renderSystemStatusBar({ services });

    try {
      const res = await apiRaw('/api/system/services/restart', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ service: svc.id }),
      });
      const body = await res.json().catch(() => ({}));
      if (body.success) {
        opsLogClient(
          `إعادة تشغيل تلقائي: ${svc.label} — نجح (محاولة ${attempt})`,
          'system',
          'status-bar',
          body.message || '',
        );
        if (body.services) renderSystemStatusBar({ services: body.services });
      } else {
        opsLogClient(
          `إعادة تشغيل تلقائي: ${svc.label} — فشل (محاولة ${attempt})`,
          'warning',
          'status-bar',
          body.message || '',
        );
      }
    } catch (e) {
      opsLogClient(
        `إعادة تشغيل تلقائي: ${svc.label} — خطأ (محاولة ${attempt})`,
        'error',
        'status-bar',
        e.message || '',
      );
    } finally {
      delete ssbRestarting[svc.id];
    }
  }
}

async function fetchRuntimeServices() {
  const res = await fetch('/api/system/services', { credentials: 'same-origin' });
  if (res.ok) return res.json();
  if (res.status === 404) {
    const st = await api('/api/status');
    if (st?.runtime_services?.services?.length) return st.runtime_services;
  }
  let data = {};
  try { data = await res.json(); } catch (_) {}
  throw new Error(data.error || data.message || res.statusText || `HTTP ${res.status}`);
}

async function pollSystemStatusBar() {
  const summaryText = document.getElementById('ssb-summary-text');
  const pulse = document.getElementById('ssb-pulse');
  try {
    const data = await fetchRuntimeServices();
    const services = data.services || [];
    services.forEach(svc => {
      if (svc.running && ssbRetryCounts[svc.id]) {
        delete ssbRetryCounts[svc.id];
        delete ssbLastAttempt[svc.id];
      }
    });
    renderSystemStatusBar(data);
    await autoRestartStoppedServices(services);
  } catch (e) {
    if (summaryText) {
      summaryText.textContent = e?.message?.includes('404')
        ? 'الخادم يحتاج إعادة تشغيل — المسار غير متاح'
        : 'تعذّر جلب حالة الخدمات';
    }
    if (pulse) pulse.className = 'ssb-pulse warn';
    const track = document.getElementById('ssb-track');
    if (track && !track.children.length) {
      track.innerHTML = '<span class="ssb-chip warn"><span class="ssb-dot"></span><span class="ssb-label">أعد تشغيل اللوحة</span></span>';
    }
  }
}

function initSystemStatusBar() {
  const bar = document.getElementById('system-status-bar');
  if (!bar) return;
  pollSystemStatusBar();
  ssbPollInterval = setInterval(pollSystemStatusBar, SSB_POLL_MS);
}
function markChartUpdating(promise) {
  chartUpdating = true;
  const done = () => { setTimeout(() => { chartUpdating = false; }, 0); };
  if (promise?.then) promise.then(done, done);
  else done();
  return promise;
}

function switchToTab(tabId) {
  activeModePage = null;
  document.querySelectorAll('.modes-rail-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === tabId);
  });
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  const panel = document.getElementById('tab-' + tabId);
  if (panel) panel.classList.add('active');
  if (tabId === 'analysis') refreshAnalysisView();
  if (tabId === 'intelligence') loadIntelligence();
  if (tabId === 'memory') loadMemory();
  if (tabId === 'overview') {
    setTimeout(resizeChart, 100);
    scheduleOverviewInsightsRefresh(lastAnalyzeStatus);
    startOverviewChartAutoRefresh();
  } else {
    stopOverviewChartAutoRefresh();
  }
  if (tabId === 'chart-vision') loadChartVision();
  if (tabId === 'cnn') loadCnnStatus();
  if (tabId === 'projection-history' && typeof window.initProjectionHistoryTab === 'function') {
    window.initProjectionHistoryTab();
  }
}

let activeModePage = null;

const MODE_PAGE_LOADERS = {
  analyze: () => { refreshAnalysisView(); renderModeAnalyzePage(lastAnalyzeStatus); },
  backtest: () => loadModeBacktestPage(),
  demo: () => loadModeBotPage('demo'),
  live: () => loadModeBotPage('live'),
  'train-ml': () => loadModeTrainMlPage(),
  'train-vision-cnn': () => loadModeVisionCnnPage(),
};

function switchToModePage(modeId) {
  if (!modeId || !document.getElementById('tab-mode-' + modeId)) return;
  activeModePage = modeId;
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.modes-rail-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.mode === modeId);
  });
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  const panel = document.getElementById('tab-mode-' + modeId);
  if (panel) panel.classList.add('active');
  const loader = MODE_PAGE_LOADERS[modeId];
  if (loader) loader();
}
window.switchToModePage = switchToModePage;

function _modeInfoRow(label, value) {
  return `<div class="mode-info-row"><span class="lbl">${label}</span><span class="val">${value ?? '—'}</span></div>`;
}

function renderModeAnalyzePage(st) {
  const dot = document.getElementById('mode-analyze-dot');
  const label = document.getElementById('mode-analyze-status-label');
  const meta = document.getElementById('mode-analyze-status-meta');
  const output = document.getElementById('mode-analyze-output');
  const summary = document.getElementById('mode-analyze-summary');
  const sigBox = document.getElementById('mode-analyze-signal');
  const confEl = document.getElementById('mode-analyze-conf');
  if (!dot || !label) return;

  const busy = !!(st?.running || st?.explanation_loading);
  if (busy) {
    dot.className = 'mode-status-dot running';
    label.textContent = 'جاري التحليل...';
    meta.textContent = st.current_stage || st.message || '—';
  } else if (st?.signal) {
    dot.className = 'mode-status-dot idle';
    label.textContent = 'اكتمل التحليل';
    meta.textContent = st.analyzed_at ? new Date(st.analyzed_at).toLocaleString('ar') : '—';
  } else {
    dot.className = 'mode-status-dot idle';
    label.textContent = 'في انتظار التشغيل';
    meta.textContent = st?.error ? `خطأ: ${st.error}` : '—';
  }

  const sig = (st?.signal?.signal || 'HOLD').toUpperCase();
  const bi = SIGNAL_BILINGUAL[sig] || { ar: sig, en: sig };
  if (sigBox) {
    sigBox.className = 'signal-box ' + (sig === 'BUY' ? 'buy' : sig === 'SELL' ? 'sell' : 'hold');
    const sl = sigBox.querySelector('.signal-label');
    if (sl) sl.innerHTML = `<span class="sig-ar">${bi.ar}</span><span class="sig-en">${bi.en}</span>`;
    const fill = sigBox.querySelector('.confidence-fill');
    const conf = Math.round((st?.signal?.confidence || 0) * 100);
    if (fill) fill.style.width = conf + '%';
    if (confEl) confEl.textContent = 'الثقة: ' + conf + '%';
  }

  if (summary && st?.signal) {
    const mqs = st.market_quality?.score;
    summary.innerHTML = [
      _modeInfoRow('الرمز', st.symbol || '—'),
      _modeInfoRow('MQS', mqs != null ? mqs.toFixed(2) : '—'),
      _modeInfoRow('ATIE', st.atie_report?.enabled ? (st.atie_report['1_executive_summary']?.signal || '—') : 'معطّل'),
      _modeInfoRow('ML', st.ml_signal?.enabled ? (st.ml_signal.signal || '—') : '—'),
    ].join('');
  }

  if (output) {
    if (st?.explanation) {
      output.classList.remove('empty');
      output.textContent = st.explanation;
    } else if (busy) {
      output.classList.remove('empty');
      output.textContent = st.current_stage || 'جاري التحليل...';
    } else if (st?.error) {
      output.classList.remove('empty');
      output.textContent = 'خطأ: ' + st.error;
    }
  }
}

async function loadModeBacktestPage() {
  const resultsEl = document.getElementById('mode-backtest-results');
  try {
    const [data, job] = await Promise.all([
      api('/api/backtests'),
      api('/api/backtests/status').catch(() => ({})),
    ]);
    updateModeBacktestProgress(job);
    const results = (data.results || []).slice(0, 8);
    if (!resultsEl) return;
    if (!results.length) {
      resultsEl.innerHTML = '<p class="muted xs">لا نتائج بعد — شغّل Backtest</p>';
      return;
    }
    resultsEl.innerHTML = `<div class="table-wrap"><table><thead><tr>
      <th>النوع</th><th>Win Rate</th><th>PF</th><th>صفقات</th><th>HTML</th><th>التاريخ</th>
    </tr></thead><tbody>${results.map(r => {
      const m = backtestDisplayMetrics(r);
      const wr = m.winRate != null ? (m.winRate * 100).toFixed(1) + '%' : (r['نسبة الربح %'] || '—');
      const pf = m.pf != null && Number.isFinite(Number(m.pf)) ? Number(m.pf).toFixed(2) : '—';
      const html = m.htmlReport ? `<a href="/api/backtests/reports/${encodeURIComponent(m.htmlReport)}" target="_blank" rel="noopener">فتح</a>` : '—';
      return `<tr onclick="switchToTab('backtests');loadBacktestDetail('${r.filename}')" style="cursor:pointer">
      <td>${backtestTypeLabel(r)}</td>
      <td>${wr}</td>
      <td>${pf}</td>
      <td>${m.trades}</td>
      <td>${html}</td>
      <td class="xs">${m.timestamp}</td>
    </tr>`;
    }).join('')}</tbody></table></div>`;
  } catch (e) {
    if (resultsEl) resultsEl.innerHTML = '<p class="negative xs">' + e.message + '</p>';
  }
}

function updateModeBacktestProgress(job) {
  if (!job || activeModePage !== 'backtest') return;
  const panel = document.getElementById('mode-backtest-progress');
  const fill = document.getElementById('mode-backtest-fill');
  const msg = document.getElementById('mode-backtest-msg');
  const active = isBacktestJobActive(job);
  if (panel) panel.style.display = active ? 'block' : 'none';
  if (fill) fill.style.width = Math.min(100, job.progress || 0) + '%';
  if (msg) msg.textContent = job.error && !job.result ? ('خطأ: ' + job.error) : (job.message || '—');
  if (isBacktestJobComplete(job)) {
    setTimeout(() => { if (panel) panel.style.display = 'none'; loadModeBacktestPage(); }, 1500);
  }
}

function renderModeBotPage(bot, mode) {
  const prefix = mode === 'live' ? 'mode-live' : 'mode-demo';
  const dot = document.getElementById(prefix + '-dot');
  const label = document.getElementById(prefix + '-status-label');
  const meta = document.getElementById(prefix + '-status-meta');
  const stats = document.getElementById(prefix + '-stats');
  const last = document.getElementById(prefix + '-last');
  if (!dot || !bot) return;

  const isLiveMode = mode === 'live';
  const running = bot.running && (isLiveMode ? bot.mode === 'live' : bot.mode !== 'live');
  dot.className = 'mode-status-dot ' + (running ? 'running' : 'stopped');
  label.textContent = running ? 'يعمل' : 'متوقف';
  meta.textContent = running
    ? (isLiveMode ? 'تداول حقيقي على MT5' : 'محاكاة Demo (dry-run)')
    : '—';

  if (stats) {
    stats.innerHTML = [
      _modeInfoRow('الدورات', bot.cycles ?? 0),
      _modeInfoRow('آخر دورة', bot.last_cycle_at ? new Date(bot.last_cycle_at).toLocaleString('ar') : '—'),
      _modeInfoRow('الوضع الفعلي', bot.mode === 'live' ? 'Live ⚠️' : 'Demo'),
    ].join('');
  }

  if (last) {
    const sig = bot.last_signal?.signal || '—';
    const tr = bot.last_trade_result;
    let execText = '—';
    if (tr?.success) {
      execText = tr.dry_run
        ? `تجريبي: ${tr.signal?.signal || ''} · ticket ${tr.ticket || '—'}`
        : `حقيقي: ${tr.signal?.signal || ''} · ticket ${tr.ticket || '—'}`;
    } else if (tr?.reason) {
      execText = tr.reason;
    }
    last.innerHTML = [
      _modeInfoRow('آخر إشارة', sig),
      _modeInfoRow('التنفيذ', execText),
      bot.last_error ? _modeInfoRow('خطأ', bot.last_error) : '',
    ].join('');
  }
}

async function loadModeBotPage(mode) {
  try {
    const bot = await api('/api/trading/status');
    renderModeBotPage(bot, mode);
  } catch (e) { /* ignore */ }
}

async function loadModeTrainMlPage() {
  const statusEl = document.getElementById('mode-ml-train-status');
  const resultsEl = document.getElementById('mode-ml-train-results');
  const panel = document.getElementById('mode-ml-train-progress');
  const fill = document.getElementById('mode-ml-train-fill');
  const msg = document.getElementById('mode-ml-train-msg');
  try {
    const [st, ml] = await Promise.all([
      api('/api/ml/train/status'),
      api('/api/ml/status').catch(() => ({})),
    ]);
    if (st.running) {
      if (panel) panel.style.display = 'block';
      if (fill) fill.style.width = (st.progress || 10) + '%';
      if (msg) msg.textContent = st.message || 'جاري التدريب...';
    } else if (panel && !mlTrainPoll) {
      panel.style.display = 'none';
    }
    if (statusEl) {
      statusEl.innerHTML = [
        _modeInfoRow('الحالة', st.running ? 'جاري التدريب' : 'متوقف'),
        _modeInfoRow('التقدم', st.progress != null ? st.progress + '%' : '—'),
        _modeInfoRow('آخر تدريب', ml.last_training ? new Date(ml.last_training).toLocaleString('ar') : '—'),
        _modeInfoRow('النماذج', (ml.sklearn_models?.length || 0) + (ml.deep_models?.length || 0)),
      ].join('');
    }
    if (resultsEl) {
      const sum = ml.training_summary;
      if (!sum || !Object.keys(sum).length) {
        resultsEl.innerHTML = '<p class="muted xs">لم يُدرَّب بعد</p>';
      } else {
        resultsEl.innerHTML = Object.entries(sum).slice(0, 6).map(([k, v]) =>
          _modeInfoRow(k, typeof v === 'number' ? v.toFixed(4) : String(v))
        ).join('');
      }
    }
  } catch (e) {
    if (statusEl) statusEl.innerHTML = '<p class="negative xs">' + e.message + '</p>';
  }
}

function _visionCnnAccBadge(acc, label) {
  if (acc == null) return `<span class="vision-cnn-acc-badge mid">${label}: —</span>`;
  const pct = (acc * 100).toFixed(1) + '%';
  const cls = acc >= 0.55 ? 'good' : acc >= 0.4 ? 'mid' : 'low';
  return `<span class="vision-cnn-acc-badge ${cls}">${label}: ${pct}</span>`;
}

function _visionCnnLabelBars(dist) {
  if (!dist || typeof dist !== 'object') return '';
  const keys = ['SELL', 'HOLD', 'BUY'];
  const vals = keys.map(k => dist[k] || 0);
  const max = Math.max(...vals, 1);
  const cls = { SELL: 'sell', HOLD: 'hold', BUY: 'buy' };
  return `<div class="vision-cnn-label-bars">${keys.map((k, i) =>
    `<div class="vision-cnn-label-bar-wrap">
      <div class="vision-cnn-label-bar ${cls[k]}" style="height:${Math.max(6, (vals[i] / max) * 100)}%"></div>
      <div>${k}</div><div class="muted">${vals[i]}</div>
    </div>`
  ).join('')}</div>`;
}

function _visionCnnConfusionTable(cm) {
  if (!cm?.length) return '';
  const labels = ['SELL', 'HOLD', 'BUY'];
  const rowMax = cm.map(row => Math.max(...row));
  let h = '<table class="vision-cnn-cm-table"><thead><tr><th>فعلي \\ متوقع</th>';
  labels.forEach(l => { h += `<th>${l}</th>`; });
  h += '</tr></thead><tbody>';
  cm.forEach((row, ri) => {
    h += `<tr><th>${labels[ri]}</th>`;
    row.forEach((v, ci) => {
      const cellCls = ri === ci ? 'cm-high' : v === 0 ? 'cm-low' : '';
      h += `<td class="${cellCls}">${v}</td>`;
    });
    h += '</tr>';
  });
  h += '</tbody></table>';
  return h;
}

function _visionCnnHyperRows(tr) {
  const hp = tr?.hyperparams || {};
  const rows = [
    ['الرمز', tr?.symbol],
    ['الإطار', tr?.timeframe],
    ['شموع البيانات', tr?.data_bars],
    ['عيّنات تدريب', tr?.train_samples],
    ['عيّنات تحقق', tr?.val_samples],
    ['شموع مستقبلية', tr?.future_bars ?? hp.future_bars],
    ['عتبة الربح', tr?.profit_threshold != null ? (tr.profit_threshold * 100).toFixed(2) + '%' : null],
    ['Batch', hp.batch_size],
    ['Learning Rate', hp.learning_rate],
    ['Val Split', hp.val_split != null ? (hp.val_split * 100).toFixed(0) + '%' : null],
    ['Render Bars', hp.render_bars],
    ['Step', hp.step],
    ['Warmup', hp.warmup_bars],
    ['Max Samples', hp.max_samples],
    ['حجم الأوزان', tr?.weights_size_kb != null ? tr.weights_size_kb + ' KB' : null],
    ['مدة التدريب', tr?.duration_sec != null ? tr.duration_sec + ' ث' : null],
  ];
  return rows.filter(([, v]) => v != null && v !== '—')
    .map(([k, v]) => _modeInfoRow(k, v)).join('');
}

function buildVisionCnnTrainHtml(tr, cnnLoaded) {
  if (!tr) return '<p class="muted xs">لا سجل تدريب — اضغط «تدريب CNN»</p>';
  if (tr.error) return `<p class="negative xs">${tr.error}</p>`;
  if (!tr.enabled && !tr.trained_at && tr.val_accuracy == null) {
    return `<p class="muted xs">${cnnLoaded ? 'CNN محمّل ✓ — لا سجل تدريب حديث' : 'اضغط «تدريب CNN» (يتطلب PyTorch)'}</p>`;
  }
  const pca = tr.per_class_accuracy || {};
  let h = '<div class="vision-cnn-summary">';
  h += _visionCnnAccBadge(tr.val_accuracy, 'Val Acc');
  h += _visionCnnAccBadge(tr.train_accuracy, 'Train Acc');
  if (tr.best_epoch) h += `<span class="vision-cnn-acc-badge mid">Best Epoch: ${tr.best_epoch}/${tr.epochs || '—'}</span>`;
  h += '</div>';
  h += [
    _modeInfoRow('الحالة', cnnLoaded ? 'محمّل ✓' : 'غير محمّل'),
    _modeInfoRow('PyTorch', tr.pytorch_available ? 'متاح ✓' : '—'),
    _modeInfoRow('عيّنات', `${tr.samples ?? '—'} (تدريب ${tr.train_samples ?? '—'} · تحقق ${tr.val_samples ?? '—'})`),
    _modeInfoRow('دقة الفئات', ['SELL', 'HOLD', 'BUY'].map(k =>
      pca[k] != null ? `${k} ${(pca[k] * 100).toFixed(0)}%` : null).filter(Boolean).join(' · ') || '—'),
    _modeInfoRow('آخر تدريب', tr.trained_at ? new Date(tr.trained_at).toLocaleString('ar') : '—'),
  ].join('');
  if (tr.epoch_history?.length) {
    const last = tr.epoch_history[tr.epoch_history.length - 1];
    h += _modeInfoRow('آخر Epoch', `loss ${last.train_loss?.toFixed(3) ?? '—'} / val ${last.val_loss?.toFixed(3) ?? '—'}`);
  }
  return h;
}

function renderVisionCnnEpochChart(tr, elId) {
  const el = document.getElementById(elId);
  if (!el) return;
  const hist = tr?.epoch_history || [];
  if (!hist.length || !window.Plotly) {
    el.innerHTML = hist.length ? '<p class="muted xs">Plotly غير متاح</p>' : '<p class="muted xs">يظهر بعد التدريب</p>';
    return;
  }
  el.innerHTML = '';
  const xs = hist.map(e => `E${e.epoch}`);
  Plotly.newPlot(el, [
    {
      type: 'scatter', mode: 'lines+markers', name: 'Val Acc', x: xs,
      y: hist.map(e => e.val_acc),
      line: { color: '#22c55e', width: 2 }, marker: { size: 6 },
    },
    {
      type: 'scatter', mode: 'lines+markers', name: 'Train Acc', x: xs,
      y: hist.map(e => e.train_acc),
      line: { color: '#6366f1', width: 2, dash: 'dot' }, marker: { size: 5 },
    },
    {
      type: 'scatter', mode: 'lines', name: 'Val Loss', x: xs,
      y: hist.map(e => e.val_loss),
      yaxis: 'y2', line: { color: '#f59e0b', width: 1.5 },
    },
  ], {
    paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
    font: { color: '#a8b8cc', size: 10 },
    margin: { t: 24, r: 48, b: 36, l: 44 },
    legend: { orientation: 'h', y: 1.12, font: { size: 9 } },
    xaxis: { gridcolor: '#3a4555' },
    yaxis: { title: 'Accuracy', gridcolor: '#3a4555', range: [0, 1], tickformat: '.0%' },
    yaxis2: { title: 'Loss', overlaying: 'y', side: 'right', gridcolor: 'transparent', showgrid: false },
  }, { responsive: true, displayModeBar: false });
}

function renderVisionCnnDistPanel(tr, elId) {
  const el = document.getElementById(elId);
  if (!el) return;
  const dist = tr?.label_distribution;
  const cm = tr?.confusion_matrix;
  if (!dist && !cm) {
    el.innerHTML = '<p class="muted xs">يظهر بعد التدريب</p>';
    return;
  }
  let h = '';
  if (dist) {
    h += '<div class="xs muted" style="margin-bottom:.25rem">توزيع التسميات (كل العيّنات)</div>';
    h += _visionCnnLabelBars(dist);
  }
  if (cm) {
    h += '<div class="xs muted" style="margin-top:.65rem">مصفوفة الالتباس (مجموعة التحقق)</div>';
    h += _visionCnnConfusionTable(cm);
  }
  el.innerHTML = h;
}

async function loadModeVisionCnnPage() {
  const infoEl = document.getElementById('mode-vision-cnn-info');
  const dot = document.getElementById('mode-vision-cnn-dot');
  const label = document.getElementById('mode-vision-cnn-status-label');
  const metaEl = document.getElementById('mode-vision-cnn-status-meta');
  const hyperEl = document.getElementById('mode-vision-cnn-hyper');
  try {
    const [status, trainMeta] = await Promise.all([
      api('/api/vision/status'),
      api('/api/vision/train-cnn').catch(() => ({})),
    ]);
    const tr = { ...(trainMeta || {}), ...(status.cnn_train || {}) };
    const loaded = !!status.cnn_loaded;
    if (dot) dot.className = 'mode-status-dot ' + (loaded ? 'running' : 'idle');
    if (label) label.textContent = loaded ? 'CNN محمّل' : 'CNN غير محمّل';
    if (metaEl) {
      const acc = tr.val_accuracy != null ? `Val ${(tr.val_accuracy * 100).toFixed(1)}%` : 'لا تدريب';
      metaEl.textContent = `${tr.symbol || status.config?.symbol || '—'} · ${tr.timeframe || '—'} · ${acc}`;
    }
    if (infoEl) infoEl.innerHTML = buildVisionCnnTrainHtml(tr, loaded);
    if (hyperEl) hyperEl.innerHTML = _visionCnnHyperRows(tr) || '<p class="muted xs">—</p>';
    renderVisionCnnEpochChart(tr, 'mode-vision-cnn-epoch-chart');
    renderVisionCnnDistPanel(tr, 'mode-vision-cnn-dist');
  } catch (e) {
    if (infoEl) infoEl.innerHTML = '<p class="negative xs">' + e.message + '</p>';
  }
}

function initModesRail() {
  document.querySelectorAll('.modes-rail-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const mode = btn.dataset.mode;
      if (activeModePage === mode) {
        switchToTab('overview');
        return;
      }
      switchToModePage(mode);
    });
  });

  bindClick('btn-mode-analyze-run', () => { switchToModePage('analyze'); runAnalysis(false, false); });
  bindClick('btn-mode-analyze-continuous', () => toggleContinuousAnalysis());
  bindClick('btn-mode-backtest-run', () => { switchToModePage('backtest'); runModeBacktest(false); });
  bindClick('btn-mode-backtest-wf', () => { switchToModePage('backtest'); runModeBacktest(true); });
  bindClick('btn-mode-demo-start', () => { switchToModePage('demo'); startBot('demo'); });
  bindClick('btn-mode-demo-stop', () => stopBot().then(() => loadModeBotPage('demo')));
  bindClick('btn-mode-live-start', () => { switchToModePage('live'); startBot('live'); });
  bindClick('btn-mode-live-stop', () => stopBot().then(() => loadModeBotPage('live')));
  bindClick('btn-mode-train-ml', () => { switchToModePage('train-ml'); trainML(); });
  bindClick('btn-mode-train-vision-cnn', () => { switchToModePage('train-vision-cnn'); runModeVisionTrainCnn(); });
}

async function runModeBacktest(walkForward) {
  const btn = walkForward ? document.getElementById('btn-mode-backtest-wf') : document.getElementById('btn-mode-backtest-run');
  if (btn) btn.disabled = true;
  try {
    const r = await apiRaw('/api/backtests/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ walk_forward: !!walkForward }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    document.getElementById('mode-backtest-progress').style.display = 'block';
    pollAllBacktests();
  } catch (e) { toast(e.message, 'err'); }
  finally { if (btn) btn.disabled = false; }
}

async function runModeVisionTrainCnn() {
  const btn = document.getElementById('btn-mode-train-vision-cnn');
  const output = document.getElementById('mode-vision-cnn-output');
  if (btn) btn.disabled = true;
  if (output) {
    output.classList.remove('empty');
    output.innerHTML = '<p class="muted xs">جاري تدريب Vision CNN — جلب البيانات، رسم الشارتات، تدريب الشبكة...</p>';
  }
  try {
    const result = await api('/api/vision/train-cnn', { method: 'POST' });
    if (result.enabled) {
      const acc = result.val_accuracy != null ? `${(result.val_accuracy * 100).toFixed(1)}%` : '—';
      if (output) {
        output.classList.remove('empty');
        output.innerHTML = buildVisionCnnTrainHtml(result, true);
      }
      toast(`CNN: val_acc ${acc} · ${result.duration_sec ?? '?'}ث · epoch ${result.best_epoch}/${result.epochs}`, 'ok');
    } else {
      const err = result.error || result.message || 'فشل التدريب';
      if (output) {
        output.classList.remove('empty');
        output.innerHTML = `<p class="negative xs">${err}</p>`;
      }
      toast(`CNN: ${err}`, 'err');
    }
    loadModeVisionCnnPage();
  } catch (e) {
    if (output) {
      output.classList.remove('empty');
      output.innerHTML = '<p class="negative xs">' + e.message + '</p>';
    }
    toast('CNN: ' + e.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}

// ─── Tabs ───────────────────────────────────────────────
function initTabs() {
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      switchToTab(btn.dataset.tab);
      const tab = btn.dataset.tab;
      if (tab === 'config') loadConfig();
      if (tab === 'system') { loadSystemHealth(); loadProject(); }
      if (tab === 'monitoring') loadMonitoring(false);
      if (tab === 'backtests') loadBacktests();
      if (tab === 'positions') loadPositions();
      if (tab === 'transparency') loadTransparency();
      if (tab === 'market') loadMarket();
      if (tab === 'historical') loadHistoricalResults();
      if (tab === 'trading') loadTradingStatus();
      if (tab === 'gguf') loadGgufCatalog();
      if (tab === 'performance') loadPerformance();
      if (tab === 'ml-engine') loadMLEngine();
      if (tab === 'chart-vision') loadChartVision();
      if (tab === 'projection-history' && typeof window.initProjectionHistoryTab === 'function') {
        window.initProjectionHistoryTab();
      }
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

  let res;
  try {
    res = await fetch(url, { ...opts, method, headers, body, credentials: 'same-origin' });
  } catch (e) {
    throw new Error(
      isTransientFetchError(e)
        ? 'تعذّر الاتصال بالخادم — تحقق من تشغيل لوحة التحكم'
        : (e.message || 'خطأ شبكة'),
    );
  }
  const contentType = res.headers.get('content-type') || '';

  if (res.status === 401) {
    let data = {};
    if (contentType.includes('application/json')) {
      try { data = await res.json(); } catch (_) {}
    }
    if (data.auth_required && !window.location.pathname.startsWith('/login')) {
      window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname);
    }
    throw new Error(data.error || 'غير مصرح — سجّل الدخول');
  }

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

const _externalDataCache = { data: null, ts: 0, TTL: 10 * 60 * 1000 };

async function fetchExternalDataCached(force = false) {
  const now = Date.now();
  if (!force && _externalDataCache.data && now - _externalDataCache.ts < _externalDataCache.TTL) {
    return _externalDataCache.data;
  }
  const data = await api('/api/external-data').catch(() => null);
  if (data && !data.error) {
    _externalDataCache.data = data;
    _externalDataCache.ts = now;
  }
  return data;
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

const _toastCooldown = {};
function toastOnce(msg, type = 'info', key = msg, cooldownMs = 30000) {
  const now = Date.now();
  if (_toastCooldown[key] && now - _toastCooldown[key] < cooldownMs) return;
  _toastCooldown[key] = now;
  toast(msg, type);
}

function isTransientFetchError(e) {
  const msg = String(e?.message || e || '').toLowerCase();
  return msg === 'failed to fetch'
    || msg.includes('networkerror')
    || msg.includes('network request failed')
    || msg.includes('load failed')
    || msg.includes('تعذّر الاتصال بالخادم');
}

function reportPanelLoadError(prefix, e, { silent = false, toastKey = '' } = {}) {
  if (silent) {
    console.warn(prefix, e);
    return;
  }
  const msg = String(e?.message || e || 'خطأ غير معروف');
  if (isTransientFetchError(e)) {
    toastOnce(
      `${prefix}: تعذّر الاتصال بالخادم — أعد المحاولة بعد لحظات`,
      'err',
      toastKey || `${prefix}-transient`,
      60000,
    );
  } else {
    toastOnce(`${prefix}: ${msg}`, 'err', toastKey || `${prefix}-${msg}`, 15000);
  }
  console.warn(prefix, e);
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
  if (dashboardShuttingDown) return;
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
  const priceEl = document.getElementById('chart-price');
  if (priceEl) priceEl.textContent = Number(price).toFixed(2);
  const spreadEl = document.getElementById('chart-spread');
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
      }, [0], chartBarsForOneDay(getOverviewChartTf())).then(() => {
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

const CHART_DEFAULT_TF = 'M5';

function getOverviewChartTf() {
  return overviewChartTf || configRaw?.web?.chart_default_timeframe || configRaw?.trading?.timeframe || CHART_DEFAULT_TF;
}

function applyDefaultChartTimeframe() {
  overviewChartTf = configRaw?.web?.chart_default_timeframe || CHART_DEFAULT_TF;
  setChartTfActive(overviewChartTf);
}

function setChartTfActive(tf) {
  document.querySelectorAll('.chart-tf-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tf === tf);
  });
}

let projectionRefreshInFlight = false;

const OVERVIEW_AUTO_REFRESH_MS = 60000;

function fmtChartRefreshCountdown(secs) {
  if (secs <= 0) return '↻ الآن';
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return m > 0 ? `↻ ${m}:${String(s).padStart(2, '0')}` : `↻ ${s}ث`;
}

function isOverviewTabActive() {
  return document.getElementById('tab-overview')?.classList.contains('active');
}

function makeOverviewAutoRefresher({ countdownElId, doRefresh }) {
  let refreshTimer = null;
  let countdownTimer = null;
  let nextAt = 0;
  let refreshing = false;

  function shouldRun() {
    return isOverviewTabActive() && !document.hidden;
  }

  function updateCountdownEl() {
    const el = document.getElementById(countdownElId);
    if (!el) return;
    if (refreshing) {
      el.textContent = '↻ جاري…';
      el.classList.add('refreshing');
      return;
    }
    el.classList.remove('refreshing');
    const remain = Math.max(0, Math.ceil((nextAt - Date.now()) / 1000));
    el.textContent = fmtChartRefreshCountdown(remain);
  }

  async function tickRefresh() {
    if (!shouldRun()) return;
    refreshing = true;
    updateCountdownEl();
    try {
      await doRefresh();
    } catch (_) { /* ignore */ }
    finally {
      refreshing = false;
      if (shouldRun()) arm();
      else updateCountdownEl();
    }
  }

  function arm() {
    nextAt = Date.now() + OVERVIEW_AUTO_REFRESH_MS;
    updateCountdownEl();
    if (refreshTimer) clearTimeout(refreshTimer);
    refreshTimer = setTimeout(tickRefresh, OVERVIEW_AUTO_REFRESH_MS);
  }

  function start() {
    stop();
    if (!shouldRun()) return;
    arm();
    countdownTimer = setInterval(updateCountdownEl, 1000);
  }

  function stop() {
    if (refreshTimer) clearTimeout(refreshTimer);
    refreshTimer = null;
    if (countdownTimer) clearInterval(countdownTimer);
    countdownTimer = null;
    refreshing = false;
    const el = document.getElementById(countdownElId);
    if (el) {
      el.textContent = '—';
      el.classList.remove('refreshing');
    }
  }

  function reset() {
    if (!shouldRun()) return;
    arm();
  }

  return { start, stop, reset };
}

const overviewPriceChartRefresher = makeOverviewAutoRefresher({
  countdownElId: 'price-chart-countdown',
  doRefresh: () => loadMarket(true),
});

const overviewProjectionChartRefresher = makeOverviewAutoRefresher({
  countdownElId: 'projection-chart-countdown',
  doRefresh: () => refreshProjectionChart({ silent: true, record: false }),
});

function startOverviewChartAutoRefresh() {
  overviewPriceChartRefresher.start();
  overviewProjectionChartRefresher.start();
}

function stopOverviewChartAutoRefresh() {
  overviewPriceChartRefresher.stop();
  overviewProjectionChartRefresher.stop();
}

function projectionQueryParams(record = false) {
  const sym = configRaw?.trading?.symbol || 'XAUUSD@';
  const tf = getOverviewChartTf() || configRaw?.trading?.timeframe || 'M5';
  const qs = new URLSearchParams({ symbol: sym, timeframe: tf });
  if (!record) qs.set('record', '0');
  return qs.toString();
}

async function refreshProjectionChart({ silent = false, record = false } = {}) {
  if (projectionRefreshInFlight) return null;
  const wrap = document.getElementById('overview-projection-chart');
  const summaryEl = document.getElementById('overview-projection-summary');
  projectionRefreshInFlight = true;
  if (!silent && summaryEl) {
    summaryEl.dataset.refreshing = '1';
    const badge = summaryEl.querySelector('.proj-refresh-badge');
    if (!badge) {
      summaryEl.insertAdjacentHTML('beforeend', '<span class="proj-refresh-badge muted xs"> · جاري التحديث...</span>');
    }
  }
  try {
    const resp = await api(`/api/projection/refresh?${projectionQueryParams(record)}`, { method: 'POST' });
    const proj = resp.projection;
    if (proj?.enabled) {
      if (lastAnalyzeStatus) lastAnalyzeStatus.price_projection = proj;
      cachedOverviewInsights.price_projection = proj;
      renderPriceProjection({ price_projection: proj }, { skipAutoRefresh: true });
      return resp;
    }
  } catch (e) {
    if (!silent && wrap && !wrap.data) {
      wrap.innerHTML = '<div class="chart-placeholder muted xs">تعذر تحديث التوقعات: ' + (e.message || e) + '</div>';
    }
  } finally {
    projectionRefreshInFlight = false;
    summaryEl?.querySelector('.proj-refresh-badge')?.remove();
    if (summaryEl) delete summaryEl.dataset.refreshing;
  }
  return null;
}

function initProjectionControls() {
  bindClick('btn-projection-refresh', () => {
    overviewProjectionChartRefresher.reset();
    refreshProjectionChart({ silent: false, record: true });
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
    chartViewport = null;
    setChartTfActive(tf);
    overviewPriceChartRefresher.reset();
    overviewProjectionChartRefresher.reset();
    loadMarket(true);
  });
  bindClick('btn-chart-refresh', () => {
    overviewPriceChartRefresher.reset();
    loadMarket(true);
  });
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
      profitEl.className = 'header-profit-value ' + (account.profit >= 0 ? 'positive' : 'negative');
    }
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
      const tip = s.mt5_connected ? 'MT5 متصل' : 'MT5 غير متصل';
      setNavRailState(mt5Badge, s.mt5_connected ? 'state-ok' : 'state-err', tip);
    }

    const modelBadge = document.getElementById('badge-model');
    if (modelBadge) {
      if (s.model_loaded) setNavRailState(modelBadge, 'state-ok', 'Model محمّل ✓');
      else if (s.model_exists) setNavRailState(modelBadge, 'state-warn', 'Model موجود — غير محمّل');
      else setNavRailState(modelBadge, 'state-err', 'Model غير متوفر');
    }

    const botBadge = document.getElementById('badge-bot');
    if (botBadge) {
      if (s.trading_bot?.running) {
        setNavRailState(botBadge, 'state-ok', 'Bot: ' + (s.trading_bot.mode || 'on'));
      } else {
        setNavRailState(botBadge, 'state-info', 'Bot: متوقف');
      }
    }

    setElText('chart-symbol', s.symbol);
    overviewChartSymbol = s.symbol;
    if (connect && s.mt5_connected) {
      await onMt5Connected();
    } else if (!overviewChartTf) {
      applyDefaultChartTimeframe();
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
  const qs = new URLSearchParams({ bars: String(chartBarsForOneDay(tf)), timeframe: tf });
  if (symbol) qs.set('symbol', symbol);
  try {
    const data = await api('/api/market?' + qs.toString());
    if (!chartLiveEnabled || includeChart) {
      const priceEl = document.getElementById('chart-price');
      if (priceEl) priceEl.textContent = data.latest.close.toFixed(2);
      const spreadEl = document.getElementById('chart-spread');
      if (spreadEl) spreadEl.textContent = 'Bid: ' + data.tick.bid.toFixed(2) + ' | Ask: ' + data.tick.ask.toFixed(2);
    }
    const condEl = document.getElementById('chart-condition');
    if (condEl) condEl.textContent = CONDITION_AR[data.market_condition] || data.market_condition;
    const sessEl = document.getElementById('chart-session');
    if (sessEl && data.session) sessEl.textContent = data.session;
    if (data.symbol) {
      overviewChartSymbol = data.symbol;
      setElText('chart-symbol', data.symbol);
    }
    if (data.timeframe && data.timeframe === getOverviewChartTf()) {
      setChartTfActive(data.timeframe);
    }
    if (data.next_event) {
      const evEl = document.getElementById('ldb-event');
      if (evEl) {
        const label = data.next_event.event + ' (' + data.next_event.minutes_until + 'm)';
        evEl.textContent = label;
        evEl.title = label;
      }
    }
    try {
      const mtf = await api('/api/mtf/analysis');
      const mtfEl = document.getElementById('ldb-mtf');
      if (mtfEl) mtfEl.textContent = (mtf.confluence_score || 0) + '% — ' + (mtf.recommended_action || '');
    } catch (_) {}
    if (includeChart) {
      chartViewport = null;
      const allOverlays = syncChartOverlaysFromApi(data);
      renderChart(data.candles, normalizeChartOverlays(allOverlays));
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
  const projEl = document.getElementById('overview-projection-chart');
  if (projEl && projEl.data && window.Plotly) {
    Plotly.Plots.resize(projEl);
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

function renderChart(candles, overlays = [], { preserveViewport = false } = {}) {
  const el = document.getElementById('price-chart');
  if (!el) return;

  if (!candles?.length) {
    el.innerHTML = '<div class="chart-placeholder"><div><p>لا توجد بيانات للمخطط</p><p class="muted xs" style="margin-top:.5rem">اتصل بـ MT5 ثم اضغط تحديث</p></div></div>';
    chartViewport = null;
    return;
  }

  let savedViewport = null;
  if (preserveViewport && el.layout && el.data?.length) {
    captureChartViewport(el);
    savedViewport = chartViewport;
  } else {
    chartViewport = null;
  }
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
      const isSr = ov.type === 'support' || ov.type === 'resistance';
      shapes.push({
        type: 'line', xref: 'paper', x0: 0, x1: 1,
        yref: 'y', y0: ov.price, y1: ov.price,
        line: { color: ov.color, width: 1.5, dash: 'dash' },
      });
      if (isSr) {
        const srcSty = SR_OVERLAY_STYLES[ov.source] || SR_OVERLAY_STYLES.market;
        const sourceLabel = ov.source_label || srcSty.name || ov.source || '';
        annotations.push({
          xref: 'paper', x: 0, y: ov.price, text: sourceLabel,
          showarrow: false, font: { color: ov.color, size: 11 }, xanchor: 'right',
        });
        annotations.push({
          xref: 'paper', x: 1, y: ov.price, text: ov.label,
          showarrow: false, font: { color: ov.color, size: 12 }, xanchor: 'left',
        });
      } else {
        annotations.push({
          xref: 'paper', x: 1, y: ov.price, text: ov.label,
          showarrow: false, font: { color: ov.color, size: 12 }, xanchor: 'left',
        });
      }
    }
  });

  Plotly.newPlot(el, traces, {
    paper_bgcolor: 'transparent', plot_bgcolor: 'rgba(15,20,28,.35)',
    font: { color: '#a8b8cc', family: 'Segoe UI', size: 13 },
    margin: { t: 36, r: 88, b: 56, l: 72 },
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
      if (preserveViewport && savedViewport?.locked) {
        chartViewport = savedViewport;
        applyChartViewport(el);
      } else {
        chartViewport = null;
        markChartUpdating(Plotly.relayout(el, { 'xaxis.autorange': true, 'yaxis.autorange': true }));
      }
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
  if (activeModePage === 'analyze') renderModeAnalyzePage(st);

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
    setNavRailState(analyzeBadge, 'state-ok is-running', 'تحليل السوق قيد التشغيل — انقر لفتح التبويب');
  } else if (analyzeErr) {
    setNavRailState(analyzeBadge, 'state-err', 'فشل التحليل — انقر لإعادة التشغيل');
  } else if (continuousAnalysis) {
    setNavRailState(analyzeBadge, 'state-warn', 'تشغيل مستمر مفعّل — انقر لبدء دورة جديدة');
  } else {
    setNavRailState(analyzeBadge, 'state-info', 'Analyze متوقف — انقر للتشغيل المستمر');
  }

  if (atieBusy) {
    setNavRailState(atieBadge, 'state-ok is-running', 'تحليل ATIE قيد التشغيل — انقر لفتح التبويب');
  } else if (continuousAtieAnalysis) {
    setNavRailState(
      atieBadge,
      'state-ok',
      atieErr ? 'خطأ مؤقت — إعادة المحاولة تلقائياً' : 'ATIE يعمل بشكل مستمر — انقر لفتح التبويب',
    );
  } else {
    setNavRailState(atieBadge, 'state-info', 'ATIE متوقف — انقر للتحقق والتشغيل المستمر');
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
    setNavRailState(badge, 'state-warn', 'جاري التحقق من ATIE...');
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
    stashOverviewInsights(st);
    updateContinuousRunBadges(st);
    renderAnalysisWorkflow(st);
    renderAtieWorkflow(st);
    renderLiveDecisionsBar(st);
    renderOverviewHeaderStatus(st);
    renderOverviewEnginesSummary(st);
    renderOverviewVisionSummary(st);
    if (st.chart_overlays?.length) {
      chartOverlays = st.chart_overlays;
      const marketTab = document.getElementById('tab-market');
      const overviewTab = document.getElementById('tab-overview');
      if (marketTab?.classList.contains('active') || overviewTab?.classList.contains('active')) {
        loadMarket(true);
      }
    }
    if (st.atie_report?.enabled) renderAtieReport(st.atie_report, false, st);
    if (st.signal) renderAnalysisResult(st);
    else if (st.atie_report?.enabled || st.market_condition) renderAnalyzeSummary(st);
    else if (st.price_projection) renderPriceProjection(st);
    if (st.running || st.explanation_loading) pollAnalysis();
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
    resetAnalysisViewFingerprints();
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
    resetAnalysisViewFingerprints();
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

let analysisEventSource = null;

function stopAnalysisStream() {
  if (analysisEventSource) {
    analysisEventSource.close();
    analysisEventSource = null;
  }
  if (analysisPolling) {
    clearInterval(analysisPolling);
    analysisPolling = null;
  }
}

function applyAnalysisStatus(st) {
  lastAnalyzeStatus = st;

  const wfFp = workflowDataFingerprint(st);
  if (wfFp !== _lastWorkflowFp) {
    _lastWorkflowFp = wfFp;
    updateContinuousRunBadges(st);
    renderAnalysisWorkflow(st);
    renderAtieWorkflow(st);
    renderLiveDecisionsBar(st);
  } else if (st.running) {
    softUpdateWorkflowProgress(st);
    updateContinuousRunBadges(st);
  }

  if (st.running) startWorkflowElapsedLocalTimer();
  else stopWorkflowElapsedLocalTimer();

  const ovFp = overviewDataFingerprint(st);
  if (ovFp !== _lastOverviewFp) {
    _lastOverviewFp = ovFp;
    stashOverviewInsights(st);
    renderOverviewHeaderStatus(st);
    renderOverviewEnginesSummary(st);
    renderOverviewVisionSummary(st);
    renderAnalysisMLInline(st);
    scheduleOverviewInsightsRefresh(st);
  }

  if (st.atie_report?.enabled) {
    const reportKey = atieReportFingerprint(st.atie_report);
    if (reportKey !== lastRenderedAtieReportKey) renderAtieReport(st.atie_report, false, st);
  }
  renderAtieDecisionMeta(st);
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

  if (!(st.running || st.explanation_loading)) {
    finishAnalysisCycle(st);
  }
}

function finishAnalysisCycle(st) {
  stopWorkflowElapsedLocalTimer();
  stopAnalysisStream();
  _lastWorkflowFp = '';
  renderAnalysisWorkflow(st);
  renderAtieWorkflow(st);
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

  if (st.chart_overlays?.length) chartOverlays = st.chart_overlays;

  const atieComplete = st.mode === 'atie' && st.atie_report?.enabled;
  if (atieComplete) {
    loadMarket();
    loadStatus();
    if (continuousAtieAnalysis) {
      const action = st.atie_report['12_trading_decision']?.action || 'HOLD';
      const conf = ((st.atie_report['10_confidence_score']?.overall || 0) * 100).toFixed(0);
      opsLogClient(`ATIE — ${action} (${conf}%) — إعادة التحليل...`, 'information', 'atie');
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

  if (document.getElementById('tab-chart-vision')?.classList.contains('active')) {
    loadChartVision(false);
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

function streamAnalysis() {
  stopAnalysisStream();
  if (typeof EventSource === 'undefined') {
    pollAnalysisFallback();
    return;
  }
  try {
    analysisEventSource = new EventSource('/api/analyze/stream');
    analysisEventSource.onmessage = (ev) => {
      try {
        const st = JSON.parse(ev.data);
        applyAnalysisStatus(st);
      } catch (_) { /* ignore parse */ }
    };
    analysisEventSource.onerror = () => {
      stopAnalysisStream();
      pollAnalysisFallback();
    };
  } catch (_) {
    pollAnalysisFallback();
  }
}

function pollAnalysisFallback() {
  if (analysisPolling) clearInterval(analysisPolling);
  analysisPolling = setInterval(async () => {
    try {
      const st = await api('/api/analyze/status');
      applyAnalysisStatus(st);
    } catch (e) { /* ignore */ }
  }, 400);
}

function pollAnalysis() {
  streamAnalysis();
}

function renderExplainTree(st) {
  const wrap = document.getElementById('analysis-explain-tree-wrap');
  const el = document.getElementById('analysis-explain-tree');
  if (!wrap || !el) return;
  const tree = st?.explainable_tree || st?.decision_meta?.explainable_tree;
  if (!tree?.enabled) {
    wrap.hidden = true;
    return;
  }
  wrap.hidden = false;
  let html = '';
  if (tree.summary_lines?.length) {
    html += '<div class="explain-tree-summary">' +
      tree.summary_lines.map(l => `<div>${escHtml(l)}</div>`).join('') +
      '</div>';
  }
  html += (tree.nodes || []).filter(n => n.level > 0).map(n => {
    const cls = n.warn ? 'warn' : n.agrees ? 'agree' : '';
    return `<div class="explain-tree-line ${cls}"><strong>${escHtml(n.label)}</strong>` +
      (n.detail ? `<span class="muted xs"> — ${escHtml(n.detail)}</span>` : '') +
      '</div>';
  }).join('');
  el.innerHTML = html || '<p class="muted xs">—</p>';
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

function formatStageDuration(s, running = false) {
  if (s.duration_label) return s.duration_label;
  if (s.duration_ms != null) return s.duration_ms + 'ms';
  if (s.status === 'active' && s.ts && running) {
    const elapsed = Date.now() - new Date(s.ts).getTime();
    if (elapsed > 300) return (elapsed / 1000).toFixed(1) + 's';
  }
  if (s.status === 'active') return 'جاري...';
  return '';
}

function _workflowCurrentStage(st, stagesKey) {
  const stages = st[stagesKey] || [];
  const active = stages.filter(s => s.status === 'active');
  if (active.length === 1) return active[0].id;
  if (active.length > 1) return active[0].id;
  if (!st.running) {
    const last = [...stages].reverse().find(s => s.status === 'done' || s.status === 'error');
    return last?.id || '';
  }
  const pending = stages.find(s => s.status === 'pending');
  return pending?.id || '';
}

function _workflowProgressFromStages(stages) {
  if (!stages?.length) return 0;
  const done = stages.filter(s => s.status === 'done' || s.status === 'error').length;
  const active = stages.some(s => s.status === 'active') ? 0.5 : 0;
  return Math.round((done + active) / stages.length * 100);
}

function _workflowStageLabel(stages, stageId) {
  if (!stageId || !stages?.length) return '';
  const hit = stages.find(s => s.id === stageId);
  return hit?.label || '';
}

function renderWorkflowPanel(st, prefix) {
  const fill = document.getElementById(prefix + '-progress-fill');
  const label = document.getElementById(prefix + '-progress-label');
  const stagesEl = document.getElementById(prefix + '-stages');
  const pointerEl = document.getElementById(prefix + '-workflow-pointer');
  if (!fill || !label || !stagesEl) return;

  const stages = st.stages || [];
  let progress = Number(st.progress);
  if (!Number.isFinite(progress) || (progress <= 0 && stages.length)) {
    progress = _workflowProgressFromStages(stages);
  }
  fill.style.width = progress + '%';
  const stageLabel = st.current_stage_label || _workflowStageLabel(stages, st.current_stage);
  const total = st.total_duration_ms ? ` | الإجمالي: ${(st.total_duration_ms / 1000).toFixed(1)}s` : '';
  label.textContent = stageLabel
    ? `${stageLabel} (${progress}%)${total}`
    : (st.running ? 'جاري التحليل...' : (stages.length ? 'اكتمل المسار' : '—'));
  const currentId = st.current_stage || '';
  let currentIdx = -1;
  if (stages.length) {
    currentIdx = stages.findIndex(s => s.status === 'active');
    if (currentIdx < 0) {
      currentIdx = stages.findIndex(s => currentId && s.id === currentId);
    }
    if (currentIdx < 0 && !st.running) {
      currentIdx = [...stages].reverse().findIndex(s => s.status === 'done' || s.status === 'error');
      if (currentIdx >= 0) currentIdx = stages.length - 1 - currentIdx;
    }
    const currentStage = currentIdx >= 0 ? stages[currentIdx] : null;

    if (pointerEl) {
      if (currentStage) {
        const pointerHtml = `
          <span class="workflow-pointer-dot" aria-hidden="true"></span>
          <span class="workflow-pointer-step">المرحلة ${currentIdx + 1} من ${stages.length}</span>
          <span class="workflow-pointer-label">${currentStage.label}</span>
          <span class="stage-current-marker">${st.running ? '● هنا الآن' : '◆ آخر نقطة'}</span>`;
        pointerEl.hidden = false;
        pointerEl.className = 'workflow-pointer' + (st.running ? ' running' : '');
        if (pointerEl._lastHtml !== pointerHtml) {
          pointerEl._lastHtml = pointerHtml;
          pointerEl.innerHTML = pointerHtml;
        }
      } else {
        pointerEl.hidden = true;
        pointerEl._lastHtml = '';
        pointerEl.innerHTML = '';
      }
    }

    const stagesHtml = stages.map((s, idx) => {
      const isCurrent = idx === currentIdx;
      const statusCls = s.status || 'pending';
      const icon = statusCls === 'done' ? '✓' : statusCls === 'active' ? '●' : statusCls === 'error' ? '✗' : '○';
      const pin = isCurrent ? '<span class="stage-pin">▼</span>' : '';
      const marker = isCurrent
        ? `<span class="stage-current-marker">${st.running ? 'هنا الآن' : 'آخر نقطة'}</span>`
        : '';
      const ring = isCurrent ? '<span class="stage-selected-ring" aria-hidden="true"></span>' : '';
      return `
      <div class="workflow-stage ${statusCls}${isCurrent ? ' current' : ''}${statusCls === 'active' ? ' active' : ''}"
           data-stage-id="${s.id || ''}" ${isCurrent ? 'aria-current="step"' : ''}>
        ${ring}
        <div class="stage-icon-wrap">
          <span class="stage-icon">${icon}</span>
          ${pin}
        </div>
        <div class="stage-body">
          <div class="stage-row">
            <strong>${marker}${idx + 1}. ${s.label}</strong>
            <span class="stage-duration">${formatStageDuration(s, st.running)}</span>
          </div>
          <p class="muted xs">${s.detail || ''}</p>
        </div>
      </div>`;
    }).join('');

    setInnerHTMLIfChanged(stagesEl, stagesHtml);

    if (currentIdx >= 0) {
      const currentEl = stagesEl.querySelector('.workflow-stage.current');
      const stageScrollKey = `${currentId}:${currentIdx}:${st.running ? 'run' : 'idle'}`;
      if (currentEl && workflowScrollKeys[prefix] !== stageScrollKey) {
        workflowScrollKeys[prefix] = stageScrollKey;
        requestAnimationFrame(() => scrollWorkflowStageIntoView(stagesEl, currentEl));
      }
    }
  } else if (pointerEl) {
    pointerEl.hidden = true;
  }
}

function renderAnalysisWorkflow(st) {
  const wf = {
    ...st,
    current_stage: _workflowCurrentStage(st, 'stages') || (st.mode !== 'atie' ? (st.current_stage || '') : ''),
  };
  renderWorkflowPanel(wf, 'analysis');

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
  const atieStages = (st.atie_stages && st.atie_stages.length) ? st.atie_stages : st.stages;
  const currentStage = _workflowCurrentStage(st, 'atie_stages') || st.current_atie_stage || st.current_stage || '';
  let progress = st.atie_progress ?? st.progress;
  if (!Number.isFinite(Number(progress)) || (Number(progress) <= 0 && atieStages?.length)) {
    progress = _workflowProgressFromStages(atieStages);
  }
  const wf = {
    progress,
    current_stage: currentStage,
    current_stage_label: st.current_atie_stage_label || st.current_stage_label
      || _workflowStageLabel(atieStages, currentStage),
    total_duration_ms: st.total_duration_ms,
    running: st.running,
    stages: atieStages,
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

function conditionTone(condition) {
  const c = String(condition || '').toLowerCase();
  if (c.includes('trending_up') || c.includes('صاعد')) return 'bullish';
  if (c.includes('trending_down') || c.includes('هابط')) return 'bearish';
  return 'neutral';
}

function signalTone(signal) {
  const s = String(signal || 'HOLD').toUpperCase();
  if (s === 'BUY') return 'bullish';
  if (s === 'SELL') return 'bearish';
  return 'neutral';
}

function applyMetricTone(wrapEl, tone) {
  if (!wrapEl) return;
  const t = 'tone-' + (tone || 'neutral');
  if (wrapEl.classList.contains(t)) return;
  wrapEl.classList.remove('tone-bullish', 'tone-bearish', 'tone-neutral');
  wrapEl.classList.add(t);
}

function setTextIfChanged(el, text) {
  if (!el) return;
  const next = text == null ? '' : String(text);
  if (el.textContent !== next) el.textContent = next;
}

function setInnerHTMLIfChanged(el, html) {
  if (!el) return false;
  if (el._lastHtml === html) return false;
  el._lastHtml = html;
  el.innerHTML = html;
  return true;
}

let _lastWorkflowFp = '';
let _lastOverviewFp = '';

function workflowDataFingerprint(st) {
  if (!st) return '';
  return JSON.stringify({
    stages: (st.stages || []).map(s => ({ id: s.id, status: s.status, detail: s.detail })),
    atie_stages: (st.atie_stages || []).map(s => ({ id: s.id, status: s.status, detail: s.detail })),
    progress: st.progress,
    atie_progress: st.atie_progress,
    current_stage: st.current_stage,
    current_atie_stage: st.current_atie_stage,
    current_stage_label: st.current_stage_label,
    current_atie_stage_label: st.current_atie_stage_label,
    running: st.running,
    explanation_loading: st.explanation_loading,
    parallel_status: st.parallel_status,
    total_duration_ms: st.total_duration_ms,
  });
}

function overviewDataFingerprint(st) {
  if (!st) return '';
  const merged = mergeOverviewStatus(st);
  const llm = getLlmSignal(merged);
  const atie = getAtieSignal(merged);
  const v = getVisionSignal(merged);
  return JSON.stringify({
    condition: merged.market_condition,
    regime: merged.market_regime,
    mqs: merged.market_quality,
    llm: llm ? { s: llm.signal, c: llm.confidence } : null,
    atie: atie ? { s: atie.signal, c: atie.confidence } : null,
    atie_fp: merged.atie_report?.enabled ? atieReportFingerprint(merged.atie_report) : null,
    ml: merged.ml_signal
      ? { s: merged.ml_signal.signal, c: merged.ml_signal.confidence, e: merged.ml_signal.error, n: merged.ml_signal.models_count }
      : null,
    rl: merged.rl_signal?.signal,
    ext: merged.external_data?.dxy,
    vision: v?.enabled ? { s: v.signal, c: v.confidence, m: v.decision_mode } : null,
    anomaly: merged.anomaly_report?.enabled ? merged.anomaly_report.severity : null,
    proj: merged.price_projection?.enabled,
    sig: merged.signal
      ? { s: merged.signal.signal, r: (merged.signal.reason || '').slice(0, 100), inf: merged.signal.inference_ms }
      : null,
    running: merged.running,
  });
}

function softUpdateWorkflowProgress(st) {
  ['analysis', 'atie'].forEach((prefix) => {
    const isAtie = prefix === 'atie';
    const stages = isAtie
      ? ((st.atie_stages && st.atie_stages.length) ? st.atie_stages : (st.stages || []))
      : (st.stages || []);
    let progress = isAtie ? (st.atie_progress ?? st.progress ?? 0) : (st.progress || 0);
    if ((!progress || progress <= 0) && stages.length) {
      progress = _workflowProgressFromStages(stages);
    }
    const fill = document.getElementById(prefix + '-progress-fill');
    const label = document.getElementById(prefix + '-progress-label');
    const stageId = isAtie
      ? (_workflowCurrentStage(st, 'atie_stages') || st.current_atie_stage || st.current_stage || '')
      : (_workflowCurrentStage(st, 'stages') || st.current_stage || '');
    const stageLabel = isAtie
      ? (st.current_atie_stage_label || st.current_stage_label || _workflowStageLabel(stages, stageId))
      : (st.current_stage_label || _workflowStageLabel(stages, stageId));
    if (fill) fill.style.width = `${progress}%`;
    if (label) {
      const total = st.total_duration_ms ? ` | الإجمالي: ${(st.total_duration_ms / 1000).toFixed(1)}s` : '';
      setTextIfChanged(
        label,
        stageLabel ? `${stageLabel} (${progress}%)${total}` : (st.running ? 'جاري التحليل...' : '—'),
      );
    }
  });
  if (!st?.running) return;
  const now = Date.now();
  const allStages = [...(st.stages || []), ...(st.atie_stages || [])];
  document.querySelectorAll('.workflow-stage.active').forEach((el) => {
    const stageId = el.dataset.stageId;
    const s = allStages.find(x => x.id === stageId);
    if (!s?.ts) return;
    const durEl = el.querySelector('.stage-duration');
    if (!durEl) return;
    const elapsed = now - new Date(s.ts).getTime();
    if (elapsed > 300) setTextIfChanged(durEl, `${(elapsed / 1000).toFixed(1)}s`);
  });
}

function resetAnalysisViewFingerprints() {
  _lastWorkflowFp = '';
  _lastOverviewFp = '';
}

let _workflowElapsedTimer = null;

function startWorkflowElapsedLocalTimer() {
  if (_workflowElapsedTimer) return;
  _workflowElapsedTimer = setInterval(() => {
    if (!lastAnalyzeStatus?.running) {
      stopWorkflowElapsedLocalTimer();
      return;
    }
    softUpdateWorkflowProgress(lastAnalyzeStatus);
  }, 500);
}

function stopWorkflowElapsedLocalTimer() {
  if (_workflowElapsedTimer) {
    clearInterval(_workflowElapsedTimer);
    _workflowElapsedTimer = null;
  }
}

function fmtLevelPrice(v) {
  if (v == null || v === '' || v === '—') return '—';
  const n = Number(v);
  return Number.isFinite(n) ? n.toFixed(2) : String(v);
}

function formatDecisionShort(decision, scale) {
  if (!decision?.signal) return '—';
  const bi = SIGNAL_BILINGUAL[decision.signal] || { ar: decision.signal };
  const conf = scale === 1
    ? `${(Number(decision.confidence) * 100).toFixed(0)}%`
    : `${normalizeConfidence10(decision.confidence).toFixed(1)}/10`;
  const confLabel = scale === 1 ? 'ثقة' : 'ثقة تحليل';
  return `${bi.ar} · ${confLabel} ${conf}`;
}

function getLlmTradeLevels(st) {
  const sig = st?.llm_signal || st?.signal;
  if (!sig) return { sl: '—', tp: '—', tp2: null };
  return {
    sl: fmtLevelPrice(sig.stop_loss),
    tp: fmtLevelPrice(sig.take_profit ?? sig.take_profit_1),
    tp2: sig.take_profit_2 != null ? fmtLevelPrice(sig.take_profit_2) : null,
  };
}

function getAtieTradeLevels(st) {
  const mgmt = st?.atie_report?.['14_trade_management_plan'] || {};
  return {
    sl: fmtLevelPrice(mgmt.stop_loss),
    tp: fmtLevelPrice(mgmt.take_profit_1),
    tp2: mgmt.take_profit_2 != null ? fmtLevelPrice(mgmt.take_profit_2) : null,
  };
}

function renderDecisionLevels(elId, levels) {
  const el = document.getElementById(elId);
  if (!el) return;
  if (!levels || (levels.sl === '—' && levels.tp === '—')) {
    el.innerHTML = '<p class="muted xs">وقف وجني — يظهر بعد التحليل</p>';
    return;
  }
  let html = `
    <div class="decision-level-item sl"><span class="lbl">وقف الخسارة</span><span class="val">${levels.sl}</span></div>
    <div class="decision-level-item tp"><span class="lbl">جني الأرباح</span><span class="val">${levels.tp}</span></div>`;
  if (levels.tp2 && levels.tp2 !== '—') {
    html += `<div class="decision-level-item tp"><span class="lbl">جني 2</span><span class="val">${levels.tp2}</span></div>`;
  }
  el.innerHTML = html;
}

function renderOverviewHeaderStatus(st) {
  const conditionRaw = st?.market_condition;
  const conditionLabel = conditionRaw
    ? (CONDITION_AR[conditionRaw] || conditionRaw)
    : '—';
  const condEl = document.getElementById('ov-market-condition');
  setTextIfChanged(condEl, conditionLabel);
  applyMetricTone(document.getElementById('ov-condition-wrap'), conditionRaw ? conditionTone(conditionRaw) : 'neutral');

  const regime = st?.market_regime || {};
  const mqs = st?.market_quality || {};
  const regimeEl = document.getElementById('ov-regime');
  const mqsEl = document.getElementById('ov-mqs');
  if (regimeEl) {
    setTextIfChanged(regimeEl, regime.ar || '—');
    applyMetricTone(document.getElementById('ov-regime-wrap'), regime.class?.includes('volatile') ? 'bearish' : regime.class?.includes('trending') ? 'bullish' : 'neutral');
  }
  if (mqsEl && mqs.enabled) {
    setTextIfChanged(mqsEl, `${mqs.score} (${mqs.grade || '—'})`);
    const mqsTone = mqs.score >= 75 ? 'bullish' : mqs.score >= 45 ? 'neutral' : 'bearish';
    applyMetricTone(document.getElementById('ov-mqs-wrap'), mqsTone);
  } else if (mqsEl) {
    setTextIfChanged(mqsEl, '—');
  }

  const llm = st ? getLlmSignal(st) : null;
  const atie = st ? getAtieSignal(st) : null;
  setTextIfChanged(document.getElementById('ov-llm-decision'), formatDecisionShort(llm, 10));
  setTextIfChanged(document.getElementById('ov-atie-decision'), formatDecisionShort(atie, 1));
  applyMetricTone(document.getElementById('ov-llm-decision-wrap'), llm?.signal ? signalTone(llm.signal) : 'neutral');
  applyMetricTone(document.getElementById('ov-atie-decision-wrap'), atie?.signal ? signalTone(atie.signal) : 'neutral');

  const finalSig = st?.signal;
  if (finalSig?.anomaly_pause) {
    const pauseNote = ' · إيقاف شذوذ';
    const llmEl = document.getElementById('ov-llm-decision');
    if (llmEl && llm && !llmEl.textContent.includes('إيقاف شذوذ')) {
      setTextIfChanged(llmEl, formatDecisionShort(llm, 10) + pauseNote);
    }
  }

  const sig = st?.signal;
  const infEl = document.getElementById('ov-inference-time');
  if (infEl) {
    const infMs = sig?.inference_ms ? `${sig.inference_ms}ms` : '—';
    const totalMs = st?.total_duration_ms ? `${(st.total_duration_ms / 1000).toFixed(1)}s` : '';
    setTextIfChanged(infEl, totalMs ? `${infMs} · ${totalMs}` : infMs);
  }

  renderOverviewVisionMetric(st);
  renderOverviewMlMetric(st);
}

function getVisionSignal(st) {
  return st?.vision_signal || null;
}

function renderOverviewVisionMetric(st) {
  const wrap = document.getElementById('ov-vision-decision-wrap');
  const arEl = document.querySelector('#ov-vision-decision .vision-ar');
  const enEl = document.querySelector('#ov-vision-decision .vision-en');
  if (!arEl || !enEl) return;

  const v = getVisionSignal(st);
  if (!v?.enabled) {
    arEl.textContent = '—';
    enEl.textContent = '—';
    applyMetricTone(wrap, 'neutral');
    return;
  }

  const sig = (v.signal || 'HOLD').toUpperCase();
  const bi = SIGNAL_BILINGUAL[sig] || { ar: sig, en: sig };
  arEl.textContent = bi.ar;
  enEl.textContent = bi.en;
  applyMetricTone(wrap, signalTone(sig));
}

function renderOverviewMlMetric(st) {
  const wrap = document.getElementById('ov-ml-decision-wrap');
  const arEl = document.querySelector('#ov-ml-decision .vision-ar');
  const enEl = document.querySelector('#ov-ml-decision .vision-en');
  if (!arEl || !enEl) return;

  const ml = st?.ml_signal || cachedOverviewInsights.ml_signal;
  if (!ml?.enabled || !ml?.signal) {
    if (ml?.error) {
      arEl.textContent = 'خطأ';
      enEl.textContent = 'ERROR';
    } else {
      arEl.textContent = '—';
      enEl.textContent = '—';
    }
    applyMetricTone(wrap, 'neutral');
    return;
  }

  const sig = (ml.signal || 'HOLD').toUpperCase();
  const bi = SIGNAL_BILINGUAL[sig] || { ar: sig, en: sig };
  arEl.textContent = bi.ar;
  enEl.textContent = bi.en;
  applyMetricTone(wrap, signalTone(sig));
}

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

function updateLdbMlSignal(ml) {
  const sigEl = document.getElementById('ldb-ml-signal');
  const confEl = document.getElementById('ldb-ml-conf');
  if (!sigEl) return;
  if (!ml?.enabled || !ml?.signal) {
    sigEl.className = 'ldb-signal hold';
    sigEl.querySelector('.sig-ar').textContent = ml?.error ? 'خطأ' : '—';
    sigEl.querySelector('.sig-en').textContent = ml?.error ? 'ERROR' : '—';
    if (confEl) confEl.textContent = ml?.error ? '' : '—';
    return;
  }
  const sig = ml.signal || 'HOLD';
  const bi = SIGNAL_BILINGUAL[sig] || { ar: sig, en: sig };
  sigEl.className = 'ldb-signal ' + sig.toLowerCase();
  sigEl.querySelector('.sig-ar').textContent = bi.ar;
  sigEl.querySelector('.sig-en').textContent = bi.en;
  if (confEl) {
    const confRaw = Number(ml.confidence);
    confEl.textContent = Number.isFinite(confRaw) ? `${(confRaw * 100).toFixed(0)}%` : '—';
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
      const confText = scale === 1
        ? `ثقة ${(confRaw * 100).toFixed(0)}%`
        : `ثقة تحليل ${normalizeConfidence10(confRaw).toFixed(1)}/10`;
      confEl.textContent = confText;
    }
  };

  setSignal('ldb-market', llm, 10);
  setSignal('ldb-atie', atie, 1);
  updateLdbMlSignal(st?.ml_signal || cachedOverviewInsights.ml_signal);

  const anBadge = document.getElementById('ldb-anomaly-badge');
  if (anBadge) {
    const ar = st?.anomaly_report;
    if (!ar?.enabled) {
      anBadge.textContent = '—';
      anBadge.className = 'ldb-anomaly-badge none';
    } else {
      const sev = ar.severity || 'none';
      const labels = { none: 'طبيعي', info: 'ملاحظة', warning: 'تحذير', critical: 'حرج' };
      anBadge.textContent = ar.count ? `${labels[sev] || sev} (${ar.count})` : (labels[sev] || 'طبيعي');
      anBadge.className = 'ldb-anomaly-badge ' + sev;
    }
  }
}

let overviewInsightsTimer = null;
let overviewInsightsInFlight = false;
const cachedOverviewInsights = {
  signal: null,
  llm_signal: null,
  signal_display: null,
  signal_explanation: null,
  market_condition: null,
  market_regime: null,
  market_quality: null,
  atie_report: null,
  ml_signal: null,
  anomaly_report: null,
  external_data: null,
  rl_signal: null,
  price_projection: null,
  vision_signal: null,
};

function stashOverviewInsights(st) {
  if (!st) return;
  if (st.signal) cachedOverviewInsights.signal = st.signal;
  if (st.llm_signal?.signal) cachedOverviewInsights.llm_signal = st.llm_signal;
  if (st.signal_display) cachedOverviewInsights.signal_display = st.signal_display;
  if (st.signal_explanation) cachedOverviewInsights.signal_explanation = st.signal_explanation;
  if (st.market_condition) cachedOverviewInsights.market_condition = st.market_condition;
  if (st.market_regime) cachedOverviewInsights.market_regime = st.market_regime;
  if (st.market_quality) cachedOverviewInsights.market_quality = st.market_quality;
  if (st.atie_report?.enabled) cachedOverviewInsights.atie_report = st.atie_report;
  if (st.ml_signal && (st.ml_signal.enabled || st.ml_signal.signal)) {
    cachedOverviewInsights.ml_signal = st.ml_signal;
  }
  if (st.anomaly_report?.enabled) cachedOverviewInsights.anomaly_report = st.anomaly_report;
  if (st.external_data && !st.external_data.error) cachedOverviewInsights.external_data = st.external_data;
  if (st.rl_signal?.enabled) cachedOverviewInsights.rl_signal = st.rl_signal;
  if (st.price_projection?.enabled) cachedOverviewInsights.price_projection = st.price_projection;
  if (st.vision_signal?.enabled) cachedOverviewInsights.vision_signal = st.vision_signal;
}

function withCachedOverviewInsights(st) {
  const merged = { ...(st || {}) };
  if (!merged.signal && cachedOverviewInsights.signal) merged.signal = cachedOverviewInsights.signal;
  if (!merged.llm_signal && cachedOverviewInsights.llm_signal) merged.llm_signal = cachedOverviewInsights.llm_signal;
  if (!merged.signal_display && cachedOverviewInsights.signal_display) {
    merged.signal_display = cachedOverviewInsights.signal_display;
  }
  if (!merged.signal_explanation && cachedOverviewInsights.signal_explanation) {
    merged.signal_explanation = cachedOverviewInsights.signal_explanation;
  }
  if (!merged.market_condition && cachedOverviewInsights.market_condition) {
    merged.market_condition = cachedOverviewInsights.market_condition;
  }
  if (!merged.market_regime && cachedOverviewInsights.market_regime) {
    merged.market_regime = cachedOverviewInsights.market_regime;
  }
  if (!merged.market_quality && cachedOverviewInsights.market_quality) {
    merged.market_quality = cachedOverviewInsights.market_quality;
  }
  if (!merged.atie_report?.enabled && cachedOverviewInsights.atie_report) {
    merged.atie_report = cachedOverviewInsights.atie_report;
  }
  if (!merged.ml_signal && cachedOverviewInsights.ml_signal) merged.ml_signal = cachedOverviewInsights.ml_signal;
  if (!merged.anomaly_report && cachedOverviewInsights.anomaly_report) {
    merged.anomaly_report = cachedOverviewInsights.anomaly_report;
  }
  if (!merged.external_data && cachedOverviewInsights.external_data) {
    merged.external_data = cachedOverviewInsights.external_data;
  }
  if (!merged.rl_signal && cachedOverviewInsights.rl_signal) merged.rl_signal = cachedOverviewInsights.rl_signal;
  if (!merged.vision_signal?.enabled && cachedOverviewInsights.vision_signal) {
    merged.vision_signal = cachedOverviewInsights.vision_signal;
  }
  if (!merged.price_projection && cachedOverviewInsights.price_projection) {
    merged.price_projection = cachedOverviewInsights.price_projection;
  }
  return merged;
}

/** دمج آخر تحليل مع تحديثات جزئية (ML/شذوذ) دون فقدان Analyze أو ATIE */
function mergeOverviewStatus(partial) {
  return withCachedOverviewInsights({ ...(lastAnalyzeStatus || {}), ...(partial || {}) });
}

function scheduleOverviewInsightsRefresh(st, proj) {
  if (overviewInsightsTimer) clearTimeout(overviewInsightsTimer);
  overviewInsightsTimer = setTimeout(() => refreshOverviewFutureInsights(st, proj), 200);
}

async function refreshOverviewFutureInsights(st, proj) {
  const base = mergeOverviewStatus(st);
  const needMl = !base.ml_signal || base.ml_signal.enabled !== true || !!base.ml_signal.error;
  const needAnomaly = !base.anomaly_report?.enabled || !!base.anomaly_report?.error;
  const needExt = !base.external_data?.dxy;
  const needVision = !getVisionSignal(base)?.enabled;

  if (needMl || needAnomaly || needExt || needVision) {
    if (overviewInsightsInFlight) {
      renderOverviewFutureInsights(base, proj ?? base.price_projection, { refreshing: true });
      return;
    }
    overviewInsightsInFlight = true;
    renderOverviewFutureInsights(base, proj ?? base.price_projection, { refreshing: true });
    try {
      const fetches = await Promise.all([
        needMl
          ? api('/api/ml/predict').catch(e => ({ enabled: false, error: e.message || 'فشل ML' }))
          : Promise.resolve(base.ml_signal),
        needAnomaly
          ? apiRaw('/api/anomaly/status').then(r => (r.ok ? r.data : { ...r.data, enabled: false, error: r.data?.error || 'فشل الشذوذ' }))
          : Promise.resolve(base.anomaly_report),
        needExt
          ? fetchExternalDataCached().catch(() => null)
          : Promise.resolve(base.external_data),
        needVision
          ? api('/api/vision/status').catch(() => null)
          : Promise.resolve(null),
      ]);
      const [ml, an, ext, visionStatus] = fetches;
      if (ml) {
        base.ml_signal = ml;
        if (lastAnalyzeStatus) lastAnalyzeStatus.ml_signal = ml;
        updateLdbMlSignal(ml);
        renderOverviewMlMetric(base);
        renderAnalysisMLInline(base);
      }
      if (an) base.anomaly_report = an;
      if (ext && !ext.error) base.external_data = ext;
      if (visionStatus) {
        const v = visionStatus.last_analysis_vision || visionStatus.last_result;
        if (v?.enabled) {
          base.vision_signal = v;
          if (lastAnalyzeStatus) lastAnalyzeStatus.vision_signal = v;
          renderOverviewVisionMetric(base);
        }
      }
      stashOverviewInsights(base);
    } catch (_) {
      /* ignore */
    } finally {
      overviewInsightsInFlight = false;
    }
  }

  stashOverviewInsights(base);
  renderOverviewFutureInsights(base, proj ?? base.price_projection);
}

function truncateOverviewText(s, max = 110) {
  if (!s) return '—';
  const t = String(s).trim();
  return t.length > max ? t.slice(0, max - 1) + '…' : t;
}

function overviewMetricHtml(label, value, wide = false) {
  const cls = wide ? 'overview-engine-metric wide' : 'overview-engine-metric';
  return `<div class="${cls}"><span class="lbl">${label}</span><span class="val">${escHtml(value ?? '—')}</span></div>`;
}

function _overviewVisionPatternsSummary(v) {
  const patterns = v?.patterns || [];
  if (!patterns.length) return '—';
  return patterns.slice(0, 2).map(p => {
    const name = p.label || p.name || 'نمط';
    const conf = p.confidence != null ? ` ${Math.round(p.confidence * 100)}%` : '';
    return `${name}${conf}`;
  }).join(' · ');
}

function _overviewVisionSrSummary(v) {
  const sup = v?.support_zones?.[0]?.price;
  const res = v?.resistance_zones?.[0]?.price;
  const parts = [];
  if (sup != null) parts.push(`دعم رؤية ${sup}`);
  if (res != null) parts.push(`مقاومة رؤية ${res}`);
  return parts.length ? parts.join(' · ') : '—';
}

function _overviewVisionMtfSummary(v) {
  const mtf = v?.mtf_alignment;
  if (!mtf?.enabled) return '—';
  const score = Math.round((mtf.alignment_score || 0) * 100);
  const sig = mtf.consensus_signal || '—';
  return `${score}% · ${sig}${mtf.aligned ? ' ✓' : ''}`;
}

function _overviewVisionCnnSummary(v) {
  const cnn = v?.cnn;
  if (!cnn?.signal) return '—';
  const conf = cnn.confidence != null ? ` ${Math.round(cnn.confidence * 100)}%` : '';
  return `${cnn.signal}${conf}`;
}

function _overviewVisionCrowdSummary(v) {
  const crowd = v?.crowd_signal;
  if (!crowd || crowd === '—') return '—';
  const bi = SIGNAL_BILINGUAL[crowd] || { ar: crowd };
  const strength = v.crowd_strength != null ? ` · ${Math.round(v.crowd_strength * 100)}%` : '';
  return `${bi.ar}${strength}`;
}

function renderOverviewVisionSummary(st) {
  const el = document.getElementById('overview-vision-summary');
  if (!el) return;

  const merged = mergeOverviewStatus(st);
  const v = getVisionSignal(merged);

  if (!v?.enabled) {
    setInnerHTMLIfChanged(
      el,
      '<p class="muted xs overview-engines-empty">شغّل <strong>تحليل فوري</strong> أو <strong>تحديث من MT5</strong> في تبويب الرؤية الحاسوبية</p>',
    );
    return;
  }

  const sig = (v.signal || 'HOLD').toUpperCase();
  const sigAction = sig.toLowerCase();
  const confPct = Math.round((Number(v.confidence) || 0) * 100);
  const trendText = v.trend_visual
    ? `${v.trend_visual}${v.trend_strength != null ? ` · ${Math.round(v.trend_strength * 100)}%` : ''}`
    : '—';
  const stability = v.signal_stability != null ? `${Math.round(v.signal_stability * 100)}%` : '—';
  const conflict = v.conflict_level != null ? `${Math.round(v.conflict_level * 100)}%` : '—';
  const mode = VISION_MODE_LABELS[v.decision_mode] || v.decision_mode || '—';
  const volume = v.volume_bias && v.volume_bias !== 'neutral'
    ? `${v.volume_bias}${v.volume_reading ? ` · ${v.volume_reading}` : ''}`
    : (v.volume_reading || '—');
  const tfMeta = [v.symbol, v.timeframe].filter(Boolean).join(' · ') || '—';
  const reason = truncateOverviewText(v.reason, 140);

  let badges = '';
  if (v.autonomous_override) badges += '<span class="overview-vision-badge override">تجاوز مستقل</span>';
  if (v.contrarian) badges += '<span class="overview-vision-badge contrarian">قرار معاكس</span>';
  if (v.anomaly_blocked) badges += '<span class="overview-vision-badge blocked">شذوذ — منع تجاوز</span>';
  if (v.regime_label) badges += `<span class="overview-vision-badge">${escHtml(v.regime_label)}</span>`;

  const visionHtml = `
    <div class="overview-engine-card vision">
      <div class="overview-engine-head">
        <span class="overview-engine-title">👁️ الرؤية الحاسوبية — ${escHtml(tfMeta)}</span>
        <span class="overview-engine-signal ${sigAction}">${SIGNAL_BILINGUAL[sig]?.ar || sig} · ${confPct}%</span>
      </div>
      ${badges ? `<div class="overview-vision-badges">${badges}</div>` : ''}
      <div class="overview-engine-metrics">
        ${overviewMetricHtml('نظام السوق', v.regime_label || v.regime)}
        ${overviewMetricHtml('الاتجاه البصري', trendText)}
        ${overviewMetricHtml('وضع القرار', mode)}
        ${overviewMetricHtml('استقرار الإشارة', stability)}
        ${overviewMetricHtml('مستوى التعارض', conflict)}
        ${overviewMetricHtml('محاذاة MTF', _overviewVisionMtfSummary(v))}
        ${overviewMetricHtml('الأنماط', _overviewVisionPatternsSummary(v))}
        ${overviewMetricHtml('دعم / مقاومة', _overviewVisionSrSummary(v))}
        ${overviewMetricHtml('انحياز الحجم', volume)}
        ${overviewMetricHtml('إجماع الآخرين', _overviewVisionCrowdSummary(v))}
        ${overviewMetricHtml('CNN', _overviewVisionCnnSummary(v))}
        ${overviewMetricHtml('الاستنتاج', reason, true)}
      </div>
      <button type="button" class="overview-engine-link" onclick="switchToTab('chart-vision')">التفاصيل ←</button>
    </div>`;
  setInnerHTMLIfChanged(el, visionHtml);
}

function renderOverviewEnginesSummary(st) {
  const el = document.getElementById('overview-engines-summary');
  if (!el) return;

  const merged = mergeOverviewStatus(st);
  const llm = getLlmSignal(merged);
  const atie = getAtieSignal(merged);
  const report = merged?.atie_report || merged?.signal?._atie_report;
  const ml = merged?.ml_signal;
  const rl = merged?.rl_signal;
  const ext = merged?.external_data;
  const sig = merged?.signal;
  const an = merged?.anomaly_report;

  const hasAnalyze = !!(llm?.signal || merged?.market_condition || merged?.signal?.reason);
  const hasAtie = !!(atie?.signal || report?.enabled);
  const hasMl = !!(ml?.enabled || ml?.signal || rl?.enabled || ext?.dxy || an?.enabled);

  if (!hasAnalyze && !hasAtie && !hasMl) {
    setInnerHTMLIfChanged(
      el,
      '<p class="muted xs overview-engines-empty">شغّل <strong>تحليل فوري</strong> لعرض أهم القيم من المحاور الثلاثة</p>',
    );
    return;
  }

  let html = '';

  if (hasAnalyze) {
    const sigAction = (llm?.signal || 'HOLD').toLowerCase();
    const conf10 = llm ? normalizeConfidence10(llm.confidence).toFixed(1) : '—';
    const condition = merged.market_condition
      ? (CONDITION_AR[merged.market_condition] || merged.market_condition)
      : '—';
    const regime = merged.market_regime?.ar || '—';
    const mqs = merged.market_quality?.enabled
      ? `${merged.market_quality.score} (${merged.market_quality.grade || '—'})`
      : '—';
    const levels = getLlmTradeLevels(merged);
    const reason = truncateOverviewText(
      merged.signal_explanation || sig?.reason || merged.signal_display?.summary
    );
    html += `
      <div class="overview-engine-card analyze">
        <div class="overview-engine-head">
          <span class="overview-engine-title">تحليل السوق — Analyze</span>
          <span class="overview-engine-signal ${sigAction}">${SIGNAL_BILINGUAL[llm?.signal]?.ar || llm?.signal || '—'} · ثقة تحليل ${conf10}/10</span>
        </div>
        <div class="overview-engine-metrics">
          ${overviewMetricHtml('حالة السوق', condition)}
          ${overviewMetricHtml('نظام السوق', regime)}
          ${overviewMetricHtml('جودة السوق MQS', mqs)}
          ${overviewMetricHtml('وقف الخسارة', levels.sl)}
          ${overviewMetricHtml('جني الأرباح', levels.tp)}
          ${overviewMetricHtml('الاستنتاج', reason, true)}
        </div>
        <button type="button" class="overview-engine-link" onclick="switchToTab('analysis')">التفاصيل ←</button>
      </div>`;
  } else {
    html += `
      <div class="overview-engine-card analyze">
        <div class="overview-engine-head"><span class="overview-engine-title">تحليل السوق — Analyze</span></div>
        <p class="muted xs">لا بيانات — شغّل التحليل</p>
      </div>`;
  }

  if (hasAtie) {
    const exec = report?.['1_executive_summary'] || {};
    const concluded = report?.['8_ai_discoveries']?.what_concluded || {};
    const risk = report?.['11_risk_assessment'] || {};
    const stat = report?.['4_statistical_analysis'] || {};
    const mgmt = report?.['14_trade_management_plan'] || {};
    const conf = report?.['10_confidence_score'] || {};
    const sigAction = (atie?.signal || 'HOLD').toLowerCase();
    const atieConf = atie
      ? `${(Number(atie.confidence) * 100).toFixed(0)}%`
      : conf.overall != null ? `${(conf.overall * 100).toFixed(0)}%` : '—';
    const headline = truncateOverviewText(exec.headline || concluded.most_likely_scenario);
    const keyPoint = truncateOverviewText((exec.key_points || [])[0], 90);
    html += `
      <div class="overview-engine-card atie">
        <div class="overview-engine-head">
          <span class="overview-engine-title">محرك الذكاء التداولي — ATIE</span>
          <span class="overview-engine-signal ${sigAction}">${SIGNAL_BILINGUAL[atie?.signal]?.ar || atie?.signal || '—'} · ${atieConf}</span>
        </div>
        <div class="overview-engine-metrics">
          ${overviewMetricHtml('الاتجاه المتوقع', concluded.expected_direction || stat.trend_direction)}
          ${overviewMetricHtml('مستوى المخاطر', risk.risk_level)}
          ${overviewMetricHtml('نسبة RR', risk.risk_reward_ratio || stat.risk_reward_ratio)}
          ${overviewMetricHtml('استمرار الاتجاه', stat.trend_continuation_probability != null ? `${(stat.trend_continuation_probability * 100).toFixed(0)}%` : '—')}
          ${overviewMetricHtml('وقف الخسارة', fmtLevelPrice(mgmt.stop_loss))}
          ${overviewMetricHtml('جني الأرباح', fmtLevelPrice(mgmt.take_profit_1))}
          ${overviewMetricHtml('الملخص', headline || keyPoint, true)}
        </div>
        <button type="button" class="overview-engine-link" onclick="switchToTab('intelligence')">التفاصيل ←</button>
      </div>`;
  } else {
    html += `
      <div class="overview-engine-card atie">
        <div class="overview-engine-head"><span class="overview-engine-title">محرك الذكاء التداولي — ATIE</span></div>
        <p class="muted xs">لا بيانات — شغّل التحليل</p>
      </div>`;
  }

  if (hasMl) {
    const mlSig = (ml?.signal || 'HOLD').toLowerCase();
    const mlConf = ml?.confidence != null ? `${Math.round(ml.confidence * 100)}%` : '—';
    const mlFusion = sig?.ml_confirms === true
      ? 'متوافق مع القرار'
      : sig?.ml_confirms === false
        ? 'متعارض مع القرار'
        : sig?.ml_decision || '—';
    const anLabels = { none: 'طبيعي', info: 'ملاحظة', warning: 'تحذير', critical: 'حرج' };
    const anLabel = an?.enabled ? (anLabels[an.severity] || an.severity) : '—';
    const votesSummary = Array.isArray(ml?.votes) && ml.votes.length
      ? ml.votes.slice(0, 3).map(v => `${v.model || '?'}:${v.signal}`).join(' · ')
      : '—';
    const rlText = rl?.enabled ? `${rl.signal} ${Math.round((rl.confidence || 0) * 100)}%` : '—';
    html += `
      <div class="overview-engine-card ml">
        <div class="overview-engine-head">
          <span class="overview-engine-title">محرك التعلم الآلي — ML</span>
          <span class="overview-engine-signal ${mlSig}">${SIGNAL_BILINGUAL[ml?.signal]?.ar || ml?.signal || '—'} · ${mlConf}</span>
        </div>
        <div class="overview-engine-metrics">
          ${overviewMetricHtml('نماذج مشاركة', ml?.models_count ?? '—')}
          ${overviewMetricHtml('طريقة الدمج', ml?.method)}
          ${overviewMetricHtml('إشارة RL', rlText)}
          ${overviewMetricHtml('DXY', ext?.dxy ? `${ext.dxy} (${ext.dxy_bias || ''})` : '—')}
          ${overviewMetricHtml('دمج في القرار', mlFusion)}
          ${overviewMetricHtml('كشف الشذوذ', anLabel)}
          ${overviewMetricHtml('أصوات النماذج', votesSummary, true)}
        </div>
        <button type="button" class="overview-engine-link" onclick="switchToTab('ml-engine')">التفاصيل ←</button>
      </div>`;
  } else {
    html += `
      <div class="overview-engine-card ml">
        <div class="overview-engine-head"><span class="overview-engine-title">محرك التعلم الآلي — ML</span></div>
        <p class="muted xs">لا بيانات — شغّل التحليل أو «تنبؤ فوري»</p>
      </div>`;
  }

  setInnerHTMLIfChanged(el, html);
  renderZcteDecisionPanel(merged, '-overview');
}

function renderOverviewAnomalySummary(report) {
  const sevEl = document.getElementById('overview-anomaly-severity');
  const listEl = document.getElementById('overview-anomaly-list');
  if (!listEl) return false;
  if (report?.error && !report?.enabled) {
    if (sevEl) { setTextIfChanged(sevEl, '—'); sevEl.className = 'anomaly-badge none'; }
    setInnerHTMLIfChanged(listEl, `<p class="muted xs negative">${report.error}</p>`);
    return false;
  }
  if (!report?.enabled) {
    if (sevEl) { setTextIfChanged(sevEl, '—'); sevEl.className = 'anomaly-badge none'; }
    setInnerHTMLIfChanged(listEl, '<p class="muted xs">لا بيانات بعد — شغّل التحليل</p>');
    return false;
  }
  const sev = report.severity || 'none';
  const labels = { none: 'طبيعي', info: 'ملاحظة', warning: 'تحذير', critical: 'حرج' };
  if (sevEl) {
    setTextIfChanged(sevEl, labels[sev] || sev);
    sevEl.className = 'anomaly-badge ' + sev;
  }
  const items = report.anomalies || [];
  if (!items.length) {
    setInnerHTMLIfChanged(listEl, '<p class="muted xs positive">لا شذوذ مكتشف — السوق ضمن النطاق الطبيعي</p>');
    return true;
  }
  const listHtml = items.map(a => `
    <div class="anomaly-item ${a.severity || 'info'}">
      <strong>${a.type || 'anomaly'}</strong>
      <div>${a.message || ''}</div>
    </div>`).join('') + (report.should_pause
    ? '<p class="negative xs" style="margin-top:.5rem">إيقاف التداول — شذوذ حرج</p>'
    : '');
  setInnerHTMLIfChanged(listEl, listHtml);
  return true;
}

function renderOverviewFutureInsights(st, proj, { refreshing = false } = {}) {
  st = mergeOverviewStatus(st);
  const emptyEl = document.getElementById('overview-future-empty');
  const mlEl = document.getElementById('overview-ml-summary');
  const detailsEl = document.getElementById('overview-projection-details');
  const ml = st?.ml_signal;
  const rl = st?.rl_signal;
  const ext = st?.external_data;
  const sig = st?.signal;

  let hasContent = false;

  if (mlEl) {
    let html = '';
    if (ml?.error) {
      hasContent = true;
      html += `<p class="muted xs negative">${ml.error}</p>`;
    } else if (ml?.enabled || (ml?.signal && ml.signal !== 'HOLD')) {
      hasContent = true;
      const conf = Math.round((ml.confidence || 0) * 100);
      html += `<div class="ml-overview-chip"><div class="val">${ml.signal || 'HOLD'}</div><div class="lbl">إشارة ML ${conf}%</div></div>`;
      if (ml.models_count) {
        html += `<div class="ml-overview-chip"><div class="val">${ml.models_count}</div><div class="lbl">نماذج مشاركة</div></div>`;
      }
      const votes = Array.isArray(ml.votes) ? ml.votes : [];
      if (votes.length) {
        html += votes.map(v => `
          <div class="ml-overview-chip">
            <div class="val xs">${v.signal || '—'}</div>
            <div class="lbl">${v.model || 'model'} · ${Math.round((v.confidence || 0) * 100)}%</div>
          </div>`).join('');
      }
      if (ml.method) {
        html += `<div class="ml-overview-chip"><div class="val xs">${ml.method}</div><div class="lbl">طريقة الدمج</div></div>`;
      }
    } else if (ml?.enabled && ml?.signal === 'HOLD') {
      hasContent = true;
      const conf = Math.round((ml.confidence || 0) * 100);
      html += `<div class="ml-overview-chip"><div class="val hold-text">HOLD</div><div class="lbl">انتظار · ${conf}%</div></div>`;
      const votes = Array.isArray(ml.votes) ? ml.votes : [];
      if (votes.length) {
        html += votes.map(v => `
          <div class="ml-overview-chip">
            <div class="val xs">${v.signal || '—'}</div>
            <div class="lbl">${v.model || 'model'} · ${Math.round((v.confidence || 0) * 100)}%</div>
          </div>`).join('');
      }
    } else if (ml && ml.enabled === false && !ml.error) {
      html += '<p class="muted xs">محرك ML معطّل — فعّله من الإعدادات</p>';
    } else if (!html && !refreshing) {
      html += '<p class="muted xs">لا توقعات ML — شغّل التحليل أو اضغط «تنبؤ فوري»</p>';
    }
    if (refreshing && hasContent) {
      html += '<p class="overview-ml-refreshing muted xs"><span class="spinner-inline"></span> جاري التحديث...</p>';
    }
    if (rl?.enabled) {
      hasContent = true;
      html += `<div class="ml-overview-chip"><div class="val">${rl.signal || '—'}</div><div class="lbl">RL ${Math.round((rl.confidence || 0) * 100)}%</div></div>`;
    }
    if (ext?.dxy) {
      hasContent = true;
      html += `<div class="ml-overview-chip"><div class="val">${ext.dxy}</div><div class="lbl">DXY ${ext.dxy_bias || ''}</div></div>`;
    }
    if (sig?.ml_decision) {
      hasContent = true;
      html += `<div class="ml-overview-chip"><div class="val xs">${sig.ml_confirms === true ? 'متوافق' : sig.ml_confirms === false ? 'متعارض' : sig.ml_decision}</div><div class="lbl">دمج ML في القرار</div></div>`;
    }
    if (html) {
      setInnerHTMLIfChanged(mlEl, html);
    } else if (refreshing && mlEl.childElementCount) {
      /* إبقاء العرض الحالي أثناء التحديث */
    } else {
      setInnerHTMLIfChanged(mlEl, '<p class="muted xs">جاري تحميل توقعات ML...</p>');
    }
  }

  if (renderOverviewAnomalySummary(st?.anomaly_report)) hasContent = true;

  if (proj?.enabled) {
    hasContent = true;
    if (detailsEl) detailsEl.style.display = 'block';
  } else if (detailsEl) {
    detailsEl.style.display = 'none';
  }

  if (emptyEl) {
    if (hasContent) emptyEl.setAttribute('hidden', '');
    else emptyEl.removeAttribute('hidden');
  }

  renderOverviewEnginesSummary(st);
  renderOverviewVisionSummary(st);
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
  renderDecisionLevels('overview-market-levels', getLlmTradeLevels(st));
  renderDecisionLevels('overview-atie-levels', getAtieTradeLevels(st));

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
      conflictEl.textContent = 'تعارض بين قرار تحليل السوق وقرار ATIE — يُنصح بالحذر قبل التنفيذ';
    } else if (st?.signal?.atie_boost) {
      conflictEl.style.display = 'block';
      conflictEl.style.borderColor = 'rgba(34,197,94,.35)';
      conflictEl.style.background = 'rgba(34,197,94,.08)';
      conflictEl.style.color = '#4ade80';
      conflictEl.textContent = 'اتفاق بين تحليل السوق وATIE — تأكيد مزدوج';
    } else {
      conflictEl.style.display = 'none';
    }
  }
}

function renderAnalyzeSummary(st) {
  if (!st) return;

  renderOverviewHeaderStatus(st);
  renderOverviewDecisions(st);

  const sig = st.signal;
  const atieReport = st.atie_report;
  if (!sig && !atieReport?.enabled) return;

  const reason = sig?.reason
    || atieReport?.['15_reasons_behind_decision']?.[0]?.reason
    || atieReport?.['1_executive_summary']?.headline
    || '—';
  const html = `
    <div class="analyze-summary-row wide">
      <div class="label">السبب</div>
      <div class="value">${String(reason).replace(/</g, '&lt;')}</div>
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

  const ovCond = document.getElementById('chart-condition');
  const condition = st.market_condition || '—';
  if (ovCond && condition !== '—') {
    ovCond.textContent = CONDITION_AR[condition] || condition;
  }

  renderOverviewEnginesSummary(st);
  renderOverviewVisionSummary(st);
}

function renderPriceProjection(st, { skipAutoRefresh = false } = {}) {
  const proj = st?.price_projection;
  const detailsEl = document.getElementById('overview-projection-details');
  const chartWrap = document.getElementById('overview-projection-chart');

  scheduleOverviewInsightsRefresh(st, proj);

  if (!proj?.enabled) {
    if (chartWrap && !chartWrap.data) {
      chartWrap.innerHTML = '<div class="chart-placeholder">يظهر بعد تشغيل التحليل الفوري</div>';
    }
    if (detailsEl) detailsEl.style.display = 'none';
    return;
  }

  if (detailsEl) detailsEl.style.display = 'block';

  const summaryEl = document.getElementById('overview-projection-summary');
  if (summaryEl) {
    const tf = proj.chart_data?.timeframe || '';
    const tracker = proj.tracker || {};
    const ver = tracker.version ? ` · إصدار v${tracker.version}` : '';
    summaryEl.innerHTML = `
      <div class="projection-chart-legend">
        <span class="projection-legend-item"><span class="projection-legend-swatch hist"></span> آخر 20 شمعة فعلية</span>
        <span class="projection-legend-item"><span class="projection-legend-swatch pred"></span> 3 شموع متوقعة</span>
      </div>
      <span>السعر الحالي: <strong>${proj.current_price}</strong></span>
      <span class="muted xs" style="margin-right:1rem"> | الإطار: ${tf || '—'} | الثقة: <strong>${proj.confidence_score}%</strong>${ver}</span>`;
  }

  renderProjectionChart(proj);
  if (!skipAutoRefresh && isOverviewTabActive()) overviewProjectionChartRefresher.reset();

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

  setTimeout(resizeChart, 120);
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
    pred.forEach((c) => {
      const isBull = +c.close >= +c.open;
      annotations.push({
        x: String(c.datetime),
        y: +c.high + yPad * 0.15,
        text: isBull ? 'صاعدة' : 'هابطة',
        showarrow: false,
        font: { color: isBull ? '#4ade80' : '#f87171', size: 11 },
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
  setTimeout(resizeChart, 120);
}

function renderAnalysisContext(st) {
  const bar = document.getElementById('analysis-context-bar');
  const regimeEl = document.getElementById('regime-badge');
  const mqsEl = document.getElementById('mqs-badge');
  const stabEl = document.getElementById('stability-badge');
  if (!bar) return;

  const regime = st?.market_regime || {};
  const mqs = st?.market_quality || {};
  const delta = st?.decision_delta || {};
  const sig = st?.signal || {};

  if (regime.ar || st.market_condition) {
    bar.hidden = false;
    if (regimeEl) {
      regimeEl.textContent = regime.ar || st.market_condition || '—';
      regimeEl.className = 'regime-badge ' + (regime.class || 'regime-neutral');
    }
  }

  if (mqsEl && mqs.enabled) {
    bar.hidden = false;
    mqsEl.textContent = `MQS ${mqs.score}`;
    mqsEl.className = 'mqs-badge ' + (mqs.score >= 75 ? 'mqs-good' : mqs.score >= 45 ? 'mqs-warn' : 'mqs-bad');
  }

  if (stabEl) {
    const unstable = sig.stability_hold || sig.pending_direction;
    stabEl.textContent = unstable ? '↔ غير مستقر' : '● مستقر';
    stabEl.className = 'stability-badge ' + (unstable ? 'stability-unstable' : 'stability-stable');
  }

  const warnEl = document.getElementById('analysis-risk-warnings');
  const warnings = st?.pre_trade_warnings || [];
  if (warnEl) {
    if (warnings.length) {
      warnEl.hidden = false;
      warnEl.innerHTML = warnings.map(w =>
        `<div class="warn-item ${w.level === 'high' ? 'high' : ''}">${escHtml(w.text)}</div>`
      ).join('');
    } else {
      warnEl.hidden = true;
      warnEl.innerHTML = '';
    }
  }

  const breakdownEl = document.getElementById('confidence-breakdown');
  const barsEl = document.getElementById('conf-bars');
  const breakdown = st?.confidence_breakdown || sig.confidence_breakdown;
  if (breakdownEl && barsEl && breakdown?.sources?.length) {
    breakdownEl.hidden = false;
    barsEl.innerHTML = breakdown.sources.map(s => {
      const pct = Math.min(100, Math.round(s.weight_pct || s.prob_action || 0));
      return `<div class="conf-bar-row">
        <span>${s.source.toUpperCase()}</span>
        <div class="conf-bar-track"><div class="conf-bar-fill" style="width:${pct}%"></div></div>
        <span>${s.action || '—'}</span>
      </div>`;
    }).join('');
  } else if (breakdownEl) {
    breakdownEl.hidden = true;
  }

  const deltaEl = document.getElementById('analysis-delta');
  if (deltaEl && delta.has_previous) {
    deltaEl.hidden = false;
    const ch = delta.signal_changed ? `تغيّر ${delta.previous_signal} → ${delta.current_signal}` : 'نفس الاتجاه';
    deltaEl.textContent = `Δ منذ آخر تحليل: ${ch} | Δثقة ${delta.confidence_delta >= 0 ? '+' : ''}${delta.confidence_delta}`;
  } else if (deltaEl) {
    deltaEl.hidden = true;
  }
}

function renderAnalysisResult(st) {
  const sig = st.signal;
  if (!sig) return;
  const display = st.signal_display || {};
  const confRaw = sig.adjusted_confidence ?? sig.confidence ?? display.confidence_10;
  const conf10 = confRaw > 10 ? confRaw / 10 : confRaw;

  renderAnalysisContext(st);
  renderExplainTree(st);
  renderSignal(sig, 'analysis-signal');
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
  stashOverviewInsights(st);
  renderAnalyzeSummary(st);
  renderLiveDecisionsBar(st);
  renderAnalysisMLInline(st);
  renderDecisionSources(st);
  renderZcteDecisionPanel(st);
  renderZcteDecisionPanel(st, '-overview');
}

function isZctePanelVisible(st) {
  const zcteOn = configRaw?.zcte?.enabled || st?.signal?.zcte_enabled;
  if (!zcteOn) return false;
  if (configRaw?.zcte?.show_decision_panel) return true;
  return !!(
    configRaw?.intelligence_engine?.auto_trade
    || st?.zcte_decision_brief
    || st?.signal?.zcte_decision_brief
    || (st?.signal?.engine_votes || []).length
  );
}

function _weightFromBreakdown(breakdown, source) {
  const row = (breakdown || []).find(s => String(s.source).toLowerCase() === source);
  return row ? `${row.weight_pct}% → ${row.action}` : '';
}

function renderDecisionSources(st) {
  const panel = document.getElementById('decision-sources-panel');
  const grid = document.getElementById('decision-sources-grid');
  const metaEl = document.getElementById('decision-ml-meta');
  if (!panel || !grid) return;

  const sig = st?.signal || {};
  const llm = st?.llm_signal || {};
  const ml = st?.ml_signal || {};
  const rl = st?.rl_signal || {};
  const vision = st?.vision_signal || {};
  const atie = st?.atie_report || {};
  const breakdown = st?.confidence_breakdown?.sources || [];
  const engineVotes = sig.engine_votes || st?.decision_meta?.votes || [];

  const cards = [];
  const llmSig = llm.signal || sig._llm_signal;
  if (llm.signal || st?.llm_signal) {
    const conf = llm.confidence > 10 ? llm.confidence / 10 : (llm.confidence || sig.confidence);
    cards.push({
      cls: 'src-llm', name: 'LLM (Mistral)', signal: llm.signal || '—',
      detail: conf ? `${Number(conf).toFixed(1)}/10` : '—',
      weight: _weightFromBreakdown(breakdown, 'llm'),
    });
  }
  if (atie?.enabled) {
    const act = atie['12_trading_decision']?.action || 'HOLD';
    const conf = atie['10_confidence_score']?.overall;
    cards.push({
      cls: 'src-atie', name: 'ATIE', signal: act,
      detail: conf != null ? `${Math.round(conf * 100)}%` : '—',
      weight: _weightFromBreakdown(breakdown, 'atie'),
    });
  }
  if (ml?.enabled !== false) {
    const mconf = Math.round((ml.confidence || 0) * 100);
    cards.push({
      cls: 'src-ml', name: 'ML (مدرب)', signal: ml.signal || 'HOLD',
      detail: ml.models_count ? `${mconf}% · ${ml.models_count} نموذج` : `${mconf}%`,
      weight: _weightFromBreakdown(breakdown, 'ml'),
    });
  }
  if (rl?.enabled) {
    cards.push({
      cls: 'src-ml', name: 'RL', signal: rl.signal || 'HOLD',
      detail: `${Math.round((rl.confidence || 0) * 100)}%`,
      weight: _weightFromBreakdown(breakdown, 'rl'),
    });
  }
  if (vision?.enabled) {
    cards.push({
      cls: 'src-atie', name: 'Vision', signal: vision.signal || 'HOLD',
      detail: `${Math.round((vision.calibrated_confidence || vision.confidence || 0) * 100)}%`,
      weight: _weightFromBreakdown(breakdown, 'vision'),
    });
  }
  if (sig.signal && !cards.length) {
    cards.push({ cls: '', name: 'القرار النهائي', signal: sig.signal, detail: String(sig.confidence ?? '—'), weight: '' });
  }

  const show = cards.length > 0 || engineVotes.length > 0;
  panel.hidden = !show;
  if (!show) return;

  let html = cards.map(c => `
    <div class="decision-source-card ${c.cls}">
      <div class="src-name">${escHtml(c.name)}</div>
      <div class="src-signal signal-${(c.signal || 'hold').toLowerCase()}">${escHtml(c.signal)}</div>
      <div class="src-weight">${escHtml(c.detail)}${c.weight ? ' · ' + escHtml(c.weight) : ''}</div>
    </div>`).join('');

  if (engineVotes.length) {
    html += engineVotes.slice(0, 8).map(v => `
      <div class="decision-source-card">
        <div class="src-name">ZCTE · ${escHtml(v.engine_id || v.source || '—')}</div>
        <div class="src-signal">${escHtml(v.action || '—')}</div>
        <div class="src-weight">وزن ${Math.round((v.effective_weight || v.weight || 0) * 100)}%</div>
      </div>`).join('');
  }
  grid.innerHTML = html;

  if (metaEl) {
    const meta = ml.meta_filter || {};
    const votes = (ml.votes || []).map(v => `${v.model}:${v.signal}`).join(', ');
    const parts = [];
    if (votes) parts.push(`تصويت ML: ${votes}`);
    if (meta.enabled) {
      parts.push(`Meta-model: ${meta.take_trade ? 'يسمح بالتداول' : 'يرفض'} (${Math.round((meta.probability || 0) * 100)}%)`);
    } else if (ml.enabled && ml.signal && ml.signal !== 'HOLD') {
      parts.push('Meta-model: غير محمّل — شغّل تدريب ML من تبويب ML');
    }
    if (st?.signal?.anomaly_pause) {
      parts.push('⚠ إيقاف مؤقت بسبب شذوذ حرج — القرار النهائي HOLD');
    } else if (st?.anomaly_report?.anomalies?.length) {
      const spreadAnom = st.anomaly_report.anomalies.find(a => a.type === 'spread_anomaly');
      if (spreadAnom) {
        parts.push(`سبريد: ${spreadAnom.spread_pips} نقطة (حد ${spreadAnom.spread_threshold || '—'})`);
      }
    }
    if (st?.trade_memory_reconciled) {
      parts.push(`مزامنة صفقات: ${st.trade_memory_reconciled}`);
    }
    metaEl.textContent = parts.join(' · ') || 'النماذج المدربة تُحمَّل من data/ml_models/ وتُدمج في كل تحليل';
  }
}

function isAutoTradeEnabled() {
  return !!(configRaw?.intelligence_engine?.auto_trade || configRaw?.zcte?.show_decision_panel);
}

function renderZcteDecisionPanel(st, suffix = '') {
  const panel = document.getElementById('zcte-decision-panel' + suffix);
  const summaryEl = document.getElementById('zcte-decision-summary' + suffix);
  const axesEl = document.getElementById('zcte-decision-axes' + suffix);
  const enginesEl = document.getElementById('zcte-decision-engines' + suffix);
  const rationaleEl = document.getElementById('zcte-decision-rationale' + suffix);
  if (!panel) return;

  const brief = st?.zcte_decision_brief || st?.signal?.zcte_decision_brief || st?.decision_meta?.zcte_decision_brief;
  const engineVotes = st?.signal?.engine_votes || [];
  const show = isZctePanelVisible(st) && (
    (brief && Object.keys(brief).length > 0) || engineVotes.length > 0
  );

  panel.hidden = !show;
  if (!show) return;

  if (!brief || !Object.keys(brief).length) {
    if (summaryEl) summaryEl.innerHTML = '<p class="muted xs">ملخص ZCTE — راجع بطاقات المصادر أعلاه</p>';
    if (enginesEl && engineVotes.length) {
      enginesEl.innerHTML = `
        <div class="zcte-engine-row header"><span>المحرك</span><span>إشارة</span><span>ثقة</span><span>الوزن</span><span>—</span></div>
        ${engineVotes.map(v => `<div class="zcte-engine-row">
          <span>${escHtml(v.engine_id || v.source || '—')}</span>
          <span>${escHtml(v.action || '—')}</span>
          <span>${Math.round((v.confidence || 0) * 100)}%</span>
          <span>${Math.round((v.effective_weight || v.weight || 0) * 100)}%</span>
          <span>—</span>
        </div>`).join('')}`;
    }
    return;
  }

  const score = brief.decision_score ?? 0;
  const scoreCls = score >= 80 ? 'score-high' : score >= 60 ? 'score-mid' : 'score-low';
  const action = brief.display_action || brief.action || 'HOLD';

  if (summaryEl) {
    summaryEl.innerHTML = `
      <div class="zcte-metric"><div class="zcte-metric-label">القرار</div><div class="zcte-metric-value">${action}</div></div>
      <div class="zcte-metric"><div class="zcte-metric-label">Decision Score</div><div class="zcte-metric-value ${scoreCls}">${score}/100</div></div>
      <div class="zcte-metric"><div class="zcte-metric-label">وضع التنفيذ</div><div class="zcte-metric-value">${brief.execution_mode || '—'}</div></div>
      <div class="zcte-metric"><div class="zcte-metric-label">حجم اللوت</div><div class="zcte-metric-value">${Math.round((brief.position_size_multiplier || 0) * 100)}%</div></div>
      <div class="zcte-metric"><div class="zcte-metric-label">التعارض</div><div class="zcte-metric-value">${Math.round((brief.conflict_index || 0) * 100)}%</div></div>
    `;
  }

  if (axesEl && brief.axes?.length) {
    axesEl.innerHTML = brief.axes.map(a =>
      `<span class="zcte-axis-chip" title="${escHtml(a.detail || '')}">${escHtml(a.axis)}: ${a.score}</span>`
    ).join('');
  }

  if (enginesEl && brief.engines?.length) {
    const rows = brief.engines.map(e => {
      const cls = e.action === 'BUY' ? 'buy' : e.action === 'SELL' ? 'sell' : '';
      return `<div class="zcte-engine-row ${cls}">
        <span>${escHtml(e.engine_label)}</span>
        <span class="engine-action">${e.action}</span>
        <span>${e.confidence}%</span>
        <span>وزن ${e.weight_pct}%</span>
        <span>موثوقية ${e.reliability_pct}%</span>
      </div>`;
    }).join('');
    enginesEl.innerHTML = `
      <div class="zcte-engine-row header"><span>المحرك</span><span>إشارة</span><span>ثقة</span><span>الوزن</span><span>الموثوقية</span></div>
      ${rows}`;
  }

  if (rationaleEl) {
    const items = [];
    if (brief.meta_narrative) items.push(`<li class="zcte-meta-narrative">${escHtml(brief.meta_narrative)}</li>`);
    if (brief.meta_recommendation) items.push(`<li><strong>توصية:</strong> ${escHtml(brief.meta_recommendation)}</li>`);
    if (brief.monte_carlo?.interpretation) items.push(`<li class="muted">${escHtml(brief.monte_carlo.interpretation)}</li>`);
    (brief.rationale || []).forEach(r => items.push(`<li>${escHtml(r)}</li>`));
    rationaleEl.innerHTML = items.length ? `<ul class="zcte-rationale">${items.join('')}</ul>` : '';
  }
}

async function pollZcteStatus() {
  if (!configRaw?.zcte?.enabled) {
    const panel = document.getElementById('zcte-reliability-panel');
    if (panel) panel.hidden = true;
    return;
  }
  try {
    const [data, experts, reliability] = await Promise.all([
      api('/api/zcte/status'),
      api('/api/zcte/experts').catch(() => ({ experts: [] })),
      api('/api/zcte/reliability').catch(() => null),
    ]);
    if (reliability && !reliability.error) {
      data.reliability = reliability;
    }
    data.experts = experts.experts || [];
    renderZcteReliabilityPanel(data);
  } catch (_) {}
}

function renderZcteReliabilityPanel(data) {
  const panel = document.getElementById('zcte-reliability-panel');
  if (!panel) return;
  panel.hidden = !data?.enabled;
  if (!data?.enabled) return;

  const waitEl = document.getElementById('zcte-wait-banner');
  if (waitEl) {
    const ws = data.wait_state;
    if (ws?.pending_direction) {
      waitEl.hidden = false;
      waitEl.textContent = `ZCTE WAIT: انتظار تأكيد ${ws.pending_direction} — Score ${ws.decision_score ?? '—'}`;
    } else {
      waitEl.hidden = true;
    }
  }

  const shadowEl = document.getElementById('zcte-shadow-stats');
  if (shadowEl && data.shadow) {
    const s = data.shadow;
    const agreePct = s.agreement_rate > 1 ? s.agreement_rate : Math.round((s.agreement_rate ?? 0) * 100);
    shadowEl.innerHTML = `
      <div class="zcte-metric"><div class="zcte-metric-label">Shadow مقارنات</div><div class="zcte-metric-value">${s.total_comparisons ?? s.total ?? 0}</div></div>
      <div class="zcte-metric"><div class="zcte-metric-label">اتفاق ZCTE/Legacy</div><div class="zcte-metric-value">${agreePct}%</div></div>
      <div class="zcte-metric"><div class="zcte-metric-label">اختلافات</div><div class="zcte-metric-value">${s.disagreements ?? 0}</div></div>
    `;
  }

  const relEl = document.getElementById('zcte-reliability-table');
  const engines = data.reliability?.engines || {};
  if (relEl && Object.keys(engines).length) {
    const rows = Object.entries(engines).map(([id, e]) => `
      <div class="zcte-engine-row">
        <span>${escHtml(id)}</span>
        <span>${e.reliability ?? '—'}</span>
        <span>WR ${e.win_rate ?? 0}%</span>
        <span>PF ${e.profit_factor ?? '—'}</span>
        <span>n=${e.total ?? 0}</span>
      </div>`).join('');
    relEl.innerHTML = `
      <div class="zcte-engine-row header"><span>محرك</span><span>موثوقية</span><span>فوز</span><span>PF</span><span>عيّنة</span></div>
      ${rows}`;
  }

  const expertsEl = document.getElementById('zcte-experts-list');
  if (expertsEl && data.experts?.length) {
    expertsEl.innerHTML = data.experts.map(e =>
      `<span class="zcte-axis-chip">${escHtml(e.label || e.id)} <span class="muted">v${e.version || '1'}</span></span>`
    ).join('');
  }

  const wfEl = document.getElementById('zcte-walk-forward');
  if (wfEl && data.walk_forward?.enabled) {
    const wf = data.walk_forward;
    wfEl.textContent = `Walk-Forward: ${wf.windows} نافذة · متوسط WR ${wf.avg_win_rate}% · ${wf.stable ? 'مستقر' : 'متذبذب'}`;
  }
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

function renderAtieReport(report, force = false, analyzeSt = null) {
  const panel = document.getElementById('atie-panel');
  const empty = document.getElementById('atie-empty-state');
  if (!panel || !report?.enabled) {
    if (panel) panel.style.display = 'none';
    if (empty) empty.style.display = 'block';
    if (!report?.enabled) {
      lastAtieReport = null;
      lastRenderedAtieReportKey = '';
    }
    return;
  }
  const reportKey = atieReportFingerprint(report);
  if (!force && reportKey === lastRenderedAtieReportKey) return;
  lastRenderedAtieReportKey = reportKey;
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
    ['اتجاه الاتجاه', v => v.trend_direction],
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
      ${reasons.map(r => `<div class="reasoning-item"><strong>${r.source}</strong><p class="xs">${r.reason}</p></div>`).join('')}
      ${(report['13_alternative_scenarios'] || []).length ? `
      <div class="atie-section-title" style="margin-top:1rem">سيناريوهات بديلة</div>
      ${(report['13_alternative_scenarios'] || []).map(s => `
        <div class="atie-scenario"><strong>${s.scenario}</strong> — احتمال ${((s.probability || 0) * 100).toFixed(0)}%
          <span class="muted xs"> | محفّز: ${s.trigger || ''}</span></div>`).join('')}` : ''}
      <div class="atie-section-title" style="margin-top:1rem">المركّب (${((conf.composite_score || 0) * 100).toFixed(0)}%)</div>
      <div class="atie-composite-bar"><div class="atie-composite-fill" style="width:${((conf.composite_score || 0.5) * 100).toFixed(0)}%"></div></div>`;
  }

  renderAtieLayerBreakdown(report);
  renderAtieMtfDetail(report);
  renderAtieKnowledgeTab(report);
  renderAtieAuditTab(report);
  renderAtieEvTab(report);
  renderAtieCalibrationTab(report);
  renderAtiePerformanceTab(report);
  renderAtieSessionTab(report);
  renderAtieFusionTab(analyzeSt || lastAnalyzeStatus);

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

function renderAtieLayerBreakdown(report) {
  const el = document.getElementById('atie-tab-layers');
  if (!el) return;
  const rows = report['17_layer_breakdown'] || [];
  if (!rows.length) {
    el.innerHTML = '<p class="muted xs">لا تفاصيل طبقات — شغّل تحليل ATIE</p>';
    return;
  }
  el.innerHTML = `
    <p class="muted xs">كل شريط = score اتجاهي (0% بيع قوي ← → 100% شراء قوي). العرض = مساهمة في القرار.</p>
    <div class="atie-layer-bars">${rows.map(r => {
      const pct = Math.round((r.score || 0.5) * 100);
      const dirClass = r.direction === 'BUY' ? 'buy' : r.direction === 'SELL' ? 'sell' : 'neutral';
      return `<div class="atie-layer-row">
        <div class="atie-layer-head"><span>${r.label || r.layer}</span>
          <span class="atie-layer-meta">w ${((r.weight || 0) * 100).toFixed(0)}% · مساهمة ${(r.contribution_pct || 0).toFixed(1)}%</span></div>
        <div class="atie-layer-track"><div class="atie-layer-fill ${dirClass}" style="width:${pct}%"></div></div>
        <div class="atie-layer-foot"><span>${r.signal || '—'}</span><span>${pct}%</span></div>
      </div>`;
    }).join('')}</div>`;
}

function renderAtieMtfDetail(report) {
  const el = document.getElementById('atie-tab-mtf');
  if (!el) return;
  const mtf = report['19_mtf_detail'] || {};
  if (!mtf.available) {
    el.innerHTML = '<p class="muted xs">بيانات MTF غير متوفرة</p>';
    return;
  }
  const tfs = mtf.timeframes || [];
  el.innerHTML = `
    <div class="atie-grid">
      <div class="atie-card"><div class="atie-card-label">توافق MTF</div><div class="atie-card-value">${mtf.confluence_score ?? '—'}%</div></div>
      <div class="atie-card"><div class="atie-card-label">التوصية</div><div class="atie-card-value xs">${mtf.recommended_action || '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">الاتجاه الرئيسي</div><div class="atie-card-value">${mtf.primary_trend || '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">محاذاة</div><div class="atie-card-value">${((mtf.signal_alignment || 0) * 100).toFixed(0)}%</div></div>
    </div>
    <div class="atie-section-title" style="margin-top:1rem">الأطر الزمنية (شموع مغلقة)</div>
    <div class="atie-mtf-table">${tfs.map(tf => `
      <div class="atie-pattern-row">
        <div class="pattern-name">${tf.timeframe}</div>
        <div class="pattern-meta">${tf.trend} | RSI ${tf.rsi} | MACD ${tf.macd} | ADX ${tf.adx} | ${tf.pattern || '—'}</div>
      </div>`).join('') || '<p class="muted xs">—</p>'}</div>
    <p class="muted xs" style="margin-top:.75rem">${mtf.summary || ''}</p>`;
}

function renderAtieKnowledgeTab(report) {
  const el = document.getElementById('atie-tab-knowledge');
  if (!el) return;
  const kn = report['9_learned_knowledge'] || {};
  const store = kn.store_status || {};
  const matching = kn.matching_patterns || [];
  const rules = kn.learned_rules || [];
  el.innerHTML = `
    <div class="atie-grid">
      <div class="atie-card"><div class="atie-card-label">أنماط إجمالي</div><div class="atie-card-value">${store.total_patterns || 0}</div></div>
      <div class="atie-card"><div class="atie-card-label">مُتحقَّق</div><div class="atie-card-value">${store.validated_patterns || 0}</div></div>
      <div class="atie-card"><div class="atie-card-label">قواعد</div><div class="atie-card-value">${store.learned_rules || 0}</div></div>
      <div class="atie-card"><div class="atie-card-label">توقّعات</div><div class="atie-card-value">${store.predictions_tracked || 0}</div></div>
    </div>
    <div class="atie-section-title" style="margin-top:1rem">أنماط مطابقة (${matching.length})</div>
    ${matching.length ? matching.map(p => `
      <div class="atie-pattern-row">
        <div class="pattern-name">${p.name || p.id || '—'}</div>
        <div class="pattern-meta">تشابه ${((p.similarity || 0) * 100).toFixed(0)}% | نجاح ${((p.success_rate || 0) * 100).toFixed(0)}% | ${p.direction || '—'}</div>
      </div>`).join('') : '<p class="muted xs">لا مطابقات في هذه الجلسة</p>'}
    <div class="atie-section-title" style="margin-top:1rem">قواعد متعلّمة</div>
    ${rules.length ? rules.map(r => `
      <div class="reasoning-item"><strong>${r.rule || '—'}</strong><p class="muted xs">ثقة ${((r.confidence || 0) * 100).toFixed(0)}%</p></div>`).join('') : '<p class="muted xs">—</p>'}`;
}

function renderAtieAuditTab(report) {
  const el = document.getElementById('atie-tab-audit');
  if (!el) return;
  const audit = report['18_decision_audit'] || {};
  const conflicts = audit.layer_conflicts || [];
  const dominant = audit.dominant_layers || [];
  el.innerHTML = `
    <div class="atie-grid">
      <div class="atie-card"><div class="atie-card-label">المركّب</div><div class="atie-card-value">${((audit.composite_score || 0) * 100).toFixed(1)}%</div></div>
      <div class="atie-card"><div class="atie-card-label">تعارضات طبقات</div><div class="atie-card-value">${audit.layer_conflicts_count || 0}</div></div>
      <div class="atie-card"><div class="atie-card-label">تأثير LLM</div><div class="atie-card-value xs">${audit.llm_influenced ? 'نعم' : 'لا'}</div></div>
      <div class="atie-card"><div class="atie-card-label">إصدار التقرير</div><div class="atie-card-value">v${report.report_version || 1}</div></div>
    </div>
    <div class="atie-section-title" style="margin-top:1rem">طبقات مهيمنة</div>
    ${dominant.length ? dominant.map(d => `
      <div class="atie-pattern-row"><div class="pattern-name">${d.label || d.layer}</div>
        <div class="pattern-meta">${d.direction} | score ${((d.score || 0) * 100).toFixed(0)}% | مساهمة ${(d.contribution_pct || 0).toFixed(1)}%</div></div>`).join('') : '<p class="muted xs">—</p>'}
    <div class="atie-section-title" style="margin-top:1rem">تعارضات مع القرار النهائي</div>
    ${conflicts.length ? conflicts.map(c => `
      <div class="atie-pattern-row atie-conflict-row"><div class="pattern-name">${c.label || c.layer}</div>
        <div class="pattern-meta">إشارة الطبقة: ${c.signal} ≠ القرار</div></div>`).join('') : '<p class="muted xs">لا تعارضات — اتساق جيد بين الطبقات</p>'}`;
}

function renderAtieEvTab(report) {
  const el = document.getElementById('atie-tab-ev');
  if (!el) return;
  const ev = report['20_expected_value'] || {};
  if (!Object.keys(ev).length) {
    el.innerHTML = '<p class="muted xs">لا بيانات EV — شغّل تحليل ATIE</p>';
    return;
  }
  const edgeClass = ev.positive_edge ? 'atie-risk-low' : 'atie-risk-high';
  el.innerHTML = `
    <div class="atie-grid">
      <div class="atie-card"><div class="atie-card-label">احتمال الفوز</div><div class="atie-card-value">${((ev.win_probability || 0) * 100).toFixed(0)}%</div></div>
      <div class="atie-card"><div class="atie-card-label">R:R</div><div class="atie-card-value">${ev.risk_reward ?? '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">Expected Value (R)</div><div class="atie-card-value ${edgeClass}">${ev.expected_value_r ?? '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">Edge Ratio</div><div class="atie-card-value">${ev.edge_ratio ?? '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">Kelly كامل</div><div class="atie-card-value">${((ev.full_kelly || 0) * 100).toFixed(1)}%</div></div>
      <div class="atie-card"><div class="atie-card-label">Half-Kelly (مُوصى)</div><div class="atie-card-value">${ev.recommended_risk_pct ?? '—'}%</div></div>
      <div class="atie-card"><div class="atie-card-label">تكلفة السبريد (R)</div><div class="atie-card-value">${ev.spread_cost_r ?? ev.spread_cost_pct ?? '—'}</div></div>
    </div>
    <p class="muted xs" style="margin-top:.75rem">${ev.positive_edge ? 'Edge إيجابي — قيمة متوقعة موجبة' : 'Edge سلبي — حذر من الدخول'}</p>
    ${report['24_position_sizing']?.recommended_risk_pct != null ? `<p class="muted xs">حجم الصفقة المقترح: ${report['24_position_sizing'].recommended_risk_pct}% من الرصيد (Half-Kelly)</p>` : ''}`;
}

function renderAtieSessionTab(report) {
  const el = document.getElementById('atie-tab-session');
  if (!el) return;
  const sess = report['23_session'] || {};
  if (!sess.available) {
    el.innerHTML = '<p class="muted xs">لا بيانات جلسة — شغّل تحليل ATIE</p>';
    return;
  }
  const recClass = sess.recommendation === 'trade' ? 'atie-risk-low'
    : sess.recommendation === 'caution' ? 'atie-risk-medium' : 'atie-risk-high';
  el.innerHTML = `
    <div class="atie-grid">
      <div class="atie-card"><div class="atie-card-label">الجلسة</div><div class="atie-card-value xs">${sess.current_session || '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">نقاط الجلسة</div><div class="atie-card-value">${((sess.session_score || 0) * 100).toFixed(0)}%</div></div>
      <div class="atie-card"><div class="atie-card-label">قابلة للتداول</div><div class="atie-card-value">${sess.tradable ? 'نعم' : 'لا'}</div></div>
      <div class="atie-card"><div class="atie-card-label">توصية</div><div class="atie-card-value ${recClass}">${sess.recommendation || '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">حجم vs المتوسط</div><div class="atie-card-value">${sess.volume_vs_average ?? '—'}x</div></div>
      <div class="atie-card"><div class="atie-card-label">تداخل جلسات</div><div class="atie-card-value">${sess.overlap ? 'نعم' : 'لا'}</div></div>
    </div>
    <p class="muted xs" style="margin-top:.75rem">${sess.note || ''}</p>`;
}

function renderAtieFusionTab(st) {
  const el = document.getElementById('atie-tab-fusion');
  if (!el) return;
  const meta = st?.decision_meta || {};
  const signal = st?.signal || {};
  const mqs = meta.market_quality || st?.market_quality || {};
  const breakdown = meta.confidence_breakdown || st?.confidence_breakdown || {};
  const votes = meta.votes_summary || breakdown.votes || [];
  const warnings = meta.pre_trade_warnings || st?.pre_trade_warnings || [];
  if (!mqs.enabled && !votes.length && !signal.signal) {
    el.innerHTML = '<p class="muted xs">شغّل تحليل ATIE أو تحليلاً كاملاً لعرض القرار الموحّد</p>';
    return;
  }
  el.innerHTML = `
    <div class="atie-grid">
      <div class="atie-card"><div class="atie-card-label">الإشارة النهائية</div><div class="atie-card-value">${signal.signal || '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">الثقة</div><div class="atie-card-value">${signal.confidence ?? '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">MQS</div><div class="atie-card-value">${mqs.score ?? '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">نظام السوق</div><div class="atie-card-value xs">${meta.market_regime?.label || st?.market_regime?.label || '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">حجم اللوت</div><div class="atie-card-value">${signal.position_lot ?? '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">مخاطرة %</div><div class="atie-card-value">${signal.resolved_risk_pct ?? '—'}</div></div>
    </div>
    <div class="atie-section-title" style="margin-top:1rem">أصوات المصادر</div>
    ${votes.length ? votes.map(v => `
      <div class="atie-pattern-row"><div class="pattern-name">${v.source || v.label || '—'}</div>
        <div class="pattern-meta">${v.action || v.signal || '—'} ${v.confidence != null ? '| ثقة ' + v.confidence : ''}</div></div>`).join('')
      : '<p class="muted xs">—</p>'}
    <div class="atie-section-title" style="margin-top:1rem">تحذيرات ما قبل التداول</div>
    ${warnings.length ? warnings.map(w => `
      <div class="reasoning-item ${w.level === 'high' ? 'atie-conflict-row' : ''}"><strong>${w.level || 'info'}</strong><p class="xs">${w.text || ''}</p></div>`).join('')
      : '<p class="muted xs">لا تحذيرات</p>'}`;
}

function renderAtieDecisionMeta(st) {
  const panel = document.getElementById('atie-decision-meta-panel');
  const body = document.getElementById('atie-decision-meta-body');
  if (!panel || !body) return;
  const meta = st?.decision_meta;
  const signal = st?.signal;
  if (!meta && !signal?.signal) {
    panel.style.display = 'none';
    return;
  }
  panel.style.display = 'block';
  renderAtieFusionTab(st);
  const mqs = meta?.market_quality || st?.market_quality || {};
  body.innerHTML = `
    <div class="atie-card"><div class="atie-card-label">إشارة</div><div class="atie-card-value">${signal?.signal || '—'}</div></div>
    <div class="atie-card"><div class="atie-card-label">MQS</div><div class="atie-card-value">${mqs.score ?? '—'}</div></div>
    <div class="atie-card"><div class="atie-card-label">Kelly %</div><div class="atie-card-value">${signal?.resolved_risk_pct ?? st?.atie_report?.['24_position_sizing']?.recommended_risk_pct ?? '—'}</div></div>
    <div class="atie-card"><div class="atie-card-label">Lot</div><div class="atie-card-value">${signal?.position_lot ?? '—'}</div></div>`;
  const warnEl = document.getElementById('atie-decision-warnings');
  const votesEl = document.getElementById('atie-decision-votes');
  const warnings = meta?.pre_trade_warnings || [];
  const votes = meta?.votes_summary || [];
  if (warnEl) {
    warnEl.innerHTML = warnings.length
      ? warnings.map(w => `<div class="reasoning-item"><strong>${w.level}</strong><p class="xs">${w.text}</p></div>`).join('')
      : '';
  }
  if (votesEl) {
    votesEl.innerHTML = votes.length
      ? `<div class="atie-section-title">أصوات</div>${votes.map(v => `<span class="badge">${v.source}: ${v.action}</span> `).join('')}`
      : '';
  }
  renderExplainTree(st);
}

function renderAtieCalibrationTab(report) {
  const el = document.getElementById('atie-tab-calibration');
  if (!el) return;
  const cal = report['21_calibration'] || report['10_confidence_score']?.calibration || {};
  const diagram = cal.reliability_diagram || [];
  el.innerHTML = `
    <div class="atie-grid">
      <div class="atie-card"><div class="atie-card-label">ثقة خام</div><div class="atie-card-value">${((cal.raw || 0) * 100).toFixed(0)}%</div></div>
      <div class="atie-card"><div class="atie-card-label">ثقة مُعايرة</div><div class="atie-card-value">${((cal.calibrated ?? cal.raw ?? 0) * 100).toFixed(0)}%</div></div>
      <div class="atie-card"><div class="atie-card-label">تعديل</div><div class="atie-card-value">${cal.adjustment != null ? (cal.adjustment * 100).toFixed(1) + '%' : '—'}</div></div>
      <div class="atie-card"><div class="atie-card-label">عيّنات bucket</div><div class="atie-card-value">${cal.samples ?? 0}</div></div>
    </div>
    <div class="atie-section-title" style="margin-top:1rem">Predicted vs Actual</div>
    <div class="atie-reliability-chart">${diagram.length ? diagram.map(b => {
      const w = b.actual != null ? Math.round(b.actual * 100) : 0;
      return `<div class="atie-rel-row"><span class="atie-rel-label">${(b.lo * 100).toFixed(0)}–${(b.hi * 100).toFixed(0)}%</span>
        <div class="atie-layer-track"><div class="atie-layer-fill buy" style="width:${w}%"></div></div>
        <span class="atie-rel-meta">n=${b.count}</span></div>`;
    }).join('') : '<p class="muted xs">يُبنى مع التعلّm الذاتي</p>'}</div>`;
}

function renderAtiePerformanceTab(report) {
  const el = document.getElementById('atie-tab-performance');
  if (!el) return;
  el.innerHTML = '<p class="muted xs">جاري تحميل الأداء...</p>';
}

function renderAtieGlobalPerformance(status) {
  const body = document.getElementById('atie-global-performance-body');
  const rel = document.getElementById('atie-reliability-chart');
  const timeline = document.getElementById('atie-performance-timeline');
  if (!body) return;
  const cal = status?.calibration || {};
  const k = status?.knowledge || {};
  const drift = cal.concept_drift || {};
  body.innerHTML = `
    <div class="atie-card"><div class="atie-card-label">Brier Score</div><div class="atie-card-value">${cal.brier_score ?? '—'}</div></div>
    <div class="atie-card"><div class="atie-card-label">دقة التعلّm</div><div class="atie-card-value">${((k.stats?.self_learning_accuracy || 0) * 100).toFixed(0)}%</div></div>
    <div class="atie-card"><div class="atie-card-label">Concept Drift</div><div class="atie-card-value xs ${drift.detected ? 'atie-risk-high' : 'atie-risk-low'}">${drift.detected ? 'مُكتشَف' : 'مستقر'}</div></div>
    <div class="atie-card"><div class="atie-card-label">عيّنات</div><div class="atie-card-value">${cal.history_count ?? 0}</div></div>`;
  if (rel && cal.reliability_diagram?.length) {
    rel.innerHTML = cal.reliability_diagram.map(b => {
      const w = b.actual != null ? Math.round(b.actual * 100) : 0;
      return `<div class="atie-rel-row"><span class="atie-rel-label">${(b.lo * 100).toFixed(0)}–${(b.hi * 100).toFixed(0)}%</span>
        <div class="atie-layer-track"><div class="atie-layer-fill neutral" style="width:${w}%"></div></div>
        <span class="atie-rel-meta">${b.count}</span></div>`;
    }).join('');
  }
  if (timeline && cal.performance_snapshots?.length) {
    timeline.innerHTML = '<div class="atie-section-title">تطور الأداء</div>' +
      cal.performance_snapshots.slice(-15).map(s =>
        `<div class="atie-pattern-row"><div class="pattern-name">${(s.timestamp || '').slice(0, 16)}</div>
          <div class="pattern-meta">دقة ${((s.accuracy || 0) * 100).toFixed(0)}% | Brier ${s.brier ?? '—'}</div></div>`
      ).join('');
  }
  const perfEl = document.getElementById('atie-tab-performance');
  if (perfEl && cal.performance_snapshots?.length) {
    perfEl.innerHTML = timeline?.innerHTML || '<p class="muted xs">—</p>';
  }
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
let intelligenceLoadPromise = null;
let intelligenceLoadQueued = false;

async function _loadIntelligenceCore() {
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
    renderAtieGlobalPerformance(status);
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
      renderAtieReport(status.last_atie_report, false, analyzeSt);
    } else if (analyzeSt?.atie_report?.enabled) {
      renderAtieReport(analyzeSt.atie_report, false, analyzeSt);
    } else {
      renderAtieReport(null);
    }
    if (analyzeSt) renderAtieDecisionMeta(analyzeSt);
}

async function loadIntelligence(opts = {}) {
  const silent = !!opts.silent;
  if (intelligenceLoadPromise) {
    intelligenceLoadQueued = true;
    return intelligenceLoadPromise;
  }

  const run = async (attempt) => {
    try {
      await _loadIntelligenceCore();
    } catch (e) {
      if (attempt < 1 && isTransientFetchError(e)) {
        await new Promise((r) => setTimeout(r, 1200));
        return run(attempt + 1);
      }
      reportPanelLoadError('فشل تحميل بيانات ATIE', e, { silent, toastKey: 'atie-load' });
    }
  };

  intelligenceLoadPromise = run(0).finally(() => {
    intelligenceLoadPromise = null;
    if (intelligenceLoadQueued) {
      intelligenceLoadQueued = false;
      loadIntelligence({ silent: true });
    }
  });
  return intelligenceLoadPromise;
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

function _pct(v) {
  if (v == null || Number.isNaN(Number(v))) return '—';
  return Math.round(Number(v) * 100) + '%';
}

function renderTrainingTransparency(training) {
  const el = document.getElementById('xai-training');
  const narrEl = document.getElementById('xai-training-narrative');
  if (!el) return;
  const job = training?.job || {};
  const d = training?.details || {};
  let h = '';

  if (job.running) {
    h += `<div class="training-status running"><span class="spinner sm"></span> ${job.message || 'جاري التدريب...'}</div>`;
    h += `<div class="progress-bar" style="margin:.5rem 0"><div class="progress-fill" style="width:${job.progress || 10}%"></div></div>`;
  } else if (job.error) {
    h += `<p class="negative">${job.error}</p>`;
  }

  const durationMs = job.duration_ms
    ?? (job.started_at && job.finished_at
      ? new Date(job.finished_at) - new Date(job.started_at) : null);
  const avgAcc = (d.models || []).filter(m => !m.error && (m.test_accuracy != null || m.train_accuracy != null));
  const meanAcc = avgAcc.length
    ? avgAcc.reduce((s, m) => s + (m.test_accuracy ?? m.train_accuracy ?? 0), 0) / avgAcc.length
    : null;

  if (narrEl) {
    if (job.running) {
      narrEl.innerHTML = '<p class="transparency-plain">جاري تدريب النماذج الآن — سيُحدَّث الملخص عند الاكتمال.</p>';
    } else if (d.trained_at) {
      let n = `آخر تدريب كان في <strong>${new Date(d.trained_at).toLocaleString('ar')}</strong>`;
      if (durationMs != null) n += ` واستغرق <strong>${formatStageDuration({ duration_ms: durationMs })}</strong>`;
      n += `. استُخدمت <strong>${d.samples ?? '—'}</strong> عيّنة و<strong>${d.features_count ?? '—'}</strong> ميزة.`;
      if (meanAcc != null) n += ` متوسط دقة النماذج: <strong>${_pct(meanAcc)}</strong>.`;
      if (d.walk_forward?.mean_accuracy != null) {
        n += ` تحسين Walk-Forward: دقة متوسطة <strong>${_pct(d.walk_forward.mean_accuracy)}</strong>.`;
      }
      narrEl.innerHTML = `<p class="transparency-plain">${n}</p>`;
    } else {
      narrEl.innerHTML = '<p class="muted xs">لم يُنفَّذ تدريب بعد — اضغط «تدريب الآن» في محرك ML.</p>';
    }
  }

  h += '<div class="training-metrics-grid transparency-kv-grid">';
  h += `<div class="transparency-kv"><span class="lbl">تاريخ التدريب</span><span class="val">${d.trained_at ? new Date(d.trained_at).toLocaleString('ar') : '—'}</span></div>`;
  h += `<div class="transparency-kv"><span class="lbl">مدة التدريب</span><span class="val">${durationMs != null ? formatStageDuration({ duration_ms: durationMs }) : (job.running ? 'جاري…' : '—')}</span></div>`;
  h += `<div class="transparency-kv"><span class="lbl">عيّنات التدريب</span><span class="val">${d.samples ?? '—'}</span></div>`;
  h += `<div class="transparency-kv"><span class="lbl">عدد الميزات</span><span class="val">${d.features_count ?? '—'}</span></div>`;
  h += `<div class="transparency-kv"><span class="lbl">نافذة Rolling</span><span class="val">${d.rolling_window ?? '—'}</span></div>`;
  if (meanAcc != null) {
    h += `<div class="transparency-kv"><span class="lbl">متوسط دقة النماذج</span><span class="val">${_pct(meanAcc)}</span></div>`;
  }
  h += '</div>';

  if (!d.trained_at && !job.running) {
    h += '<p class="muted xs">لم يُنفَّذ تدريب بعد — اضغط «تدريب الآن» في محرك ML</p>';
  }

  if ((d.features || []).length) {
    h += `<p class="muted xs" style="margin-top:.4rem">الميزات: ${d.features.slice(0, 14).join(' · ')}${d.features_count > 14 ? ' …' : ''}</p>`;
  }

  if (d.walk_forward) {
    const wf = d.walk_forward;
    h += '<div style="margin-top:.6rem;padding-top:.6rem;border-top:1px solid rgba(255,255,255,.08)">';
    h += '<strong class="xs">التحسينات — Walk-Forward</strong>';
    h += '<div class="training-metrics-grid transparency-kv-grid" style="margin-top:.4rem">';
    h += `<div class="transparency-kv"><span class="lbl">متوسط الدقة</span><span class="val">${_pct(wf.mean_accuracy)}</span></div>`;
    h += `<div class="transparency-kv"><span class="lbl">الانحراف</span><span class="val">${wf.std_accuracy != null ? '±' + _pct(wf.std_accuracy) : '—'}</span></div>`;
    h += '</div>';
    if ((wf.fold_scores || []).length) {
      h += `<p class="muted xs">الطيات: ${wf.fold_scores.map(s => _pct(s)).join(' · ')}</p>`;
    }
    h += '</div>';
    renderTrainingChart(d);
  } else {
    renderTrainingChart({});
  }

  if (d.rl && typeof d.rl === 'object') {
    h += '<div style="margin-top:.6rem;padding-top:.6rem;border-top:1px solid rgba(255,255,255,.08)">';
    h += '<strong class="xs">تعلّم معزّز (RL)</strong>';
    h += _kv('الحلقات', d.rl.episodes ?? '—');
    h += _kv('متوسط المكافأة', d.rl.avg_reward != null ? Number(d.rl.avg_reward).toFixed(4) : '—');
    h += '</div>';
  }

  if (d.pytorch_note) h += `<p class="muted xs">${d.pytorch_note}</p>`;

  if ((d.models || []).length) {
    h += '<div class="ml-training-table" style="margin-top:.6rem">';
    d.models.forEach(m => {
      if (m.error) {
        h += `<div class="ml-model-row"><span>${m.name}</span><span class="ml-model-acc err">فشل</span></div>`;
        return;
      }
      const acc = m.test_accuracy ?? m.train_accuracy;
      const pct = acc != null ? _pct(acc) : '—';
      const cls = acc >= 0.55 ? 'ml-model-acc' : acc >= 0.45 ? 'ml-model-acc warn' : 'ml-model-acc err';
      let extra = '';
      if (m.f1 != null) extra = ` · F1 ${_pct(m.f1)}`;
      h += `<div class="ml-model-row"><span>${m.name} <span class="muted xs">(${m.type || '—'})</span></span><span class="${cls}">${pct}${extra}</span></div>`;
    });
    h += '</div>';
  }

  const tail = job.output_tail || [];
  if (tail.length) {
    h += '<details style="margin-top:.8rem"><summary class="muted sm">سجل التدريب الأخير</summary>';
    h += `<pre class="training-log">${tail.map(l => String(l).replace(/</g, '&lt;')).join('\n')}</pre></details>`;
  }

  el.innerHTML = h || '<p class="muted">لا بيانات تدريب</p>';
}

let mlTrainPoll = null;

async function loadTransparency() {
  const elL = document.getElementById('xai-learned');
  const elU = document.getElementById('xai-understood');
  const elW = document.getElementById('xai-why');
  const elQ = document.getElementById('xai-quant');
  const narrL = document.getElementById('xai-learned-narrative');
  const narrU = document.getElementById('xai-understood-narrative');
  const narrW = document.getElementById('xai-why-narrative');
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
      if (narrL) {
        const patN = ks.patterns_discovered ?? 0;
        const tradeN = ks.total_trades_learned ?? 0;
        narrL.innerHTML = `<p class="transparency-plain">من <strong>${tradeN}</strong> صفقة و<strong>${patN}</strong> نمط، بنى النظام قاعدة معرفة تتطور مع كل تحليل. دقّة التوقّعات الذاتية حالياً: <strong>${Math.round((sl.accuracy || 0) * 100)}%</strong>.</p>`;
      }
    } catch (_) {
      if (narrL) {
        const patN = ks.patterns_discovered ?? 0;
        narrL.innerHTML = `<p class="transparency-plain">اكتشف النظام <strong>${patN}</strong> نمطاً من التحليلات السابقة ويُحدّث قواعده مع كل دورة.</p>`;
      }
    }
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
    if (narrU) {
      const parts = [];
      if (U.market_condition) parts.push(`السوق في حالة <strong>${U.market_condition}</strong>`);
      if (U.session) parts.push(`جلسة <strong>${U.session}</strong>`);
      if (U.regime?.regime) parts.push(`نظام <strong>${U.regime.regime}</strong>`);
      if (U.candles?.reading) parts.push(`قراءة الشموع: <strong>${U.candles.reading}</strong>`);
      narrU.innerHTML = parts.length
        ? `<p class="transparency-plain">${parts.join(' — ')}.</p>`
        : '<p class="muted xs">شغّل تحليلاً لعرض ما فهمه النظام من السوق الحالي.</p>';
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
    const atieReasons = (W.atie_reasons || []).slice(0, 4);
    if (atieReasons.length) {
      wh += '<div style="margin-top:.6rem"><span class="muted">أسباب ATIE:</span><ul>' +
        atieReasons.map(r => `<li>${r.reason || r}</li>`).join('') + '</ul></div>';
    }
    if ((W.decision_logic || []).length) {
      wh += '<div style="margin-top:.6rem"><span class="muted">خطوات المنطق:</span><ul class="xs">' +
        W.decision_logic.slice(0, 5).map(l => `<li>${l.step || l.factor || ''}: ${l.detail || l.reason || ''}</li>`).join('') +
        '</ul></div>';
    }
    const ff = W.fusion_flags || {};
    const flags = [];
    if (ff.atie_boost) flags.push('تأكيد ATIE');
    if (ff.atie_override) flags.push('تجاوز ATIE');
    if (ff.atie_conflict) flags.push('تعارض ATIE/LLM');
    if (flags.length) wh += _kv('حالة الدمج', flags.join(' · '));
    if (narrW) {
      const topFactor = (W.factor_contributions || [])[0];
      let nw = W.final_signal
        ? `قرّر النظام <strong>${W.final_signal}</strong>`
        : 'لم يُتخذ قرار بعد';
      if (W.confidence != null) nw += ` بثقة <strong>${Math.round(Number(W.confidence) * (Number(W.confidence) > 1 ? 1 : 100))}%</strong>`;
      if (topFactor) nw += `. العامل الأقوى: <strong>${topFactor.factor}</strong> (${topFactor.contribution_pct}%)`;
      if (flags.length) nw += `. ${flags.join(' · ')}`;
      narrW.innerHTML = `<p class="transparency-plain">${nw}.</p>`;
    }
    elW.innerHTML = wh || '<p class="muted">شغّل تحليلاً لعرض أسباب القرار</p>';

    // 4) التحليل الكمّي
    renderQuant(elQ, await api('/api/quant/analysis'));

    renderTrainingTransparency(d.training);

  // 5) ملخص ML مبسّط (التفاصيل التقنية في تبويب ML)
    const elM = document.getElementById('xai-ml');
    if (elM) {
      try {
        const st = await api('/api/analyze/status');
        const sig = st.ml_signal;
        const sigMain = st.signal;
        let mlHtml = '';
        if (sig?.enabled) {
          const voteSummary = (sig.votes || []).slice(0, 3)
            .map(v => `${v.model}: ${v.signal}`)
            .join(' · ');
          mlHtml += `<p class="transparency-plain">رأى النظام أن السوق يميل إلى <strong>${sig.signal}</strong> بثقة ${Math.round((sig.confidence || 0) * 100)}%.</p>`;
          if (voteSummary) mlHtml += `<p class="muted xs">أبرز آراء النماذج: ${voteSummary}</p>`;
          if (sigMain?.ml_confirms === true) mlHtml += '<p class="positive xs">✓ يؤكد القرار الرئيسي</p>';
          else if (sigMain?.ml_confirms === false) mlHtml += '<p class="negative xs">✗ يتعارض مع القرار الرئيسي — خُفّضت الثقة</p>';
        } else {
          mlHtml += '<p class="muted">لم يُدرَّب النموذج بعد أو لا توجد تنبؤات — شغّل التدريب من محرك ML.</p>';
        }
        if (st.anomaly_report?.enabled && st.anomaly_report.should_pause) {
          mlHtml += '<p class="negative xs">⚠ شذوذ في السوق — يُنصح بالحذر</p>';
        }
        mlHtml += '<button type="button" class="btn btn-secondary btn-sm" style="margin-top:.5rem" onclick="switchToTab(\'ml-engine\')">التفاصيل التقنية في محرك ML ←</button>';
        elM.innerHTML = mlHtml;
      } catch (e) {
        elM.innerHTML = '<p class="negative">' + e.message + '</p>';
      }
    }
  } catch (e) {
    const elT = document.getElementById('xai-training');
    [elL, elU, elW, elQ, elT, narrL, narrU, narrW].forEach(el => {
      if (el) el.innerHTML = '<p class="negative">' + e.message + '</p>';
    });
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
  if (mc.enabled) {
    const ev = mc.expected_value_R;
    const evTxt = ev == null || Number.isNaN(Number(ev)) ? '—' : `${ev}R`;
    h += `<div class="stat-card"><div class="muted">مونت كارلو</div><div class="stat-value">${Math.round((mc.p_tp_before_sl || 0) * 100)}%</div><div class="muted sm">P(TP قبل SL) · EV ${evTxt}</div></div>`;
  }
  h += `<div class="stat-card"><div class="muted">جودة الإشارة</div><div class="stat-value">${sq.score || '—'}</div><div class="muted sm">${sq.grade || ''}</div></div>`;
  if (rr.available) h += `<div class="stat-card"><div class="muted">Kelly / RR</div><div class="stat-value">${(rr.kelly_fraction*100||0).toFixed(1)}%</div><div class="muted sm">RR ${rr.current_rr} · ${rr.verdict}</div></div>`;
  if (sig.available) h += `<div class="stat-card"><div class="muted">دلالة الأداء</div><div class="stat-value">${Math.round((sig.win_rate||0)*100)}%</div><div class="muted sm">n=${sig.n} · p=${sig.p_value} ${sig.better_than_random ? '✓' : ''}</div></div>`;
  h += '</div>';
  if (q.summary) h += `<p style="margin-top:.8rem">${q.summary}</p>`;
  if (q.regime) h += `<p class="muted sm">${q.regime.tradability}</p>`;
  el.innerHTML = h;
}

// ─── Backtests ──────────────────────────────────────────
function backtestDisplayMetrics(r) {
  const am = r.advanced_metrics || {};
  const rm = r.run_meta || {};
  const parsePct = (v) => {
    if (v == null || v === '—') return null;
    if (typeof v === 'number') return v > 1 ? v / 100 : v;
    const n = parseFloat(String(v).replace('%', '').trim());
    return Number.isFinite(n) ? n / 100 : null;
  };
  const htmlName = r.html_report ? String(r.html_report).split(/[/\\]/).pop() : null;
  const fmtPeriod = (a, b) => {
    if (a && b) return `${a} → ${b}`;
    if (a) return String(a);
    return '—';
  };
  const started = r.run_started_display || rm.run_started_display || r.run_started_at || '';
  const finished = r.run_finished_display || rm.run_finished_full || r.run_finished_at || '';
  return {
    type: r.backtest_type || 'llm',
    runMode: r.run_mode || (r.diagnostics?.fast_mode ? 'fast' : 'full'),
    winRate: r.win_rate ?? parsePct(r['نسبة الربح %']) ?? (am.win_rate != null ? (am.win_rate > 1 ? am.win_rate / 100 : am.win_rate) : null),
    returnPct: r['العائد الكلي %'] || (am.total_return != null ? am.total_return.toFixed(1) + '%' : '—'),
    sharpe: r['Sharpe Ratio'] ?? (am.sharpe_ratio != null ? am.sharpe_ratio.toFixed(2) : '—'),
    pf: r.profit_factor ?? parseFloat(r['Profit Factor']) ?? am.profit_factor,
    trades: r.total_trades ?? r.trade_count ?? r['إجمالي الصفقات'] ?? am.total_trades ?? r.segment_count ?? '—',
    capital: r['رأس المال النهائي'] || '—',
    htmlReport: htmlName,
    timestamp: r.timestamp || r.filename || '—',
    period: fmtPeriod(r.period_start || rm.period_start, r.period_end || rm.period_end),
    started: started ? String(started).replace('T', ' ').slice(0, 16) : '—',
    finished: finished ? String(finished).replace('T', ' ').slice(0, 16) : '—',
    sampleSize: r.sample_size ?? rm.sample_size ?? r.diagnostics?.sample_points ?? r.diagnostics?.bars_analyzed ?? '—',
    duration: r.duration_display || rm.duration_display || '—',
  };
}

function backtestTypeLabel(r) {
  const t = r.backtest_type || 'llm';
  const map = {
    llm: 'LLM', ml: 'ML', ml_walk_forward: 'ML-WF', llm_walk_forward: 'LLM-WF',
    atie: 'ATIE', atie_walk_forward: 'ATIE-WF',
  };
  return map[t] || String(t).toUpperCase();
}

function backtestZeroTradesHint(r) {
  const trades = r.total_trades ?? r.trade_count ?? r['إجمالي الصفقات'] ?? 0;
  if (Number(trades) > 0) return '';
  const d = r.diagnostics || {};
  if (d.warning) return d.warning;
  if (d.zero_trades_reason) return `لا صفقات: ${d.zero_trades_reason}`;
  if (d.bars_analyzed === 0) return 'لم يُحلَّل أي شمعة — تحقق من MT5 وbars_history';
  if (d.bars_analyzed) {
    return `حُلّل ${d.bars_analyzed} شمعة — ${d.trades_taken ?? 0} صفقة (معظمها HOLD أو ثقة منخفضة)`;
  }
  return 'لا صفقات — شغّل الاختبار مجدداً أو افتح تقرير HTML';
}

async function deleteBacktestResult(filename, ev) {
  if (ev) ev.stopPropagation();
  if (!filename || !confirm('حذف هذه النتيجة وجميع ملفاتها (JSON/HTML/trades)؟')) return;
  try {
    const r = await apiRaw('/api/backtests/' + encodeURIComponent(filename), { method: 'DELETE' });
    if (!r.ok) throw new Error(r.data.message || r.data.error);
    toast(r.data.message || 'تم الحذف', 'ok');
    loadBacktests();
  } catch (e) { toast(e.message, 'err'); }
}

async function deleteAllBacktestResults() {
  if (!confirm('حذف جميع نتائج Backtest (LLM + ML + ATIE)؟ لا يمكن التراجع.')) return;
  try {
    const r = await apiRaw('/api/backtests/delete-all', { method: 'POST' });
    if (!r.ok) throw new Error(r.data.message || r.data.error);
    toast(r.data.message || 'تم الحذف', 'ok');
    loadBacktests();
  } catch (e) { toast(e.message, 'err'); }
}

async function loadBacktests() {
  const el = document.getElementById('backtests-list');
  el.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    const data = await api('/api/backtests');
    if (!data.results.length) {
      el.innerHTML = '<div class="glass-panel"><p class="muted">لا توجد نتائج — شغّل Backtest من الأزرار أعلاه</p></div>';
      return;
    }
    const typeLabel = backtestTypeLabel;
    el.innerHTML = data.results.map(r => {
      const m = backtestDisplayMetrics(r);
      window._backtestResultsCache = window._backtestResultsCache || {};
      window._backtestResultsCache[r.filename] = r;
      const htmlBtn = m.htmlReport
        ? `<a class="btn btn-xs btn-secondary" href="/api/backtests/reports/${encodeURIComponent(m.htmlReport)}" target="_blank" rel="noopener" style="margin-right:.35rem" onclick="event.stopPropagation()">HTML</a>`
        : '';
      const delBtn = `<button type="button" class="btn btn-xs btn-secondary" style="color:#f87171" onclick="deleteBacktestResult('${r.filename}', event)">حذف</button>`;
      const wr = m.winRate != null ? (m.winRate * 100).toFixed(1) + '%' : (r['نسبة الربح %'] || '—');
      const pf = m.pf != null && Number.isFinite(Number(m.pf)) ? Number(m.pf).toFixed(2) : (r['Profit Factor'] || '—');
      const zeroHint = backtestZeroTradesHint(r);
      const zeroCls = Number(m.trades) === 0 ? ' negative' : '';
      return `
      <div class="glass-panel backtest-card">
        <div class="panel-title" style="display:flex;flex-wrap:wrap;align-items:center;gap:.5rem">
          <span class="backtest-type-badge ${r.backtest_type || 'llm'}">${typeLabel(r)}</span>
          ${backtestModeBadge(r)}
          <span class="muted xs">${m.started !== '—' ? 'بدء ' + m.started : r.filename}</span>
          ${m.finished !== '—' ? `<span class="muted xs">→ انتهى ${m.finished}</span>` : ''}
          <span style="margin-right:auto;display:flex;gap:.25rem">${delBtn}${htmlBtn}</span>
        </div>
        <p class="muted xs" style="margin:.25rem 0 .5rem">الفترة: ${m.period} · عيّنة: ${m.sampleSize}${m.duration !== '—' ? ' · مدة ' + m.duration : ''}</p>
        <div class="grid grid-4" onclick="loadBacktestDetail('${r.filename}')" style="cursor:pointer">
          <div><span class="muted xs">نسبة الربح</span><br><strong class="positive">${wr}</strong></div>
          <div><span class="muted xs">العائد</span><br><strong>${m.returnPct}</strong></div>
          <div><span class="muted xs">Sharpe</span><br><strong>${m.sharpe}</strong></div>
          <div><span class="muted xs">PF / صفقات</span><br><strong>${pf} · ${m.trades}</strong></div>
        </div>
        ${r['رأس المال النهائي'] ? `<p class="muted xs" style="margin-top:.5rem">رأس المال: ${r['رأس المال الابتدائي'] || '—'} → ${r['رأس المال النهائي']}</p>` : ''}
        ${zeroHint ? `<p class="muted xs${zeroCls}" style="margin-top:.5rem">${zeroHint}</p>` : ''}
        ${(r.segments || []).length ? `<p class="muted xs">Walk-Forward: ${r.segment_count || r.segments.length} قطعة — انقر للتفاصيل</p>` : ''}
      </div>`;
    }).join('');
  } catch (e) { el.innerHTML = '<p class="negative">' + e.message + '</p>'; }
}

async function loadBacktestDetail(filename) {
  const r = (window._backtestResultsCache || {})[filename] || {};
  await loadBacktestTrades(filename);
  const diag = r.diagnostics || {};
  const tradesCard = document.getElementById('backtest-trades-card');
  if (tradesCard && Object.keys(diag).length) {
    const hint = document.getElementById('backtest-diag-hint');
    const diagHtml = `<p class="muted xs" id="backtest-diag-hint" style="margin-bottom:.5rem">
      ${r.run_mode === 'fast' ? '⚡ وضع سريع · ' : ''}
      ${diag.sample_points != null ? `عيّنة ${diag.sample_points}` : ''}
      ${diag.llm_calls != null ? ` · LLM ${diag.llm_calls}` : ''}
      ${diag.trades_taken != null ? ` · ${diag.trades_taken} trade(s)` : ''}
      ${diag.batch_ml ? ' · batch ML' : ''}
    </p>`;
    if (hint) hint.outerHTML = diagHtml;
    else tradesCard.insertAdjacentHTML('afterbegin', diagHtml);
  }
  const segments = r.segments || [];
  const wfCard = document.getElementById('backtest-wf-card');
  const wfTable = document.getElementById('backtest-wf-table');
  if (!segments || !segments.length) {
    if (wfCard) wfCard.style.display = 'none';
    return;
  }
  if (wfCard) wfCard.style.display = 'block';
  if (wfTable) {
    wfTable.innerHTML = `<table><thead><tr>
      <th>تدريب من</th><th>اختبار من</th><th>اختبار إلى</th><th>صفقات</th><th>Win%</th><th>Sharpe</th>
    </tr></thead><tbody>${segments.map(s => `<tr>
      <td>${(s.train_from||'').slice(0,10)}</td>
      <td>${(s.test_from||'').slice(0,10)}</td>
      <td>${(s.test_to||'').slice(0,10)}</td>
      <td>${s.trades_count ?? s.metrics?.total_trades ?? '—'}</td>
      <td>${s.metrics?.win_rate != null ? s.metrics.win_rate.toFixed(1) + '%' : '—'}</td>
      <td>${s.metrics?.sharpe_ratio != null ? s.metrics.sharpe_ratio.toFixed(2) : '—'}</td>
    </tr>`).join('')}</tbody></table>`;
  }
}

window.loadBacktestTrades = loadBacktestTrades;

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

let _awaitingBacktestRefresh = false;
const _backtestCompletedSeen = {};

function markBacktestPending() {
  _awaitingBacktestRefresh = true;
  _backtestCompletedSeen.llm = null;
  _backtestCompletedSeen.ml = null;
  _backtestCompletedSeen.atie = null;
}

function isBacktestJobActive(job) {
  if (!job) return false;
  if (job.running) return true;
  if (!job.running && (job.finished_at || job.result || job.progress >= 100)) return false;
  if (job.error && job.progress > 0 && job.progress < 100) return true;
  return !!(job.progress > 0 && job.progress < 100);
}

function isBacktestJobComplete(job) {
  if (!job || job.running) return false;
  return !!(job.finished_at || job.result || job.progress >= 100);
}

function onBacktestEngineComplete(engine, job) {
  const key = job.finished_at || job.started_at || String(Date.now());
  if (_backtestCompletedSeen[engine] === key) return;
  _backtestCompletedSeen[engine] = key;
  const labels = { llm: 'LLM', ml: 'ML', atie: 'ATIE' };
  const html = job.result?.html_report;
  if (job.error && !job.result) {
    toast(`Backtest ${labels[engine] || engine}: ${job.error}`, 'err');
    return;
  }
  toast(`اكتمل Backtest ${labels[engine] || engine}${html ? ' — راجع قائمة النتائج لتقرير HTML' : ''}`, 'ok');
  loadBacktests();
}

function backtestModeBadge(r) {
  const mode = r.run_mode || (r.diagnostics?.fast_mode ? 'fast' : null);
  if (mode === 'fast') return '<span class="backtest-mode-fast">⚡ سريع</span>';
  return '';
}

function renderBacktestLivePreview(preview, engine) {
  const el = document.getElementById('backtest-live-preview');
  if (!el || !preview) return;
  el.style.display = 'grid';
  const wrCls = preview.win_rate >= 50 ? 'positive' : preview.win_rate > 0 ? '' : 'muted';
  el.innerHTML = `
    <div class="lp-stat"><div class="lp-lbl">${(engine || 'BT').toUpperCase()} · ${preview.points_done}/${preview.points_total}</div>
      <div class="lp-val">${preview.progress_pct || 0}%</div></div>
    <div class="lp-stat"><div class="lp-lbl">صفقات</div><div class="lp-val">${preview.trades || 0}</div></div>
    <div class="lp-stat"><div class="lp-lbl">Win Rate</div><div class="lp-val ${wrCls}">${preview.win_rate ?? 0}%</div></div>
    <div class="lp-stat"><div class="lp-lbl">Equity</div><div class="lp-val">$${Number(preview.capital || 0).toFixed(0)}</div></div>
    ${preview.fast_mode ? '<div class="lp-stat"><div class="lp-lbl">الوضع</div><div class="lp-val" style="color:#38bdf8">⚡ سريع</div></div>' : ''}`;
}

async function runBacktest(walkForward = false, fast = false) {
  const btn = walkForward
    ? document.getElementById('btn-run-walkforward')
    : (fast ? document.getElementById('btn-run-backtest-fast') : document.getElementById('btn-run-backtest'));
  if (btn) btn.disabled = true;
  try {
    const r = await apiRaw('/api/backtests/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ walk_forward: !!walkForward, fast: !!fast }),
    });
    if (!r.ok) throw new Error(r.data.message);
    toast(r.data.message, 'ok');
    document.getElementById('backtest-progress-panel').style.display = 'block';
    markBacktestPending();
    pollAllBacktests();
  } catch (e) { toast(e.message, 'err'); }
  finally { if (btn) btn.disabled = false; }
}

async function runMLBacktest(walkForward = false, fast = false) {
  const btn = walkForward
    ? document.getElementById('btn-run-ml-walkforward')
    : (fast ? document.getElementById('btn-run-ml-backtest-fast') : document.getElementById('btn-run-ml-backtest'));
  if (btn) btn.disabled = true;
  try {
    const r = await apiRaw('/api/ml/backtest/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ walk_forward: !!walkForward, fast: !!fast }),
    });
    if (!r.ok) throw new Error(r.data.message || r.data.error);
    toast(r.data.message, 'ok');
    document.getElementById('backtest-progress-panel').style.display = 'block';
    markBacktestPending();
    pollAllBacktests();
  } catch (e) { toast(e.message, 'err'); }
  finally { if (btn) btn.disabled = false; }
}

function updateEngineBacktestProgress(engine, job) {
  if (!job) return;
  const eng = engine || job.engine || (job.job_type === 'ml_backtest' ? 'ml' : job.job_type === 'atie_backtest' ? 'atie' : 'llm');
  const row = document.getElementById('backtest-progress-' + eng);
  const fill = document.getElementById('backtest-progress-fill-' + eng);
  const msg = document.getElementById('backtest-progress-msg-' + eng);
  const panel = document.getElementById('backtest-progress-panel');
  const active = isBacktestJobActive(job);
  if (row) row.style.display = active ? 'block' : 'none';
  if (fill) fill.style.width = Math.min(100, job.progress || 0) + '%';
  if (msg) {
    if (job.error && !job.result) msg.textContent = 'خطأ: ' + job.error;
    else if (isBacktestJobComplete(job)) msg.textContent = job.message || 'اكتمل';
    else msg.textContent = job.message || '—';
  }
  if (panel) {
    const anyVisible = ['llm', 'ml', 'atie'].some(e => {
      const r = document.getElementById('backtest-progress-' + e);
      return r && r.style.display !== 'none';
    });
    panel.style.display = anyVisible ? 'block' : 'none';
  }
  if (job.live_preview && job.running) renderBacktestLivePreview(job.live_preview, eng);
  else if (!active) {
    const lp = document.getElementById('backtest-live-preview');
    if (lp && eng === 'llm') lp.style.display = 'none';
  }
  if (eng === 'atie') updateAtieBacktestProgress(job);
  if (eng === 'llm') updateModeBacktestProgress(job);
  if (isBacktestJobComplete(job)) onBacktestEngineComplete(eng, job);
}

function updateBacktestProgress(job) {
  if (!job) return;
  if (job.llm_job || job.ml_job || job.atie_job) {
    updateEngineBacktestProgress('llm', job.llm_job || job);
    updateEngineBacktestProgress('ml', job.ml_job || {});
    updateEngineBacktestProgress('atie', job.atie_job || {});
    return;
  }
  const eng = job.engine || (job.job_type === 'ml_backtest' ? 'ml' : job.job_type === 'atie_backtest' ? 'atie' : 'llm');
  updateEngineBacktestProgress(eng, job);
  if (!job.running && job.progress === 100) {
    toast('اكتمل Backtest ' + eng.toUpperCase(), 'ok');
    loadBacktests();
  }
}

async function runAtieBacktest(walkForward = false) {
  const btn = walkForward ? document.getElementById('btn-run-atie-walkforward') : document.getElementById('btn-run-atie-backtest');
  const btnTab = document.getElementById('btn-atie-backtest');
  if (btn) btn.disabled = true;
  if (btnTab) btnTab.disabled = true;
  try {
    const r = await apiRaw('/api/intelligence/backtest/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ walk_forward: !!walkForward }),
    });
    if (!r.ok) throw new Error(r.data.message || r.data.error);
    toast(r.data.message, 'ok');
    document.getElementById('backtest-progress-panel').style.display = 'block';
    const tabPanel = document.getElementById('atie-backtest-progress');
    if (tabPanel) tabPanel.style.display = 'block';
    markBacktestPending();
    pollAllBacktests();
  } catch (e) { toast(e.message, 'err'); }
  finally {
    if (btn) btn.disabled = false;
    if (btnTab) btnTab.disabled = false;
  }
}

function updateAtieBacktestProgress(job) {
  const panel = document.getElementById('atie-backtest-progress');
  if (!panel || !job) return;
  const active = isBacktestJobActive(job);
  panel.style.display = active ? 'block' : 'none';
  const fill = document.getElementById('atie-backtest-fill');
  const msg = document.getElementById('atie-backtest-msg');
  if (fill) fill.style.width = Math.min(100, job.progress || 0) + '%';
  if (msg) {
    if (job.error && !job.result) msg.textContent = 'خطأ: ' + job.error;
    else msg.textContent = job.message || '—';
  }
}

async function pollBacktest(engine = 'llm') {
  try {
    const url = engine === 'ml' ? '/api/ml/backtest/status'
      : engine === 'atie' ? '/api/intelligence/backtest/status'
      : '/api/backtests/status';
    const job = await api(url);
    if (job.job_type === 'ml_backtest') job.engine = 'ml';
    if (job.job_type === 'atie_backtest') job.engine = 'atie';
    if (job.llm_job) {
      updateEngineBacktestProgress('llm', job.llm_job);
      updateEngineBacktestProgress('ml', job.ml_job || {});
      updateEngineBacktestProgress('atie', job.atie_job || {});
    } else {
      updateBacktestProgress(job);
    }
    const statusJob = job.llm_job ? (engine === 'ml' ? job.ml_job : engine === 'atie' ? job.atie_job : job.llm_job) : job;
    const running = job.any_running || statusJob?.running || job.running;
    if (running) setTimeout(() => pollBacktest(engine), 2000);
    else if (statusJob && !statusJob.running && statusJob.progress === 100) loadBacktests();
  } catch (e) { /* ignore */ }
}

async function pollAllBacktests() {
  try {
    const combined = await api('/api/backtests/status').catch(() => ({}));
    const llmJob = combined.llm_job || combined;
    const mlJob = combined.ml_job || await api('/api/ml/backtest/status').catch(() => ({}));
    const atieJob = combined.atie_job || await api('/api/intelligence/backtest/status').catch(() => ({}));
    updateEngineBacktestProgress('llm', llmJob);
    updateEngineBacktestProgress('ml', mlJob);
    updateEngineBacktestProgress('atie', atieJob);
    const anyRunning = !!(llmJob?.running || mlJob?.running || atieJob?.running);
    if (anyRunning) {
      setTimeout(pollAllBacktests, 2000);
      return;
    }
    _awaitingBacktestRefresh = false;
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

  if (bot.last_signal) {
    renderZcteDecisionPanel({
      signal: bot.last_signal,
      zcte_decision_brief: bot.last_signal.zcte_decision_brief,
    }, '-trading');
  }

  if (bot.last_error) {
    errEl.style.display = 'block';
    errEl.textContent = bot.last_error;
  } else {
    errEl.style.display = 'none';
  }

  updateAutoTradeToggle(bot.running, bot.mode);
  if (activeModePage === 'demo') renderModeBotPage(bot, 'demo');
  if (activeModePage === 'live') renderModeBotPage(bot, 'live');
}

function updateAutoTradeToggle(running, mode) {
  const btns = [
    document.getElementById('btn-toggle-auto-trade'),
    document.getElementById('btn-toggle-auto-trade-tab'),
  ];
  btns.forEach(btn => {
    if (!btn) return;
    btn.dataset.running = running ? 'true' : 'false';
    const tip = running ? 'تعطيل التداول الآلي' : 'تفعيل التداول الآلي (Demo)';
    if (btn.id === 'btn-toggle-auto-trade') {
      btn.className = 'nav-rail-btn' + (running ? ' active' : '');
      setNavRailTip(btn, tip);
    } else {
      btn.textContent = running ? 'تعطيل التداول الآلي' : 'تفعيل التداول الآلي';
      btn.className = 'btn btn-toggle ' + (running ? 'btn-toggle-on' : 'btn-toggle-off');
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
      const mode = document.getElementById('auto-trade-mode')?.value || 'demo';
      await startBot(mode);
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
  const editor = document.getElementById('config-editor');
  try {
    configRaw = await api('/api/config');
    if (editor) editor.value = JSON.stringify(configRaw, null, 2);
    if (typeof settingsInit === 'function') settingsInit(configRaw);
  } catch (e) {
    if (editor) editor.value = e.message;
    toast(e.message, 'err');
  }
}

async function saveConfig() {
  const el = document.getElementById('config-save-status');
  try {
    let parsed;
    if (typeof settingsIsAdvancedMode === 'function' && settingsIsAdvancedMode()) {
      parsed = JSON.parse(document.getElementById('config-editor').value);
    } else if (typeof settingsCollectFromForm === 'function') {
      parsed = settingsCollectFromForm(configRaw);
    } else {
      parsed = JSON.parse(document.getElementById('config-editor').value);
    }
    const r = await apiRaw('/api/config', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(parsed) });
    if (!r.ok) throw new Error(r.data.message);
    el.className = 'form-status show ok';
    el.textContent = r.data.message;
    toast('تم حفظ الإعدادات', 'ok');
    configRaw = parsed;
    const editor = document.getElementById('config-editor');
    if (editor) editor.value = JSON.stringify(configRaw, null, 2);
    if (typeof settingsInit === 'function') settingsInit(configRaw);
  } catch (e) {
    el.className = 'form-status show err';
    el.textContent = e.message;
    toast(e.message, 'err');
  }
}

// ─── System Health ──────────────────────────────────────
async function loadSystemHealth() {
  const grid = document.getElementById('system-health-grid');
  const summaryEl = document.getElementById('system-health-summary');
  grid.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  if (summaryEl) summaryEl.innerHTML = '';
  try {
    const data = await api('/api/system/health');
    const s = data.summary || {};
    const readyClass = data.ready ? 'ok' : 'warn';
    const readyLabel = data.ready ? 'النظام جاهز للتشغيل' : 'يوجد نواقص تحتاج انتباه';
    if (summaryEl) {
      summaryEl.innerHTML = `
        <div class="glass-panel system-summary-card ${readyClass}">
          <div class="system-summary-main">
            <strong>${readyLabel}</strong>
            <span class="muted xs">آخر تحديث: ${s.updated_at ? new Date(s.updated_at).toLocaleString('ar-EG') : '—'}</span>
          </div>
          <div class="system-summary-stats">
            <span class="health-stat ok">${s.ok || 0} سليم</span>
            <span class="health-stat warn">${s.warn || 0} تحذير</span>
            <span class="health-stat err">${s.err || 0} خطأ</span>
            <span class="health-stat info">${s.info || 0} معلومة</span>
          </div>
        </div>`;
    }
    grid.innerHTML = data.checks.map(c => `
      <div class="health-card ${c.status}">
        <h4>${c.title}</h4>
        <p>${c.detail}</p>
      </div>`).join('');
  } catch (e) { grid.innerHTML = '<p class="negative">' + e.message + '</p>'; }
}

function _monitorBadge(status) {
  const labels = { ok: 'سليم', warn: 'تحذير', err: 'خطأ', info: 'معلومة' };
  return `<span class="monitor-health-badge ${status}">${labels[status] || status}</span>`;
}

function _monitorRow(label, value) {
  return `<div class="monitor-row"><span class="monitor-label">${label}</span><span class="monitor-value">${value}</span></div>`;
}

function renderMonitoringData(data) {
  const summaryEl = document.getElementById('monitoring-summary');
  const extGrid = document.getElementById('monitor-external-grid');
  const s = data.sections || {};
  const alertClass = (data.alerts || 0) > 0 ? 'warn' : 'ok';
  if (summaryEl) {
    summaryEl.innerHTML = `
      <div class="glass-panel system-summary-card ${alertClass}">
        <div class="system-summary-main">
          <strong>${data.probed ? 'تم فحص المصادر' : 'تحديث سريع — اضغط «فحص المصادر» للتحقق الحي'}</strong>
          <span class="muted xs">${data.updated_at ? new Date(data.updated_at).toLocaleString('ar-EG') : '—'}</span>
        </div>
        <div class="system-summary-stats">
          <span class="health-stat ${alertClass}">${data.alerts || 0} تنبيه مصدر</span>
        </div>
      </div>`;
  }
  const feeds = s.external_feeds?.feeds || [];
  if (extGrid) {
    extGrid.innerHTML = feeds.length
      ? feeds.map(f => {
        const cacheHint = f.cache
          ? `<span class="muted xs"> · ${f.cache.stale ? 'قديم' : 'مخزّن'} ${f.cache.age_sec ?? '?'}s</span>`
          : '';
        return `
        <div class="health-card ${f.status || 'info'}">
          <h4>${f.title} ${_monitorBadge(f.status || 'info')}</h4>
          <p>${f.detail || '—'}${cacheHint}</p>
        </div>`;
      }).join('')
      : '<p class="muted">لا بيانات</p>';
  }

  const ml = s.ml_quality || {};
  const ph = ml.pipeline_health || {};
  const bt = ml.backtests || {};
  const latest = bt.latest;
  document.getElementById('monitor-ml-panel').innerHTML = [
    _monitorRow('الحالة', ml.loaded ? 'نماذج محمّلة' : 'غير محمّلة'),
    _monitorRow('صحة الأنبوب', ph.score_pct != null ? `${ph.score_pct}% (${ph.passed || 0}/${ph.total || 0})` : '—'),
    _monitorRow('آخر تدريب', ml.last_training ? new Date(ml.last_training).toLocaleString('ar-EG') : '—'),
    _monitorRow('Sklearn', (ml.sklearn_models || []).join(', ') || '—'),
    _monitorRow('Deep', (ml.deep_models || []).join(', ') || '—'),
    _monitorRow('Backtests', `${bt.llm || 0} LLM · ${bt.ml || 0} ML`),
    latest ? _monitorRow('آخر Backtest', `${latest.file} — win ${latest.win_rate ?? '—'}%`) : '',
  ].join('');

  const ctx = s.context || {};
  const llm = ctx.llm || {};
  const news = ctx.news || {};
  const an = ctx.analysis || {};
  const nd = news.last_direction || {};
  document.getElementById('monitor-context-panel').innerHTML = [
    _monitorRow('ملف GGUF', llm.file_exists ? llm.path : 'غير موجود'),
    _monitorRow('LLM في الذاكرة', llm.loaded ? 'نعم' : 'لا'),
    _monitorRow('حد السياق', ctx.model_context_limit || '—'),
    _monitorRow('مجدول الأخبار', news.scheduler_active ? 'نشط' : 'متوقف'),
    _monitorRow('اتجاه الأخبار', nd.label || nd.direction || '—'),
    _monitorRow('آخر تحليل', an.running ? 'قيد التشغيل...' : (an.last_signal || '—')),
    _monitorRow('بيانات خارجية في التحليل', an.has_external ? 'نعم' : 'لا'),
    _monitorRow('MTF في التحليل', an.has_mtf ? 'نعم' : 'لا'),
  ].join('');

  const bot = s.trading_bot || {};
  document.getElementById('monitor-bot-panel').innerHTML = [
    _monitorRow('الحالة', bot.running ? `يعمل (${bot.mode || ''})` : 'متوقف'),
    _monitorRow('الدورات', bot.cycles ?? 0),
    _monitorRow('Demo', bot.dry_run ? 'نعم' : 'لا'),
    _monitorRow('آخر إشارة', bot.last_signal || '—'),
    bot.last_error ? _monitorRow('آخر خطأ', bot.last_error) : '',
  ].join('');

  const n = s.notifications || {};
  document.getElementById('monitor-notify-panel').innerHTML = [
    _monitorRow('مفعّل', n.enabled ? 'نعم' : 'لا'),
    _monitorRow('Telegram', n.telegram_configured ? 'مضبوط' : 'ناقص Token/Chat'),
    _monitorRow('جاهز للإرسال', n.telegram_ready ? 'نعم' : 'لا'),
    _monitorRow('صوت', n.sound_enabled ? 'نعم' : 'لا'),
    _monitorRow('ملاحظة', n.detail || '—'),
  ].join('');

  const ops = s.ops_log || {};
  document.getElementById('monitor-ops-panel').innerHTML = [
    _monitorRow('الرسائل', ops.messages ?? '—'),
    _monitorRow('تحليلات', ops.analyses ?? '—'),
    _monitorRow('إشارات', ops.signals ?? '—'),
    _monitorRow('صفقات', ops.trades ?? '—'),
    _monitorRow('حجم الملف', ops.file_kb != null ? `${ops.file_kb} KB` : '—'),
  ].join('');
}

async function loadMonitoring(probe = false) {
  const extGrid = document.getElementById('monitor-external-grid');
  if (extGrid) extGrid.innerHTML = '<div class="loading"><div class="spinner"></div></div>';
  try {
    const [data, tg, health] = await Promise.all([
      api('/api/monitoring/overview?probe=' + (probe ? '1' : '0')),
      api('/api/config/telegram'),
      api('/api/health/detailed').catch(() => null),
    ]);
    renderMonitoringData(data);
    renderHealthDetailed(health);
    populateTelegramForm(tg);
  } catch (e) {
    if (extGrid) extGrid.innerHTML = '<p class="negative">' + e.message + '</p>';
  }
}

function renderHealthDetailed(health) {
  const el = document.getElementById('monitor-health-detailed');
  if (!el) return;
  if (!health || health.error) {
    el.innerHTML = `<p class="muted xs">${health?.error || '—'}</p>`;
    return;
  }
  const sys = health.system || health.health || {};
  const checks = sys.checks || health.checks || [];
  let h = '';
  if (sys.status) h += _monitorRow('الحالة العامة', sys.status);
  if (sys.uptime_sec != null) h += _monitorRow('Uptime', `${Math.round(sys.uptime_sec / 60)} د`);
  if (checks.length) {
    h += checks.map(c =>
      `<div class="monitor-row"><span>${c.name || c.id}</span><span class="${c.ok ? 'positive' : 'negative'}">${c.ok ? '✓' : '✗'} ${c.detail || ''}</span></div>`
    ).join('');
  } else if (typeof health === 'object') {
    h += _monitorRow('MT5', health.mt5_connected ? 'متصل' : 'غير متصل');
    h += _monitorRow('البوت', health.bot_running ? 'يعمل' : 'متوقف');
  }
  el.innerHTML = h || '<p class="muted xs">—</p>';
}

function populateTelegramForm(tg = {}) {
  const enabledEl = document.getElementById('tg-enabled');
  const chatEl = document.getElementById('tg-chat');
  if (enabledEl) enabledEl.checked = !!tg.enabled;
  if (chatEl) chatEl.value = tg.telegram_chat_id || '';
}

function initMonitoringControls() {
  document.getElementById('btn-monitoring-refresh')?.addEventListener('click', () => loadMonitoring(false));
  document.getElementById('btn-monitoring-probe')?.addEventListener('click', () => loadMonitoring(true));

  document.getElementById('monitor-telegram-test')?.addEventListener('click', async () => {
    const btn = document.getElementById('monitor-telegram-test');
    if (btn) btn.disabled = true;
    try {
      const token = document.getElementById('tg-token')?.value?.trim() || '';
      const chatId = document.getElementById('tg-chat')?.value?.trim() || '';
      const body = {};
      if (token) body.telegram_token = token;
      if (chatId) body.telegram_chat_id = chatId;
      const r = await api('/api/notifications/telegram/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      toast(r.message || 'تم إرسال رسالة الاختبار', 'ok');
    } catch (e) {
      toast(e.message || 'فشل اختبار Telegram', 'error');
    } finally {
      if (btn) btn.disabled = false;
      loadMonitoring(false);
    }
  });

  document.getElementById('monitor-ops-trim')?.addEventListener('click', async () => {
    if (!confirm('أرشفة الرسائل القديمة والإبقاء على آخر 2000؟')) return;
    const r = await api('/api/ops/trim', { method: 'POST', body: JSON.stringify({ keep: 2000 }) });
    toast(`أُزيل ${r.removed} رسالة — متبقٍ ${r.remaining}`, 'ok');
    loadMonitoring(false);
  });
  document.getElementById('monitor-ops-clear')?.addEventListener('click', async () => {
    if (!confirm('مسح رسائل Ops Log؟')) return;
    await api('/api/ops/clear', { method: 'POST', body: JSON.stringify({ scope: 'messages' }) });
    toast('تم مسح الرسائل', 'info');
    loadMonitoring(false);
  });
  document.getElementById('monitor-ops-clear-all')?.addEventListener('click', async () => {
    if (!confirm('مسح كل سجل Ops (رسائل + تحليلات + إشارات + صفقات)؟')) return;
    await api('/api/ops/clear', { method: 'POST', body: JSON.stringify({ scope: 'all' }) });
    toast('تم مسح السجل بالكامل', 'info');
    loadMonitoring(false);
  });
  document.getElementById('monitor-ops-export')?.addEventListener('click', async () => {
    const data = await api('/api/ops/export');
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'ops-log-' + new Date().toISOString().slice(0, 19).replace(/:/g, '-') + '.json';
    a.click();
  });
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

async function onMt5Connected() {
  applyDefaultChartTimeframe();
  await loadMarket(true);
  try {
    await refreshVisionFromMt5({ silent: true });
  } catch (e) {
    console.warn('Chart Vision on MT5 connect:', e);
  }
}

// ─── Connect MT5 ────────────────────────────────────────
async function connectMT5() {
  const btn = document.getElementById('btn-connect');
  btn.disabled = true; btn.textContent = 'جاري الاتصال...';
  try {
    const res = await api('/api/connect', { method:'POST' });
    toast(res.message, 'ok');
    await loadStatus(true);
    startLiveFeeds();
  } catch (e) { toast('فشل: ' + e.message, 'err'); }
  finally { btn.disabled = false; btn.textContent = 'اتصال MT5'; }
}

async function disconnectMT5() {
  if (!confirm('قطع اتصال MT5؟')) return;
  try {
    const r = await apiRaw('/api/disconnect', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok) throw new Error(r.data.error || r.data.message || 'فشل');
    toast(r.data.message || 'تم قطع الاتصال', 'ok');
    await loadStatus();
  } catch (e) {
    toast('قطع MT5: ' + e.message, 'err');
  }
}

async function runKnowledgeLearn() {
  const btn = document.getElementById('btn-knowledge-learn');
  if (btn) btn.disabled = true;
  try {
    const r = await apiRaw('/api/knowledge/learn', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok) throw new Error(r.data.error || r.data.message || 'فشل');
    toast(r.data.message || 'تم التعلم من الصفقات', 'ok');
    await loadIntelligence();
  } catch (e) {
    toast('تعلم المعرفة: ' + e.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function refreshVisionFeedback() {
  try {
    const fb = await api('/api/vision/feedback').catch(() => null);
    if (fb) renderVisionFeedback({ feedback: fb }, { feedback: fb });
    toast('تم تحديث Feedback', 'ok');
  } catch (e) {
    toast('Feedback: ' + e.message, 'err');
  }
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
    await loadConfig();
    await loadStatus();
    await onMt5Connected();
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
    await loadStatus();
    await onMt5Connected();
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
let _perfDays = 30;

const PERF_PLOT_LAYOUT = {
  paper_bgcolor: 'transparent',
  plot_bgcolor: 'transparent',
  font: { color: '#94a3b8', size: 11 },
  margin: { t: 24, b: 40, l: 48, r: 16 },
  xaxis: { gridcolor: '#1e293b', zerolinecolor: '#334155' },
  yaxis: { gridcolor: '#1e293b', zerolinecolor: '#334155' },
};

function perfPlotLayout(extra = {}) {
  return Object.assign({}, PERF_PLOT_LAYOUT, extra);
}

function bindPerformanceControls() {
  document.querySelectorAll('.perf-period-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.perf-period-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      const d = btn.dataset.days;
      _perfDays = d === 'all' ? 'all' : parseInt(d, 10);
      loadPerformance();
    });
  });
  bindClick('btn-perf-refresh', loadPerformance);
}

function renderPerfKpiCard(label, value, sub, cls) {
  return `<div class="stat-card ${cls || ''}">
    <div class="stat-label">${label}</div>
    <div class="stat-value${String(value).length > 8 ? ' sm' : ''}">${value}</div>
    ${sub ? `<div class="stat-sub">${sub}</div>` : ''}
  </div>`;
}

function renderPerfAlerts(alerts) {
  const el = document.getElementById('perf-alerts');
  if (!el) return;
  if (!alerts?.length) { el.innerHTML = ''; return; }
  el.innerHTML = alerts.map(a =>
    `<div class="perf-alert ${a.level}">${a.text}</div>`
  ).join('');
}

function renderPerfKpis(data) {
  const s = data.summary || data.stats || {};
  const row1 = document.getElementById('perf-stats-row');
  const row2 = document.getElementById('perf-stats-row-2');
  if (!row1) return;

  const profitCls = (s.total_profit || 0) >= 0 ? 'positive' : 'negative';
  const wrCls = (s.win_rate || 0) >= 50 ? 'positive' : (s.win_rate || 0) < 40 ? 'negative' : 'neutral';

  row1.innerHTML = [
    renderPerfKpiCard('معدل الفوز', `${(s.win_rate || 0).toFixed(1)}%`, `${s.wins || 0} رابحة / ${s.losses || 0} خاسرة`, wrCls),
    renderPerfKpiCard('صافي الربح', fmt(s.total_profit), `إجمالي ${s.total_trades || 0} صفقة`, profitCls),
    renderPerfKpiCard('عامل الربح', s.profit_factor_money ?? s.profit_factor ?? '—', `متوقع/صفقة: ${fmt(s.expectancy_money)}`, 'neutral'),
    renderPerfKpiCard('أقصى انسحاب', `${(s.max_drawdown_pct || 0).toFixed(1)}%`, `$${fmt(s.max_drawdown)}`, s.max_drawdown_pct >= 15 ? 'negative' : 'neutral'),
  ].join('');

  if (row2) {
    const streak = s.current_streak_type === 'WIN'
      ? `${s.current_streak} فوز`
      : s.current_streak_type === 'LOSS'
        ? `${s.current_streak} خسارة`
        : '—';
    row2.innerHTML = [
      renderPerfKpiCard('متوسط ربح', `+${(s.avg_win_pips || 0).toFixed(1)} pip`, `متوسط خسارة: -${(s.avg_loss_pips || 0).toFixed(1)}`, 'positive'),
      renderPerfKpiCard('نسبة R:R', (s.reward_risk_ratio || 0).toFixed(2), `مدة متوسطة: ${s.avg_duration_minutes || 0} د`, 'neutral'),
      renderPerfKpiCard('أفضل / أسوأ', `${fmt(s.best_trade)} / ${fmt(s.worst_trade)}`, streak, 'neutral'),
      renderPerfKpiCard('صفقات مفتوحة', data.open_trades_count || 0, data.best_hour != null ? `أفضل ساعة: ${data.best_hour}:00 UTC` : '', 'neutral'),
    ].join('');
  }

  const noteEl = document.getElementById('perf-period-note');
  if (noteEl) {
    const period = _perfDays === 'all' ? 'كل الصفقات' : `آخر ${_perfDays} يوم`;
    noteEl.textContent = `${period} — ${data.equity_note || ''}`;
  }
  const eqNote = document.getElementById('perf-equity-note');
  if (eqNote) eqNote.textContent = data.equity_note || '';
}

function renderPerfEquityChart(data) {
  const el = document.getElementById('equity-chart');
  if (!el || typeof Plotly === 'undefined') return;

  const labels = data.equity_labels || [];
  const equity = data.equity_curve || [];
  const dd = data.drawdown_series || [];

  if (!equity.length) {
    Plotly.newPlot(el, [], perfPlotLayout({
      annotations: [{ text: 'لا توجد صفقات مغلقة بعد', showarrow: false,
        font: { color: '#64748b', size: 12 }, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5 }],
    }), { displayModeBar: false, responsive: true });
    return;
  }

  const x = labels.length === equity.length ? labels : equity.map((_, i) => i + 1);
  const lineColor = equity[equity.length - 1] >= 0 ? '#22c55e' : '#ef4444';

  Plotly.newPlot(el, [
    {
      x, y: equity, name: 'الربح التراكمي', type: 'scatter', mode: 'lines',
      fill: 'tozeroy', line: { color: lineColor, width: 2 },
      fillcolor: equity[equity.length - 1] >= 0 ? 'rgba(34,197,94,.12)' : 'rgba(239,68,68,.12)',
    },
    {
      x, y: dd.map(v => -v), name: 'الانسحاب', type: 'scatter', mode: 'lines',
      yaxis: 'y2', line: { color: '#f59e0b', width: 1, dash: 'dot' },
      fill: 'tozeroy', fillcolor: 'rgba(245,158,11,.08)',
    },
  ], perfPlotLayout({
    yaxis: { title: 'الربح ($)', gridcolor: '#1e293b' },
    yaxis2: { title: 'الانسحاب', overlaying: 'y', side: 'right', gridcolor: 'transparent', showgrid: false },
    legend: { orientation: 'h', y: 1.12, x: 0 },
    hovermode: 'x unified',
  }), { displayModeBar: false, responsive: true });
}

function renderPerfBarChart(elId, labels, values, color, yTitle) {
  const el = document.getElementById(elId);
  if (!el || typeof Plotly === 'undefined' || !labels.length) {
    if (el) el.innerHTML = '<p class="muted xs" style="padding:1rem">لا توجد بيانات كافية</p>';
    return;
  }
  const colors = Array.isArray(color) ? color : labels.map((_, i) => color || '#3b82f6');
  Plotly.newPlot(el, [{
    x: labels, y: values, type: 'bar', marker: { color: colors },
  }], perfPlotLayout({ yaxis: { title: yTitle || '', rangemode: 'tozero' } }),
  { displayModeBar: false, responsive: true });
}

function renderPerfHistogram(data) {
  const hist = data.profit_histogram || {};
  const labels = Object.keys(hist);
  const vals = Object.values(hist);
  const colors = labels.map((_, i) => i < 3 ? '#ef4444' : '#22c55e');
  renderPerfBarChart('profit-histogram', labels, vals, colors, 'عدد الصفقات');
}

function renderPerfSessionChart(data) {
  const sessWr = data.session_win_rates || {};
  renderPerfBarChart('session-win-chart', Object.keys(sessWr), Object.values(sessWr), '#a78bfa', 'معدل الفوز %');
}

function renderPerfDayChart(data) {
  const dow = data.day_of_week || {};
  const labels = Object.keys(dow);
  const vals = labels.map(k => dow[k].win_rate);
  renderPerfBarChart('day-win-chart', labels, vals, '#38bdf8', 'معدل الفوز %');
}

function renderPerfHourChart(data) {
  const hourHist = data.hour_histogram || data.stats?.hour_win_rates || {};
  const hours = Object.keys(hourHist).map(Number).sort((a, b) => a - b);
  if (!hours.length) {
    const el = document.getElementById('hour-win-chart');
    if (el) el.innerHTML = '<p class="muted xs" style="padding:1rem">لا توجد بيانات ساعية</p>';
    return;
  }
  const labels = hours.map(h => `${h}:00`);
  const vals = hours.map(h => hourHist[h] ?? hourHist[String(h)] ?? 0);
  const colors = vals.map(v => v >= 55 ? '#22c55e' : v < 45 ? '#ef4444' : '#3b82f6');
  renderPerfBarChart('hour-win-chart', labels, vals, colors, 'معدل الفوز %');
}

function renderPerfSignalBreakdown(data) {
  const el = document.getElementById('signal-breakdown');
  if (!el) return;
  const br = data.signal_breakdown || {};
  const keys = Object.keys(br);
  if (!keys.length) {
    el.innerHTML = '<p class="muted xs">لا توجد بيانات إشارات</p>';
    return;
  }
  el.innerHTML = keys.map(sig => {
    const v = br[sig];
    const wrCls = v.win_rate >= 55 ? 'positive' : v.win_rate < 45 ? 'negative' : '';
    return `<div class="perf-signal-card">
      <div class="sig-name">${sig}</div>
      <div class="sig-wr ${wrCls}">${v.win_rate}%</div>
      <div class="sig-meta">${v.total} صفقة · $${fmt(v.profit)}</div>
    </div>`;
  }).join('');
}

function renderPerfConfidenceTable(data) {
  const el = document.getElementById('perf-confidence-table');
  if (!el) return;
  const rows = data.confidence_buckets || [];
  if (!rows.length) {
    el.innerHTML = '<p class="muted xs">لا توجد بيانات ثقة كافية</p>';
    return;
  }
  el.innerHTML = `<table>
    <tr><th>نطاق الثقة</th><th>صفقات</th><th>معدل الفوز</th><th>متوسط الربح</th></tr>
    ${rows.map(r => `<tr>
      <td>${r.range}</td><td>${r.total}</td>
      <td>${r.win_rate}%</td>
      <td class="${r.avg_profit >= 0 ? 'profit-pos' : 'profit-neg'}">${fmt(r.avg_profit)}</td>
    </tr>`).join('')}
  </table>`;
}

function renderPerfMonthlyTable(data) {
  const el = document.getElementById('perf-monthly-table');
  if (!el) return;
  const monthly = data.monthly_breakdown || {};
  const keys = Object.keys(monthly).sort().reverse();
  if (!keys.length) {
    el.innerHTML = '<p class="muted xs">لا توجد بيانات شهرية</p>';
    return;
  }
  el.innerHTML = `<table>
    <tr><th>الشهر</th><th>صفقات</th><th>معدل الفوز</th><th>الربح</th></tr>
    ${keys.map(m => {
      const v = monthly[m];
      return `<tr>
        <td>${m}</td><td>${v.trades}</td><td>${v.win_rate}%</td>
        <td class="${v.profit >= 0 ? 'profit-pos' : 'profit-neg'}">${fmt(v.profit)}</td>
      </tr>`;
    }).join('')}
  </table>`;
}

function renderPerfProjection(data) {
  const chartEl = document.getElementById('perf-projection-chart');
  const sumEl = document.getElementById('perf-projection-summary');
  const proj = data.projection || {};
  if (!chartEl) return;

  if (typeof Plotly === 'undefined') return;

  const series = proj.chart_series || [];
  if (!series.length) {
    chartEl.innerHTML = '<p class="muted xs" style="padding:1rem">لا توجد تقييمات توقعات بعد</p>';
    if (sumEl) sumEl.innerHTML = '';
    return;
  }

  const dates = series.map(s => s.date);
  const acc = series.map(s => (s.accuracy != null ? s.accuracy * 100 : null));
  Plotly.newPlot(chartEl, [{
    x: dates, y: acc, type: 'scatter', mode: 'lines+markers',
    line: { color: '#c084fc', width: 2 }, marker: { size: 5 },
    name: 'دقة التوقعات %',
  }], perfPlotLayout({ yaxis: { title: 'الدقة %', rangemode: 'tozero' } }),
  { displayModeBar: false, responsive: true });

  if (sumEl) {
    const accPct = proj.accuracy != null ? `${(proj.accuracy * 100).toFixed(1)}%` : '—';
    sumEl.innerHTML = `
      <span>الدقة التراكمية: <strong>${accPct}</strong></span>
      <span>مُقيَّمة: <strong>${proj.evaluated || 0}</strong></span>
      <span>معلّقة: <strong>${proj.pending || 0}</strong></span>
      <span>إجمالي: <strong>${proj.total_predictions || 0}</strong></span>`;
  }
}

function renderPerfLessons(data) {
  const el = document.getElementById('perf-lessons');
  if (!el) return;
  const text = data.lessons || '';
  if (!text || text.includes('لا توجد')) {
    el.innerHTML = '<p class="muted">ستُستخلص الدروس تلقائياً بعد إغلاق عدد كافٍ من الصفقات</p>';
    return;
  }
  el.innerHTML = text.split('\n').map(line =>
    line.startsWith('-') ? `<div>${line.slice(1).trim()}</div>` : `<div>${line}</div>`
  ).join('');
}

function renderPerfTradesTable(data) {
  const el = document.getElementById('perf-trades-table');
  const countEl = document.getElementById('perf-trades-count');
  if (!el) return;
  const trades = data.recent_trades || [];
  if (countEl) countEl.textContent = `${trades.length} صفقة معروضة`;
  if (!trades.length) {
    el.innerHTML = '<p class="muted">لا توجد صفقات مسجّلة بعد</p>';
    return;
  }
  el.innerHTML = `<table>
    <tr>
      <th>الوقت</th><th>الرمز</th><th>إشارة</th><th>ثقة</th>
      <th>الجلسة</th><th>النتيجة</th><th>الربح $</th><th>نقاط</th><th>المدة</th>
    </tr>
    ${trades.map(t => {
      const profit = t.profit_money || 0;
      const oc = t.outcome === 'WIN' ? 'outcome-win' : 'outcome-loss';
      const pc = profit >= 0 ? 'profit-pos' : 'profit-neg';
      return `<tr>
        <td>${(t.timestamp || '').slice(0, 16).replace('T', ' ')}</td>
        <td>${t.symbol || '—'}</td>
        <td>${t.signal || '—'}</td>
        <td>${t.confidence != null ? Math.round(t.confidence) + '%' : '—'}</td>
        <td>${t.session || '—'}</td>
        <td class="${oc}">${t.outcome || '—'}</td>
        <td class="${pc}">${fmt(profit)}</td>
        <td class="${pc}">${(t.profit_pips || 0).toFixed(1)}</td>
        <td>${t.duration_minutes || 0} د</td>
      </tr>`;
    }).join('')}
  </table>`;
}

async function loadPerformance() {
  const statsEl = document.getElementById('perf-stats-row');
  try {
    const daysParam = _perfDays === 'all' ? 'all' : _perfDays;
    const data = await api(`/api/performance/report?days=${daysParam}&limit=200`);

    renderPerfAlerts(data.alerts);
    renderPerfKpis(data);
    renderPerfEquityChart(data);
    renderPerfHistogram(data);
    renderPerfSessionChart(data);
    renderPerfDayChart(data);
    renderPerfHourChart(data);
    renderPerfSignalBreakdown(data);
    renderPerfConfidenceTable(data);
    renderPerfMonthlyTable(data);
    renderPerfProjection(data);
    renderPerfLessons(data);
    renderPerfTradesTable(data);
  } catch (e) {
    if (statsEl) statsEl.innerHTML = `<p class="negative">${e.message}</p>`;
  }
}

async function loadMemory() {
  try {
    const overview = await api('/api/memory/overview?limit=30');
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
    const payload = {
      enabled: document.getElementById('tg-enabled').checked,
      telegram_chat_id: document.getElementById('tg-chat').value,
    };
    const token = document.getElementById('tg-token').value.trim();
    if (token) payload.telegram_token = token;
    await api('/api/config/telegram', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    toast('تم حفظ إعدادات Telegram', 'ok');
    document.getElementById('tg-token').value = '';
    loadMonitoring(false);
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
    setNavRailState(badge, 'state-ok is-running', 'تحليل الأخبار قيد التشغيل — انقر لإيقاف المجدول');
    badge.dataset.active = active ? 'true' : 'false';
  } else if (active && hasError) {
    setNavRailState(badge, 'state-err', `خطأ: ${st.error} — انقر لإيقاف المجدول`);
    badge.dataset.active = 'true';
  } else if (active) {
    setNavRailState(badge, 'state-ok', 'التحليل الدوري نشط — انقر لإيقافه');
    badge.dataset.active = 'true';
  } else {
    setNavRailState(badge, 'state-err', 'تحليل الأخبار لا يعمل — انقر لتشغيل التحليل الدوري');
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
  const tip = visible ? 'إخفاء لوحة الأخبار' : 'إظهار لوحة الأخبار';
  setNavRailTip(btn, tip);
}

function setNewsPanelVisible(visible, persist = true) {
  const shell = document.getElementById('app-shell');
  if (!shell) return;
  shell.classList.toggle('news-panel-collapsed', !visible);
  document.body.classList.toggle('news-panel-collapsed', !visible);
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

function fmtCountdown(mins) {
  if (mins == null) return '—';
  if (mins < 0) return 'صدر الآن';
  if (mins < 60) return `خلال ${mins}د`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `خلال ${h}س ${m}د` : `خلال ${h}س`;
}

// تنبيهات التقويم الاقتصادي + تحويل رأس القسم للأحمر قبل التقرير بساعة
function renderCalendarAlerts(cal) {
  const wrap = document.getElementById('news-calendar-alerts');
  const header = document.getElementById('news-sidebar-header');
  if (!wrap) return;

  const events = (cal && cal.events) || [];
  // التقارير التي ستُعلَن (أو صدرت خلال آخر 20 دقيقة) — كلها عالية التأثير على الذهب
  const relevant = events
    .filter(e => typeof e.minutes_until === 'number' && e.minutes_until >= -20 && e.minutes_until <= 480)
    .sort((a, b) => a.minutes_until - b.minutes_until);

  // إنذار: أي تقرير خلال ساعة أو أقل (وحتى لحظة صدوره)
  const imminent = relevant.some(e => e.minutes_until <= 60 && e.minutes_until >= -20);
  if (header) header.classList.toggle('alert-imminent', imminent);

  if (!relevant.length) {
    wrap.hidden = true;
    wrap.innerHTML = '';
    return;
  }

  wrap.hidden = false;
  wrap.innerHTML = relevant.slice(0, 6).map(e => {
    const soon = e.minutes_until <= 60;
    const icon = e.minutes_until < 0 ? '🔴' : soon ? '⚠️' : '🗓️';
    const cur = e.currency || '';
    const fc = (e.forecast && e.forecast !== '—') ? ` · توقع ${e.forecast}` : '';
    const prev = (e.previous && e.previous !== '—') ? ` · سابق ${e.previous}` : '';
    return `<div class="news-cal-alert ${soon ? 'imminent' : ''}">
      <span class="cal-icon">${icon}</span>
      <div class="cal-body">
        <div class="cal-title">${e.event || '—'} <span class="muted xs">${cur}</span></div>
        <div class="cal-meta">${e.time || ''}${fc}${prev}</div>
      </div>
      <span class="cal-countdown">${fmtCountdown(e.minutes_until)}</span>
    </div>`;
  }).join('');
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

    api('/api/calendar/today')
      .then(renderCalendarAlerts)
      .catch(() => { /* تجاهل أعطال التقويم حتى لا تكسر اللوحة */ });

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

// ─── ML Engine Dashboard ─────────────────────────────────
const ML_PIPELINE_STEPS = [
  { n: 1, kind: 'what', q: 'ماذا يقرأ؟', short: 'المدخلات' },
  { n: 2, kind: 'how', q: 'كيف يقرأ؟', short: 'المعالجة' },
  { n: 3, kind: 'what', q: 'ماذا يتعلم؟', short: 'الهدف' },
  { n: 4, kind: 'how', q: 'كيف يتعلم؟', short: 'التدريب' },
  { n: 5, kind: 'what', q: 'ماذا يفهم؟', short: 'الفهم' },
  { n: 6, kind: 'how', q: 'كيف يفهم؟', short: 'التفسير' },
  { n: 7, kind: 'what', q: 'ماذا يستنتج؟', short: 'الاستنتاج' },
  { n: 8, kind: 'how', q: 'كيف يستنتج؟', short: 'القرار' },
];

function _mlPlotlyLayout(title) {
  return {
    title: { text: title || '', font: { size: 12, color: '#94a3b8' } },
    paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
    font: { family: 'inherit', color: '#94a3b8', size: 11 },
    margin: { t: 36, r: 12, b: 40, l: 44 },
    xaxis: { gridcolor: 'rgba(255,255,255,.06)', tickangle: -25 },
    yaxis: { gridcolor: 'rgba(255,255,255,.06)', tickformat: '.0%' },
    showlegend: false,
  };
}

function renderMLFlowTrack(highlightStep) {
  const el = document.getElementById('ml-flow-track');
  if (!el) return;
  const hi = highlightStep || 5;
  el.innerHTML = ML_PIPELINE_STEPS.map(s =>
    `<div class="ml-flow-node ${s.kind}${s.n === hi ? ' current' : ''}" title="${s.q}">
      <span class="ml-flow-num">${s.n}</span>${s.short}</div>`).join('');
}

function renderMLCharts(pred, trainDetails) {
  const accEl = document.getElementById('ml-chart-accuracy');
  const voteEl = document.getElementById('ml-chart-votes');
  if (!window.Plotly) return;

  const models = trainDetails?.models || [];
  if (accEl) {
    const withAcc = models.filter(m => !m.error && (m.test_accuracy != null || m.val_accuracy != null || m.train_accuracy != null));
    if (!withAcc.length) {
      accEl.innerHTML = '<p class="muted xs">يظهر بعد التدريب</p>';
    } else {
      accEl.innerHTML = '';
      Plotly.newPlot(accEl, [{
        type: 'bar',
        x: withAcc.map(m => m.name),
        y: withAcc.map(m => m.test_accuracy ?? m.val_accuracy ?? m.train_accuracy ?? 0),
        marker: {
          color: withAcc.map(m => {
            const a = m.test_accuracy ?? m.val_accuracy ?? m.train_accuracy ?? 0;
            return a >= 0.55 ? '#22c55e' : a >= 0.45 ? '#eab308' : '#ef4444';
          }),
        },
        text: withAcc.map(m => {
          const a = m.test_accuracy ?? m.val_accuracy ?? m.train_accuracy;
          const tag = m.test_accuracy != null ? 'OOS' : m.val_accuracy != null ? 'val' : 'train';
          return `${_pct(a)} (${tag})`;
        }),
        textposition: 'outside',
      }], _mlPlotlyLayout(''), { responsive: true, displayModeBar: false });
    }
  }

  if (voteEl) {
    const votes = pred?.votes || [];
    if (!votes.length) {
      voteEl.innerHTML = '<p class="muted xs">يظهر بعد التنبؤ</p>';
    } else {
      voteEl.innerHTML = '';
      const colors = { BUY: '#22c55e', SELL: '#ef4444', HOLD: '#94a3b8' };
      Plotly.newPlot(voteEl, [{
        type: 'pie',
        labels: votes.map(v => v.model),
        values: votes.map(v => v.confidence || 0.01),
        text: votes.map(v => `${v.signal} ${Math.round((v.confidence || 0) * 100)}%`),
        textinfo: 'text',
        marker: { colors: votes.map(v => colors[v.signal] || '#64748b') },
        hole: 0.42,
      }], {
        ..._mlPlotlyLayout(''),
        margin: { t: 24, r: 8, b: 8, l: 8 },
      }, { responsive: true, displayModeBar: false });
    }
  }
}

function renderTrainingChart(trainDetails) {
  const el = document.getElementById('xai-training-chart');
  if (!el || !window.Plotly) return;
  const folds = trainDetails?.walk_forward?.fold_scores || [];
  if (!folds.length) { el.innerHTML = ''; return; }
  el.innerHTML = '';
  Plotly.newPlot(el, [{
    type: 'scatter',
    mode: 'lines+markers',
    x: folds.map((_, i) => `طية ${i + 1}`),
    y: folds,
    line: { color: '#a78bfa', width: 2 },
    marker: { size: 8, color: '#c4b5fd' },
    fill: 'tozeroy',
    fillcolor: 'rgba(167,139,250,.12)',
  }], {
    ..._mlPlotlyLayout('دقة Walk-Forward عبر الطيات'),
    yaxis: { ..._mlPlotlyLayout('').yaxis, range: [0, Math.min(1, Math.max(...folds) * 1.15 + 0.05)] },
  }, { responsive: true, displayModeBar: false });
}

function _mlTags(items) {
  if (!items?.length) return '';
  return `<div class="ml-pipeline-tags">${items.map(t => `<span class="ml-pipeline-tag">${t}</span>`).join('')}</div>`;
}

function _mlMiniBars(values) {
  if (!values?.length) return '';
  const max = Math.max(...values, 0.01);
  return `<div class="ml-pipeline-chart">${values.map(v =>
    `<div class="ml-pipeline-bar" style="height:${Math.max(8, (v / max) * 100)}%"></div>`).join('')}</div>`;
}

function renderMLEnginePipeline(status, analyzeSt, trainDetails) {
  const el = document.getElementById('ml-pipeline');
  if (!el) return;

  const cfg = configRaw?.ml_engine || {};
  const symbol = configRaw?.trading?.symbol || 'XAUUSD';
  const tf = configRaw?.trading?.timeframe || 'H1';
  const sklearn = status?.sklearn_models || cfg.sklearn_models || [];
  const deep = status?.deep_models || cfg.deep_models || [];
  const allModels = [...(status?.sklearn_models || []), ...(status?.deep_models || [])];
  const featureCount = status?.features_count || trainDetails?.features_count || '—';
  const pred = analyzeSt?.ml_signal;
  const votes = pred?.votes || [];
  const voteHeights = votes.map(v => v.confidence || 0);
  const modelAccs = (trainDetails?.models || []).map(m => m.test_accuracy ?? m.train_accuracy ?? 0).filter(Boolean);
  const algoTags = [...sklearn, ...deep].slice(0, 8);

  const steps = [
    {
      n: 1, kind: 'what', q: 'ماذا يقرأ؟',
      body: `بيانات OHLCV من MT5 (${symbol} ${tf})، الحجم، السبريد، المؤشرات الفنية (RSI، MACD، ATR، SMA)، وبيانات خارجية اختيارية (DXY، سبريد العقود).`,
      tags: ['MT5 OHLCV', 'مؤشرات فنية', 'DXY', 'GC Spread', `${featureCount} ميزة`],
      info: 'مصادر البيانات: منصة التداول + مؤشرات محسوبة + بيانات ماكرو اختيارية.',
    },
    {
      n: 2, kind: 'how', q: 'كيف يقرأ؟',
      body: 'جلب الشموع التاريخية → حساب المؤشرات → إزالة القيم الفارغة (SMA_200) → بناء متجه ميزات لكل شمعة مغلقة عبر FeatureEngineer.',
      tags: ['prepare_live_market_frame', '280+ شمعة', 'StandardScaler'],
      info: 'تسلسل: fetch → indicators → dropna → build_live_feature_vector.',
    },
    {
      n: 3, kind: 'what', q: 'ماذا يتعلم؟',
      body: `علاقة بين حالة السوق (${featureCount} ميزة) ونتيجة Triple-Barrier (SL/TP/timeout) خلال ${cfg.future_bars || 10} شموع — متسقة مع backtest.`,
      tags: [`Label: ${trainDetails?.labeling_mode || cfg.labeling_mode || 'triple_barrier'}`, 'أنماط شموع', 'جلسات', 'Spread'],
      chart: modelAccs.length ? _mlMiniBars(modelAccs) : '',
      info: 'الهدف: تصنيف اتجاه السعر المستقبلي من الحالة الحالية.',
    },
    {
      n: 4, kind: 'how', q: 'كيف يتعلم؟',
      body: `تدريب offline على ${trainDetails?.samples ?? '—'} عيّنة · Scaler بدون تسريب للتقييم · Purged Walk-Forward · early stopping للنماذج العميقة.`,
      tags: algoTags.length ? algoTags : ['RandomForest', 'GradientBoosting', 'LSTM', 'CNN'],
      info: 'خوارزميات متعددة + Walk-Forward + إعادة تدريب دورية.',
    },
    {
      n: 5, kind: 'what', q: 'ماذا يفهم؟',
      body: pred?.enabled
        ? `تصويت ${pred.models_count || votes.length || 0} نموذج → إشارة ${pred.signal || 'HOLD'} بثقة ${Math.round((pred.confidence || 0) * 100)}%`
        : 'مخرجات وسيطة: احتمالات كل نموذج، درجة شذوذ، وانحياز السوق من الميزات الحالية.',
      tags: allModels.length ? allModels.slice(0, 6) : ['لا نماذج محمّلة'],
      chart: voteHeights.length ? _mlMiniBars(voteHeights) : '',
      info: 'فهم وسيط: احتمالات + شذوذ + انحياز السوق.',
    },
    {
      n: 6, kind: 'how', q: 'كيف يفهم؟',
      body: `تطبيع الميزات (Scaler) → تنبؤ كل نموذج → دمج الأصوات (${pred?.method || cfg.ensemble_mode || 'weighted'}) → تسلسل LSTM/CNN/Transformer عند التوفر.`,
      tags: ['Ensemble', 'feature importance', 'AnomalyDetector'],
      info: 'تطبيع → تنبؤ فردي → دمج ensemble → كشف شذوذ.',
    },
    {
      n: 7, kind: 'what', q: 'ماذا يستنتج؟',
      body: pred?.enabled
        ? `توصية ML: ${pred.signal} — تُدمج في قرار التداول عبر signal_fusion مع LLM وATIE.`
        : 'بانتظار نماذج مدربة أو تشغيل «تنبؤ فوري».',
      tags: analyzeSt?.signal?.ml_decision ? [`دمج: ${analyzeSt.signal.ml_decision}`] : ['تنبؤ مستقل'],
      info: 'مخرج نهائي: إشارة ML + درجة ثقة.',
    },
    {
      n: 8, kind: 'how', q: 'كيف يستنتج؟',
      body: `أغلبية مرجّحة أو تصويت مرجّح → عتبة ثقة ${Math.round((cfg.min_confidence || 0.55) * 100)}% → تأكيد/تعارض مع القرار الرئيسي (ml_confirms).`,
      tags: ['signal_fusion', 'RL agent', 'Risk gates'],
      info: 'تصويت مرجّح → عتبة ثقة → دمج مع LLM/ATIE.',
    },
  ];

  const activeStep = pred?.enabled ? 7 : (allModels.length ? 5 : 1);
  renderMLFlowTrack(activeStep);

  el.innerHTML = steps.map(s => `
    <div class="ml-pipeline-step ${s.kind}">
      <div class="ml-pipeline-step-head">
        <span class="ml-pipeline-num">${s.n}</span>
        <span class="ml-pipeline-q">${s.q}</span>
        <span class="ml-pipeline-kind">${s.kind === 'what' ? 'ماذا' : 'كيف'}</span>
      </div>
      <p class="ml-pipeline-body">${s.body}</p>
      <div class="ml-pipeline-info-box"><strong>ملخص تقني</strong>${s.info || ''}</div>
      ${_mlTags(s.tags)}
      ${s.chart || ''}
    </div>`).join('');
}

function renderMLSignalBox(sig) {
  const box = document.getElementById('ml-signal-box');
  const confEl = document.getElementById('ml-signal-conf');
  if (!box) return;
  if (!sig?.enabled) {
    box.className = 'signal-box hold';
    box.querySelector('.signal-label').textContent = 'HOLD';
    const fill = box.querySelector('.confidence-fill');
    if (fill) fill.style.width = '0%';
    if (confEl) confEl.textContent = sig?.error || 'لا نماذج مدربة';
    return;
  }
  const s = sig.signal || 'HOLD';
  box.className = 'signal-box ' + s.toLowerCase();
  box.querySelector('.signal-label').textContent = s;
  const c = Math.min(100, (sig.confidence || 0) * 100);
  const fill = box.querySelector('.confidence-fill');
  if (fill) fill.style.width = c + '%';
  const voteHint = (sig.votes || []).filter(v => v.signal && v.signal !== 'HOLD').length;
  if (confEl) {
    confEl.textContent = `الثقة: ${c.toFixed(0)}% · ${sig.models_count || 0} نموذج` +
      (voteHint ? ` · ${voteHint} اتجاهي` : '');
  }
}

function renderMLVotes(votes) {
  const el = document.getElementById('ml-votes-list');
  if (!el) return;
  if (!votes?.length) {
    el.innerHTML = '<p class="muted xs">لا أصوات — درّب النماذج أولاً</p>';
    return;
  }
  el.innerHTML = votes.map(v => `
    <div class="ml-vote-row">
      <span>${v.model}</span>
      <span class="vote-sig ${(v.signal || 'hold').toLowerCase()}">${v.signal}</span>
      <span>${Math.round((v.confidence || 0) * 100)}%</span>
    </div>`).join('');
}

function renderAnomalyPanel(report) {
  const sevEl = document.getElementById('ml-anomaly-severity');
  const listEl = document.getElementById('ml-anomaly-list');
  if (!listEl) return;
  if (!report?.enabled) {
    if (sevEl) { sevEl.textContent = '—'; sevEl.className = 'anomaly-badge none'; }
    listEl.innerHTML = '<p class="muted">لا بيانات</p>';
    return;
  }
  const sev = report.severity || 'none';
  const labels = { none: 'طبيعي', info: 'ملاحظة', warning: 'تحذير', critical: 'حرج' };
  if (sevEl) {
    sevEl.textContent = labels[sev] || sev;
    sevEl.className = 'anomaly-badge ' + sev;
  }
  const items = report.anomalies || [];
  if (!items.length) {
    listEl.innerHTML = '<p class="muted positive">لا شذوذ مكتشف</p>';
    return;
  }
  listEl.innerHTML = items.map(a => `
    <div class="anomaly-item ${a.severity || 'info'}">
      <strong>${a.type || 'anomaly'}</strong>
      <div>${a.message || ''}</div>
    </div>`).join('');
  if (report.should_pause) {
    listEl.innerHTML += '<p class="negative xs" style="margin-top:.5rem">إيقاف التداول — شذوذ حرج</p>';
  }
}

function renderMLTrainingResults(summary) {
  const el = document.getElementById('ml-training-results');
  if (!el) return;
  const models = summary || {};
  const keys = Object.keys(models);
  if (!keys.length) {
    el.innerHTML = '<p class="muted">لم يُدرَّب بعد</p>';
    return;
  }
  el.innerHTML = keys.map(name => {
    const m = models[name];
    if (m.error) return `<div class="ml-model-row"><span>${name}</span><span class="ml-model-acc err">فشل</span></div>`;
    const acc = m.test_accuracy ?? m.val_accuracy ?? m.best_val_accuracy ?? m.train_accuracy;
    let label = 'OOS';
    if (m.val_accuracy != null) label = 'val';
    else if (m.test_accuracy == null && m.train_accuracy != null) label = 'train';
    const pct = acc != null ? (acc * 100).toFixed(1) + '%' : '—';
    const cls = acc >= 0.55 ? 'ml-model-acc' : acc >= 0.45 ? 'ml-model-acc warn' : 'ml-model-acc err';
    return `<div class="ml-model-row"><span>${name}</span><span class="${cls}">${pct} <span class="muted xs">(${label})</span></span></div>`;
  }).join('') + `<p class="muted xs" style="margin-top:.5rem">للملخص المبسّط راجع
    <button type="button" class="btn-link-inline" onclick="switchToTab('transparency')">الشفافية والشرح</button></p>`;
}

function renderMLHealthPanel(status, trainDetails) {
  const health = status?.pipeline_health || trainDetails?.pipeline_health;
  const scoreEl = document.getElementById('ml-health-score');
  const metaEl = document.getElementById('ml-health-meta');
  const checksEl = document.getElementById('ml-health-checks');
  const wfEl = document.getElementById('ml-wf-chart');
  const statHealth = document.getElementById('ml-stat-health');

  if (statHealth) {
    statHealth.textContent = health ? `${health.score_pct}%` : '—';
    statHealth.className = 'stat-value' + (health?.score_pct >= 70 ? ' positive' : health?.score_pct >= 40 ? '' : ' negative');
  }

  if (!health) {
    if (scoreEl) scoreEl.innerHTML = '<span class="muted">—</span>';
    if (metaEl) metaEl.textContent = 'شغّل التدريب لعرض فحوصات الجودة';
    if (checksEl) checksEl.innerHTML = '<p class="muted xs">لا بيانات صحة مسار بعد</p>';
    return;
  }

  if (scoreEl) {
    scoreEl.innerHTML = `<span class="ml-health-pct ${health.score_pct >= 70 ? 'ok' : health.score_pct >= 40 ? 'warn' : 'bad'}">${health.score_pct}%</span>
      <span class="muted xs"> (${health.passed}/${health.total} فحص)</span>`;
  }

  const wf = trainDetails?.walk_forward || status?.walk_forward;
  const labels = trainDetails?.label_distribution || status?.label_distribution;
  const labelMode = trainDetails?.labeling_mode || status?.labeling_mode || '—';
  const sched = status?.scheduler?.schedule || '—';

  if (metaEl) {
    metaEl.innerHTML = [
      `Pipeline ${health.pipeline_version || status?.pipeline_version || '—'}`,
      `Labels: <strong>${labelMode}</strong>`,
      labels ? `BUY ${labels.BUY || 0} · SELL ${labels.SELL || 0} · HOLD ${labels.HOLD || 0}` : '',
      wf ? `WF: ${(wf.mean_accuracy * 100).toFixed(1)}% ± ${(wf.std_accuracy * 100).toFixed(1)}%` : '',
      `جدولة: ${sched}`,
    ].filter(Boolean).join(' · ');
  }

  if (checksEl) {
    const impactCls = { critical: 'critical', high: 'high', medium: 'medium', low: 'low' };
    checksEl.innerHTML = (health.checks || []).map(c => `
      <div class="ml-health-check ${c.ok ? 'pass' : 'fail'} impact-${impactCls[c.impact] || 'medium'}">
        <span class="ml-health-icon">${c.ok ? '✓' : '✗'}</span>
        <span class="ml-health-name">${c.name}</span>
        <span class="ml-health-impact muted xs">${c.category || c.impact}</span>
      </div>`).join('');
  }

  const catEl = document.getElementById('ml-health-categories');
  if (catEl && health.by_category) {
    const labels = { critical: 'Critical/High', medium: 'Medium', polish: 'Polish' };
    catEl.innerHTML = Object.entries(health.by_category).map(([k, v]) => {
      const pct = v.total ? Math.round(v.passed / v.total * 100) : 0;
      return `<span class="ml-cat-badge ${pct >= 70 ? 'ok' : 'warn'}">${labels[k] || k}: ${v.passed}/${v.total}</span>`;
    }).join('');
  }

  if (wfEl && window.Plotly) {
    const folds = wf?.fold_scores || [];
    if (!folds.length) {
      wfEl.innerHTML = '<p class="muted xs" style="padding:.5rem">Walk-Forward يظهر بعد التدريب</p>';
    } else {
      wfEl.innerHTML = '';
      Plotly.newPlot(wfEl, [{
        type: 'scatter',
        mode: 'lines+markers',
        x: folds.map((_, i) => `طية ${i + 1}`),
        y: folds,
        line: { color: '#22c55e', width: 2 },
        marker: { size: 8 },
        fill: 'tozeroy',
        fillcolor: 'rgba(34,197,94,.1)',
      }], {
        ..._mlPlotlyLayout('Purged Walk-Forward Accuracy'),
        height: 200,
        margin: { t: 36, r: 12, b: 40, l: 44 },
      }, { responsive: true, displayModeBar: false });
    }
  }
}

function renderMLCriticalPanel(status) {
  const gateEl = document.getElementById('ml-deploy-gate');
  const ccEl = document.getElementById('ml-champion-box');
  const mcEl = document.getElementById('ml-monte-carlo');
  const pkEl = document.getElementById('ml-purged-kfold');
  const deployEl = document.getElementById('ml-deploy-status');
  const metaEl = document.getElementById('ml-meta-model-box');
  const gate = status?.deploy_gate;
  const cc = status?.champion_challenger;
  const mc = status?.monte_carlo;
  const pk = status?.purged_kfold;
  const deploy = status?.deploy_status;
  const meta = status?.meta_model;
  const costs = status?.transaction_costs;

  if (deployEl) {
    if (!deploy) deployEl.innerHTML = '<p class="muted xs">Staging → Production</p>';
    else deployEl.innerHTML = _kv('النشر', deploy.promoted ? '✅ Production' : '⛔ Blocked') +
      _kv('السبب', deploy.reason || '—') +
      (costs ? _kv('Spread', costs.spread_pips + ' pips') + _kv('Slippage', (costs.slippage_pct * 100).toFixed(3) + '%') : '');
  }
  if (metaEl) {
    if (!meta?.enabled && !status?.separate_meta_model) metaEl.innerHTML = '<p class="muted xs">Meta-model منفصل</p>';
    else if (meta?.error) metaEl.innerHTML = `<p class="negative xs">${meta.error}</p>`;
    else metaEl.innerHTML = _kv('عينات', meta?.samples ?? '—') +
      _kv('AUC', meta?.auc ?? '—') +
      _kv('Min Prob', meta?.min_probability ?? '—') +
      _kv('Profitable%', meta?.profitable_rate != null ? (meta.profitable_rate * 100).toFixed(1) + '%' : '—');
  }

  if (gateEl) {
    if (!gate) gateEl.innerHTML = '<p class="muted xs">يظهر بعد التدريب + backtest</p>';
    else {
      const ok = gate.passed;
      gateEl.innerHTML = `<p class="${ok ? 'positive' : 'negative'} xs"><strong>${gate.message || (ok ? 'Pass' : 'Fail')}</strong></p>` +
        Object.entries(gate.checks || {}).map(([k, v]) => _kv(k, v ? '✓' : '✗')).join('') +
        (gate.metrics ? _kv('Sharpe', gate.metrics.sharpe_ratio) + _kv('PF', gate.metrics.profit_factor) + _kv('Win%', gate.metrics.win_rate + '%') : '');
    }
  }
  if (ccEl) {
    if (!cc) ccEl.innerHTML = '<p class="muted xs">Champion/Challenger — بعد التدريب</p>';
    else ccEl.innerHTML = _kv('النتيجة', cc.promoted ? '✅ Promoted' : '⏸ Retained') +
      _kv('السبب', cc.reason || '—') +
      _kv('Champion Sharpe', cc.champion_sharpe ?? '—') +
      _kv('Challenger Sharpe', cc.challenger_sharpe ?? '—');
  }
  if (mcEl) {
    if (!mc?.enabled) mcEl.innerHTML = '<p class="muted xs">Monte Carlo — بعد backtest</p>';
    else mcEl.innerHTML = _kv('Prob Profit', mc.prob_profit_pct + '%') +
      _kv('Return mean', mc.return_mean_pct + '%') +
      _kv('Return P5', mc.return_p5_pct + '%') +
      _kv('Max DD P95', mc.max_dd_p95_pct + '%') +
      _kv('Simulations', mc.simulations);
  }
  if (pkEl) {
    if (!pk) pkEl.innerHTML = '<p class="muted xs">Purged K-Fold — بعد التدريب</p>';
    else pkEl.innerHTML = _kv('Mean Acc', (pk.mean_accuracy * 100).toFixed(1) + '%') +
      _kv('Std', (pk.std_accuracy * 100).toFixed(1) + '%') +
      _kv('Embargo', pk.embargo + ' bars') +
      _kv('Folds', (pk.fold_scores || []).map(f => (f * 100).toFixed(0) + '%').join(' · '));
  }
}

function renderMLMediumPanel(status) {
  const grid = document.getElementById('ml-pro-features-grid');
  const tmEl = document.getElementById('ml-trading-metrics');
  const feats = status?.features || [];
  const proMap = [
    ['MTF_H4_Trend', 'MTF H4'], ['MTF_D1_Trend', 'MTF D1'], ['Regime_Cluster', 'Regime'],
    ['FVG_Bull', 'FVG'], ['OB_Bull_Prox', 'Order Block'], ['SMC_Liq_Sweep', 'Liq Sweep'],
    ['SMC_BOS_Bull', 'BOS'], ['SMC_CHoCH', 'CHoCH'],
    ['VP_POC_Dist', 'Vol POC'], ['VP_HVN_Dist', 'Vol HVN'],
    ['Calendar_Minutes', 'Calendar'], ['Stat_ZScore', 'Statistics'], ['GC_Spread_Change', 'GC Series'],
  ];
  if (grid) {
    grid.innerHTML = proMap.map(([col, lbl]) =>
      `<div class="ml-pro-chip ${feats.includes(col) ? 'on' : 'off'}">${lbl} ${feats.includes(col) ? '✓' : '—'}</div>`
    ).join('') + (status?.separate_meta_model ? '<div class="ml-pro-chip on">Meta-Model ✓</div>' :
      (status?.use_meta_labels ? '<div class="ml-pro-chip on">Meta-Labels ✓</div>' : ''));
  }
  const tm = status?.trading_metrics;
  if (tmEl) {
    if (!tm) tmEl.innerHTML = '<p class="muted xs">Trading metrics من backtest</p>';
    else tmEl.innerHTML = _kv('صفقات', tm.total_trades) + _kv('Win%', tm.win_rate + '%') +
      _kv('Sharpe', tm.sharpe_ratio) + _kv('Expectancy', '$' + tm.expectancy) +
      _kv('Net', '$' + tm.net_profit);
  }
}

function renderMLShapChart(explain) {
  const el = document.getElementById('ml-shap-chart');
  if (!el || !window.Plotly) return;
  const top = explain?.top_features || [];
  if (!top.length) { el.innerHTML = '<p class="muted xs">SHAP — بعد تدريب RandomForest</p>'; return; }
  el.innerHTML = '';
  Plotly.newPlot(el, [{
    type: 'bar', orientation: 'h',
    y: top.map(t => t.name).reverse(),
    x: top.map(t => t.importance).reverse(),
    marker: { color: '#8b5cf6' },
  }], { ..._mlPlotlyLayout('Top Feature Importance'), height: 260, margin: { l: 120 } },
  { responsive: true, displayModeBar: false });
}

function renderMLDrift(drift) {
  const stEl = document.getElementById('ml-drift-status');
  const listEl = document.getElementById('ml-drift-list');
  if (!stEl) return;
  if (!drift || drift.error) {
    stEl.innerHTML = `<p class="muted xs">${drift?.error || drift?.message || 'Baseline غير متوفر'}</p>`;
    if (listEl) listEl.innerHTML = '';
    return;
  }
  stEl.innerHTML = drift.drift_detected
    ? `<p class="negative xs"><strong>⚠ Drift detected</strong> — ${drift.count} ميزة${drift.should_retrain ? ' · يُنصح بإعادة التدريب' : ''}</p>`
    : '<p class="positive xs">✓ لا drift — الميزات ضمن النطاق</p>';
  if (listEl) {
    listEl.innerHTML = (drift.features || []).map(f => `
      <div class="ml-health-check ${f.severity === 'critical' ? 'fail' : 'pass'}">
        <span class="ml-health-name">${f.feature}</span>
        <span class="muted xs">z=${f.z_score}${f.psi != null ? ' · psi=' + f.psi : ''}</span>
      </div>`).join('') || '<p class="muted xs">—</p>';
  }
}

function renderMLExperiments(status) {
  const el = document.getElementById('ml-experiments-list');
  if (!el) return;
  const exps = status?.experiments || [];
  if (!exps.length) {
    el.innerHTML = '<p class="muted xs">لا تجارب مسجّلة — شغّل التدريب</p>';
    return;
  }
  el.innerHTML = exps.map(e => {
    const t = e.logged_at || e.trained_at || '—';
    const typ = e.type || 'train';
    const deploy = e.deploy?.promoted ?? e.deploy_status?.promoted;
    return `<div class="ml-health-check ${deploy ? 'pass' : 'fail'}">
      <span class="ml-health-name">${typ}</span>
      <span class="muted xs">${new Date(t).toLocaleString('ar')} · ${deploy ? '✅ deployed' : '⏸ staging'}</span>
    </div>`;
  }).join('');
}

function renderMLExplain(data) {
  const el = document.getElementById('ml-explain-box');
  if (!el) return;
  if (!data || data.error) {
    el.innerHTML = `<p class="muted xs">${data?.error || 'لا بيانات SHAP'}</p>`;
    return;
  }
  if (data.message) {
    el.innerHTML = `<p class="muted xs">${data.message}</p>`;
    return;
  }
  const feats = data.top_features || data.features || [];
  if (!feats.length) {
    el.innerHTML = '<p class="muted xs">لا ميزات مفسّرة بعد</p>';
    return;
  }
  el.innerHTML = feats.slice(0, 12).map(f => {
    const name = f.feature || f.name || '—';
    const imp = f.importance ?? f.mean_abs_shap ?? f.value ?? '—';
    return `<div class="ml-health-check pass"><span class="ml-health-name">${name}</span><span class="muted xs">${typeof imp === 'number' ? imp.toFixed(4) : imp}</span></div>`;
  }).join('');
}

function renderMLEvaluation(data) {
  const el = document.getElementById('ml-evaluation-box');
  if (!el) return;
  if (!data || data.error) {
    el.innerHTML = `<p class="muted xs">${data?.error || '—'}</p>`;
    return;
  }
  let h = '';
  const dg = data.deploy_gate || {};
  if (Object.keys(dg).length) {
    h += _kv('Deploy Gate', dg.passed ? '✓ يمر' : '✗ لا يمر');
    if (dg.reasons?.length) h += `<p class="muted xs">${dg.reasons.join(' · ')}</p>`;
  }
  const mc = data.monte_carlo || {};
  if (mc.mean_return != null) h += _kv('Monte Carlo', `عائد ${(mc.mean_return * 100).toFixed(1)}%`);
  const tm = data.trading_metrics || {};
  if (tm.win_rate != null) h += _kv('Win Rate', `${tm.win_rate}%`);
  if (tm.profit_factor != null) h += _kv('Profit Factor', tm.profit_factor);
  el.innerHTML = h || '<p class="muted xs">شغّل التدريب لعرض التقييم</p>';
}

function renderMLTracking(data) {
  const el = document.getElementById('ml-tracking-box');
  if (!el) return;
  if (!data || data.error) {
    el.innerHTML = `<p class="muted xs">${data?.error || 'MLflow غير متاح'}</p>`;
    return;
  }
  let h = '';
  if (data.mlflow_enabled != null) h += _kv('MLflow', data.mlflow_enabled ? 'مفعّل' : 'معطّل');
  if (data.experiment_name) h += _kv('التجربة', data.experiment_name);
  if (data.latest_run) h += _kv('آخر Run', data.latest_run);
  if (data.experiments_count != null) h += _kv('التجارب', data.experiments_count);
  el.innerHTML = h || '<p class="muted xs">—</p>';
}

function renderMLFusionInfo(st) {
  const el = document.getElementById('ml-fusion-info');
  if (!el) return;
  const sig = st?.signal;
  if (!sig) {
    el.innerHTML = '<p class="muted">شغّل تحليل السوق لعرض دمج ML</p>';
    return;
  }
  let h = '';
  if (sig.ml_decision) h += _kv('قرار ML', sig.ml_decision);
  if (sig.rl_decision) h += _kv('قرار RL', sig.rl_decision);
  if (sig.ml_confirms === true) h += _kv('تأكيد ML', 'متوافق');
  if (sig.ml_confirms === false) h += _kv('تعارض ML', 'يخفّض الثقة');
  el.innerHTML = h || '<p class="muted">لم يُدمج ML في آخر قرار</p>';
}

function renderAnalysisMLInline(st) {
  const el = document.getElementById('analysis-ml-inline');
  if (!el) return;
  const merged = withCachedOverviewInsights(st);
  const ml = merged?.ml_signal;
  const rl = merged?.rl_signal;
  const an = merged?.anomaly_report;
  const ext = merged?.external_data;
  if (!ml && !rl && !an && !ext) {
    el.innerHTML = '<p class="muted xs">يظهر بعد التحليل</p>';
    return;
  }
  let h = '';
  if (ml?.enabled) h += `<div class="ml-inline-chip"><div class="chip-title">ML</div><strong>${ml.signal}</strong> ${Math.round((ml.confidence||0)*100)}%</div>`;
  if (rl?.enabled) h += `<div class="ml-inline-chip"><div class="chip-title">RL</div><strong>${rl.signal}</strong></div>`;
  if (an?.enabled) h += `<div class="ml-inline-chip"><div class="chip-title">شذوذ</div><strong>${an.severity}</strong></div>`;
  if (ext?.dxy) h += `<div class="ml-inline-chip"><div class="chip-title">DXY</div>${ext.dxy}</div>`;
  el.innerHTML = h;
}

let visionRefreshInFlight = false;
let visionBootstrapDone = false;

async function refreshVisionFromMt5({ silent = false, force = false } = {}) {
  if (visionRefreshInFlight) return null;
  visionRefreshInFlight = true;
  try {
    const result = await api('/api/vision/refresh', { method: 'POST' });
    visionBootstrapDone = true;
    if (!silent) toast('تم تحديث الرؤية الحاسوبية من MT5', 'ok');
    const status = await api('/api/vision/status');
    const analyzeSt = await api('/api/analyze/status').catch(() => ({}));
    renderVisionPanel(status, analyzeSt, result);
    renderOverviewVisionMetric({ vision_signal: result });
    stashOverviewInsights({ vision_signal: result });
    renderOverviewVisionSummary({ vision_signal: result });
    return result;
  } catch (e) {
    if (!silent) toast('الرؤية الحاسوبية: ' + e.message, 'err');
    if (!force) return null;
    throw e;
  } finally {
    visionRefreshInFlight = false;
  }
}
window.refreshVisionFromMt5 = refreshVisionFromMt5;

// ───────────── CNN Dashboard (Phase 4) ─────────────
let cnnAutoRefreshTimer = null;
function _cnnSigClass(sig) {
  if (sig === 'BUY') return 'tone-pos';
  if (sig === 'SELL') return 'tone-neg';
  return 'tone-neutral';
}
function _cnnPct(v) {
  if (v === null || v === undefined) return '—';
  const n = Number(v);
  if (Number.isNaN(n)) return '—';
  return (n <= 1 ? (n * 100) : n).toFixed(1) + '%';
}
function _cnnRow(label, value) {
  return `<div class="mode-info-row"><span class="lbl muted xs">${label}</span><span class="val">${value ?? '—'}</span></div>`;
}

function _renderVisionCnn(vc) {
  if (!vc) return '<p class="muted xs">لا توجد بيانات</p>';
  if (vc.error) return `<p class="tone-neg xs">خطأ: ${vc.error}</p>`;
  const m = vc.model || {};
  const pred = vc.last_prediction;
  const enabled = vc.enabled;
  const statusBadge = enabled
    ? '<span class="badge tone-pos">مُفعَّل</span>'
    : '<span class="badge tone-neg">معطّل (use_cnn=false)</span>';
  let predHtml = '<p class="muted xs">لا تنبؤ حي (الشبكة معطّلة — الاستدلال لا يُنفَّذ)</p>';
  if (pred) {
    const p = pred.probabilities || {};
    predHtml = `
      <div class="vision-bilingual-signal ${_cnnSigClass(pred.signal)}" style="margin:8px 0;">
        <span class="sig-en">${pred.signal || '—'}</span>
      </div>
      ${_cnnRow('الثقة', _cnnPct(pred.confidence))}
      ${_cnnRow('احتمال BUY', _cnnPct(p.BUY))}
      ${_cnnRow('احتمال SELL', _cnnPct(p.SELL))}
      ${_cnnRow('احتمال HOLD', _cnnPct(p.HOLD))}`;
  }
  const bv = vc.blended_vision_signal || {};
  const noteHtml = vc.note ? `<p class="muted xs" style="margin-top:8px;border-top:1px solid var(--border);padding-top:6px;">${vc.note}</p>` : '';
  return `
    <div style="margin-bottom:8px;">${statusBadge}</div>
    ${predHtml}
    <div style="margin-top:10px;border-top:1px solid var(--border);padding-top:8px;">
      ${_cnnRow('دقة التحقّق (val)', _cnnPct(m.val_accuracy))}
      ${_cnnRow('دقة BUY', _cnnPct((m.per_class_accuracy||{}).BUY))}
      ${_cnnRow('دقة SELL', _cnnPct((m.per_class_accuracy||{}).SELL))}
      ${_cnnRow('دقة HOLD', _cnnPct((m.per_class_accuracy||{}).HOLD))}
      ${_cnnRow('تاريخ التدريب', (m.trained_at||'—').slice(0,16).replace('T',' '))}
      ${_cnnRow('وزن الرؤية في القرار', vc.decision_weight ?? '—')}
      ${_cnnRow('إشارة الرؤية المدمجة', `${bv.signal||'—'} (${_cnnPct(bv.confidence)})`)}
    </div>
    ${noteHtml}`;
}

function _renderMlCnn(mc) {
  if (!mc) return '<p class="muted xs">لا توجد بيانات</p>';
  if (mc.error) return `<p class="tone-neg xs">خطأ: ${mc.error}</p>`;
  const enabled = mc.enabled;
  const statusBadge = enabled
    ? '<span class="badge tone-pos">مُفعَّل (يصوّت)</span>'
    : '<span class="badge tone-neg">غير مُدرَج</span>';
  const pred = mc.last_prediction;
  let predHtml = `<p class="muted xs">${mc.live_note || 'لا تصويت CNN حي'}</p>`;
  if (pred) {
    predHtml = `
      <div class="vision-bilingual-signal ${_cnnSigClass(pred.signal)}" style="margin:8px 0;">
        <span class="sig-en">${pred.signal || '—'}</span>
      </div>
      ${_cnnRow('ثقة صوت الـ CNN', _cnnPct(pred.confidence))}`;
  }
  const ag = mc.agreement;
  let agHtml = '';
  if (ag) {
    const agBadge = ag.with_ml_ensemble
      ? '<span class="badge tone-pos">متّفق مع الإجماع</span>'
      : '<span class="badge tone-neg">مُتجاوَز (outvoted)</span>';
    agHtml = `<div style="margin-top:8px;">${agBadge}
      <p class="muted xs">CNN=${ag.cnn_signal} · ML ensemble=${ag.ensemble_signal}</p></div>`;
  }
  const es = mc.ensemble_signal || {};
  const votes = (mc.all_votes || []).map(v =>
    `<span class="badge ${_cnnSigClass(v.signal)}" title="${v.model}">${v.model}:${v.signal}</span>`
  ).join(' ');
  const noteHtml = mc.note ? `<p class="muted xs" style="margin-top:8px;">${mc.note}</p>` : '';
  return `
    <div style="margin-bottom:8px;">${statusBadge}</div>
    ${predHtml}
    ${agHtml}
    <div style="margin-top:10px;border-top:1px solid var(--border);padding-top:8px;">
      ${_cnnRow('زمن الاستدلال', mc.live_inference_ms ? mc.live_inference_ms + ' ms' : '—')}
      ${_cnnRow('وضع التجميع', mc.ensemble_mode)}
      ${_cnnRow('إجماع ML النهائي', `${es.signal||'—'} (${_cnnPct(es.confidence)})`)}
      ${_cnnRow('عدد النماذج المصوِّتة', es.models_count ?? '—')}
      ${_cnnRow('وزن ML في القرار', mc.decision_weight ?? '—')}
      ${_cnnRow('دقة CNN التدريبية', _cnnPct((mc.model||{}).val_accuracy))}
    </div>
    <div style="margin-top:8px;"><p class="muted xs">كل الأصوات:</p>${votes || '<span class="muted xs">—</span>'}</div>
    ${noteHtml}`;
}

async function loadCnnStatus() {
  const sumEl = document.getElementById('cnn-summary');
  const vEl = document.getElementById('cnn-vision-body');
  const mEl = document.getElementById('cnn-ml-body');
  if (!sumEl) return;
  try {
    const d = await api('/api/cnn/status');
    const s = d.summary || {};
    sumEl.innerHTML = `
      <div class="grid grid-3">
        ${_cnnRow('مسار القرار', s.decision_path)}
        ${_cnnRow('Chart-Vision CNN', s.vision_cnn_active ? '🟢 فعّال' : '🔴 معطّل')}
        ${_cnnRow('ML Deep CNN', s.ml_cnn_active ? '🟢 يصوّت' : '🔴 غير مُدرَج')}
      </div>
      <p class="muted xs" style="margin-top:8px;">${s.note || ''}</p>`;
    if (vEl) vEl.innerHTML = _renderVisionCnn(d.vision_cnn);
    if (mEl) mEl.innerHTML = _renderMlCnn(d.ml_cnn);
  } catch (e) {
    sumEl.innerHTML = `<p class="tone-neg xs">تعذّر تحميل حالة CNN: ${e.message}</p>`;
  }
  // تحديث تلقائي
  const auto = document.getElementById('cnn-autorefresh');
  if (cnnAutoRefreshTimer) { clearInterval(cnnAutoRefreshTimer); cnnAutoRefreshTimer = null; }
  if (auto && auto.checked) {
    cnnAutoRefreshTimer = setInterval(() => {
      const panel = document.getElementById('tab-cnn');
      if (panel && panel.classList.contains('active') && auto.checked) {
        api('/api/cnn/status').then(d => {
          if (document.getElementById('cnn-vision-body'))
            document.getElementById('cnn-vision-body').innerHTML = _renderVisionCnn(d.vision_cnn);
          if (document.getElementById('cnn-ml-body'))
            document.getElementById('cnn-ml-body').innerHTML = _renderMlCnn(d.ml_cnn);
        }).catch(() => {});
      }
    }, 15000);
  }
}
window.loadCnnStatus = loadCnnStatus;

let visionAutoRefreshTimer = null;
function initVisionAutoRefresh() {
  if (visionAutoRefreshTimer) clearInterval(visionAutoRefreshTimer);
  visionAutoRefreshTimer = setInterval(async () => {
    try {
      const s = await api('/api/status');
      if (!s.mt5_connected) return;

      const status = await api('/api/vision/status');
      if (!status.enabled) return;

      const tf = status.timeframe || status.config?.timeframe || 'M5';
      const defaultSec = tf === 'M5' ? 60 : Number(status.config?.refresh_interval_sec || 60);
      const sec = Number(status.refresh_interval_sec || defaultSec);
      const last = status.last_analysis_vision?.analyzed_at || status.last_result?.analyzed_at;
      if (last) {
        const age = (Date.now() - new Date(last).getTime()) / 1000;
        if (age < sec - 2) return;
      }
      if (visionRefreshInFlight) return;
      await refreshVisionFromMt5({ silent: true });
    } catch (_) { /* ignore background refresh errors */ }
  }, 15000);
}

async function saveVisionTimeframe() {
  const sel = document.getElementById('vision-timeframe');
  if (!sel) return;
  try {
    const r = await api('/api/vision/settings', {
      method: 'POST',
      body: JSON.stringify({ timeframe: sel.value }),
    });
    toast('تم حفظ إطار الرؤية: ' + r.timeframe, 'ok');
    await refreshVisionFromMt5({ silent: true });
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function loadChartVision(tryBootstrap = true) {
  try {
    const [status, analyzeSt] = await Promise.all([
      api('/api/vision/status'),
      api('/api/analyze/status').catch(() => ({})),
    ]);
    const sel = document.getElementById('vision-timeframe');
    const tf = status.timeframe || status.config?.timeframe;
    if (sel && tf) sel.value = tf;
    let v = status.last_analysis_vision || analyzeSt?.vision_signal || status.last_result;
    if (
      tryBootstrap &&
      !visionBootstrapDone &&
      !visionRefreshInFlight &&
      (!v || !v.candles?.length) &&
      status.enabled !== false
    ) {
      try {
        const sys = await api('/api/status');
        if (sys.mt5_connected) {
          v = await refreshVisionFromMt5({ silent: true }) || v;
        }
      } catch (_) { /* fallback to cached */ }
    }
    renderVisionPanel(status, analyzeSt, v);
    renderOverviewVisionMetric(analyzeSt?.vision_signal ? analyzeSt : { vision_signal: v });
    renderOverviewVisionSummary(analyzeSt?.vision_signal ? analyzeSt : { vision_signal: v });
  } catch (e) {
    toast('الرؤية الحاسوبية: ' + e.message, 'err');
  }
}
window.loadChartVision = loadChartVision;

function _visionKv(label, value) {
  return _kv(label, value ?? '—');
}

const VISION_MODE_LABELS = {
  override: 'تجاوز مستقل',
  contrarian_override: 'معاكس + تجاوز',
  contrarian: 'قرار معاكس',
  hold: 'انتظار',
  visual: 'إشارة بصرية',
  anomaly_blocked: 'محظور (شذوذ)',
  consensus: 'إجماع',
  idle: '—',
};

function renderVisionHero(v) {
  const hero = document.getElementById('vision-hero-signal');
  const sub = document.getElementById('vision-decision-sub');
  const confFill = document.getElementById('vision-hero-conf-fill');
  const confText = document.getElementById('vision-hero-conf-text');
  const badges = document.getElementById('vision-hero-badges');
  const reason = document.getElementById('vision-hero-reason');

  if (!v?.enabled) {
    if (hero) {
      hero.className = 'vision-bilingual-signal hold';
      hero.querySelector('.sig-ar').textContent = '—';
      hero.querySelector('.sig-en').textContent = '—';
    }
    if (sub) sub.textContent = v?.reason || 'شغّل تحليل السوق لتوليد قرار بصري';
    if (confFill) confFill.style.width = '0%';
    if (confText) confText.textContent = 'الثقة: —';
    if (badges) badges.innerHTML = '';
    if (reason) reason.textContent = '—';
    return;
  }

  const sig = (v.signal || 'HOLD').toUpperCase();
  const bi = SIGNAL_BILINGUAL[sig] || { ar: sig, en: sig };
  if (hero) {
    hero.className = 'vision-bilingual-signal ' + sig.toLowerCase();
    hero.querySelector('.sig-ar').textContent = bi.ar;
    hero.querySelector('.sig-en').textContent = bi.en;
  }
  if (sub) {
    const decay = v.confidence_decay_factor != null && v.confidence_decay_factor < 1
      ? ` · decay ${Math.round(v.confidence_decay_factor * 100)}%` : '';
    sub.textContent = `${v.symbol || '—'} · ${v.timeframe || '—'} · ${v.method || 'mt5_direct'} · ${v.data_bars || '—'} شمعة${decay}`;
  }
  const confPct = Math.round((Number(v.confidence) || 0) * 100);
  const basePct = Math.round((Number(v.base_confidence ?? v.visual_confidence) || 0) * 100);
  if (confFill) confFill.style.width = confPct + '%';
  if (confText) {
    confText.textContent = `الثقة النهائية: ${confPct}% · أساس: ${basePct}% · خام: ${Math.round((v.visual_confidence || 0) * 100)}%`;
  }

  if (badges) {
    let bh = '';
    const mode = v.decision_mode || '';
    if (v.autonomous_override) bh += '<span class="vision-badge override">تجاوز مستقل</span>';
    if (v.contrarian) bh += '<span class="vision-badge contrarian">قرار معاكس</span>';
    if (v.anomaly_blocked) bh += '<span class="vision-badge blocked">شذوذ — منع تجاوز</span>';
    if (v.regime_label) bh += `<span class="vision-badge">${v.regime_label}</span>`;
    else if (v.trend_visual) bh += `<span class="vision-badge">${v.trend_visual}</span>`;
    if (mode) bh += `<span class="vision-mode-badge ${mode.includes('override') ? 'override' : mode === 'anomaly_blocked' ? 'blocked' : mode === 'contrarian' ? 'contrarian' : ''}">${VISION_MODE_LABELS[mode] || mode}</span>`;
    badges.innerHTML = bh;
  }
  if (reason) reason.textContent = v.reason || '—';
}

function renderVisionCandleChart(v) {
  const wrap = document.getElementById('vision-live-chart');
  const meta = document.getElementById('vision-snapshot-meta');
  if (!wrap) return;
  const candles = v?.candles || [];
  if (!candles.length || typeof Plotly === 'undefined') {
    wrap.innerHTML = '<p class="muted xs">اضغط «تحديث من MT5» لتحميل شموع الإطار المحدد</p>';
    if (meta) meta.textContent = 'مصدر البيانات: MT5 مباشر · بدون صور وسيطة';
    return;
  }
  wrap.innerHTML = '';
  const x = candles.map(c => String(c.datetime));
  Plotly.newPlot(wrap, [{
    x,
    open: candles.map(c => +c.open),
    high: candles.map(c => +c.high),
    low: candles.map(c => +c.low),
    close: candles.map(c => +c.close),
    type: 'candlestick',
    name: v.timeframe || 'MT5',
    increasing: { line: { color: '#22c55e', width: 1.2 }, fillcolor: 'rgba(34,197,94,.85)' },
    decreasing: { line: { color: '#ef4444', width: 1.2 }, fillcolor: 'rgba(239,68,68,.85)' },
  }], {
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    font: { color: '#a8b8cc', family: 'Segoe UI', size: 11 },
    margin: { t: 16, r: 16, b: 40, l: 48 },
    xaxis: { gridcolor: '#3a4555', rangeslider: { visible: false }, type: 'category', tickangle: -30 },
    yaxis: { gridcolor: '#3a4555', tickformat: '.2f' },
    showlegend: false,
  }, { responsive: true, displayModeBar: false });
  if (meta) {
    meta.textContent = `${v.symbol || '—'} · ${v.timeframe || '—'} · ${candles.length} شمعة · ${v.analyzed_at || ''} · MT5 مباشر`;
  }
}

function renderVisionSnapshot(v) {
  renderVisionCandleChart(v);
}

function renderVisionStats(status, v) {
  const set = (id, val) => { const e = document.getElementById(id); if (e) e.textContent = val; };
  set('vision-stat-enabled', status.enabled ? 'مفعّل ✓' : 'معطّل');
  set('vision-stat-cnn', status.cnn_loaded ? 'محمّل ✓' : 'غير متاح');
  const crowd = v?.crowd_signal || '—';
  const crowdStr = crowd !== '—' ? (SIGNAL_BILINGUAL[crowd]?.ar || crowd) + ' / ' + crowd : '—';
  set('vision-stat-crowd', crowdStr);
  set('vision-stat-time', v?.analyzed_at ? new Date(v.analyzed_at).toLocaleString('ar') : '—');
  renderVisionKpi(status, v);
}

function renderVisionKpi(status, v) {
  const set = (id, val) => { const e = document.getElementById(id); if (e) e.textContent = val; };
  const stab = v?.signal_stability;
  set('vision-kpi-stability', stab != null ? `${Math.round(stab * 100)}%` : '—');
  const stabFill = document.getElementById('vision-kpi-stability-fill');
  if (stabFill) stabFill.style.width = `${Math.round((stab || 0) * 100)}%`;

  const conflict = v?.conflict_level;
  set('vision-kpi-conflict', conflict != null ? `${Math.round(conflict * 100)}%` : '—');
  const confFill = document.getElementById('vision-kpi-conflict-fill');
  if (confFill) confFill.style.width = `${Math.round((conflict || 0) * 100)}%`;

  set('vision-kpi-regime', v?.regime_label || v?.regime || '—');
  set('vision-kpi-mode', VISION_MODE_LABELS[v?.decision_mode] || v?.decision_mode || '—');

  const cvOk = status.opencv_available !== false;
  const cnnOk = status.cnn_loaded;
  set('vision-kpi-health', `${cvOk ? 'OpenCV ✓' : 'OpenCV ✗'} · ${cnnOk ? 'CNN ✓' : 'CNN —'}`);

  let ageStr = '—';
  if (v?.signal_age_sec != null) ageStr = `${Math.round(v.signal_age_sec)}ث`;
  else if (v?.analyzed_at) {
    const sec = (Date.now() - new Date(v.analyzed_at).getTime()) / 1000;
    ageStr = sec < 60 ? `${Math.round(sec)}ث` : `${Math.round(sec / 60)}د`;
    if (v.confidence_decay_factor != null && v.confidence_decay_factor < 1) {
      ageStr += ` · decay ${Math.round(v.confidence_decay_factor * 100)}%`;
    }
  }
  set('vision-kpi-age', ageStr);
}

function renderVisionConfidence(v) {
  const el = document.getElementById('vision-confidence-box');
  if (!el) return;
  if (!v?.enabled) { el.innerHTML = '<p class="muted">—</p>'; return; }
  el.innerHTML = [
    _visionKv('ثقة أساسية (base)', v.base_confidence != null ? `${(v.base_confidence * 100).toFixed(0)}%` : '—'),
    _visionKv('ثقة بصرية خام', v.visual_confidence != null ? `${(v.visual_confidence * 100).toFixed(0)}%` : '—'),
    _visionKv('تعديل الإجماع', v.consensus_adjustment != null ? `${v.consensus_adjustment >= 0 ? '+' : ''}${(v.consensus_adjustment * 100).toFixed(1)}%` : '—'),
    _visionKv('تعديل المعاكسة', v.contrarian_adjustment != null ? `+${(v.contrarian_adjustment * 100).toFixed(1)}%` : '—'),
    _visionKv('تعديل MTF', v.mtf_adjustment != null ? `${v.mtf_adjustment >= 0 ? '+' : ''}${(v.mtf_adjustment * 100).toFixed(1)}%` : '—'),
    _visionKv('ثقة نهائية', v.confidence != null ? `${(v.confidence * 100).toFixed(0)}%` : '—'),
    _visionKv('معايرة backtest', v.calibration_meta?.applied
      ? `${(v.calibrated_confidence * 100).toFixed(0)}% (×${v.calibration_meta.scale})`
      : (v.calibration_meta?.reason || '—')),
  ].join('');
}

function renderVisionBreakdown(v) {
  const el = document.getElementById('vision-breakdown-box');
  if (!el) return;
  const sig = (v?.signal || 'HOLD').toUpperCase();
  const bd = v?.breakdown?.[sig] || v?.breakdown?.BUY || v?.breakdown?.SELL || {};
  const keys = Object.keys(bd);
  if (!keys.length) {
    el.innerHTML = '<p class="muted xs">لا مساهمات — HOLD أو بيانات ناقصة</p>';
    return;
  }
  const labels = { trend: 'اتجاه', volume: 'حجم', pattern: 'نمط', matrix: 'مصفوفة', sr: 'دعم/مق', image: 'صورة' };
  const max = Math.max(...Object.values(bd), 0.01);
  el.innerHTML = keys.map(k => {
    const pct = Math.round((bd[k] / max) * 100);
    const cls = sig === 'SELL' ? 'sell' : 'buy';
    return `<div class="vision-bd-row">
      <span class="vision-bd-label">${labels[k] || k}</span>
      <div class="vision-bd-bar-wrap"><div class="vision-bd-bar ${cls}" style="width:${pct}%"></div></div>
      <span class="vision-bd-pct">${(bd[k] * 100).toFixed(0)}%</span>
    </div>`;
  }).join('');
}

function renderVisionRegime(v) {
  const el = document.getElementById('vision-regime-box');
  if (!el) return;
  if (!v?.enabled) { el.innerHTML = '<p class="muted">—</p>'; return; }
  const rd = v.regime_detail || {};
  el.innerHTML = [
    _visionKv('النظام', v.regime_label || v.regime || '—'),
    _visionKv('درجة النظام', rd.score != null ? `${(rd.score * 100).toFixed(0)}%` : '—'),
    _visionKv('R² (اتجاه)', rd.r_squared ?? v.trend_r_squared ?? '—'),
    _visionKv('ضغط/نطاق', rd.compression ?? '—'),
    _visionKv('اتجاه بصري', `${v.trend_visual || '—'} (${v.trend_strength != null ? (v.trend_strength * 100).toFixed(0) + '%' : '—'})`),
  ].join('');
}

function renderVisionAnomaly(v) {
  const el = document.getElementById('vision-anomaly-box');
  if (!el) return;
  const an = v?.anomaly_report;
  if (!an?.enabled) {
    el.innerHTML = '<p class="muted positive xs">لا شذوذ — البوابة مفتوحة</p>';
    return;
  }
  const sevLabels = { none: 'طبيعي', info: 'ملاحظة', warning: 'تحذير', critical: 'حرج' };
  let h = _visionKv('الشدة', sevLabels[an.severity] || an.severity);
  h += _visionKv('منع التجاوز', v.anomaly_blocked ? 'نعم ✓' : 'لا');
  h += _visionKv('إيقاف تداول', an.should_pause ? 'نعم' : 'لا');
  const items = an.anomalies || [];
  if (items.length) {
    h += '<div class="muted xs" style="margin-top:.4rem">تفاصيل:</div><ul class="vision-reasons-list">';
    items.slice(0, 4).forEach(a => { h += `<li>${a.message || a.type}</li>`; });
    h += '</ul>';
  }
  el.innerHTML = h;
}

function renderVisionMtf(v) {
  const el = document.getElementById('vision-mtf-box');
  if (!el) return;
  const mtf = v?.mtf_alignment;
  if (!mtf?.enabled) {
    el.innerHTML = '<p class="muted xs">MTF غير متاح — فعّل mtf_enabled في الإعدادات</p>';
    return;
  }
  let h = [
    _visionKv('درجة المحاذاة', `${Math.round((mtf.alignment_score || 0) * 100)}%`),
    _visionKv('محاذاة؟', mtf.aligned ? 'نعم ✓' : 'لا'),
    _visionKv('تعارض؟', mtf.conflict ? 'نعم ⚡' : 'لا'),
    _visionKv('إجماع MTF', mtf.consensus_signal || '—'),
    _visionKv('تعديل الثقة', mtf.adjustment != null ? `${mtf.adjustment >= 0 ? '+' : ''}${(mtf.adjustment * 100).toFixed(1)}%` : '—'),
  ].join('');
  const tfs = mtf.timeframes || {};
  const tfKeys = Object.keys(tfs);
  if (tfKeys.length) {
    h += '<div class="muted xs" style="margin-top:.45rem">إطارات:</div><ul class="vision-reasons-list">';
    tfKeys.forEach(tf => {
      const info = tfs[tf];
      h += `<li><strong>${tf}</strong> — ${info.trend || '—'} (${info.source || ''}) · ${info.signal || '—'}</li>`;
    });
    h += '</ul>';
  }
  if (mtf.summary) h += `<p class="muted xs" style="margin-top:.35rem">${mtf.summary}</p>`;
  el.innerHTML = h;
}

function renderVisionBacktest(status) {
  const el = document.getElementById('vision-backtest-box');
  if (!el) return;
  const bt = status?.backtest;
  const cal = status?.calibration || status?.last_analysis_vision?.calibration;
  let h = '';
  if (bt?.enabled) {
    h += _visionKv('Win Rate', `${Math.round((bt.win_rate || 0) * 100)}%`);
    h += _visionKv('عيّنات', `${bt.samples || 0} (${bt.wins || 0}W / ${bt.losses || 0}L)`);
    h += _visionKv('إطار', `${bt.symbol || '—'} ${bt.timeframe || ''}`);
    h += _visionKv('future bars', bt.future_bars ?? '—');
    if (bt.by_signal) {
      h += '<div class="muted xs" style="margin-top:.35rem">حسب الإشارة:</div>';
      Object.entries(bt.by_signal).forEach(([sig, info]) => {
        h += _visionKv(sig, `${info.count} · ${Math.round((info.hit_rate || 0) * 100)}%`);
      });
    }
    if (bt.calibration && Object.keys(bt.calibration).length) {
      h += '<div class="muted xs" style="margin-top:.35rem">معايرة Backtest:</div>';
      Object.entries(bt.calibration).forEach(([bin, info]) => {
        h += _visionKv(bin, `${info.count} · hit ${Math.round((info.hit_rate || 0) * 100)}%`);
      });
    }
    if (bt.ran_at) h += _visionKv('آخر تشغيل', new Date(bt.ran_at).toLocaleString('ar'));
  } else {
    h += `<p class="muted xs">${bt?.message || bt?.error || 'اضغط «تشغيل Backtest» لتقييم دقة الإشارات'}</p>`;
  }
  if (cal?.enabled) {
    h += '<div class="muted xs" style="margin-top:.5rem">توزيع السجل:</div>';
    const dist = cal.signal_distribution || {};
    h += _visionKv('BUY/SELL/HOLD', `${dist.BUY || 0} / ${dist.SELL || 0} / ${dist.HOLD || 0}`);
    h += _visionKv('متوسط الثقة', cal.confidence_mean ?? '—');
  }
  el.innerHTML = h || '<p class="muted">—</p>';
}

function renderVisionFeedback(status, v) {
  const el = document.getElementById('vision-feedback-box');
  if (!el) return;
  const fb = v?.feedback || status?.feedback;
  if (!fb?.enabled) {
    el.innerHTML = `<p class="muted xs">${fb?.summary || 'شغّل Backtest لتوليد توصيات الضبط'}</p>`;
    return;
  }
  let h = [
    _visionKv('Win Rate (backtest)', fb.win_rate != null ? `${Math.round(fb.win_rate * 100)}%` : '—'),
    _visionKv('min_confidence الحالي', fb.current_min_confidence ?? '—'),
    _visionKv('مقترح min_confidence', fb.suggested_min_confidence ?? '—'),
    _visionKv('override الحالي', fb.current_override_threshold ?? '—'),
    _visionKv('مقترح override', fb.suggested_override_threshold ?? '—'),
  ].join('');
  h += `<p class="muted xs" style="margin-top:.4rem">${fb.summary || ''}</p>`;
  if (fb.recommendations?.length) {
    h += '<ul class="vision-reasons-list">';
    fb.recommendations.forEach(r => { h += `<li>${r}</li>`; });
    h += '</ul>';
  }
  const applyBtn = document.getElementById('btn-vision-apply-feedback');
  if (applyBtn) {
    applyBtn.disabled = !fb.has_changes;
    applyBtn.title = fb.has_changes ? 'كتابة min_confidence و override_threshold إلى config.yaml' : 'لا تغييرات مقترحة';
  }
  el.innerHTML = h;
}

function renderVisionRlScheduler(status) {
  const el = document.getElementById('vision-rl-scheduler-box');
  if (!el) return;
  const sched = status?.scheduler || {};
  const rl = status?.rl_hint || {};
  let h = '';
  h += _visionKv('جدولة Backtest', sched.enabled ? `كل ${sched.interval_hours || 24} ساعة ✓` : 'معطّلة');
  if (sched.last_run) h += _visionKv('آخر تشغيل مجدول', new Date(sched.last_run).toLocaleString('ar'));
  if (sched.running) h += _visionKv('الحالة', 'قيد التشغيل...');
  if (rl?.enabled) {
    h += '<div class="muted xs" style="margin-top:.4rem">تلميح RL (وزن vision في الدمج):</div>';
    h += _visionKv('الوزن الحالي', rl.current_weight ?? '—');
    h += _visionKv('مقترح', `${rl.suggested_weight ?? '—'} (${rl.action || 'hold'})`);
  } else {
    h += '<p class="muted xs" style="margin-top:.35rem">شغّل Backtest لمزامنة RL/المعرفة</p>';
  }
  el.innerHTML = h || '<p class="muted">—</p>';
}

async function applyVisionFeedback() {
  const btn = document.getElementById('btn-vision-apply-feedback');
  if (btn) btn.disabled = true;
  try {
    const r = await apiRaw('/api/vision/feedback/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    if (!r.ok || !r.data.success) throw new Error(r.data.reason || r.data.message || 'فشل');
    toast(`طُبّقت التوصيات: min=${r.data.min_confidence} override=${r.data.override_threshold}`, 'ok');
    await loadChartVision(false);
  } catch (e) {
    toast('تطبيق Feedback: ' + e.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}
window.applyVisionFeedback = applyVisionFeedback;

async function runVisionScheduler() {
  const btn = document.getElementById('btn-vision-scheduler-run');
  if (btn) btn.disabled = true;
  try {
    const r = await apiRaw('/api/vision/scheduler/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    if (!r.ok) throw new Error(r.data.error || r.data.message || 'فشل');
    toast('تم تشغيل جدولة Vision Backtest', 'ok');
    await loadChartVision(false);
  } catch (e) {
    toast('جدولة Vision: ' + e.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}
window.runVisionScheduler = runVisionScheduler;

async function runBackupNow() {
  const btn = document.getElementById('btn-run-backup');
  if (btn) btn.disabled = true;
  try {
    const r = await apiRaw('/api/backup/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    if (!r.ok || !r.data.success) throw new Error(r.data.error || 'فشل النسخ');
    const files = (r.data.files || []).join(', ') || '—';
    toast('نسخ احتياطي: ' + files, 'ok');
  } catch (e) {
    toast('نسخ احتياطي: ' + e.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}
window.runBackupNow = runBackupNow;

function renderVisionCnnTrain(status) {
  const el = document.getElementById('vision-cnn-train-box');
  if (!el) return;
  const tr = status?.cnn_train;
  const cnnLoaded = status?.cnn_loaded;
  el.innerHTML = buildVisionCnnTrainHtml(tr, cnnLoaded);
  renderVisionCnnEpochChart(tr, 'vision-cnn-epoch-chart');
  renderVisionCnnExperiments(status);
}

function renderVisionCnnExperiments(status) {
  const el = document.getElementById('vision-cnn-experiments-box');
  if (!el) return;
  const exps = status?.cnn_experiments || status?.cnn_train?.experiments || [];
  if (!exps.length) {
    el.innerHTML = '<p class="muted xs">لا سجل بعد — شغّل «تدريب CNN»</p>';
    return;
  }
  el.innerHTML = exps.map(e => {
    const t = e.logged_at || e.trained_at || '—';
    const acc = e.val_accuracy != null ? `${(e.val_accuracy * 100).toFixed(1)}%` : '—';
    const typ = e.type || 'train';
    return `<div class="ml-health-check pass">
      <span class="ml-health-name">${typ}</span>
      <span class="muted xs">${new Date(t).toLocaleString('ar')} · val ${acc} · n=${e.samples ?? '—'}</span>
    </div>`;
  }).join('');
}

async function runVisionTrainCnn() {
  const btn = document.getElementById('btn-vision-train-cnn');
  if (btn) btn.disabled = true;
  try {
    toast('جاري تدريب Vision CNN...', 'info');
    const result = await api('/api/vision/train-cnn', { method: 'POST' });
    if (result.enabled) {
      const acc = result.val_accuracy != null ? `${(result.val_accuracy * 100).toFixed(1)}%` : '—';
      const cls = result.per_class_accuracy
        ? Object.entries(result.per_class_accuracy).map(([k, v]) => `${k} ${(v * 100).toFixed(0)}%`).join(' · ')
        : '';
      toast(`CNN: val ${acc}${cls ? ' · ' + cls : ''} · ${result.duration_sec ?? '?'}ث`, 'ok');
    } else {
      toast(`CNN: ${result.error || result.message || 'فشل التدريب'}`, 'err');
    }
    await loadChartVision(false);
  } catch (e) {
    toast('CNN: ' + e.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}
window.runVisionTrainCnn = runVisionTrainCnn;

async function runVisionBacktest() {
  const btn = document.getElementById('btn-vision-backtest');
  if (btn) btn.disabled = true;
  try {
    toast('جاري تشغيل Vision Backtest...', 'info');
    const result = await api('/api/vision/backtest', { method: 'POST' });
    toast(`Backtest: Win Rate ${Math.round((result.win_rate || 0) * 100)}% (${result.samples || 0} عيّنة)`, result.enabled ? 'ok' : 'err');
    await loadChartVision(false);
  } catch (e) {
    toast('Backtest: ' + e.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}
window.runVisionBacktest = runVisionBacktest;

function renderVisionHistory(status, v) {
  const el = document.getElementById('vision-history-table');
  if (!el) return;
  const hist = status.history || v?.history || [];
  if (!hist.length) {
    el.innerHTML = '<p class="muted xs">يُملأ بعد عدة دورات تحليل</p>';
    return;
  }
  const rows = [...hist].reverse().slice(0, 15).map(h => {
    const sig = (h.signal || 'HOLD').toUpperCase();
    const bi = SIGNAL_BILINGUAL[sig] || { ar: sig };
    const t = h.analyzed_at ? new Date(h.analyzed_at).toLocaleString('ar', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '—';
    return `<tr>
      <td>${t}</td>
      <td>${bi.ar}</td>
      <td>${Math.round((h.confidence || 0) * 100)}%</td>
      <td>${h.regime || '—'}</td>
      <td>${VISION_MODE_LABELS[h.decision_mode] || h.decision_mode || '—'}</td>
      <td>${h.contrarian ? '↔️' : '—'}</td>
      <td>${h.patterns_count ?? '—'}</td>
    </tr>`;
  }).join('');
  el.innerHTML = `<table><thead><tr>
    <th>الوقت</th><th>إشارة</th><th>ثقة</th><th>نظام</th><th>وضع</th><th>معاكس</th><th>أنماط</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
}

function renderVisionTrend(v) {
  const el = document.getElementById('vision-trend-box');
  if (!el) return;
  if (!v?.enabled) { el.innerHTML = '<p class="muted">—</p>'; return; }
  el.innerHTML = [
    _visionKv('الاتجاه', v.trend_visual || '—'),
    _visionKv('قوة الاتجاه', v.trend_strength != null ? `${(v.trend_strength * 100).toFixed(0)}%` : '—'),
    _visionKv('R² regression', v.trend_r_squared ?? '—'),
    _visionKv('الطريقة', v.method || '—'),
  ].join('');
}

function renderVisionVolume(v) {
  const el = document.getElementById('vision-volume-box');
  if (!el) return;
  if (!v?.enabled) { el.innerHTML = '<p class="muted">—</p>'; return; }
  el.innerHTML = [
    _visionKv('القراءة', v.volume_reading || '—'),
    _visionKv('الانحياز', v.volume_bias || '—'),
    _visionKv('Z-Score', v.volume_z ?? '—'),
    _visionKv('نسبة للخط الأساس', v.volume_ratio ?? '—'),
  ].join('');
}

function renderVisionPatterns(v) {
  const el = document.getElementById('vision-patterns-box');
  if (!el) return;
  const patterns = v?.patterns || [];
  if (!patterns.length) {
    el.innerHTML = '<p class="muted">لم يُكتشف نمط بصري واضح في هذه الدورة</p>';
    return;
  }
  el.innerHTML = patterns.map(p => `
    <div class="vision-pattern-item ${p.bias || ''}">
      <strong>${p.label || p.name}</strong>
      <span class="muted xs">انحياز: ${p.bias || '—'} · ثقة ${Math.round((p.confidence || 0) * 100)}%</span>
    </div>`).join('');
}

function renderVisionSR(v) {
  const el = document.getElementById('vision-sr-box');
  if (!el) return;
  const sup = v?.support_zones || [];
  const res = v?.resistance_zones || [];
  if (!sup.length && !res.length) {
    el.innerHTML = '<p class="muted">—</p>';
    return;
  }
  let h = '<div class="muted xs" style="margin-bottom:.35rem">دعم</div>';
  h += sup.length
    ? sup.map(z => `<div class="vision-sr-level"><span>${z.price}</span><span class="muted xs">${z.touches} لمسة · ${Math.round((z.strength || 0) * 100)}%</span></div>`).join('')
    : '<p class="muted xs">—</p>';
  h += '<div class="muted xs" style="margin:.5rem 0 .35rem">مقاومة</div>';
  h += res.length
    ? res.map(z => `<div class="vision-sr-level"><span>${z.price}</span><span class="muted xs">${z.touches} لمسة · ${Math.round((z.strength || 0) * 100)}%</span></div>`).join('')
    : '<p class="muted xs">—</p>';
  el.innerHTML = h;
}

function renderVisionContrarian(v) {
  const el = document.getElementById('vision-contrarian-box');
  if (!el) return;
  if (!v?.enabled) { el.innerHTML = '<p class="muted">—</p>'; return; }
  el.innerHTML = [
    _visionKv('معاكس للإجماع؟', v.contrarian ? 'نعم ↔️' : 'لا'),
    _visionKv('درجة المعاكسة', v.contrarian_score != null ? `${(v.contrarian_score * 100).toFixed(0)}%` : '—'),
    _visionKv('مستوى التعارض', v.conflict_level != null ? `${(v.conflict_level * 100).toFixed(0)}%` : '—'),
    _visionKv('تجاوز مستقل؟', v.autonomous_override ? 'نعم — القرار البصري يتفوق' : 'لا'),
    _visionKv('استقرار الإشارة', v.signal_stability != null ? `${(v.signal_stability * 100).toFixed(0)}%` : '—'),
    _visionKv('قوة الإجماع الجماعي', v.crowd_strength != null ? `${(v.crowd_strength * 100).toFixed(0)}%` : '—'),
  ].join('');
}

function renderVisionVsCrowd(v) {
  const el = document.getElementById('vision-vs-crowd-box');
  if (!el) return;
  if (!v?.enabled) { el.innerHTML = '<p class="muted">—</p>'; return; }
  const vs = (v.signal || 'HOLD').toUpperCase();
  const cs = (v.crowd_signal || 'HOLD').toUpperCase();
  const vBi = SIGNAL_BILINGUAL[vs] || { ar: vs, en: vs };
  const cBi = SIGNAL_BILINGUAL[cs] || { ar: cs, en: cs };
  const clash = vs !== cs && vs !== 'HOLD' && cs !== 'HOLD';
  el.innerHTML = `
    <div class="vision-vs-col">
      <div class="lbl">الرؤية البصرية</div>
      <div class="val">${vBi.ar}</div>
      <div class="muted xs">${vBi.en}</div>
    </div>
    <div class="vision-vs-arrow">${clash ? '⚡' : '='}</div>
    <div class="vision-vs-col">
      <div class="lbl">إجماع المحللين</div>
      <div class="val">${cBi.ar}</div>
      <div class="muted xs">${cBi.en}</div>
    </div>`;
}

function renderVisionCnn(v) {
  const el = document.getElementById('vision-cnn-box');
  if (!el) return;
  const cnn = v?.cnn;
  if (!cnn) {
    el.innerHTML = '<p class="muted">CNN غير محمّل — يعمل المحرك عبر OpenCV والهندسة البصرية</p>';
    return;
  }
  const probs = cnn.probabilities || {};
  el.innerHTML = [
    _visionKv('إشارة CNN', cnn.signal),
    _visionKv('ثقة', `${Math.round((cnn.confidence || 0) * 100)}%`),
    _visionKv('BUY', probs.BUY != null ? `${(probs.BUY * 100).toFixed(1)}%` : '—'),
    _visionKv('SELL', probs.SELL != null ? `${(probs.SELL * 100).toFixed(1)}%` : '—'),
    _visionKv('HOLD', probs.HOLD != null ? `${(probs.HOLD * 100).toFixed(1)}%` : '—'),
  ].join('');
}

function renderVisionMatrix(v) {
  const el = document.getElementById('vision-matrix-box');
  if (!el) return;
  const m = v?.matrix_stats || {};
  el.innerHTML = [
    _visionKv('كثافة الاتجاه (مصفوفة)', m.density_trend ?? '—'),
    _visionKv('تماثل', m.symmetry ?? '—'),
    _visionKv('ضغط/تجميع', m.compression ?? '—'),
    _visionKv('OpenCV', m.opencv === false ? 'غير متاح ✗' : 'متاح ✓'),
    _visionKv('مصدر البيانات', v?.data_source || 'mt5_direct'),
  ].join('');
}

function renderVisionFusion(status, analyzeSt) {
  const el = document.getElementById('vision-fusion-box');
  if (!el) return;
  const sig = analyzeSt?.signal || status.fused_signal;
  const fusion = analyzeSt?.fusion || status.fusion;
  if (!sig && !fusion) {
    el.innerHTML = '<p class="muted">شغّل تحليل السوق لرؤية تأثير الرؤية على القرار الموحّد</p>';
    return;
  }
  let h = '';
  if (sig) {
    const bi = SIGNAL_BILINGUAL[sig.signal] || { ar: sig.signal, en: sig.signal };
    h += _visionKv('القرار النهائي بعد الدمج', `${bi.ar} / ${bi.en}`);
    if (sig.vision_override) h += _visionKv('تجاوز بصري', 'نعم ✓');
    if (sig.contrarian_trade) h += _visionKv('صفقة معاكسة', 'نعم');
    if (sig.vision_confirms === true) h += _visionKv('تأكيد بصري', 'متوافق');
    if (sig.vision_confirms === false) h += _visionKv('تأكيد بصري', 'متعارض');
    if (sig.vision_breakout) h += _visionKv('اختراق بصري', 'الرؤية كسرت HOLD');
  }
  if (fusion?.method) h += _visionKv('طريقة الدمج', fusion.method);
  if (fusion?.factors?.length) {
    h += '<div class="muted xs" style="margin-top:.5rem">عوامل الدمج:</div><ul class="vision-reasons-list">';
    fusion.factors.forEach(f => { h += `<li>${f}</li>`; });
    h += '</ul>';
  }
  el.innerHTML = h || '<p class="muted">—</p>';
}

function renderVisionConfig(status) {
  const el = document.getElementById('vision-config-box');
  const cfg = status.config || {};
  if (!el) return;
  el.innerHTML = [
    _visionKv('إطار الرؤية', cfg.timeframe ?? 'M5'),
    _visionKv('مصدر البيانات', cfg.mt5_direct_only !== false ? 'MT5 مباشر' : 'مختلط'),
    _visionKv('تحديث دوري (ث)', cfg.refresh_interval_sec ?? '—'),
    _visionKv('حد الثقة الأدنى', cfg.min_confidence ?? '—'),
    _visionKv('حد التجاوز المستقل', cfg.override_threshold ?? '—'),
    _visionKv('حد المعاكسة', cfg.contrarian_min_score ?? '—'),
    _visionKv('معاكسة مفعّلة', cfg.allow_contrarian_override ? 'نعم' : 'لا'),
    _visionKv('منع تجاوز عند شذوذ', cfg.block_override_on_anomaly !== false ? 'نعم' : 'لا'),
    _visionKv('decay (ث)', cfg.confidence_decay_tau_sec ?? '—'),
    _visionKv('شموع التحليل', cfg.render_bars ?? '—'),
  ].join('');
}

function renderVisionReasons(v) {
  const el = document.getElementById('vision-reasons-list');
  if (!el) return;
  const reasons = v?.reasons || [];
  if (!reasons.length && v?.reason) {
    el.innerHTML = `<li>${v.reason}</li>`;
    return;
  }
  if (!reasons.length) {
    el.innerHTML = '<li class="muted">—</li>';
    return;
  }
  el.innerHTML = reasons.map(r => `<li>${r}</li>`).join('');
}

function renderVisionOverlays(v) {
  const el = document.getElementById('vision-overlays-box');
  if (!el) return;
  const overlays = v?.overlays || [];
  if (!overlays.length) {
    el.innerHTML = '<p class="muted xs">—</p>';
    return;
  }
  el.innerHTML = overlays.map(o => {
    const side = _srOverlaySide(o);
    const source = o.source || 'vision';
    const sty = SR_OVERLAY_STYLES[source]?.[side];
    const color = sty?.color || o.color || '#94a3b8';
    return `<span class="vision-overlay-chip ${o.type || ''}" data-source="${escHtml(source)}" style="border-color:${color}66;color:${color}">${escHtml(o.label || o.type)} @ ${o.price ?? '—'}</span>`;
  }).join('');
}

function renderVisionPanel(status, analyzeSt, v) {
  renderVisionHero(v);
  renderVisionSnapshot(v);
  renderVisionStats(status, v);
  renderVisionConfidence(v);
  renderVisionBreakdown(v);
  renderVisionRegime(v);
  renderVisionAnomaly(v);
  renderVisionMtf(v);
  renderVisionBacktest(status);
  renderVisionFeedback(status, v);
  renderVisionRlScheduler(status);
  renderVisionCnnTrain(status);
  renderVisionTrend(v);
  renderVisionVolume(v);
  renderVisionPatterns(v);
  renderVisionSR(v);
  renderVisionContrarian(v);
  renderVisionVsCrowd(v);
  renderVisionCnn(v);
  renderVisionMatrix(v);
  renderVisionFusion(status, analyzeSt);
  renderVisionConfig(status);
  renderVisionReasons(v);
  renderVisionOverlays(v);
  renderVisionHistory(status, v);
}

let mlEngineLoadPromise = null;
let mlEngineLoadQueued = false;

async function _loadMLEngineCore() {
    let [status, ext, analyzeSt, trainSt] = await Promise.all([
      api('/api/ml/status'),
      fetchExternalDataCached().catch(() => ({})),
      api('/api/analyze/status').catch(() => ({})),
      api('/api/ml/train/status').catch(() => ({})),
    ]);
    const trainDetails = trainSt?.training_details || {};
    const sklearn = status.sklearn_models || [];
    const deep = status.deep_models || [];
    const total = sklearn.length + deep.length;
    const set = (id, val) => { const e = document.getElementById(id); if (e) e.textContent = val; };
    set('ml-stat-models', total || '0');
    set('ml-stat-trained', status.last_training ? new Date(status.last_training).toLocaleString('ar') : '—');
    set('ml-stat-features', status.features_count || '—');
    renderMLTrainingResults(status.training_summary);
    renderMLHealthPanel(status, { ...trainDetails, ...status });
    renderMLCriticalPanel(status);
    renderMLMediumPanel(status);
    renderMLExperiments(status);
    renderMLShapChart(status.feature_importance);
    try {
      const drift = await api('/api/ml/drift').catch(() => null);
      renderMLDrift(drift);
    } catch (_) { renderMLDrift(null); }
    try {
      const [explain, evaluation, tracking] = await Promise.all([
        api('/api/ml/explain').catch(() => null),
        api('/api/ml/evaluation').catch(() => null),
        api('/api/ml/tracking').catch(() => null),
      ]);
      renderMLExplain(explain);
      renderMLEvaluation(evaluation);
      renderMLTracking(tracking);
    } catch (_) { /* optional panels */ }
    let pred = analyzeSt.ml_signal;
    if (!pred?.enabled) {
      try { pred = await api('/api/ml/predict'); } catch (e) {
        pred = { enabled: false, error: e.message };
      }
    }
    if (pred?.enabled) {
      if (!analyzeSt.ml_signal) analyzeSt = { ...analyzeSt, ml_signal: pred };
      updateLdbMlSignal(pred);
    }
    renderMLEnginePipeline(status, analyzeSt, trainDetails);
    renderMLCharts(pred, trainDetails);
    renderMLSignalBox(pred);
    renderMLVotes(pred?.votes);
    renderAnomalyPanel(analyzeSt.anomaly_report || await api('/api/anomaly/status').catch(() => null));
    renderMLFusionInfo(analyzeSt);
    const rlEl = document.getElementById('ml-rl-box');
    if (rlEl && analyzeSt.rl_signal?.enabled) {
      rlEl.innerHTML = `RL: ${analyzeSt.rl_signal.signal} (${Math.round(analyzeSt.rl_signal.confidence * 100)}%)`;
    }
    const extEl = document.getElementById('ml-external-data');
    if (extEl) {
      let eh = '';
      if (ext.dxy) eh += _kv('DXY', `${ext.dxy} — ${ext.dxy_bias || ''}`);
      if (ext.gc_spot_spread != null) eh += _kv('GC Spread', ext.gc_spot_spread);
      extEl.innerHTML = eh || '<p class="muted">—</p>';
    }
}

async function loadMLEngine(opts = {}) {
  const silent = !!opts.silent;
  if (mlEngineLoadPromise) {
    mlEngineLoadQueued = true;
    return mlEngineLoadPromise;
  }

  const run = async (attempt) => {
    try {
      await _loadMLEngineCore();
    } catch (e) {
      if (attempt < 1 && isTransientFetchError(e)) {
        await new Promise((r) => setTimeout(r, 1200));
        return run(attempt + 1);
      }
      reportPanelLoadError('ML', e, { silent, toastKey: 'ml-load' });
    }
  };

  mlEngineLoadPromise = run(0).finally(() => {
    mlEngineLoadPromise = null;
    if (mlEngineLoadQueued) {
      mlEngineLoadQueued = false;
      loadMLEngine({ silent: true });
    }
  });
  return mlEngineLoadPromise;
}
window.loadMLEngine = loadMLEngine;

const ML_TRAIN_BTN_DEFAULT = {
  'btn-ml-train': { className: 'btn btn-primary', text: 'تدريب الآن', tip: 'تدريب الآن' },
  'btn-navbar-ml-train': { className: 'nav-rail-btn', tip: 'بدء تدريب نماذج ML' },
};

function updateMlTrainButtons(running) {
  Object.entries(ML_TRAIN_BTN_DEFAULT).forEach(([id, def]) => {
    const b = document.getElementById(id);
    if (!b) return;
    if (running) {
      if (id === 'btn-navbar-ml-train') {
        b.className = 'nav-rail-btn is-running';
        setNavRailTip(b, 'جاري التدريب...');
      } else {
        b.className = def.className.replace('btn-primary', 'btn-success').replace('btn-secondary', 'btn-success') + ' btn-ml-train-running';
        b.textContent = 'جاري التدريب...';
      }
      b.disabled = true;
      b.dataset.training = 'true';
    } else {
      b.className = def.className;
      if (id === 'btn-navbar-ml-train') {
        setNavRailTip(b, def.tip);
      } else {
        b.textContent = def.text;
      }
      b.disabled = false;
      b.dataset.training = 'false';
    }
  });
}

async function pollMlTrainStatus() {
  try {
    const st = await api('/api/ml/train/status');
    const panel = document.getElementById('ml-train-progress');
    const fill = document.getElementById('ml-train-fill');
    const msg = document.getElementById('ml-train-msg');
    if (panel) panel.style.display = 'block';
    if (fill) fill.style.width = (st.progress || 10) + '%';
    if (msg) msg.textContent = st.message || 'جاري التدريب...';

    const modeFill = document.getElementById('mode-ml-train-fill');
    const modeMsg = document.getElementById('mode-ml-train-msg');
    const modePanel = document.getElementById('mode-ml-train-progress');
    if (st.running) {
      if (modePanel) modePanel.style.display = 'block';
      if (modeFill) modeFill.style.width = (st.progress || 10) + '%';
      if (modeMsg) modeMsg.textContent = st.message || 'جاري التدريب...';
    }

    renderTrainingTransparency({ job: st, details: st.training_details });

    if (!st.running) {
      clearInterval(mlTrainPoll);
      mlTrainPoll = null;
      updateMlTrainButtons(false);
      if (st.error) {
        if (msg) msg.textContent = st.error;
        toast(st.error, 'err');
      } else {
        if (fill) fill.style.width = '100%';
        if (msg) msg.textContent = 'اكتمل التدريب';
        toast('اكتمل تدريب ML', 'ok');
        loadMLEngine();
        loadTransparency();
        loadStatus();
        if (activeModePage === 'train-ml') loadModeTrainMlPage();
      }
      setTimeout(() => { if (panel) panel.style.display = 'none'; }, 4000);
    }
  } catch (e) {
    console.error('ML train poll:', e);
  }
}

async function trainML() {
  if (mlTrainPoll) return;
  const panel = document.getElementById('ml-train-progress');
  const fill = document.getElementById('ml-train-fill');
  const msg = document.getElementById('ml-train-msg');
  updateMlTrainButtons(true);
  if (panel) panel.style.display = 'block';
  if (fill) fill.style.width = '5%';
  if (msg) msg.textContent = 'جاري بدء التدريب...';
  try {
    const r = await apiRaw('/api/ml/train', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok) throw new Error(r.data.message || r.data.error || 'فشل');
    toast(r.data.message || 'بدأ تدريب ML', 'ok');
    if (r.data.command && msg) msg.textContent = r.data.command;
    mlTrainPoll = setInterval(pollMlTrainStatus, 2000);
    pollMlTrainStatus();
  } catch (e) {
    if (msg) msg.textContent = e.message;
    toast(e.message, 'err');
    updateMlTrainButtons(false);
    if (panel) panel.style.display = 'none';
  }
}

async function trainMLFromNavbar() {
  switchToTab('ml-engine');
  loadMLEngine();
  await trainML();
}

async function initMlTrainStatus() {
  try {
    const st = await api('/api/ml/train/status');
    if (!st.running) return;
    updateMlTrainButtons(true);
    const panel = document.getElementById('ml-train-progress');
    if (panel) panel.style.display = 'block';
    if (!mlTrainPoll) {
      mlTrainPoll = setInterval(pollMlTrainStatus, 2000);
      pollMlTrainStatus();
    }
  } catch (_) {}
}

async function predictML() {
  try {
    const pred = await api('/api/ml/predict');
    renderMLSignalBox(pred);
    renderMLVotes(pred.votes);
    renderMLCharts(pred, (await api('/api/ml/train/status').catch(() => ({}))).training_details || {});
    renderMLFlowTrack(7);
    toast(`ML: ${pred.signal}`, 'ok');
  } catch (e) { toast(e.message, 'err'); }
}

async function incrementalML() {
  const btn = document.getElementById('btn-ml-incremental');
  if (btn) { btn.disabled = true; btn.textContent = 'جاري التحديث...'; }
  try {
    const r = await apiRaw('/api/ml/incremental', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok) throw new Error(r.data.error || 'فشل');
    toast(`تحديث incremental: ${r.data.samples || '—'} عينة`, 'ok');
    loadMLEngine();
  } catch (e) { toast(e.message, 'err'); }
  finally {
    if (btn) { btn.disabled = false; btn.textContent = 'تحديث سريع'; }
  }
}

async function promoteMLStaging() {
  if (!confirm('نشر نماذج staging إلى production؟ (تجاوز deploy gate)')) return;
  try {
    const r = await apiRaw('/api/ml/deploy/promote', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!r.ok || !r.data.success) throw new Error(r.data.error || r.data.reason || 'فشل');
    toast('تم النشر إلى production', 'ok');
    loadMLEngine();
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
bindClick('btn-disconnect-mt5', disconnectMT5);
bindClick('btn-knowledge-learn', runKnowledgeLearn);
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
bindClick('btn-run-backup', runBackupNow);

function stopDashboardActivity() {
  if (dashboardShuttingDown) return;
  dashboardShuttingDown = true;

  continuousAnalysis = false;
  continuousAtieAnalysis = false;
  toggleContinuousAnalysisUI(false);
  toggleContinuousAtieAnalysisUI(false);
  stopAtieContinuousWatchdog();
  stopAnalysisStream();
  stopLiveFeeds();
  stopWorkflowElapsedLocalTimer();

  if (opsPollInterval) { clearInterval(opsPollInterval); opsPollInterval = null; }
  if (newsPolling) { clearInterval(newsPolling); newsPolling = null; }
  if (mlTrainPoll) { clearInterval(mlTrainPoll); mlTrainPoll = null; }
  if (cnnAutoRefreshTimer) { clearInterval(cnnAutoRefreshTimer); cnnAutoRefreshTimer = null; }
  if (visionAutoRefreshTimer) { clearInterval(visionAutoRefreshTimer); visionAutoRefreshTimer = null; }
  stopOverviewChartAutoRefresh();
  if (overviewInsightsTimer) { clearTimeout(overviewInsightsTimer); overviewInsightsTimer = null; }
  if (marketLiveInterval) { clearInterval(marketLiveInterval); marketLiveInterval = null; }
  if (monitorInterval) { clearInterval(monitorInterval); monitorInterval = null; }

  dashboardIntervals.forEach((id) => clearInterval(id));
  dashboardIntervals = [];
}

async function logoutDashboard() {
  stopDashboardActivity();
  const btn = document.getElementById('btn-logout');
  if (btn) {
    btn.disabled = true;
    btn.setAttribute('aria-busy', 'true');
    setNavRailTip(btn, 'جاري الخروج...');
  }
  try {
    await setContinuousReanalysis(false);
  } catch (_) { /* ignore */ }
  try {
    await fetch('/api/auth/logout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: '{}',
    });
  } catch (_) { /* ignore */ }
  window.location.replace('/login?logged_out=1');
}

bindClick('btn-logout', logoutDashboard);
bindClick('btn-ml-train', trainML);
bindClick('btn-vision-refresh', () => refreshVisionFromMt5());
bindClick('btn-vision-backtest', () => runVisionBacktest());
bindClick('btn-vision-train-cnn', () => runVisionTrainCnn());
bindClick('btn-vision-apply-feedback', () => applyVisionFeedback());
bindClick('btn-vision-scheduler-run', () => runVisionScheduler());
bindClick('btn-vision-feedback-refresh', () => refreshVisionFeedback());
bindClick('btn-vision-tf-save', saveVisionTimeframe);
bindClick('btn-projection-history', () => switchToTab('projection-history'));
bindClick('btn-navbar-ml-train', trainMLFromNavbar);
bindClick('btn-ml-predict', predictML);
bindClick('btn-run-atie-backtest', () => runAtieBacktest(false));
bindClick('btn-run-atie-walkforward', () => runAtieBacktest(true));
bindClick('btn-atie-backtest', () => { switchToTab('backtests'); runAtieBacktest(false); });
bindClick('btn-run-ml-backtest', () => runMLBacktest(false, false));
bindClick('btn-run-ml-backtest-fast', () => runMLBacktest(false, true));
bindClick('btn-run-ml-walkforward', () => runMLBacktest(true, false));
bindClick('btn-run-backtest', () => runBacktest(false, false));
bindClick('btn-run-backtest-fast', () => runBacktest(false, true));
bindClick('btn-delete-all-backtests', () => deleteAllBacktestResults());
bindClick('btn-run-walkforward', () => runBacktest(true, false));
bindClick('btn-toggle-auto-trade', toggleAutoTrade);
bindClick('btn-toggle-auto-trade-tab', toggleAutoTrade);
bindClick('btn-start-live', () => startBot('live'));
bindClick('mlb-details-btn', () => switchToTab('memory'));
bindClick('mlb-title', () => switchToTab('memory'));

function syncTopnavHeight() {
  const nav = document.querySelector('.topnav');
  if (!nav) return;
  const h = Math.ceil(nav.getBoundingClientRect().height);
  document.documentElement.style.setProperty('--nav-h', `${h}px`);
}

function initTopnavResponsive() {
  const nav = document.querySelector('.topnav');
  if (!nav) return;
  syncTopnavHeight();
  if (typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(() => syncTopnavHeight()).observe(nav);
  }
  window.addEventListener('resize', syncTopnavHeight);
  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', syncTopnavHeight);
  }
}

function initDashboard() {
  initModesRail();
  initTabs();
  initTopnavResponsive();
  initAtieTabs();
  initPatternDrawer();
  initNewsPanel();
  initChartTimeframeSelector();
  initProjectionControls();
  bindPerformanceControls();
  initVisionAutoRefresh();
  clearOverviewLayoutStorage();
  applyDefaultChartTimeframe();

  const tabParam = new URLSearchParams(window.location.search).get('tab');
  if (tabParam) switchToTab(tabParam);
  const modeParam = new URLSearchParams(window.location.search).get('mode');
  if (modeParam && MODE_PAGE_LOADERS[modeParam]) switchToModePage(modeParam);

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
  loadConfig().then(() => {
    try {
      const ie = (configRaw && configRaw.intelligence_engine) || {};
      if (ie.auto_continuous_analysis && !continuousAnalysis) {
        // تفعيل التحليل المستمر تلقائياً عند الإقلاع (بلا ضغط زر)
        toggleContinuousAnalysis();
      }
    } catch (_) {}
  });
  loadSystemHealth();
  loadProject();
  loadMarket();
  loadMonitor();
  refreshAnalysisView().then(() => scheduleOverviewInsightsRefresh(lastAnalyzeStatus));
  setTimeout(() => loadIntelligence(), 400);
  loadMemoryBar();
  setTimeout(() => loadMLEngine(), 900);
  initMlTrainStatus();
  startLiveFeeds();
  if (isOverviewTabActive()) startOverviewChartAutoRefresh();
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      stopLiveFeeds();
      stopOverviewChartAutoRefresh();
    } else {
      startLiveFeeds();
      if (isOverviewTabActive()) startOverviewChartAutoRefresh();
    }
  });
  initOpsConsole();
  initSystemStatusBar();
  initMonitoringControls();
  document.getElementById('btn-refresh-zcte')?.addEventListener('click', () => pollZcteStatus());
  pollZcteStatus();
  dashboardIntervals.push(setInterval(pollZcteStatus, 45000));

  dashboardIntervals.push(setInterval(() => loadStatus(), 30000));
  dashboardIntervals.push(setInterval(() => loadMemoryBar(), 30000));
  dashboardIntervals.push(setInterval(async () => {
    if (continuousAnalysis || continuousAtieAnalysis || lastAnalyzeStatus?.running) return;
    try {
      const st = await api('/api/analyze/status');
      if (st?.signal || st?.running) {
        lastAnalyzeStatus = st;
        renderLiveDecisionsBar(st);
      }
    } catch (_) {}
  }, 15000));
  dashboardIntervals.push(setInterval(() => loadMonitor(), 5000));
  dashboardIntervals.push(setInterval(() => {
    const live = document.getElementById('market-live-toggle');
    if (live?.checked && document.getElementById('tab-market')?.classList.contains('active')) loadMarket(false);
  }, 15000));
  dashboardIntervals.push(setInterval(() => {
    const tradingTab = document.getElementById('tab-trading');
    if (tradingTab?.classList.contains('active')) loadTradingStatus();
    if (activeModePage === 'demo') loadModeBotPage('demo');
    if (activeModePage === 'live') loadModeBotPage('live');
  }, 10000));
  // تحديث تلقائي لجدول الصفقات أثناء فتح التبويب (إصلاح P3)
  dashboardIntervals.push(setInterval(() => {
    const posTab = document.getElementById('tab-positions');
    if (posTab?.classList.contains('active')) loadPositions();
  }, 7000));
  api('/api/backtests/status').then(st => {
    const panel = document.getElementById('backtest-progress-panel');
    const running = st?.any_running || st?.llm_job?.running || st?.ml_job?.running || st?.atie_job?.running;
    if (running) {
      if (panel) panel.style.display = 'block';
      pollAllBacktests();
    } else {
      [st?.llm_job, st?.ml_job, st?.atie_job].forEach(j => {
        if (j && isBacktestJobComplete(j)) {
          const eng = j.engine || (j.job_type === 'ml_backtest' ? 'ml' : j.job_type === 'atie_backtest' ? 'atie' : 'llm');
          updateEngineBacktestProgress(eng, j);
        }
      });
      loadBacktests();
    }
  }).catch(() => {});
  window.addEventListener('resize', resizeChart);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initDashboard);
} else {
  initDashboard();
}
