"""atie_adapter — محرك ATIE."""

from __future__ import annotations

import time

from src.decision.calibration_store import calibrate_with_store
from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.evidence_normalizer import action_to_probabilities


def atie_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    report = ctx.atie_report or {}
    if not report.get("enabled"):
        return ExpertEvidence(engine_id="atie", enabled=False, quality=0.0)

    action = report.get("12_trading_decision", {}).get("action", "HOLD")
    raw = float(report.get("10_confidence_score", {}).get("overall", 0) or 0)
    calibrated = calibrate_with_store("atie", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated)
    reasons = []
    for r in (report.get("15_reasons_behind_decision") or [])[:3]:
        reasons.append({
            "source": f"ATIE: {r.get('source', '')}",
            "reason": r.get("reason", "")[:120],
            "weight": float(r.get("weight", 0.1)),
        })

    tm = report.get("14_trade_management_plan") or {}
    features = {
        "tp": tm.get("take_profit_1") or tm.get("take_profit"),
        "sl": tm.get("stop_loss"),
        "primary_scenario": report.get("12_trading_decision", {}).get("primary_scenario"),
        "layer_scores": report.get("layer_scores", {}),
    }

    return ExpertEvidence(
        engine_id="atie",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=reasons,
        features=features,
        quality=0.95,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=True,
    )
