"""
chart_vision_mtf.py — محاذاة الرؤية البصرية عبر إطارات زمنية متعددة.
"""

from __future__ import annotations

from typing import Any, Optional

import pandas as pd
from loguru import logger

from src.chart_vision_cv import detect_trend_geometry

_TREND_TO_SIGNAL = {
    "bullish": "BUY",
    "bearish": "SELL",
    "range": "HOLD",
    "neutral": "HOLD",
}

_MTF_TREND_MAP = {
    "BULLISH": "bullish",
    "BEARISH": "bearish",
    "NEUTRAL": "neutral",
}


def _trend_to_signal(trend: str) -> str:
    return _TREND_TO_SIGNAL.get(str(trend).lower(), "HOLD")


def _fetch_tf_frame(symbol: str, timeframe: str, bars: int = 120) -> Optional[pd.DataFrame]:
    try:
        from src.data_fetcher import fetch_historical_data
        df = fetch_historical_data(symbol, timeframe, bars=bars)
        return df if df is not None and len(df) >= 30 else None
    except Exception as e:
        logger.debug(f"vision MTF fetch {timeframe}: {e}")
        return None


def analyze_visual_mtf(
    symbol: str,
    primary_tf: str,
    primary_signal: str,
    primary_trend: str,
    *,
    timeframes: Optional[list[str]] = None,
    render_bars: int = 80,
    mtf_data: Optional[dict] = None,
) -> dict:
    """
    محاذاة الإشارة البصرية مع اتجاهات إطارات أعلى.
    يستخدم mtf_data من MTFAnalyzer إن وُجد، ويُكمل بتحليل بصري مباشر.
    """
    timeframes = timeframes or ["M15", "H1", "H4", "D1", "W1"]
    primary_tf = primary_tf.upper()
    tfs = [tf.upper() for tf in timeframes if tf.upper() != primary_tf]

    per_tf: dict[str, dict] = {}
    if mtf_data and mtf_data.get("timeframes"):
        for tf, data in mtf_data["timeframes"].items():
            raw = data.get("trend", "NEUTRAL")
            visual = _MTF_TREND_MAP.get(raw, "neutral")
            per_tf[tf.upper()] = {
                "trend": visual,
                "signal": _trend_to_signal(visual),
                "source": "mtf_analyzer",
                "strength": 0.6 if raw != "NEUTRAL" else 0.2,
            }

    for tf in tfs:
        if tf in per_tf:
            continue
        df = _fetch_tf_frame(symbol, tf, bars=max(render_bars + 40, 120))
        if df is None:
            continue
        geom = detect_trend_geometry(df, min(render_bars, len(df) - 5))
        per_tf[tf] = {
            "trend": geom.get("trend", "neutral"),
            "signal": _trend_to_signal(geom.get("trend", "neutral")),
            "source": "visual_geometry",
            "strength": float(geom.get("strength", 0)),
            "r_squared": geom.get("r_squared", 0),
        }

    if not per_tf:
        return {
            "enabled": False,
            "alignment_score": 0.0,
            "aligned": False,
            "conflict": False,
            "timeframes": {},
            "consensus_signal": "HOLD",
            "adjustment": 0.0,
            "summary": "لا بيانات MTF",
        }

    primary_sig = (primary_signal or "HOLD").upper()
    votes: dict[str, int] = {"BUY": 0, "SELL": 0, "HOLD": 0}
    aligned_count = 0
    conflict_count = 0
    total_weight = 0.0
    aligned_weight = 0.0

    for tf, info in per_tf.items():
        sig = info.get("signal", "HOLD")
        if tf == "W1":
            w = 1.35
        elif tf in ("H4", "D1"):
            w = 1.2
        elif tf == "H1":
            w = 1.0
        else:
            w = 0.85
        strength = float(info.get("strength", 0.5))
        w *= 0.5 + strength * 0.5
        total_weight += w
        votes[sig] = votes.get(sig, 0) + 1

        if primary_sig == "HOLD" or sig == "HOLD":
            continue
        if sig == primary_sig:
            aligned_count += 1
            aligned_weight += w
        else:
            conflict_count += 1

    consensus = max(votes, key=votes.get)
    n = len(per_tf)
    alignment_score = aligned_weight / total_weight if total_weight > 0 else 0.0
    if primary_sig == "HOLD":
        alignment_score = votes[consensus] / max(n, 1)

    aligned = primary_sig != "HOLD" and aligned_count > conflict_count and alignment_score >= 0.55
    conflict = primary_sig != "HOLD" and conflict_count > aligned_count and alignment_score < 0.4

    adjustment = 0.0
    if primary_sig in ("BUY", "SELL"):
        if aligned:
            adjustment = min(0.08, 0.03 + alignment_score * 0.06)
        elif conflict:
            adjustment = -min(0.1, 0.04 + (1 - alignment_score) * 0.06)

    summary_parts = [f"{tf}:{info['trend']}" for tf, info in sorted(per_tf.items())]
    summary = " · ".join(summary_parts)
    if aligned:
        summary = f"محاذاة {alignment_score:.0%} — {summary}"
    elif conflict:
        summary = f"تعارض MTF — {summary}"

    return {
        "enabled": True,
        "alignment_score": round(alignment_score, 3),
        "aligned": aligned,
        "conflict": conflict,
        "aligned_count": aligned_count,
        "conflict_count": conflict_count,
        "timeframes": per_tf,
        "consensus_signal": consensus,
        "primary_signal": primary_sig,
        "primary_trend": primary_trend,
        "adjustment": round(adjustment, 3),
        "summary": summary,
    }
