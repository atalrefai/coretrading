"""
performance_analytics.py — تحليلات الأداء الشاملة للوحة التحكم
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

DAY_LABELS_AR = {
    "Monday": "الإثنين",
    "Tuesday": "الثلاثاء",
    "Wednesday": "الأربعاء",
    "Thursday": "الخميس",
    "Friday": "الجمعة",
    "Saturday": "السبت",
    "Sunday": "الأحد",
}

SESSION_LABELS_AR = {
    "Asian": "آسيا",
    "London": "لندن",
    "New York": "نيويورك",
    "London-NY Overlap": "تداخل لندن-نيويورك",
    "Sydney": "سيدني",
    "Unknown": "غير محدد",
}

PROFIT_HIST_BINS = [
    ((-float("inf"), -50), "< -50"),
    ((-50, -20), "-50..-20"),
    ((-20, 0), "-20..0"),
    ((0, 20), "0..20"),
    ((20, 50), "20..50"),
    ((50, float("inf")), "> 50"),
]


def _parse_ts(ts) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(ts))
    except (ValueError, TypeError):
        return None


def _arabic_session(name: str) -> str:
    return SESSION_LABELS_AR.get(name, name)


def _arabic_day(name: str) -> str:
    return DAY_LABELS_AR.get(name, name)


def filter_trades_by_days(trades: list[dict], days: Optional[int]) -> list[dict]:
    if not days or days <= 0:
        return list(trades)
    cutoff = datetime.now() - timedelta(days=days)
    out = []
    for t in trades:
        dt = _parse_ts(t.get("timestamp"))
        if dt and dt >= cutoff:
            out.append(t)
    return out


def _profit_histogram(profits: list[float]) -> dict[str, int]:
    hist = {lbl: 0 for _, lbl in PROFIT_HIST_BINS}
    for p in profits:
        for (lo, hi), lbl in PROFIT_HIST_BINS:
            if lo <= p < hi:
                hist[lbl] += 1
                break
    return hist


def _streaks(outcomes: list[str]) -> dict:
    """outcomes من الأحدث للأقدم (كما في get_recent_trades)."""
    current_type = outcomes[0] if outcomes else None
    current_len = 0
    for o in outcomes:
        if o == current_type:
            current_len += 1
        else:
            break

    max_win = max_loss = 0
    run = 0
    last = None
    for o in reversed(outcomes):
        if o == last:
            run += 1
        else:
            run = 1
            last = o
        if o == "WIN":
            max_win = max(max_win, run)
        elif o == "LOSS":
            max_loss = max(max_loss, run)

    return {
        "current_streak_type": current_type,
        "current_streak": current_len,
        "max_win_streak": max_win,
        "max_loss_streak": max_loss,
    }


def _signal_breakdown(trades: list[dict]) -> dict:
    buckets: dict[str, dict] = {}
    for t in trades:
        sig = (t.get("signal") or "UNKNOWN").upper()
        buckets.setdefault(sig, {"wins": 0, "losses": 0, "total": 0, "profit": 0.0})
        buckets[sig]["total"] += 1
        buckets[sig]["profit"] += t.get("profit_money", 0) or 0
        if t.get("outcome") == "WIN":
            buckets[sig]["wins"] += 1
        elif t.get("outcome") == "LOSS":
            buckets[sig]["losses"] += 1
    result = {}
    for sig, v in buckets.items():
        result[sig] = {
            "total": v["total"],
            "wins": v["wins"],
            "losses": v["losses"],
            "win_rate": round(v["wins"] / v["total"] * 100, 1) if v["total"] else 0,
            "profit": round(v["profit"], 2),
        }
    return result


def _confidence_buckets(trades: list[dict]) -> list[dict]:
    edges = [(0, 60), (60, 70), (70, 80), (80, 90), (90, 101)]
    rows = []
    for lo, hi in edges:
        subset = [t for t in trades if lo <= (t.get("confidence") or 0) < hi]
        if not subset:
            continue
        wins = sum(1 for t in subset if t.get("outcome") == "WIN")
        rows.append({
            "range": f"{lo}–{hi - 1 if hi <= 100 else 100}%",
            "total": len(subset),
            "win_rate": round(wins / len(subset) * 100, 1),
            "avg_profit": round(sum(t.get("profit_money", 0) or 0 for t in subset) / len(subset), 2),
        })
    return rows


def compute_equity_series(trades: list[dict]) -> list[dict]:
    sorted_trades = sorted(
        trades,
        key=lambda t: _parse_ts(t.get("timestamp")) or datetime.min,
    )
    cum = 0.0
    peak = 0.0
    series = []
    for t in sorted_trades:
        p = float(t.get("profit_money", 0) or 0)
        cum += p
        peak = max(peak, cum)
        dd = peak - cum
        dt = _parse_ts(t.get("timestamp"))
        series.append({
            "timestamp": t.get("timestamp", ""),
            "label": dt.strftime("%m-%d %H:%M") if dt else "",
            "cumulative": round(cum, 2),
            "profit": round(p, 2),
            "drawdown": round(dd, 2),
            "drawdown_pct": round(dd / peak * 100, 2) if peak > 0 else 0.0,
            "outcome": t.get("outcome", ""),
            "signal": t.get("signal", ""),
        })
    return series


def compute_drawdown_stats(equity_series: list[dict]) -> dict:
    if not equity_series:
        return {"max_drawdown": 0, "max_drawdown_pct": 0, "current_drawdown": 0, "peak_equity": 0}
    peak = 0.0
    max_dd = 0.0
    max_dd_pct = 0.0
    for pt in equity_series:
        cum = pt["cumulative"]
        peak = max(peak, cum)
        dd = peak - cum
        max_dd = max(max_dd, dd)
        if peak > 0:
            max_dd_pct = max(max_dd_pct, dd / peak * 100)
    last = equity_series[-1]
    current_dd = last.get("drawdown", 0)
    return {
        "max_drawdown": round(max_dd, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "current_drawdown": round(current_dd, 2),
        "peak_equity": round(peak, 2),
    }


def compute_summary(trades: list[dict]) -> dict:
    if not trades:
        return {}

    wins = [t for t in trades if t.get("outcome") == "WIN"]
    losses = [t for t in trades if t.get("outcome") == "LOSS"]
    profits = [float(t.get("profit_money", 0) or 0) for t in trades]
    pips = [float(t.get("profit_pips", 0) or 0) for t in trades]

    total_profit = sum(profits)
    gross_win = sum(p for p in profits if p > 0)
    gross_loss = abs(sum(p for p in profits if p < 0))
    profit_factor_money = round(gross_win / gross_loss, 2) if gross_loss > 0 else round(gross_win, 2)

    avg_win_pips = sum(t.get("profit_pips", 0) or 0 for t in wins) / max(len(wins), 1)
    avg_loss_pips = abs(sum(t.get("profit_pips", 0) or 0 for t in losses) / max(len(losses), 1))
    avg_duration = sum(t.get("duration_minutes", 0) or 0 for t in trades) / len(trades)

    win_rate = len(wins) / len(trades) * 100
    expectancy_money = total_profit / len(trades)
    expectancy_pips = sum(pips) / len(trades)

    outcomes = [t.get("outcome", "") for t in trades]
    streak = _streaks(outcomes)
    consec_losses = streak["current_streak"] if streak.get("current_streak_type") == "LOSS" else 0

    equity_series = compute_equity_series(trades)
    dd_stats = compute_drawdown_stats(equity_series)

    return {
        "total_trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(win_rate, 1),
        "total_profit": round(total_profit, 2),
        "gross_win": round(gross_win, 2),
        "gross_loss": round(gross_loss, 2),
        "profit_factor_money": profit_factor_money,
        "avg_win_pips": round(avg_win_pips, 1),
        "avg_loss_pips": round(avg_loss_pips, 1),
        "reward_risk_ratio": round(avg_win_pips / avg_loss_pips, 2) if avg_loss_pips > 0 else 0,
        "avg_duration_minutes": round(avg_duration, 0),
        "expectancy_money": round(expectancy_money, 2),
        "expectancy_pips": round(expectancy_pips, 1),
        "best_trade": round(max(profits), 2) if profits else 0,
        "worst_trade": round(min(profits), 2) if profits else 0,
        "consecutive_losses": consec_losses,
        **dd_stats,
        **streak,
    }


def compute_day_of_week(trades: list[dict]) -> dict:
    stats: dict[str, dict] = {}
    for t in trades:
        dt = _parse_ts(t.get("timestamp"))
        if not dt:
            continue
        dow = dt.strftime("%A")
        stats.setdefault(dow, {"wins": 0, "total": 0, "profit": 0.0})
        stats[dow]["total"] += 1
        stats[dow]["profit"] += t.get("profit_money", 0) or 0
        if t.get("outcome") == "WIN":
            stats[dow]["wins"] += 1
    return {
        _arabic_day(d): {
            "win_rate": round(v["wins"] / v["total"] * 100, 1) if v["total"] else 0,
            "trades": v["total"],
            "profit": round(v["profit"], 2),
        }
        for d, v in sorted(stats.items(), key=lambda x: list(DAY_LABELS_AR).index(x[0]) if x[0] in DAY_LABELS_AR else 99)
    }


def build_performance_report(
    trades: list[dict],
    *,
    days: Optional[int] = None,
    base_stats: Optional[dict] = None,
    lessons: str = "",
    open_trades_count: int = 0,
    account_balance: Optional[float] = None,
    projection: Optional[dict] = None,
) -> dict:
    filtered = filter_trades_by_days(trades, days)
    summary = compute_summary(filtered)
    equity_series = compute_equity_series(filtered) if filtered else []

    equity_curve = [pt["cumulative"] for pt in equity_series]
    equity_labels = [pt["label"] for pt in equity_series]
    drawdown_series = [pt["drawdown"] for pt in equity_series]

    profits = [float(t.get("profit_money", 0) or 0) for t in filtered]
    profit_histogram = _profit_histogram(profits)

    stats = dict(base_stats or {})
    if summary:
        stats.update(summary)

    sess_wr = stats.get("session_win_rates", {})
    sess_wr_ar = {_arabic_session(k): v for k, v in sess_wr.items()}

    equity_note = ""
    if filtered:
        period = f"آخر {days} يوم" if days else f"آخر {len(filtered)} صفقة"
        equity_note = f"{period} — {len(filtered)} صفقة مغلقة"
    elif account_balance and account_balance > 0:
        equity_curve = [account_balance, account_balance]
        equity_labels = ["", ""]
        equity_note = f"رصيد الحساب ({account_balance:.2f}) — لا صفقات مغلقة في الفترة"
    else:
        equity_curve = [0, 0]
        equity_labels = ["", ""]
        equity_note = "لا توجد صفقات مغلقة — شغّل التداول الآلي أو انتظر إغلاق الصفقات"

    if open_trades_count:
        equity_note += f" | {open_trades_count} صفقة مفتوحة"

    alerts = []
    cl = summary.get("consecutive_losses", stats.get("consecutive_losses", 0))
    if cl >= 3:
        alerts.append({"level": "danger", "text": f"سلسلة {cl} خسارة متتالية — خفّض الحجم"})
    if summary.get("max_drawdown_pct", 0) >= 15:
        alerts.append({"level": "warn", "text": f"أقصى انسحاب {summary['max_drawdown_pct']:.1f}%"})
    if summary.get("win_rate", 100) < 40 and summary.get("total_trades", 0) >= 10:
        alerts.append({"level": "warn", "text": f"معدل فوز منخفض ({summary['win_rate']}%)"})
    pf = summary.get("profit_factor_money", stats.get("profit_factor", 0))
    if pf >= 1.5 and summary.get("total_trades", 0) >= 5:
        alerts.append({"level": "good", "text": f"عامل ربح قوي ({pf})"})

    return {
        "days": days,
        "stats": stats,
        "summary": summary,
        "lessons": lessons,
        "equity_curve": equity_curve,
        "equity_labels": equity_labels,
        "drawdown_series": drawdown_series,
        "equity_series": equity_series,
        "equity_note": equity_note,
        "open_trades_count": open_trades_count,
        "recent_trades": filtered[:30],
        "session_win_rates": sess_wr_ar or sess_wr,
        "hour_histogram": stats.get("hour_win_rates", {}),
        "day_of_week": compute_day_of_week(filtered),
        "best_hour": stats.get("best_hour"),
        "worst_hour": stats.get("worst_hour"),
        "best_day_of_week": _arabic_day(stats.get("best_day_of_week", "")) if stats.get("best_day_of_week") else None,
        "profit_histogram": profit_histogram,
        "monthly_breakdown": stats.get("monthly_breakdown", {}),
        "signal_breakdown": _signal_breakdown(filtered),
        "confidence_buckets": _confidence_buckets(filtered),
        "alerts": alerts,
        "projection": projection or {},
    }
