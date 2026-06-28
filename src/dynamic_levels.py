"""
dynamic_levels.py — مستويات SL/TP ديناميكية موحّدة حسب ATR والتقلب.
"""

from __future__ import annotations

from typing import Any, Optional


def enrich_signal_levels(
    signal: dict,
    snapshot: Any,
    config: dict,
    *,
    atie_report: Optional[dict] = None,
) -> dict:
    """
    استكمال أو تصحيح SL/TP من RiskManager عند غيابها أو عدم منطقيتها.
    يُستدعى بعد الدمج وقبل العرض/التنفيذ.
    """
    action = signal.get("signal", "HOLD")
    if action not in ("BUY", "SELL"):
        return signal

    dec = config.get("decision_engine", {})
    if not dec.get("dynamic_levels_enabled", True):
        return signal

    try:
        from src.risk_manager import build_risk_manager_from_config

        row = snapshot.row
        df = snapshot.df
        entry = float(row.get("close", 0) or 0)
        if entry <= 0:
            return signal

        atr = float(row.get("ATR", 0) or 0)
        if atr <= 0:
            return signal

        atr_avg = float(df["ATR"].rolling(50).mean().iloc[-1]) if len(df) >= 50 else atr
        rm = build_risk_manager_from_config(config)

        existing_sl = signal.get("stop_loss")
        existing_tp = signal.get("take_profit") or signal.get("take_profit_1")

        sl, tp = rm.calculate_sl_tp(
            action, entry, atr,
            stop_loss=existing_sl,
            take_profit=existing_tp,
            atr_avg=atr_avg,
        )

        sl_mult, tp_mult, _ = rm.get_adaptive_multipliers(atr, atr_avg)
        signal["stop_loss"] = sl
        if not signal.get("take_profit"):
            signal["take_profit"] = tp
        if not signal.get("take_profit_1"):
            signal["take_profit_1"] = tp

        # مستويات إضافية من ATIE إن وُجدت
        if atie_report and atie_report.get("enabled"):
            mgmt = atie_report.get("14_trade_management_plan") or {}
            if mgmt.get("take_profit_2") and not signal.get("take_profit_2"):
                signal["take_profit_2"] = mgmt["take_profit_2"]
            if mgmt.get("take_profit_3") and not signal.get("take_profit_3"):
                signal["take_profit_3"] = mgmt["take_profit_3"]

        rr = abs(tp - entry) / max(abs(entry - sl), 1e-9)
        signal["dynamic_levels"] = {
            "enabled": True,
            "entry": round(entry, 2),
            "atr": round(atr, 5),
            "atr_avg": round(atr_avg, 5),
            "sl_multiplier": sl_mult,
            "tp_multiplier": tp_mult,
            "risk_reward": round(rr, 2),
            "method": "atr_adaptive",
        }
    except Exception:  # noqa: BLE001
        pass

    return signal
