"""
backtest_html_report.py — تقارير HTML موسّعة للاختبار الخلفي (LLM / ML / ATIE)
"""

from __future__ import annotations

import html
import json
import os
from collections import defaultdict
from datetime import datetime
from typing import Any, Optional

import pandas as pd

from src.indicators import detect_candle_patterns, find_support_resistance, get_market_condition
from src.prompt_builder import _candle_description


def _esc(value: Any) -> str:
    if value is None:
        return "—"
    return html.escape(str(value))


def _fmt_list(items: list, limit: int = 8) -> str:
    if not items:
        return "—"
    out = []
    for x in items[:limit]:
        if isinstance(x, dict):
            name = x.get("name") or x.get("pattern") or x.get("description")
            if name:
                extra = []
                if x.get("success_rate") is not None:
                    extra.append(f"نجاح {float(x['success_rate']):.0%}")
                if x.get("direction"):
                    extra.append(str(x["direction"]))
                if x.get("confidence") is not None:
                    extra.append(f"ثقة {float(x['confidence']):.0%}")
                out.append(name + (f" ({', '.join(extra)})" if extra else ""))
            else:
                out.append(str(x)[:80])
        else:
            out.append(str(x))
    if len(items) > limit:
        out.append(f"… +{len(items) - limit}")
    return " · ".join(out)


