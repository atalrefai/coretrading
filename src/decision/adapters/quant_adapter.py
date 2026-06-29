"""quant_adapter — التحليل الكمّي."""

from __future__ import annotations

import time

from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.calibration_store import calibrate_with_store


def quant_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    quant = ctx.quant_report or {}
    if not quant.get("enabled"):
        return ExpertEvidence(engine_id="quant", enabled=False, quality=0.0)

    action = quant.get("quant_direction") or quant.get("signal_direction") or "HOLD"
    grade = quant.get("signal_quality", {}).get("grade", "")
    raw = 0.65 if grade in ("ممتازة", "جيدة") else 0.48
    raw = float(quant.get("direction_confidence", raw) or raw)
    calibrated = calibrate_with_store("quant", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    return ExpertEvidence(
        engine_id="quant",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{"source": "Quant", "reason": (quant.get("summary") or "")[:200], "weight": calibrated}],
        features={"monte_carlo": quant.get("monte_carlo"), "grade": grade},
        quality=0.8,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=action in ("BUY", "SELL", "HOLD"),
    )
