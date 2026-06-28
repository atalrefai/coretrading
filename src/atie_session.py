"""
atie_session.py — تحليل جلسة التداول لطبقة ATIE (القسم 23).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd

from src.indicators import get_market_session, is_tradable_session


def _session_bucket(session_name: str) -> str:
    if "Overlap" in session_name or "BEST" in session_name:
        return "overlap"
    if "London" in session_name:
        return "london"
    if "New York" in session_name:
        return "new_york"
    if "Tokyo" in session_name:
        return "tokyo"
    return "off_hours"


def _volume_vs_average(df: pd.DataFrame, lookback: int = 20) -> Optional[float]:
    if df is None or len(df) < lookback + 1 or "volume" not in df.columns:
        return None
    recent = float(df["volume"].iloc[-1])
    avg = float(df["volume"].iloc[-lookback - 1:-1].mean())
    if avg <= 0:
        return None
    return round(recent / avg, 2)


def _session_score(session_name: str, tradable: bool, volume_ratio: Optional[float]) -> float:
    bucket = _session_bucket(session_name)
    base = {
        "overlap": 0.95,
        "london": 0.82,
        "new_york": 0.78,
        "tokyo": 0.55,
        "off_hours": 0.15,
    }.get(bucket, 0.4)
    if not tradable:
        base *= 0.35
    if volume_ratio is not None:
        if volume_ratio >= 1.2:
            base = min(1.0, base + 0.08)
        elif volume_ratio < 0.6:
            base = max(0.05, base - 0.12)
    return round(base, 3)


def analyze_session(
    df: pd.DataFrame,
    row: pd.Series,
    config: Optional[dict] = None,
    bar_time: Optional[datetime] = None,
) -> dict[str, Any]:
    """تحليل الجلسة الحالية وتأثيرها على جودة الإشارة."""
    cfg = (config or {}).get("intelligence_engine", {})
    upgrades = (config or {}).get("upgrades", {})
    allowed = upgrades.get("allowed_sessions")

    session_name = get_market_session()
    tradable = is_tradable_session(allowed)
    volume_ratio = _volume_vs_average(df)
    score = _session_score(session_name, tradable, volume_ratio)
    bucket = _session_bucket(session_name)

    if score >= 0.75:
        recommendation = "trade"
        note = "جلسة نشطة — سيولة وتذبذب مناسبان للتداول"
    elif score >= 0.45:
        recommendation = "caution"
        note = "جلسة متوسطة — انتظر تأكيداً إضافياً قبل الدخول"
    else:
        recommendation = "avoid"
        note = "جلسة ضعيفة — يُفضّل تجنّب صفقات جديدة"

    hour_utc = (bar_time or datetime.now(timezone.utc)).hour
    overlap = bucket == "overlap"

    return {
        "available": True,
        "current_session": session_name,
        "session_bucket": bucket,
        "hour_utc": hour_utc,
        "tradable": tradable,
        "overlap": overlap,
        "session_score": score,
        "volume_vs_average": volume_ratio,
        "recommendation": recommendation,
        "note": note,
        "filter_enabled": upgrades.get("session_filter", True),
        "allowed_sessions": allowed or ["London", "New York", "Tokyo", "Overlap", "BEST"],
        "bar_close": float(row["close"]) if "close" in row else None,
    }