def build_trade_context(
    df: pd.DataFrame,
    i: int,
    engine: str,
    *,
    signal_data: Optional[dict] = None,
    atie_report: Optional[dict] = None,
    ml_pred: Optional[dict] = None,
    mtf_data: Optional[dict] = None,
) -> dict[str, Any]:
    """سياق قرار الصفقة: شموع، أنماط، فهم، ومنطق."""
    row = df.iloc[i]
    slice_df = df.iloc[max(0, i - 60): i + 1]
    patterns = detect_candle_patterns(slice_df)
    condition = get_market_condition(slice_df)
    levels = find_support_resistance(slice_df)

    o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
    body = abs(c - o)
    rng = max(h - l, 1e-9)
    ctx: dict[str, Any] = {
        "engine": engine,
        "condition": condition,
        "patterns": patterns[-8:],
        "candle": {
            "open": round(o, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "close": round(c, 2),
            "description": _candle_description(row),
            "body_ratio": round(body / rng, 3),
            "upper_wick_ratio": round((h - max(o, c)) / rng, 3),
            "lower_wick_ratio": round((min(o, c) - l) / rng, 3),
            "is_bullish": c >= o,
        },
        "indicators": {
            "RSI": round(float(row.get("RSI", 0) or 0), 1),
            "ADX": round(float(row.get("ADX", 0) or 0), 1),
            "ATR": round(float(row.get("ATR", 0) or 0), 2),
            "MACD_Hist": round(float(row.get("MACD_Hist", 0) or 0), 4),
            "BB_Pos": round(float(row.get("BB_Pos", 0.5) or 0.5), 2),
            "Volume_Ratio": round(float(row.get("Volume_Ratio", 1) or 1), 2),
        },
        "levels": {
            "support": [round(x, 2) for x in (levels.get("support") or [])[:4]],
            "resistance": [round(x, 2) for x in (levels.get("resistance") or [])[:4]],
        },
    }

    if mtf_data:
        ctx["mtf"] = {
            "confluence": mtf_data.get("confluence_score"),
            "action": mtf_data.get("recommended_action"),
        }

    if engine == "llm" and signal_data:
        ctx["decision"] = {
            "signal": signal_data.get("signal"),
            "confidence": signal_data.get("confidence"),
            "reason": signal_data.get("reason", ""),
            "invalidation": signal_data.get("invalidation", ""),
            "trade_type": signal_data.get("trade_type", ""),
            "risk_reward": signal_data.get("risk_reward"),
        }
        ctx["understanding"] = signal_data.get("reason") or "استدلال LLM على بنية السوق والمؤشرات"
    elif engine == "atie" and atie_report:
        candle_layer = atie_report.get("3_candle_intelligence") or {}
        pat_layer = atie_report.get("6_pattern_recognition") or {}
        decision = atie_report.get("12_trading_decision") or {}
        exec_sum = atie_report.get("1_executive_summary") or {}
        ai_pats = atie_report.get("7_ai_discovered_patterns") or []
        behavioral = atie_report.get("4_behavioral_analysis") or {}
        structural = atie_report.get("5_structural_analysis") or {}

        active = pat_layer.get("active_patterns") or candle_layer.get("known_patterns") or patterns
        discovered = pat_layer.get("discovered_patterns") or []
        ctx["patterns"] = active[-8:] if isinstance(active, list) else patterns
        ctx["discovered_patterns"] = (discovered + ai_pats)[:10]
        ctx["candle_detail"] = candle_layer.get("current_candle") or {}
        ctx["candle_sequence"] = candle_layer.get("sequence") or []
        ctx["formations"] = candle_layer.get("formations") or []
        ctx["behavior_shift"] = candle_layer.get("behavior_shift") or candle_layer.get("summary", "")
        ctx["decision"] = {
            "signal": decision.get("action"),
            "confidence": atie_report.get("10_confidence_score", {}).get("overall"),
            "headline": exec_sum.get("headline"),
            "rationale": decision.get("rationale") or decision.get("reasoning"),
            "entry_logic": decision.get("entry_logic"),
            "invalidation": decision.get("invalidation"),
        }
        ctx["understanding"] = exec_sum.get("headline") or candle_layer.get("summary", "")
        ctx["structural"] = structural.get("summary") or structural.get("reading")
        ctx["behavioral"] = behavioral.get("summary") or behavioral.get("market_psychology")
        votes = atie_report.get("11_decision_votes") or atie_report.get("decision_votes")
        if votes:
            ctx["votes"] = votes
    elif engine == "ml" and ml_pred:
        votes = ml_pred.get("votes") or ml_pred.get("model_votes") or []
        vote_txt = "; ".join(
            f"{v.get('model', v.get('name', '?'))}: {v.get('signal', '?')} ({v.get('confidence', v.get('prob', ''))})"
            for v in votes[:6]
            if isinstance(v, dict)
        )
        ctx["decision"] = {
            "signal": ml_pred.get("signal"),
            "confidence": ml_pred.get("confidence"),
            "votes": votes,
        }
        ctx["understanding"] = ml_pred.get("explanation") or vote_txt or "إجماع نماذج ML على الاتجاه"

    return ctx


def aggregate_pattern_stats(trades: list[dict]) -> list[dict]:
    """إحصاء الأداء حسب النمط المكتشف."""
    bucket: dict[str, dict] = defaultdict(lambda: {"wins": 0, "losses": 0, "pnl": 0.0, "count": 0})

    def _add(name: str, result: str, pnl: float) -> None:
        key = name.strip() or "غير محدد"
        b = bucket[key]
        b["count"] += 1
        b["pnl"] += float(pnl or 0)
        if result == "win":
            b["wins"] += 1
        elif result == "loss":
            b["losses"] += 1

    for t in trades:
        ctx = t.get("context") or {}
        pnl = t.get("pnl", 0)
        result = t.get("result", "")
        names: list[str] = []
        for p in ctx.get("patterns") or []:
            names.append(p if isinstance(p, str) else str(p.get("name", p)))
        for p in ctx.get("discovered_patterns") or []:
            if isinstance(p, dict):
                names.append(str(p.get("name", "")))
            else:
                names.append(str(p))
        for f in ctx.get("formations") or []:
            names.append(str(f))
        if not names:
            names = ["بدون نمط محدد"]
        for n in names:
            _add(n, result, pnl)

    rows = []
    for name, b in bucket.items():
        total = b["wins"] + b["losses"]
        wr = (b["wins"] / total * 100) if total else 0
        rows.append({
            "name": name,
            "count": b["count"],
            "wins": b["wins"],
            "losses": b["losses"],
            "win_rate": wr,
            "pnl": b["pnl"],
        })
    rows.sort(key=lambda x: (-x["count"], -x["win_rate"]))
    return rows


def _candle_svg(candle: dict) -> str:
    """رسم شمعة OHLC مبسّط."""
    o, h, l, c = candle.get("open", 0), candle.get("high", 0), candle.get("low", 0), candle.get("close", 0)
    if h <= l:
        h, l = max(o, c) + 1, min(o, c) - 1
    top, bot = 10, 90
    span = h - l

    def y(price: float) -> float:
        return top + (h - price) / span * (bot - top)

    yo, yc, yh, yl = y(o), y(c), y(h), y(l)
    bull = c >= o
    color = "#22c55e" if bull else "#ef4444"
    body_top = min(yo, yc)
    body_h = max(abs(yo - yc), 2)
    return (
        f'<svg class="candle-svg" viewBox="0 0 40 100" width="40" height="70">'
        f'<line x1="20" y1="{yh:.1f}" x2="20" y2="{yl:.1f}" stroke="{color}" stroke-width="1.5"/>'
        f'<rect x="12" y="{body_top:.1f}" width="16" height="{body_h:.1f}" fill="{color}" rx="1"/>'
        f"</svg>"
    )


def _base_css() -> str:
    return """
:root{
  --bg:#0b1120;--surface:#131c31;--surface2:#1a2744;--border:#2a3a5c;
  --text:#e8eef9;--muted:#94a3b8;--accent:#38bdf8;--accent2:#818cf8;
  --ok:#4ade80;--bad:#f87171;--warn:#fbbf24;
}
*{box-sizing:border-box}
body{font-family:'Segoe UI',system-ui,Tahoma,sans-serif;margin:0;background:var(--bg);color:var(--text);line-height:1.55;font-size:15px}
.wrap{max-width:1280px;margin:0 auto;padding:1.25rem 1.5rem 3rem}
.report-hero{background:linear-gradient(135deg,#1e293b 0%,#0f172a 60%);border:1px solid var(--border);border-radius:16px;padding:1.5rem 1.75rem;margin-bottom:1.5rem}
.report-hero h1{margin:0 0 .35rem;font-size:1.65rem;font-weight:700;letter-spacing:-.02em}
.hero-sub{color:var(--muted);font-size:.92rem;margin:0}
.engine-badge{display:inline-block;padding:.25rem .65rem;border-radius:999px;font-size:.75rem;font-weight:700;margin-left:.5rem;vertical-align:middle}
.engine-llm .engine-badge{background:#4c1d95;color:#e9d5ff}
.engine-ml .engine-badge{background:#0c4a6e;color:#bae6fd}
.engine-atie .engine-badge{background:#78350f;color:#fde68a}
.meta-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:.75rem;margin-top:1.1rem}
.meta-item{background:rgba(15,23,42,.55);border:1px solid var(--border);border-radius:10px;padding:.65rem .85rem}
.meta-item span{display:block;font-size:.72rem;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;margin-bottom:.2rem}
.meta-item strong{font-size:.95rem;color:var(--text)}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:.75rem;margin:1.25rem 0}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:1rem;text-align:center}
.kpi .lbl{font-size:.72rem;color:var(--muted);margin-bottom:.35rem}
.kpi .val{font-size:1.35rem;font-weight:700;color:var(--accent)}
.kpi .val.ok{color:var(--ok)}.kpi .val.bad{color:var(--bad)}
.section{background:var(--surface);border:1px solid var(--border);border-radius:14px;padding:1.25rem 1.35rem;margin:1.25rem 0}
.section h2{margin:0 0 1rem;font-size:1.15rem;color:#f1f5f9;border-bottom:1px solid var(--border);padding-bottom:.55rem}
h3{font-size:1rem;color:#cbd5e1;margin:1rem 0 .5rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0;font-size:.88rem}
th,td{border:1px solid var(--border);padding:.55rem .65rem;text-align:right;vertical-align:top}
th{background:var(--surface2);color:var(--muted);font-weight:600;font-size:.78rem}
tr:nth-child(even){background:rgba(15,23,42,.35)}
.positive{color:var(--ok)}.negative{color:var(--bad)}
details.trade-card{background:var(--surface2);border:1px solid var(--border);border-radius:10px;margin:.55rem 0;padding:.55rem .85rem}
details.trade-card summary{cursor:pointer;font-weight:600;list-style:none;display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
details.trade-card summary::-webkit-details-marker{display:none}
.grid-2{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
.grid-3{display:grid;grid-template-columns:repeat(3,1fr);gap:.75rem}
@media(max-width:860px){.grid-2,.grid-3,.meta-grid,.kpi-grid{grid-template-columns:1fr}}
.tag{display:inline-block;background:#334155;color:#cbd5e1;padding:.18rem .5rem;border-radius:6px;margin:.12rem;font-size:.78rem}
.candle-box{display:flex;align-items:center;gap:1rem;background:#0f172a;padding:.75rem;border-radius:8px;border:1px solid var(--border)}
.candle-meta{font-size:.85rem;color:var(--muted)}
.badge{padding:.2rem .55rem;border-radius:6px;font-size:.72rem;font-weight:700}
.badge-win{background:#14532d;color:#86efac}.badge-loss{background:#450a0a;color:#fca5a5}
.chart-box{background:#0f172a;border-radius:10px;padding:.5rem;border:1px solid var(--border)}
"""


def _render_run_meta_html(run_meta: dict, diagnostics: dict, engine: str) -> str:
    if not run_meta and not diagnostics:
        return ""
    rm = run_meta or {}
    diag = diagnostics or {}
    engine_labels = {"llm": "LLM · GGUF", "ml": "ML · sklearn", "atie": "ATIE · طبقات"}
    return f"""
<div class="meta-grid">
  <div class="meta-item"><span>المحرك</span><strong>{_esc(engine_labels.get(engine, engine))}</strong></div>
  <div class="meta-item"><span>بدء التشغيل</span><strong>{_esc(rm.get('run_started_display') or '—')}</strong></div>
  <div class="meta-item"><span>انتهاء التشغيل</span><strong>{_esc(rm.get('run_finished_full') or rm.get('run_finished_display') or '—')}</strong></div>
  <div class="meta-item"><span>مدة التشغيل</span><strong>{_esc(rm.get('duration_display') or '—')}</strong></div>
  <div class="meta-item"><span>فترة البيانات</span><strong>{_esc(rm.get('period_start') or '—')} → {_esc(rm.get('period_end') or '—')}</strong></div>
  <div class="meta-item"><span>حجم العيّنة</span><strong>{_esc(rm.get('sample_size') or diag.get('sample_points') or diag.get('bars_analyzed') or '—')} نقطة</strong></div>
  <div class="meta-item"><span>الرمز / الإطار</span><strong>{_esc(rm.get('symbol', '—'))} · {_esc(rm.get('timeframe', '—'))}</strong></div>
  <div class="meta-item"><span>شموع / خطوة</span><strong>{_esc(rm.get('bars_total') or diag.get('bars_total') or '—')} · step {_esc(rm.get('step') or '—')}</strong></div>
</div>"""


def render_backtest_html(
    engine: str,
    title: str,
    metrics: dict,
    trades: list[dict],
    equity_curve: list,
    *,
    report_extra: Optional[dict] = None,
    max_trades: int = 120,
) -> str:
    """بناء HTML موسّع."""
    report_extra = report_extra or {}
    pattern_stats = aggregate_pattern_stats(trades)
    eq_json = json.dumps(equity_curve)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    pat_rows = "".join(
        f"<tr><td>{_esc(p['name'])}</td><td>{p['count']}</td>"
        f"<td class='positive'>{p['wins']}</td><td class='negative'>{p['losses']}</td>"
        f"<td>{p['win_rate']:.1f}%</td><td class='{'positive' if p['pnl']>=0 else 'negative'}'>{p['pnl']:.2f}</td></tr>"
        for p in pattern_stats[:25]
    )

    trade_blocks = []
    for idx, t in enumerate(trades[:max_trades]):
        ctx = t.get("context") or {}
        candle = ctx.get("candle") or {}
        dec = ctx.get("decision") or {}
        res = t.get("result", "")
        badge = "badge-win" if res == "win" else "badge-loss" if res == "loss" else ""
        svg = _candle_svg(candle) if candle else ""
        patterns_html = " ".join(f'<span class="tag">{_esc(p)}</span>' for p in (ctx.get("patterns") or [])[:6])
        disc_html = " ".join(
            f'<span class="tag">{_esc(x.get("name") if isinstance(x, dict) else x)}</span>'
            for x in (ctx.get("discovered_patterns") or [])[:5]
        )
        formations = " · ".join(_esc(f) for f in (ctx.get("formations") or []))
        seq = " → ".join(_esc(s) for s in (ctx.get("candle_sequence") or [])[-5:])
        understanding = ctx.get("understanding") or dec.get("reason") or dec.get("headline") or t.get("reason") or "—"
        rationale = dec.get("rationale") or dec.get("entry_logic") or ""
        if isinstance(rationale, list):
            rationale = " · ".join(str(x) for x in rationale[:5])

        ind = ctx.get("indicators") or {}
        ind_txt = " | ".join(f"{k}: {v}" for k, v in ind.items()) if ind else "—"
        lvl = ctx.get("levels") or {}
        sup = ", ".join(str(x) for x in lvl.get("support", [])) or "—"
        res_lv = ", ".join(str(x) for x in lvl.get("resistance", [])) or "—"

        votes_html = ""
        votes = dec.get("votes") or t.get("model_votes") or ctx.get("votes")
        if votes and isinstance(votes, list):
            votes_html = "<ul>" + "".join(
                f"<li>{_esc(v.get('model', v.get('source', v.get('name', '?'))))}: "
                f"{_esc(v.get('signal', v.get('vote', '')))} "
                f"({ _esc(v.get('confidence', v.get('weight', ''))) })</li>"
                for v in votes[:8] if isinstance(v, dict)
            ) + "</ul>"

        trade_blocks.append(f"""
<details class="trade-card engine-{engine}">
  <summary>
    #{idx+1} {_esc(t.get('time',''))} — {_esc(t.get('signal',''))}
    <span class="badge {badge}">{_esc(res)}</span>
    PNL: <span class="{'positive' if (t.get('pnl') or 0)>=0 else 'negative'}">{t.get('pnl',0):.2f}</span>
    · ثقة: {_esc(t.get('confidence', dec.get('confidence', '—')))}
  </summary>
  <div class="grid-2" style="margin-top:.75rem">
    <div>
      <h4>🕯️ الشمعة عند القرار</h4>
      <div class="candle-box">{svg}<div class="candle-meta">
        O {_esc(candle.get('open'))} · H {_esc(candle.get('high'))} · L {_esc(candle.get('low'))} · C {_esc(candle.get('close'))}<br>
        {_esc(candle.get('description'))}<br>
        جسم {float(candle.get('body_ratio',0))*100:.0f}% · ظل علوي {float(candle.get('upper_wick_ratio',0))*100:.0f}% · سفلي {float(candle.get('lower_wick_ratio',0))*100:.0f}%
        {f'<br>تسلسل: {seq}' if seq else ''}
        {f'<br>تشكيلات: {formations}' if formations else ''}
      </div></div>
      <h4>📐 المؤشرات</h4><p class="candle-meta">{_esc(ind_txt)}</p>
      <p class="candle-meta">حالة السوق: <strong>{_esc(ctx.get('condition'))}</strong>
      · دعم: {sup} · مقاومة: {res_lv}</p>
    </div>
    <div>
      <h4>🔍 الأنماط</h4>
      <p>{patterns_html or '—'}</p>
      {f'<h4>🧠 أنماط مكتشفة (AI)</h4><p>{disc_html}</p>' if disc_html else ''}
      <h4>💡 ماذا فهم النظام؟</h4>
      <p>{_esc(understanding)}</p>
      {f'<h4>⚖️ منطق القرار</h4><p>{_esc(rationale)}</p>' if rationale else ''}
      {f'<h4>🗳️ أصوات / نماذج</h4>{votes_html}' if votes_html else ''}
      {f'<p class="candle-meta">هيكل: {_esc(ctx.get("structural"))}</p>' if ctx.get('structural') else ''}
      {f'<p class="candle-meta">سلوك: {_esc(ctx.get("behavioral"))}</p>' if ctx.get('behavioral') else ''}
      {f'<p class="candle-meta">سلوك الشموع: {_esc(ctx.get("behavior_shift"))}</p>' if ctx.get('behavior_shift') else ''}
    </div>
  </div>
  <p class="candle-meta">دخول {_esc(t.get('entry'))} · SL {_esc(t.get('sl'))} · TP {_esc(t.get('tp'))} · {t.get('bars',0)} شموع</p>
</details>""")

    extra_sections = ""
    segments = report_extra.get("segments") or []
    if segments:
        seg_rows = "".join(
            f"<tr><td>{_esc((s.get('train_from') or '')[:10])}</td>"
            f"<td>{_esc((s.get('test_from') or '')[:10])}</td>"
            f"<td>{_esc((s.get('test_to') or '')[:10])}</td>"
            f"<td>{s.get('trades_count', s.get('metrics', {}).get('total_trades', '—'))}</td>"
            f"<td>{s.get('metrics', {}).get('win_rate', 0):.1f}%</td>"
            f"<td>{s.get('metrics', {}).get('sharpe_ratio', 0):.2f}</td></tr>"
            for s in segments
        )
        extra_sections += f"""
<section class="section"><h2>قطع Walk-Forward ({len(segments)})</h2>
<table><tr><th>تدريب من</th><th>اختبار من</th><th>اختبار إلى</th><th>صفقات</th><th>Win%</th><th>Sharpe</th></tr>
{seg_rows}</table></section>"""

    hist = metrics.get("profit_histogram") or []
    if hist:
        hist_rows = "".join(f"<tr><td>{_esc(h.get('bin'))}</td><td>{h.get('count',0)}</td></tr>" for h in hist)
        extra_sections += f"<section class='section'><h2>توزيع الأرباح</h2><table><tr><th>الفئة</th><th>عدد</th></tr>{hist_rows}</table></section>"

    diagnostics = report_extra.get("diagnostics") or {}
    if diagnostics:
        extra_sections += f"""
<section class="section"><h2>🔬 تشخيص ATIE</h2>
<div class="grid-3">
  <div class="metric"><span>شموع محلّلة</span><strong>{diagnostics.get('bars_analyzed', 0)}</strong></div>
  <div class="metric"><span>BUY / SELL / HOLD</span><strong>{diagnostics.get('signals_buy', 0)} / {diagnostics.get('signals_sell', 0)} / {diagnostics.get('signals_hold', 0)}</strong></div>
  <div class="metric"><span>صفقات منفّذة</span><strong>{diagnostics.get('trades_taken', len(trades))}</strong></div>
  <div class="metric"><span>تخطّي (ثقة)</span><strong>{diagnostics.get('skipped_confidence', 0)}</strong></div>
  <div class="metric"><span>تخطّي (جلسة)</span><strong>{diagnostics.get('skipped_session', 0)}</strong></div>
  <div class="metric"><span>min_confidence</span><strong>{diagnostics.get('min_confidence', '—')}</strong></div>
</div></section>"""

    analysis_samples = report_extra.get("analysis_samples") or []
    if analysis_samples:
        sample_blocks = []
        for idx, s in enumerate(analysis_samples[:120]):
            ctx = s.get("context") or {}
            candle = ctx.get("candle") or {}
            dec = ctx.get("decision") or {}
            svg = _candle_svg(candle) if candle else ""
            patterns_html = " ".join(f'<span class="tag">{_esc(p)}</span>' for p in (ctx.get("patterns") or [])[:6])
            understanding = ctx.get("understanding") or dec.get("reason") or dec.get("headline") or "—"
            skipped = s.get("skipped")
            status_badge = (
                f'<span class="badge badge-win">صفقة</span>' if not skipped
                else f'<span class="badge" style="background:#334155;color:#94a3b8">{_esc(skipped)}</span>'
            )
            sample_blocks.append(f"""
<details class="trade-card engine-{engine}">
  <summary>#{idx+1} {_esc(s.get('time',''))} — {_esc(s.get('signal',''))} · ثقة {s.get('confidence','—')} {status_badge}</summary>
  <div class="grid-2" style="margin-top:.75rem">
    <div><div class="candle-box">{svg}<div class="candle-meta">{_esc(candle.get('description',''))}</div></div>
    <p class="candle-meta">أنماط: {patterns_html or '—'}</p></div>
    <div><h4>💡 فهم النظام</h4><p>{_esc(understanding)}</p></div>
  </div>
</details>""")
        extra_sections += f"""
<section class="section"><h2>🧪 عينات التحليل ({len(analysis_samples)})</h2>
<p class="candle-meta">تحليل ATIE على الشموع حتى بدون تنفيذ صفقات — يوضّح الأنماط والقرارات المرفوضة</p>
{''.join(sample_blocks)}</section>"""

    monthly = metrics.get("monthly_breakdown") or {}
    if monthly:
        mon_rows = "".join(
            f"<tr><td>{_esc(m)}</td><td>{v.get('trades',0)}</td><td>{v.get('win_rate',0):.1f}%</td><td>{v.get('profit',0):.2f}</td></tr>"
            for m, v in sorted(monthly.items())
        )
        extra_sections += f"<section class='section'><h2>أداء شهري</h2><table><tr><th>شهر</th><th>صفقات</th><th>Win%</th><th>ربح</th></tr>{mon_rows}</table></section>"

    engine_label = {"llm": "LLM", "ml": "ML", "atie": "ATIE"}.get(engine, engine.upper())
    run_meta = report_extra.get("run_meta") or {}
    diagnostics = report_extra.get("diagnostics") or {}
    meta_html = _render_run_meta_html(run_meta, diagnostics, engine)
    net = metrics.get("net_profit", 0)
    wr = metrics.get("win_rate", 0)

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(title)}</title>
<script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>
<style>{_base_css()}</style>
</head><body><div class="wrap engine-{engine}">

