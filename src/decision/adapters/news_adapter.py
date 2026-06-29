"""news_adapter — سياق الأخبار (محرك اختياري)."""

from __future__ import annotations

import time

from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.evidence_normalizer import action_to_probabilities
from src.decision.calibration_store import calibrate_with_store


def news_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    news = ctx.news_context or {}
    if not news:
        return ExpertEvidence(engine_id="news", enabled=False, quality=0.0)

    direction = news.get("direction")
    raw = float(news.get("confidence", 0) or 0)
    if raw > 10:
        raw /= 10
    if direction == "UP":
        action = "BUY"
    elif direction == "DOWN":
        action = "SELL"
    else:
        action = "HOLD"

    calibrated = calibrate_with_store("news", max(raw, 0.4) if action != "HOLD" else 0.35, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    return ExpertEvidence(
        engine_id="news",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{"source": "News", "reason": (news.get("summary") or "")[:200], "weight": calibrated}],
        features={"direction_label": news.get("direction_label")},
        quality=0.7 if raw >= 0.5 else 0.5,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=action != "HOLD" or raw > 0,
    )
