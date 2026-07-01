/**

 * projection_history.js — سجل توقعات السعر المستقبلي (مدمج في لوحة التحكم)

 */



async function phApi(path, options = {}) {
  const r = await fetch(path, { credentials: 'same-origin', ...options });
  if (r.status === 401) {
    window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname);
    throw new Error('غير مصرح');
  }
  const ct = r.headers.get('content-type') || '';
  let data = null;
  if (ct.includes('application/json')) {
    data = await r.json();
  } else {
    await r.text();
    if (r.status === 404 || r.status === 405) {
      throw new Error('الخادم يحتاج إعادة تشغيل — أوقف لوحة التحكم ثم: python main.py --mode dashboard');
    }
    throw new Error(`استجابة غير متوقعة من الخادم (${r.status})`);
  }
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

function phToast(msg, type = 'info') {
  if (typeof window.toast === 'function') {
    window.toast(msg, type);
    return;
  }
  let c = document.getElementById('toast-container');
  if (!c) {
    c = document.createElement('div');
    c.id = 'toast-container';
    c.className = 'toast-container';
    document.body.appendChild(c);
  }
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  c.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

function phConfirm(message, { title = 'تأكيد الحذف', confirmLabel = 'حذف', cancelLabel = 'إلغاء' } = {}) {
  return new Promise(resolve => {
    const modal = phQs('ph-confirm-modal');
    const titleEl = phQs('ph-confirm-title');
    const msgEl = phQs('ph-confirm-message');
    const okBtn = phQs('ph-confirm-ok');
    if (!modal || !msgEl || !okBtn) {
      resolve(false);
      return;
    }
    if (titleEl) titleEl.textContent = title;
    msgEl.textContent = message;
    okBtn.textContent = confirmLabel;
    modal.hidden = false;

    const cleanup = () => {
      modal.hidden = true;
      okBtn.removeEventListener('click', onOk);
      modal.querySelectorAll('[data-ph-confirm-cancel]').forEach(el => {
        el.removeEventListener('click', onCancel);
      });
    };
    const onOk = () => { cleanup(); resolve(true); };
    const onCancel = () => { cleanup(); resolve(false); };

    okBtn.addEventListener('click', onOk);
    modal.querySelectorAll('[data-ph-confirm-cancel]').forEach(el => {
      el.addEventListener('click', onCancel);
    });
  });
}

async function phApiPost(path, body) {
  return phApi(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}



const RESULT_LABELS = {

  win: 'كامل',

  loss: 'خاسر',

  partial: 'جزئي',

  pending: 'معلّق',

  evaluated: 'مُقيَّم',

  superseded: 'مستبدَل',

  incomplete: 'غير مكتمل',

};



const PH_PAGE_SIZE = 50;

let phCurrentPage = 1;

let phActiveFilter = { type: '', value: '' };



const TYPE_LABELS = {

  analysis: 'تحليل فوري',

  refresh: 'تحديث مخطط',

};



let historyData = null;

let projectionHistoryReady = false;



function phQs(id) { return document.getElementById(id); }



function buildQuery() {

  const params = new URLSearchParams();

  const sym = phQs('filter-symbol')?.value?.trim();

  const tf = phQs('filter-timeframe')?.value;

  const from = phQs('filter-from')?.value;

  const to = phQs('filter-to')?.value;

  const resultSel = phQs('filter-result')?.value;

  if (sym) params.set('symbol', sym);

  if (tf) params.set('timeframe', tf);

  if (from) params.set('from', from);

  if (to) params.set('to', to + 'T23:59:59');

  if (resultSel === 'evaluated') {
    params.set('status', 'evaluated');
  } else if (resultSel) {
    params.set('result', resultSel);
  } else if (phActiveFilter.type === 'status' && phActiveFilter.value) {
    params.set('status', phActiveFilter.value);
  } else if (phActiveFilter.type === 'result' && phActiveFilter.value) {
    params.set('result', phActiveFilter.value);
  }

  params.set('limit', String(PH_PAGE_SIZE));

  params.set('page', String(phCurrentPage));

  return params.toString() ? '?' + params.toString() : '';

}



function renderPagination(pagination) {
  const pag = pagination || {};
  const total = pag.total ?? 0;
  const page = pag.page ?? 1;
  const totalPages = pag.total_pages ?? 1;
  const limit = pag.limit ?? PH_PAGE_SIZE;
  const from = total ? (page - 1) * limit + 1 : 0;
  const to = total ? Math.min(page * limit, total) : 0;

  phCurrentPage = page;

  const infoEl = phQs('ph-page-info');
  const numEl = phQs('ph-page-num');
  if (infoEl) {
    infoEl.textContent = total
      ? `عرض ${from}–${to} من ${total} توقع (${limit} لكل صفحة)`
      : 'لا توجد توقعات';
  }
  if (numEl) numEl.textContent = `${page} / ${totalPages}`;

  const firstBtn = phQs('ph-page-first');
  const prevBtn = phQs('ph-page-prev');
  const nextBtn = phQs('ph-page-next');
  const lastBtn = phQs('ph-page-last');
  const atStart = page <= 1;
  const atEnd = page >= totalPages || total === 0;
  if (firstBtn) firstBtn.disabled = atStart;
  if (prevBtn) prevBtn.disabled = atStart;
  if (nextBtn) nextBtn.disabled = atEnd;
  if (lastBtn) lastBtn.disabled = atEnd;
}

function syncFilterChips() {
  const resultSel = phQs('filter-result')?.value || '';
  let type = '';
  let value = '';
  if (resultSel === 'evaluated') {
    type = 'status';
    value = 'evaluated';
  } else if (resultSel) {
    type = 'result';
    value = resultSel;
  } else {
    type = phActiveFilter.type;
    value = phActiveFilter.value;
  }
  document.querySelectorAll('.ph-filter-chip').forEach(chip => {
    const chipType = chip.dataset.filterType || '';
    const chipVal = chip.dataset.filter || '';
    const active = chipType === type && chipVal === value;
    chip.classList.toggle('active', active);
  });
}

function setResultFilter(type, value) {
  phActiveFilter = { type: type || '', value: value || '' };
  const sel = phQs('filter-result');
  if (sel) {
    if (type === 'status' && value === 'evaluated') {
      sel.value = 'evaluated';
    } else if (type === 'result' && value) {
      sel.value = value;
    } else {
      sel.value = '';
    }
  }
  syncFilterChips();
}

function goToPage(page) {
  phCurrentPage = Math.max(1, page);
  loadProjectionHistory();
}

function renderSummary(summary, modelState) {

  phQs('stat-total').textContent = summary?.total_shown ?? '—';

  phQs('stat-wins').textContent = summary?.wins ?? modelState?.wins ?? '—';

  phQs('stat-losses').textContent = summary?.losses ?? modelState?.losses ?? '—';

  const acc = summary?.rolling_accuracy ?? modelState?.rolling_accuracy;

  phQs('stat-accuracy').textContent = acc != null ? Math.round(acc * 100) + '%' : '—';

}



function renderPerformanceChart(chartData) {

  const el = phQs('ph-performance-chart');

  if (!el || typeof Plotly === 'undefined') return;



  const series = chartData?.series || [];

  if (!series.length) {

    el.innerHTML = '<p class="muted xs chart-placeholder">لا توجد بيانات أداء كافية بعد</p>';

    return;

  }



  const dates = series.map(s => s.date);

  const accuracy = series.map(s => s.accuracy != null ? s.accuracy * 100 : null);

  const matchScores = series.map(s => s.avg_match_score != null ? s.avg_match_score * 100 : null);



  Plotly.newPlot(el, [

    {

      x: dates, y: accuracy, name: 'دقة تراكمية %', type: 'scatter', mode: 'lines+markers',

      line: { color: '#22c55e', width: 2 },

    },

    {

      x: dates, y: matchScores, name: 'متوسط التطابق %', type: 'scatter', mode: 'lines+markers',

      line: { color: '#d4af37', width: 2, dash: 'dot' },

    },

  ], {

    paper_bgcolor: 'transparent',

    plot_bgcolor: 'transparent',

    font: { color: '#a8b8cc', family: 'Segoe UI', size: 12 },

    margin: { t: 24, r: 24, b: 48, l: 48 },

    xaxis: { gridcolor: '#3a4555' },

    yaxis: { gridcolor: '#3a4555', ticksuffix: '%', range: [0, 100] },

    legend: { orientation: 'h', y: 1.12 },

  }, { responsive: true, displayModeBar: false });

}



function resultClass(result) {

  if (result === 'win') return 'positive';

  if (result === 'loss') return 'negative';

  if (result === 'partial') return 'warning-text';

  if (result === 'superseded' || result === 'incomplete') return 'muted';

  return 'muted';

}



function getSelectedPredictionIds() {
  return [...document.querySelectorAll('.ph-row-check:checked')]
    .map(cb => cb.dataset.id)
    .filter(Boolean);
}

function updateDeleteButtons() {
  const selected = getSelectedPredictionIds();
  const btnSelected = phQs('ph-btn-delete-selected');
  const btnAll = phQs('ph-btn-delete-all');
  if (btnSelected) btnSelected.disabled = selected.length === 0;
  if (btnAll) btnAll.disabled = !(historyData?.pagination?.total || historyData?.predictions?.length);
}

function syncSelectAllCheckbox() {
  const selectAll = phQs('ph-select-all');
  const checks = document.querySelectorAll('.ph-row-check');
  if (!selectAll || !checks.length) {
    if (selectAll) selectAll.checked = false;
    return;
  }
  const checked = document.querySelectorAll('.ph-row-check:checked').length;
  selectAll.checked = checked === checks.length;
  selectAll.indeterminate = checked > 0 && checked < checks.length;
}

function renderPredictionsTable(predictions) {
  const tbody = phQs('ph-predictions-body');
  if (!tbody) return;

  if (!predictions?.length) {
    tbody.innerHTML = '<tr><td colspan="10" class="muted">لا توجد توقعات مسجّلة</td></tr>';
    updateDeleteButtons();
    syncSelectAllCheckbox();
    return;
  }

  tbody.innerHTML = predictions.map((p, idx) => {
    const match = p.match_score != null ? Math.round(p.match_score * 100) + '%' : '—';
    const impCount = (p.model_improvements?.length || 0) + (p.corrections?.length || 0);
    const pid = p.id || '';
    return `<tr class="ph-row-clickable" data-idx="${idx}" data-id="${pid}">
      <td class="ph-col-check"><input type="checkbox" class="ph-row-check" data-id="${pid}" aria-label="تحديد"></td>
      <td>${(p.created_at || '').replace('T', ' ').slice(0, 16)}</td>
      <td>${p.symbol || '—'}</td>
      <td>${p.timeframe || '—'}</td>
      <td>${TYPE_LABELS[p.prediction_type] || p.prediction_type || '—'}</td>
      <td>v${p.version || 1}</td>
      <td>${p.confidence_score != null ? p.confidence_score + '%' : '—'}</td>
      <td>${match}</td>
      <td class="${resultClass(p.overall_result)}">${RESULT_LABELS[p.overall_result] || p.overall_result || '—'}</td>
      <td>${impCount || '—'}</td>
    </tr>`;
  }).join('');

  tbody.querySelectorAll('.ph-row-check').forEach(cb => {
    cb.addEventListener('click', e => e.stopPropagation());
    cb.addEventListener('change', () => {
      updateDeleteButtons();
      syncSelectAllCheckbox();
    });
  });

  tbody.querySelectorAll('.ph-row-clickable').forEach(row => {
    row.addEventListener('click', e => {
      if (e.target.closest('.ph-col-check')) return;
      const idx = parseInt(row.dataset.idx, 10);
      showPredictionDetail(predictions[idx]);
    });
  });

  updateDeleteButtons();
  syncSelectAllCheckbox();
}



function renderImprovements(improvements) {

  const el = phQs('ph-improvements-list');

  if (!el) return;

  if (!improvements?.length) {

    el.innerHTML = '<p class="muted xs">لا تحسينات مسجّلة بعد</p>';

    return;

  }

  el.innerHTML = improvements.slice().reverse().map(imp => `

    <div class="ph-improvement-item">

      <div class="ph-imp-meta">

        <span class="muted xs">${(imp.at || '').replace('T', ' ').slice(0, 16)}</span>

        <span class="ph-imp-type">${imp.category || imp.type || 'تحسين'}</span>

      </div>

      <div>${imp.description || '—'}</div>

      ${imp.changes ? `<div class="muted xs ph-imp-changes">${Object.entries(imp.changes).map(([k,v]) => `${k}: ${v}`).join(' · ')}</div>` : ''}

    </div>`).join('');

}



function ohlcRow(label, ohlc, cls) {

  if (!ohlc) return '';

  return `

    <div class="projection-ohlc ph-detail-ohlc ${cls || ''}">

      <div class="muted xs" style="grid-column:1/-1;margin-bottom:.25rem">${label}</div>

      <span>فتح</span><span>${ohlc.open ?? '—'}</span>

      <span>إغلاق</span><span>${ohlc.close ?? '—'}</span>

      <span>أعلى</span><span>${ohlc.high ?? '—'}</span>

      <span>أدنى</span><span>${ohlc.low ?? '—'}</span>

    </div>`;

}



function phCandlesFromRecord(rows) {
  return (rows || [])
    .map(c => ({
      datetime: String(c.datetime || ''),
      open: +(c.open ?? 0),
      high: +(c.high ?? 0),
      low: +(c.low ?? 0),
      close: +(c.close ?? 0),
      confidence: c.confidence,
    }))
    .filter(c => c.datetime && (c.open || c.close));
}

function phActualFromComparisons(comparisons) {
  return (comparisons || [])
    .filter(c => c.actual)
    .map(c => ({
      datetime: String(c.target_datetime || ''),
      open: +(c.actual.open ?? 0),
      high: +(c.actual.high ?? 0),
      low: +(c.actual.low ?? 0),
      close: +(c.actual.close ?? 0),
    }))
    .filter(c => c.datetime && (c.open || c.close));
}

function phPredictedFromRecord(p) {
  const fromStore = phCandlesFromRecord(p.predicted_candles);
  if (fromStore.length) return fromStore;
  return (p.comparisons || [])
    .map(c => ({
      datetime: String(c.target_datetime || ''),
      open: +(c.predicted?.open ?? 0),
      high: +(c.predicted?.high ?? 0),
      low: +(c.predicted?.low ?? 0),
      close: +(c.predicted?.close ?? 0),
      confidence: c.predicted?.confidence,
    }))
    .filter(c => c.datetime && (c.open || c.close));
}

function phYRange(historical, futureA, futureB) {
  const all = [...historical, ...futureA, ...futureB];
  if (!all.length) return null;
  const lows = all.map(c => c.low);
  const highs = all.map(c => c.high);
  const pad = (Math.max(...highs) - Math.min(...lows)) * 0.08 || 1;
  return [Math.min(...lows) - pad, Math.max(...highs) + pad];
}

function plotPhHistFutureChart(containerId, historical, future, options = {}) {
  const el = document.getElementById(containerId);
  if (!el || typeof Plotly === 'undefined') return;
  if (!historical.length) {
    el.innerHTML = '<p class="muted xs chart-placeholder">لا توجد شموع تاريخية</p>';
    return;
  }

  const histX = historical.map(c => c.datetime);
  const traces = [{
    x: histX,
    open: historical.map(c => c.open),
    high: historical.map(c => c.high),
    low: historical.map(c => c.low),
    close: historical.map(c => c.close),
    type: 'candlestick',
    name: options.histName || 'فعلي (تاريخي)',
    increasing: { line: { color: '#22c55e', width: 1.5 }, fillcolor: 'rgba(34,197,94,.85)' },
    decreasing: { line: { color: '#ef4444', width: 1.5 }, fillcolor: 'rgba(239,68,68,.85)' },
  }];

  const shapes = [];
  const annotations = [];
  const sep = options.separator || (historical.length ? historical[historical.length - 1].datetime : null);

  if (future.length) {
    const futX = future.map(c => c.datetime);
    traces.push({
      x: futX,
      open: future.map(c => c.open),
      high: future.map(c => c.high),
      low: future.map(c => c.low),
      close: future.map(c => c.close),
      type: 'candlestick',
      name: options.futureName || 'مستقبلي',
      increasing: options.futureInc || { line: { color: '#d4af37', width: 2 }, fillcolor: 'rgba(212,175,55,.65)' },
      decreasing: options.futureDec || { line: { color: '#b8941f', width: 2 }, fillcolor: 'rgba(184,148,31,.55)' },
    });
    if (sep) {
      shapes.push({
        type: 'line',
        x0: sep,
        x1: sep,
        y0: 0,
        y1: 1,
        yref: 'paper',
        line: { color: options.sepColor || 'rgba(212,175,55,.65)', width: 2, dash: 'dot' },
      });
      annotations.push({
        x: sep,
        y: 1.06,
        yref: 'paper',
        text: options.sepLabel || '← تاريخي | مستقبلي →',
        showarrow: false,
        font: { color: options.sepColor || '#d4af37', size: 10 },
        xanchor: 'center',
      });
    }
    if (options.showConfidence) {
      future.forEach(c => {
        if (c.confidence == null) return;
        annotations.push({
          x: c.datetime,
          y: c.high,
          text: c.confidence + '%',
          showarrow: false,
          font: { color: '#d4af37', size: 9 },
          yanchor: 'bottom',
          yshift: 6,
        });
      });
    }
  }

  const layout = {
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    font: { color: '#a8b8cc', family: 'Segoe UI', size: 11 },
    margin: { t: 32, r: 16, b: 52, l: 48 },
    xaxis: { gridcolor: '#3a4555', type: 'category', tickangle: -30, tickfont: { size: 9 } },
    yaxis: { gridcolor: '#3a4555', tickformat: '.2f', tickfont: { size: 10 } },
    legend: { orientation: 'h', y: 1.18, font: { size: 10 } },
    shapes,
    annotations,
  };
  if (options.yRange) layout.yaxis.range = options.yRange;

  Plotly.newPlot(el, traces, layout, { responsive: true, displayModeBar: false });
}

function renderMatchChartsSection(p) {
  const historical = phCandlesFromRecord(p.historical_candles);
  const predicted = phPredictedFromRecord(p);
  const actual = phActualFromComparisons(p.comparisons);

  if (!historical.length || typeof Plotly === 'undefined') {
    return '<p class="muted xs">لا توجد بيانات مخطط كافية لهذا التوقع</p>';
  }

  const yRange = phYRange(historical, predicted, actual);
  const sep = p.base_timestamp || (historical.length ? historical[historical.length - 1].datetime : '');
  const predChartId = 'ph-chart-predicted';
  const actualChartId = 'ph-chart-actual';

  setTimeout(() => {
    plotPhHistFutureChart(predChartId, historical, predicted, {
      separator: String(sep),
      futureName: 'متوقع',
      sepLabel: '← فعلي | متوقع →',
      sepColor: '#d4af37',
      showConfidence: true,
      yRange,
    });
    if (actual.length) {
      plotPhHistFutureChart(actualChartId, historical, actual, {
        separator: String(sep),
        futureName: 'فعلي (بعد التقييم)',
        futureInc: { line: { color: '#38bdf8', width: 2 }, fillcolor: 'rgba(56,189,248,.7)' },
        futureDec: { line: { color: '#0284c7', width: 2 }, fillcolor: 'rgba(2,132,199,.65)' },
        sepLabel: '← فعلي | ما حدث →',
        sepColor: '#38bdf8',
        yRange,
      });
    }
  }, 50);

  const actualBlock = actual.length
    ? `<div class="ph-match-chart-card">
        <div class="ph-match-chart-title">المخطط الأصلي <span class="muted xs">(تاريخي + ما حدث فعلاً)</span></div>
        <div id="${actualChartId}" class="ph-detail-candle-chart"></div>
      </div>`
    : `<div class="ph-match-chart-card ph-match-chart-placeholder">
        <div class="ph-match-chart-title">المخطط الأصلي <span class="muted xs">(تاريخي + فعلي)</span></div>
        <p class="muted xs chart-placeholder">لم يُقيَّم بعد — سيظهر المخطط الفعلي بعد اكتمال الشموع</p>
      </div>`;

  return `
    <div class="ph-match-charts-grid">
      ${actualBlock}
      <div class="ph-match-chart-card">
        <div class="ph-match-chart-title">مخطط التنبؤ <span class="muted xs">(تاريخي + ما تنبأ به النموذج)</span></div>
        <div id="${predChartId}" class="ph-detail-candle-chart"></div>
      </div>
    </div>`;
}



function showPredictionDetail(p) {

  if (!p) return;

  const modal = phQs('ph-detail-modal');

  const content = phQs('ph-detail-content');

  if (!modal || !content) return;



  const comps = (p.comparisons || []).map(c => {

    const d = c.details || {};

    return `<div class="ph-comp-card">

      <strong>شمعة ${c.candle_index}</strong> — ${c.target_datetime || ''}

      <div class="grid grid-2" style="margin-top:.5rem;gap:.75rem">

        ${ohlcRow('متوقع (OHLC)', c.predicted, 'pred')}

        ${ohlcRow('فعلي (OHLC)', c.actual, 'act')}

      </div>

      <div class="muted xs" style="margin-top:.35rem">تطابق: ${c.match_score != null ? Math.round(c.match_score * 100) + '%' : '—'}

        · اتجاه: ${d.direction_match ? '✓' : '✗'} · شكل: ${d.shape_score != null ? Math.round(d.shape_score * 100) + '%' : '—'}</div>

    </div>`;

  }).join('');



  const imps = [...(p.model_improvements || []), ...(p.corrections || [])].map(imp => {

    const desc = imp.description || imp.reason || JSON.stringify(imp);

    return `<li>${desc}</li>`;

  }).join('');



  content.innerHTML = `

    <h2>تفاصيل التوقع v${p.version || 1}</h2>

    <p class="muted xs">${p.created_at} · ${p.symbol} · ${p.timeframe} · ${TYPE_LABELS[p.prediction_type] || p.prediction_type}</p>

    <p>الثقة: <strong>${p.confidence_score ?? '—'}%</strong>

       · النتيجة: <strong class="${resultClass(p.overall_result)}">${RESULT_LABELS[p.overall_result] || p.overall_result}</strong>

       · التطابق: <strong>${p.match_score != null ? Math.round(p.match_score * 100) + '%' : '—'}</strong></p>

    ${p.prediction_explanation ? `<p class="xs">${p.prediction_explanation}</p>` : ''}

    <h3>معاينة التطابق البصري</h3>
    <p class="muted xs ph-match-hint">قارن المخططين جنباً إلى جنب — نفس المحور السعري والشموع التاريخية، مع اختلاف الشموع المستقبلية فقط.</p>
    ${renderMatchChartsSection(p)}

    <h3>مقارنة الشموع (OHLC)</h3>${comps || '<p class="muted xs">لا مقارنات بعد</p>'}

    ${imps ? `<h3>التحسينات</h3><ul class="ph-detail-list">${imps}</ul>` : ''}

    ${p.factors_used?.length ? `<h3>العوامل</h3><p class="xs">${p.factors_used.join(' · ')}</p>` : ''}`;



  modal.hidden = false;

}



async function loadProjectionHistory() {

  if (!phQs('ph-predictions-body')) return;

  try {

    const [history, perf] = await Promise.all([

      phApi('/api/projection/history' + buildQuery()),

      phApi('/api/projection/performance?days=60'),

    ]);

    historyData = history;

    renderSummary(history.summary, history.model_state);

    renderPerformanceChart(perf.chart);

    renderPredictionsTable(history.predictions);

    renderImprovements(history.improvements);

    renderPagination(history.pagination);

    syncFilterChips();

  } catch (e) {

    const tbody = phQs('ph-predictions-body');

    if (tbody) tbody.innerHTML = `<tr><td colspan="10" class="negative">${e.message}</td></tr>`;
    renderPagination({ total: 0, page: 1, total_pages: 1, limit: PH_PAGE_SIZE });
  }
}

async function deleteSelectedPredictions() {
  const ids = getSelectedPredictionIds();
  if (!ids.length) return;
  const msg = ids.length === 1
    ? 'حذف التوقع المحدّد؟ لا يمكن التراجع عن هذه العملية.'
    : `حذف ${ids.length} توقعات محدّدة؟ لا يمكن التراجع عن هذه العملية.`;
  if (!await phConfirm(msg)) return;
  const btn = phQs('ph-btn-delete-selected');
  if (btn) btn.disabled = true;
  try {
    const result = await phApiPost('/api/projection/history', { action: 'delete', ids });
    phToast(`تم حذف ${result.deleted || ids.length} توقع`, 'ok');
    await loadProjectionHistory();
  } catch (e) {
    phToast('فشل الحذف: ' + (e.message || e), 'err');
    updateDeleteButtons();
  }
}

async function deleteAllPredictions() {
  const total = historyData?.pagination?.total ?? historyData?.predictions?.length ?? 0;
  if (!total) return;
  if (!await phConfirm(
    `حذف جميع التوقعات (${total})؟ لا يمكن التراجع عن هذه العملية.`,
    { title: 'حذف الكل' }
  )) return;
  const btn = phQs('ph-btn-delete-all');
  if (btn) btn.disabled = true;
  try {
    const result = await phApiPost('/api/projection/history', { action: 'delete', all: true });
    phToast(`تم حذف ${result.deleted || total} توقع`, 'ok');
    await loadProjectionHistory();
  } catch (e) {
    phToast('فشل الحذف: ' + (e.message || e), 'err');
    updateDeleteButtons();
  }
}

function initProjectionHistoryFilters() {
  if (projectionHistoryReady) return;
  phQs('btn-apply-filters')?.addEventListener('click', () => {
    phCurrentPage = 1;
    const resultSel = phQs('filter-result')?.value || '';
    if (resultSel === 'evaluated') {
      setResultFilter('status', 'evaluated');
    } else if (resultSel) {
      setResultFilter('result', resultSel);
    } else {
      setResultFilter('', '');
    }
    loadProjectionHistory();
  });
  phQs('filter-result')?.addEventListener('change', () => {
    phCurrentPage = 1;
    const resultSel = phQs('filter-result')?.value || '';
    if (resultSel === 'evaluated') {
      setResultFilter('status', 'evaluated');
    } else if (resultSel) {
      setResultFilter('result', resultSel);
    } else {
      setResultFilter('', '');
    }
    loadProjectionHistory();
  });
  document.querySelectorAll('.ph-filter-chip').forEach(chip => {
    chip.addEventListener('click', () => {
      phCurrentPage = 1;
      const type = chip.dataset.filterType || '';
      const value = chip.dataset.filter || '';
      setResultFilter(type, value);
      loadProjectionHistory();
    });
  });
  phQs('ph-page-first')?.addEventListener('click', () => goToPage(1));
  phQs('ph-page-prev')?.addEventListener('click', () => goToPage(phCurrentPage - 1));
  phQs('ph-page-next')?.addEventListener('click', () => goToPage(phCurrentPage + 1));
  phQs('ph-page-last')?.addEventListener('click', () => {
    const last = historyData?.pagination?.total_pages || 1;
    goToPage(last);
  });
  phQs('ph-btn-delete-selected')?.addEventListener('click', deleteSelectedPredictions);
  phQs('ph-btn-delete-all')?.addEventListener('click', deleteAllPredictions);
  phQs('ph-select-all')?.addEventListener('change', e => {
    const checked = e.target.checked;
    document.querySelectorAll('.ph-row-check').forEach(cb => { cb.checked = checked; });
    updateDeleteButtons();
    syncSelectAllCheckbox();
  });
  document.querySelectorAll('[data-close-modal]').forEach(el => {
    el.addEventListener('click', () => { const m = phQs('ph-detail-modal'); if (m) m.hidden = true; });
  });
  projectionHistoryReady = true;
}



async function initProjectionHistoryDefaults() {

  try {

    const cfg = await phApi('/api/config');

    const sym = cfg?.trading?.symbol;

    const tf = cfg?.trading?.timeframe;

    if (sym && phQs('filter-symbol') && !phQs('filter-symbol').value) phQs('filter-symbol').value = sym;

    if (tf && phQs('filter-timeframe')) phQs('filter-timeframe').value = tf;

  } catch (_) { /* ignore */ }

}



window.initProjectionHistoryTab = async function initProjectionHistoryTab() {

  if (!document.getElementById('tab-projection-history')) return;

  initProjectionHistoryFilters();

  await initProjectionHistoryDefaults();

  await loadProjectionHistory();

};



if (document.body.classList.contains('projection-history-page')) {

  document.addEventListener('DOMContentLoaded', async () => {

    initProjectionHistoryFilters();

    await initProjectionHistoryDefaults();

    loadProjectionHistory();

  });

}