<header class="report-hero">
  <h1>{_esc(title)} <span class="engine-badge">{engine_label}</span></h1>
  <p class="hero-sub">تقرير اختبار خلفي · {ts} · {len(trades)} صفقة منفّذة</p>
  {meta_html}
</header>

<section class="section">
  <h2>📊 مؤشرات الأداء</h2>
  <div class="kpi-grid">
    <div class="kpi"><div class="lbl">Win Rate</div><div class="val {'ok' if wr>=50 else ''}">{wr:.1f}%</div></div>
    <div class="kpi"><div class="lbl">Sharpe</div><div class="val">{metrics.get('sharpe_ratio', 0):.2f}</div></div>
    <div class="kpi"><div class="lbl">Sortino</div><div class="val">{metrics.get('sortino_ratio', 0):.2f}</div></div>
    <div class="kpi"><div class="lbl">Max Drawdown</div><div class="val bad">{metrics.get('max_drawdown', 0):.1f}%</div></div>
    <div class="kpi"><div class="lbl">Profit Factor</div><div class="val">{metrics.get('profit_factor', 0):.2f}</div></div>
    <div class="kpi"><div class="lbl">Expectancy</div><div class="val">${metrics.get('expectancy', 0):.2f}</div></div>
    <div class="kpi"><div class="lbl">الصفقات</div><div class="val">{metrics.get('total_trades', len(trades))}</div></div>
    <div class="kpi"><div class="lbl">صافي الربح</div><div class="val {'ok' if net>=0 else 'bad'}">${net:.2f}</div></div>
  </div>
