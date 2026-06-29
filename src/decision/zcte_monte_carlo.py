"""
zcte_monte_carlo.py — محاكاة Monte Carlo مبسطة لـ Decision Score.
"""

from __future__ import annotations

import random
from typing import Any


def simulate_decision_scores(
    brief: dict,
    n: int = 500,
    noise: float = 0.08,
) -> dict[str, Any]:
    """
    يحاكي توزيع Score عند تذبذب ثقة المحركات.
    """
    base = int(brief.get("decision_score", 50))
    conflict = float(brief.get("conflict_index", 0.3))
    samples = []
    for _ in range(n):
        jitter = random.gauss(0, noise * 100)
        adj = base + jitter - conflict * random.uniform(0, 15)
        samples.append(max(0, min(100, int(adj))))

    samples.sort()
    p10 = samples[int(n * 0.1)]
    p50 = samples[int(n * 0.5)]
    p90 = samples[int(n * 0.9)]
    trade_rate = sum(1 for s in samples if s >= 60) / n

    return {
        "enabled": True,
        "samples": n,
        "base_score": base,
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "estimated_trade_rate": round(trade_rate, 3),
        "interpretation": (
            f"في {trade_rate:.0%} من السيناريوهات Score ≥ 60 "
            f"(وسيط {p50}, مدى {p10}-{p90})"
        ),
    }
