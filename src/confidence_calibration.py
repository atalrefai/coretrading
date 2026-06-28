"""
confidence_calibration.py — معايرة ثقة القرار من أداء الصفقات الفعلي.
"""

from __future__ import annotations

from typing import Optional


def get_historical_win_rate(min_trades: int = 8, lookback: int = 50) -> Optional[float]:
    """نسبة الفوز التاريخية 0–1 أو None إذا عيّنة غير كافية."""
    try:
        from src.trade_memory import TradeMemoryEngine
        perf = TradeMemoryEngine().get_performance_stats(lookback)
        if perf.get("total_trades", 0) < min_trades:
            return None
        return float(perf.get("win_rate", 0) or 0) / 100.0
    except Exception:  # noqa: BLE001
        return None


def calibration_multiplier(win_rate: float) -> float:
    """
    تحويل win-rate إلى معامل معايرة.
    50% → 1.0 | 65% → ~1.05 | 35% → ~0.95
    """
    wr = max(0.0, min(1.0, float(win_rate)))
    return round(0.85 + wr * 0.3, 4)


def apply_confidence_calibration(signal: dict, config: dict) -> dict:
    """تعديل الثقة بناءً على أداء النظام التاريخي."""
    dec = config.get("decision_engine", {})
    if not dec.get("calibration_enabled", True):
        return signal

    min_trades = int(dec.get("calibration_min_trades", 8))
    lookback = int(dec.get("calibration_lookback", 50))
    wr = get_historical_win_rate(min_trades=min_trades, lookback=lookback)
    if wr is None:
        return signal

    mult = calibration_multiplier(wr)
    raw = signal.get("adjusted_confidence", signal.get("confidence", 5))
    conf = float(raw or 5)
    if conf > 10:
        conf /= 10
    calibrated = round(min(10.0, max(0.0, conf * mult)), 1)
    signal["confidence"] = calibrated
    signal["adjusted_confidence"] = calibrated
    signal["calibration"] = {
        "enabled": True,
        "win_rate": round(wr * 100, 1),
        "multiplier": mult,
        "raw_confidence": round(conf, 1),
    }
    return signal
