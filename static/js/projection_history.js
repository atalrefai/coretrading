/**

 * projection_history.js — سجل توقعات السعر المستقبلي (مدمج في لوحة التحكم)

 */



async function phApi(path) {

  const r = await fetch(path, { credentials: 'same-origin' });

  if (r.status === 401) {

    window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname);

    throw new Error('غير مصرح');

  }

  const data = await r.json();

  if (!r.ok) throw new Error(data.error || r.statusText);

  return data;

}



const RESULT_LABELS = {

  win: 'رابح',

  loss: 'خاسر',

  partial: 'جزئي',

  pending: 'معلّق',

  evaluated: 'مُقيَّم',

};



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

  const result = phQs('filter-result')?.value;

  if (sym) params.set('symbol', sym);

  if (tf) params.set('timeframe', tf);

  if (from) params.set('from', from);

  if (to) params.set('to', to + 'T23:59:59');

  if (result) params.set('result', result);

  params.set('limit', '100');

  return params.toString() ? '?' + params.toString() : '';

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

  return 'muted';

}



function renderPredictionsTable(predictions) {

  const tbody = phQs('ph-predictions-body');

  if (!tbody) return;



  if (!predictions?.length) {

    tbody.innerHTML = '<tr><td colspan="9" class="muted">لا توجد توقعات مسجّلة</td></tr>';

    return;

  }



  tbody.innerHTML = predictions.map((p, idx) => {

    const match = p.match_score != null ? Math.round(p.match_score * 100) + '%' : '—';

    const impCount = (p.model_improvements?.length || 0) + (p.corrections?.length || 0);

    return `<tr class="ph-row-clickable" data-idx="${idx}">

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



  tbody.querySelectorAll('.ph-row-clickable').forEach(row => {

    row.addEventListener('click', () => {

      const idx = parseInt(row.dataset.idx, 10);

      showPredictionDetail(predictions[idx]);

    });

  });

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



function renderDetailCandlestickChart(p) {

  const comparisons = p.comparisons || [];

  const predicted = comparisons.map((c, i) => ({

    datetime: c.target_datetime || `متوقع ${i + 1}`,

    open: +(c.predicted?.open ?? 0),

    high: +(c.predicted?.high ?? 0),

    low: +(c.predicted?.low ?? 0),

    close: +(c.predicted?.close ?? 0),

    confidence: c.predicted?.confidence,

  })).filter(c => c.open || c.close);



  const actual = comparisons

    .filter(c => c.actual)

    .map((c, i) => ({

      datetime: (c.target_datetime || `فعلي ${i + 1}`) + ' (فعلي)',

      open: +(c.actual.open ?? 0),

      high: +(c.actual.high ?? 0),

      low: +(c.actual.low ?? 0),

      close: +(c.actual.close ?? 0),

    }));



  if (!predicted.length || typeof Plotly === 'undefined') return '';



  const traces = [{

    x: predicted.map(c => String(c.datetime)),

    open: predicted.map(c => c.open),

    high: predicted.map(c => c.high),

    low: predicted.map(c => c.low),

    close: predicted.map(c => c.close),

    type: 'candlestick',

    name: 'متوقع (V1)',

    increasing: { line: { color: '#d4af37', width: 2 }, fillcolor: 'rgba(212,175,55,.65)' },

    decreasing: { line: { color: '#b8941f', width: 2 }, fillcolor: 'rgba(184,148,31,.55)' },

  }];



  if (actual.length) {

    traces.push({

      x: actual.map(c => String(c.datetime)),

      open: actual.map(c => c.open),

      high: actual.map(c => c.high),

      low: actual.map(c => c.low),

      close: actual.map(c => c.close),

      type: 'candlestick',

      name: 'فعلي',

      increasing: { line: { color: '#22c55e', width: 1.5 }, fillcolor: 'rgba(34,197,94,.8)' },

      decreasing: { line: { color: '#ef4444', width: 1.5 }, fillcolor: 'rgba(239,68,68,.8)' },

    });

  }



  const chartId = 'ph-detail-candle-chart';

  setTimeout(() => {

    const el = document.getElementById(chartId);

    if (!el) return;

    const annotations = predicted.map((c, i) => ({

      x: String(c.datetime),

      y: c.high,

      text: (c.confidence != null ? c.confidence + '%' : ''),

      showarrow: false,

      font: { color: '#d4af37', size: 10 },

      yanchor: 'bottom',

      yshift: 8,

    })).filter(a => a.text);



    Plotly.newPlot(el, traces, {

      paper_bgcolor: 'transparent',

      plot_bgcolor: 'transparent',

      font: { color: '#a8b8cc', family: 'Segoe UI', size: 11 },

      margin: { t: 28, r: 24, b: 48, l: 52 },

      xaxis: { gridcolor: '#3a4555', type: 'category', tickangle: -25 },

      yaxis: { gridcolor: '#3a4555', tickformat: '.2f' },

      legend: { orientation: 'h', y: 1.14 },

      annotations,

    }, { responsive: true, displayModeBar: false });

  }, 50);



  return `<div id="${chartId}" class="ph-detail-candle-chart"></div>`;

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

    <h3>مخطط الشموع — V1 (متوقع مقابل فعلي)</h3>

    ${renderDetailCandlestickChart(p)}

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

  } catch (e) {

    const tbody = phQs('ph-predictions-body');

    if (tbody) tbody.innerHTML = `<tr><td colspan="9" class="negative">${e.message}</td></tr>`;

  }

}



function initProjectionHistoryFilters() {

  if (projectionHistoryReady) return;

  phQs('btn-apply-filters')?.addEventListener('click', loadProjectionHistory);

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


