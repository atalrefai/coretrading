"""
context_engine.py — بناء سياق السوق لتحديد الأوزان الديناميكية.
"""

from __future__ import annotations

from typing import Any, Optional

from src.decision.contracts import ContextSnapshot


def build_context_snapshot(
    *,
    snapshot: Any,
    condition: str,
    session: str,
    symbol: str,
    timeframe: str,
    news_context: Optional[dict] = None,
    anomaly_pause: bool = False,
    row: Any = None,
) -> ContextSnapshot:
    mqs = 70.0
    try:
        from src.decision_engine import compute_market_quality_score
        mqs_result = compute_market_quality_score(snapshot, tick=getattr(snapshot, "tick", None))
        mqs = float(mqs_result.get("score", 70))
    except Exception:  # noqa: BLE001
        pass

    adx = vol_ratio = volume_ratio = 1.0
    if row is not None:
        try:
            from src.indicators import row_scalar
            adx = row_scalar(row, "ADX")
            volume_ratio = row_scalar(row, "Volume_Ratio", 1.0)
        except (TypeError, ValueError):
            pass
    if row is not None and hasattr(snapshot, "df"):
        try:
            from src.indicators import row_scalar
            df = snapshot.df if hasattr(snapshot, "df") else None
            if df is not None and "ATR" in df.columns and len(df) > 50:
                atr = row_scalar(row, "ATR")
                atr_ma = float(df["ATR"].rolling(50).mean().iloc[-1])
                vol_ratio = atr / atr_ma if atr_ma > 0 else 1.0
        except Exception:  # noqa: BLE001
            pass

    news_impact = "none"
    if news_context:
        nconf = float(news_context.get("confidence", 0) or 0)
        if nconf > 10:
            nconf /= 10
        if nconf >= 0.7:
            news_impact = "high"
        elif nconf >= 0.45:
            news_impact = "medium"

    return ContextSnapshot(
        symbol=symbol,
        timeframe=timeframe,
        regime=condition or "ranging",
        session=session or "",
        mqs_score=mqs,
        volatility_ratio=round(vol_ratio, 3),
        adx=round(adx, 2),
        volume_ratio=round(volume_ratio, 3),
        news_impact=news_impact,
        anomaly_pause=anomaly_pause,
        bar_time=getattr(snapshot, "bar_time", "") or "",
    )


# مضاعفات السياق لكل محرك حسب نظام السوق
REGIME_MULTIPLIERS: dict[str, dict[str, float]] = {
    "trending_up": {"atie": 1.3, "ml": 1.2, "vision": 1.1, "indicators": 0.7, "analyze": 1.0, "quant": 1.1, "news": 0.9},
    "trending_down": {"atie": 1.3, "ml": 1.2, "vision": 1.1, "indicators": 0.7, "analyze": 1.0, "quant": 1.1, "news": 0.9},
    "ranging": {"atie": 1.0, "ml": 0.85, "vision": 1.35, "indicators": 1.25, "analyze": 1.05, "quant": 1.0, "news": 1.0},
    "volatile": {"atie": 0.9, "ml": 0.6, "vision": 0.85, "indicators": 0.75, "analyze": 1.15, "quant": 0.95, "news": 0.7},
}


def context_weight_multiplier(engine_id: str, ctx: ContextSnapshot, config: dict) -> float:
    """مضاعف الوزن حسب السياق."""
    mult = 1.0
    regime_mult = REGIME_MULTIPLIERS.get(ctx.regime, {})
    mult *= regime_mult.get(engine_id, 1.0)

    if ctx.volatility_ratio > 1.35:
        mult *= {"ml": 0.65, "indicators": 0.7, "analyze": 1.1}.get(engine_id, 0.92)
    if ctx.news_impact == "high":
        mult *= {"news": 1.4, "analyze": 1.3, "ml": 0.5, "indicators": 0.35}.get(engine_id, 1.0)
    if ctx.adx < 18 and engine_id == "indicators":
        mult *= 0.5

    custom = (config.get("zcte") or {}).get("context_multipliers", {}).get(ctx.regime, {})
    mult *= float(custom.get(engine_id, 1.0))
    return round(max(0.1, mult), 4)
