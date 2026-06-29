"""
session_bias_expert.py — خبير plugin مثال: انحياز الجلسة (قابل للتفعيل من config).
"""

from __future__ import annotations

import time

from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.calibration_store import calibrate_with_store
from src.decision.evidence_normalizer import action_to_probabilities


def session_bias_expert(ctx: DecisionContext) -> ExpertEvidence:
    """انحياز بسيط حسب جلسة التداول من ATIE أو السياق."""
    t0 = time.time()
    atie = ctx.atie_report or {}
    session = atie.get("23_session") or {}
    rec = str(session.get("recommendation") or "").lower()
    score = float(session.get("session_score") or 0.5)

    if rec == "avoid":
        action = "HOLD"
        raw = 0.35
    elif rec in ("favorable", "good", "active") and score >= 0.55:
        llm = (ctx.llm_signal or {}).get("signal", "HOLD")
        action = llm if llm in ("BUY", "SELL") else "HOLD"
        raw = min(0.85, 0.45 + score * 0.4)
    else:
        action = "HOLD"
        raw = 0.4

    calibrated = calibrate_with_store("session_bias", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    return ExpertEvidence(
        engine_id="session_bias",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{"source": "SessionBias", "reason": f"جلسة: {rec or 'neutral'}", "weight": calibrated}],
        quality=0.65 if action != "HOLD" else 0.4,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=action != "HOLD",
    )
