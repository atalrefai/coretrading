"""
online_learner.py — تعلم ذاتي مستمر بعد كل صفقة مغلقة.
"""

from __future__ import annotations

from typing import Optional

from loguru import logger


def on_trade_closed(
    trade: dict,
    open_context: Optional[dict] = None,
    config: Optional[dict] = None,
) -> dict:
    """
    تحديث Reliability + معايرة الأوزان بعد إغلاق صفقة.
    """
    cfg = config or {}
    zcte = cfg.get("zcte", {})
    if not zcte.get("online_learning", True):
        return {"skipped": True}

    ctx = open_context or {}
    engine_votes = (
        ctx.get("engine_votes")
        or (ctx.get("signal_meta") or {}).get("engine_votes")
        or (trade.get("market_context") or {}).get("engine_votes")
        or []
    )
    if not engine_votes:
        zcte_meta = ctx.get("zcte") or trade.get("zcte") or {}
        audit = zcte_meta.get("audit_trail") or {}
        engine_votes = audit.get("votes", [])

    symbol = trade.get("symbol", "")
    timeframe = ctx.get("timeframe") or trade.get("timeframe", "")
    regime = ctx.get("market_condition", trade.get("market_condition", "ranging"))
    final_action = trade.get("signal", "HOLD")
    profit = float(trade.get("profit", trade.get("profit_money", 0)) or 0)
    outcome = "WIN" if profit > 0 else "LOSS"

    results = {}
    try:
        from src.decision.reliability_engine import record_engine_attribution, update_dynamic_base_weights, get_reliability_report
        record_engine_attribution(
            engine_votes, outcome, profit, symbol, timeframe, regime, final_action,
        )
        results["reliability"] = "updated"
        if zcte.get("dynamic_base_weights", True):
            perf = {eid: d["reliability"] for eid, d in get_reliability_report().get("engines", {}).items()}
            results["base_weights"] = update_dynamic_base_weights(cfg, perf)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"ZCTE reliability update: {e}")
        results["reliability"] = {"error": str(e)}

    try:
        _update_calibration_curves(engine_votes, outcome, final_action)
        results["calibration"] = "updated"
    except Exception as e:  # noqa: BLE001
        results["calibration"] = {"error": str(e)}

    return results


def _update_calibration_curves(
    votes: list[dict],
    outcome: str,
    final_action: str,
    ema: float = 0.05,
) -> None:
    """تعديل معايرة per-engine مع حفظ دائم."""
    from src.decision.calibration_store import update_engine_curve

    win = outcome == "WIN"
    for v in votes:
        eid = v.get("engine_id") or v.get("engine")
        if not eid:
            continue
        action = v.get("action", "HOLD")
        conf = float(v.get("calibrated_confidence", v.get("confidence", 0.5)) or 0.5)
        if action not in ("BUY", "SELL"):
            continue
        correct = win and action == final_action
        target = 1.0 if correct else 0.0
        error = target - conf
        update_engine_curve(eid, bias_delta=ema * error * 0.1)
        try:
            from src.decision.zcte_isotonic import record_sample
            record_sample(eid, conf, target)
        except Exception:  # noqa: BLE001
            pass
