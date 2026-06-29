"""ml_adapter — محرك Machine Learning."""

from __future__ import annotations

import time

from src.decision.calibration_store import calibrate_with_store
from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.evidence_normalizer import action_to_probabilities


def ml_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    ml = ctx.ml_signal or {}
    if not ml.get("enabled") or ml.get("signal") not in ("BUY", "SELL", "HOLD"):
        return ExpertEvidence(engine_id="ml", enabled=False, quality=0.0)

    action = ml.get("signal", "HOLD")
    raw = float(ml.get("confidence", ml.get("probability", 0)) or 0)
    calibrated = calibrate_with_store("ml", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    return ExpertEvidence(
        engine_id="ml",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{"source": "ML", "reason": (ml.get("reason") or "")[:120], "weight": calibrated}],
        features={"model": ml.get("model"), "probability": ml.get("probability")},
        quality=0.85,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=True,
    )