</section>

<section class="section"><h2>📈 منحنى Equity</h2>
<div class="chart-box"><div id="equity-chart" style="height:440px"></div></div></section>

<section class="section"><h2>🎯 أداء الأنماط</h2>
<p class="candle-meta">تجميع حسب أنماط الشموع/السلوك عند كل صفقة</p>
<table><thead><tr><th>النمط</th><th>مرات</th><th>رابحة</th><th>خاسرة</th><th>Win%</th><th>PNL</th></tr></thead>
<tbody>{pat_rows or '<tr><td colspan="6">لا بيانات أنماط</td></tr>'}</tbody>
</table></section>

{extra_sections}

<section class="section"><h2>📋 تفاصيل الصفقات</h2>
<p class="candle-meta">اضغط على أي صفقة للتفاصيل · أول {min(len(trades), max_trades)} صفقة</p>
{''.join(trade_blocks) or '<p>لا صفقات</p>'}
</section>

<script>
Plotly.newPlot('equity-chart', [{{
  x: Array.from({{length:{len(equity_curve)}}}, (_, i) => i),
  y: {eq_json},
  type: 'scatter', mode: 'lines', fill: 'tozeroy',
  line: {{color: '#38bdf8', width: 2.5}},
  fillcolor: 'rgba(56,189,248,0.12)'
}}], {{
  paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
  font: {{color: '#94a3b8', family: 'Segoe UI, sans-serif'}},
  margin: {{t: 24, r: 16, b: 48, l: 56}},
  xaxis: {{title: 'خطوة الزمن', gridcolor: '#2a3a5c', zeroline: false}},
  yaxis: {{title: 'Equity ($)', gridcolor: '#2a3a5c', zeroline: false}}
}});
</script>
</div></body></html>"""


def write_backtest_html(
    output_dir: str,
    filename_prefix: str,
    engine: str,
    title: str,
    metrics: dict,
    trades: list[dict],
    equity_curve: list,
    *,
    report_extra: Optional[dict] = None,
) -> str:
    """كتابة ملف HTML وإرجاع اسم الملف فقط."""
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{filename_prefix}_{ts}.html"
    path = os.path.join(output_dir, filename)
    content = render_backtest_html(
        engine, title, metrics, trades, equity_curve, report_extra=report_extra,
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return filename
