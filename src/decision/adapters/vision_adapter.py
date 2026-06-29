"""vision_adapter — محرك Chart Vision."""

from __future__ import annotations

import time

from src.decision.calibration_store import calibrate_with_store
from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.evidence_normalizer import action_to_probabilities


def vision_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    vis = ctx.vision_signal or {}
    if not vis.get("enabled"):
        return ExpertEvidence(engine_id="vision", enabled=False, quality=0.0)

    action = vis.get("signal", "HOLD")
    raw = float(vis.get("confidence", 0) or 0)
    calibrated = calibrate_with_store("vision", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    patterns = vis.get("patterns_detected") or vis.get("indicators_summary") or []
    return ExpertEvidence(
        engine_id="vision",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{
            "source": "Chart Vision",
            "reason": vis.get("summary", vis.get("reason", ""))[:200],
            "weight": calibrated,
        }],
        features={
            "patterns": patterns[:5] if isinstance(patterns, list) else [],
            "breakout": vis.get("breakout"),
            "trend": vis.get("trend"),
            "momentum": vis.get("momentum"),
        },
        quality=0.88 if not vis.get("anomaly_blocked") else 0.3,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=True,
    )
