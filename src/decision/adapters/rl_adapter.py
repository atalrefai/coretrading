"""rl_adapter — محرك التعلم المعزز."""

from __future__ import annotations

import time

from src.decision.calibration_store import calibrate_with_store
from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.evidence_normalizer import action_to_probabilities


def rl_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    rl = ctx.rl_signal or {}
    if not rl.get("enabled") or rl.get("signal") not in ("BUY", "SELL", "HOLD"):
        return ExpertEvidence(engine_id="rl", enabled=False, quality=0.0)

    action = rl.get("signal", "HOLD")
    raw = float(rl.get("confidence", 0) or 0)
    calibrated = calibrate_with_store("rl", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    return ExpertEvidence(
        engine_id="rl",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{"source": "RL", "reason": (rl.get("reason") or "إشارة RL")[:120], "weight": calibrated}],
        features={"agent": rl.get("agent")},
        quality=0.75,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=True,
    )
