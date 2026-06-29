"""
confidence_fusion.py — دمج الثقة والأدلة بمعادلة Bayesian Log-Odds.
"""

from __future__ import annotations

import math
from typing import Any

from src.decision.contracts import ExpertEvidence
from src.decision.evidence_normalizer import log_odds_ratio


def fuse_bayesian(
    evidence: list[ExpertEvidence],
    weights: dict[str, float],
    reliabilities: dict[str, float],
    conflict_alpha: float = 0.35,
) -> dict[str, Any]:
    """
    دمج log-odds مرجّح → توزيع احتمالي نهائي + ثقة مدمجة.
    """
    if not evidence:
        return {
            "probabilities": {"BUY": 0.0, "SELL": 0.0, "HOLD": 1.0},
            "confidence": 0.0,
            "conflict_index": 0.0,
            "log_odds": 0.0,
        }

    active = [e for e in evidence if e.enabled and e.action in ("BUY", "SELL", "HOLD")]
    if not active:
        return {
            "probabilities": {"BUY": 0.0, "SELL": 0.0, "HOLD": 1.0},
            "confidence": 0.0,
            "conflict_index": 0.0,
            "log_odds": 0.0,
        }

    log_odds_sum = 0.0
    weight_sum = 0.0
    combined = {"BUY": 0.0, "SELL": 0.0, "HOLD": 0.0}

    for ev in active:
        w = float(weights.get(ev.engine_id, 0.1))
        r = float(reliabilities.get(ev.engine_id, 0.55))
        eff = w * r * max(0.3, ev.quality)
        weight_sum += eff

        for act, p in ev.probabilities.items():
            combined[act] = combined.get(act, 0.0) + eff * p

        if ev.action in ("BUY", "SELL"):
            log_odds_sum += eff * log_odds_ratio(ev.probabilities)

    if weight_sum > 0:
        for act in combined:
            combined[act] /= weight_sum

    total = sum(combined.values()) or 1.0
    combined = {k: v / total for k, v in combined.items()}

    # conflict: انقسام BUY vs SELL بين المحركات النشطة
    buy_v = sum(1 for e in active if e.action == "BUY")
    sell_v = sum(1 for e in active if e.action == "SELL")
    directional = buy_v + sell_v
    conflict_index = 0.0
    if directional > 0 and buy_v > 0 and sell_v > 0:
        minority = min(buy_v, sell_v)
        conflict_index = minority / directional

    best = max(combined, key=combined.get)
    raw_conf = combined[best]
    fused_conf = raw_conf * (1.0 - conflict_alpha * conflict_index)

    log_odds = log_odds_sum / weight_sum if weight_sum > 0 else 0.0

    return {
        "probabilities": {k: round(v, 4) for k, v in combined.items()},
        "confidence": round(fused_conf, 4),
        "conflict_index": round(conflict_index, 4),
        "log_odds": round(log_odds, 4),
        "best_action": best,
    }
