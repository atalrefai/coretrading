"""analyze_adapter — محرك Analyze (LLM)."""

from __future__ import annotations

import time

from src.decision.calibration_store import calibrate_with_store
from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.evidence_normalizer import action_to_probabilities, norm_confidence


def analyze_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    sig = ctx.llm_signal or {}
    action = sig.get("signal", "HOLD")
    raw = float(sig.get("confidence", 5))
    raw_n = norm_confidence(raw, scale_0_10=True)
    calibrated = calibrate_with_store("analyze", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated, scale_0_10=False)

    return ExpertEvidence(
        engine_id="analyze",
        action=action,
        raw_confidence=round(raw_n, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{
            "source": "Analyze",
            "reason": (sig.get("reason") or "")[:200],
            "weight": calibrated,
        }],
        features={"ensemble_votes": sig.get("ensemble_votes")},
        quality=0.9 if action in ("BUY", "SELL") else 0.6,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=True,
    )
