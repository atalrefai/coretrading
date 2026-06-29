"""
backtest_meta.py — بيانات وصفية موحّدة لتقارير الاختبار الخلفي.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

import pandas as pd


def _fmt_dt(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    s = str(value).strip()
    if not s:
        return None
    if len(s) >= 16:
        return s[:16].replace("T", " ")
    return s


def build_run_meta(
    *,
    run_started: datetime,
    run_finished: datetime,
    df: pd.DataFrame,
    indices: list[int],
    diagnostics: Optional[dict] = None,
    symbol: str = "XAUUSD",
    timeframe: str = "H1",
    step: int = 1,
    engine: str = "llm",
) -> dict[str, Any]:
    """بناء metadata للتقرير واللوحة."""
    diag = diagnostics or {}
    sample_size = int(diag.get("sample_points") or len(indices) or 0)
    period_start = str(df.index[indices[0]]) if indices and len(df.index) > 0 else None
    period_end = str(df.index[indices[-1]]) if indices and len(df.index) > 0 else None
    duration_sec = max(0, int((run_finished - run_started).total_seconds()))

    return {
        "engine": engine,
        "symbol": symbol,
        "timeframe": timeframe,
        "run_started_at": run_started.isoformat(timespec="seconds"),
        "run_finished_at": run_finished.isoformat(timespec="seconds"),
        "run_started_display": run_started.strftime("%Y-%m-%d %H:%M"),
        "run_finished_display": run_finished.strftime("%H:%M"),
        "run_finished_full": run_finished.strftime("%Y-%m-%d %H:%M"),
        "duration_sec": duration_sec,
        "duration_display": _format_duration(duration_sec),
        "period_start": _fmt_dt(period_start),
        "period_end": _fmt_dt(period_end),
        "sample_size": sample_size,
        "bars_total": int(diag.get("bars_total") or len(df)),
        "step": int(step),
        "bars_analyzed": int(diag.get("bars_analyzed") or sample_size),
    }


def _format_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} ث"
    mins, sec = divmod(seconds, 60)
    if mins < 60:
        return f"{mins} د {sec} ث"
    hrs, mins = divmod(mins, 60)
    return f"{hrs} س {mins} د"


def enrich_report_with_meta(report: dict, run_meta: dict) -> dict:
    """دمج metadata في التقرير المحفوظ."""
    report = dict(report)
    report["run_meta"] = run_meta
    report["run_started_at"] = run_meta.get("run_started_at")
    report["run_finished_at"] = run_meta.get("run_finished_at")
    report["period_start"] = run_meta.get("period_start")
    report["period_end"] = run_meta.get("period_end")
    report["sample_size"] = run_meta.get("sample_size")
    return report
