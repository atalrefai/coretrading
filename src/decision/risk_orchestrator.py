"""
risk_orchestrator.py — دمج SL/TP وحجم الصفقة مع ZCTE.
"""

from __future__ import annotations

from typing import Any, Optional


def fuse_sl_tp(
    evidence: list,
    atie_report: Optional[dict],
    row: Any,
    signal_action: str,
) -> tuple[float, float, float]:
    """دمج مستويات SL/TP من ATIE + ATR."""
    sl = tp = 0.0
    rr = 1.5

    if atie_report and atie_report.get("enabled"):
        tm = atie_report.get("14_trade_management_plan") or {}
        sl = float(tm.get("stop_loss") or 0)
        tp = float(tm.get("take_profit_1") or tm.get("take_profit") or 0)
        ev = atie_report.get("20_expected_value") or {}
        rr = float(ev.get("risk_reward") or rr)

    if row is not None and sl <= 0:
        try:
            price = float(row.get("close", 0))
            atr = float(row.get("ATR", 0) or 0)
            if atr > 0 and price > 0:
                if signal_action == "BUY":
                    sl = price - atr * 1.5
                    tp = price + atr * 3.0
                elif signal_action == "SELL":
                    sl = price + atr * 1.5
                    tp = price - atr * 3.0
        except (TypeError, ValueError):
            pass

    return sl, tp, rr


def apply_staged_entry(
    execution_mode: str,
    position_size_multiplier: float,
    config: dict,
) -> dict[str, Any]:
    """دخول مرحلي: 50% الآن + 50% عند التأكيد."""
    zcte = config.get("zcte", {})
    if not zcte.get("staged_entry_enabled", True):
        return {"staged": False, "immediate_mult": position_size_multiplier, "pending_mult": 0.0}

    if execution_mode in ("REDUCED", "NORMAL") and position_size_multiplier >= 0.5:
        immediate = round(position_size_multiplier * 0.5, 3)
        pending = round(position_size_multiplier * 0.5, 3)
        return {
            "staged": True,
            "immediate_mult": immediate,
            "pending_mult": pending,
            "stage": 1,
            "note": "دخول مرحلي: 50% الآن + 50% عند التأكيد",
        }
    return {"staged": False, "immediate_mult": position_size_multiplier, "pending_mult": 0.0}
