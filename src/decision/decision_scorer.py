"""
decision_scorer.py — Decision Score 0–100 من محاور متعددة.
"""

from __future__ import annotations

from src.decision.contracts import ContextSnapshot, ExpertEvidence


def compute_decision_score(
    fused: dict,
    evidence: list[ExpertEvidence],
    reliabilities: dict[str, float],
    ctx: ContextSnapshot,
    risk_reward: float = 1.5,
) -> int:
    probs = fused.get("probabilities", {})
    best = fused.get("best_action", "HOLD")
    conflict = float(fused.get("conflict_index", 0))
    fused_conf = float(fused.get("confidence", 0))

    p_best = float(probs.get(best, 0))
    p_opp = float(probs.get("SELL" if best == "BUY" else "BUY", 0))
    direction_quality = max(0.0, min(1.0, p_best - p_opp))

    agreement = 1.0 - conflict
    signal_strength = fused_conf
    data_quality = ctx.mqs_score / 100.0

    supporters = [e for e in evidence if e.enabled and e.action == best]
    if supporters:
        rel_avg = sum(reliabilities.get(e.engine_id, 0.55) for e in supporters) / len(supporters)
    else:
        rel_avg = 0.5

    regime_fit = _regime_fit(evidence, ctx, best)
    rr_norm = min(1.0, risk_reward / 3.0) if risk_reward > 0 else 0.5
    risk_gate = 1.0 if ctx.mqs_score >= 35 and not ctx.anomaly_pause else 0.3

    score = (
        0.20 * direction_quality
        + 0.15 * agreement
        + 0.15 * signal_strength
        + 0.10 * data_quality
        + 0.15 * rel_avg
        + 0.10 * regime_fit
        + 0.10 * rr_norm
        + 0.05 * risk_gate
    ) * 100

    return int(max(0, min(100, round(score))))


def _regime_fit(evidence: list[ExpertEvidence], ctx: ContextSnapshot, best: str) -> float:
    """هل المحركات القوية في هذا النظام متفقة مع الاتجاه؟"""
    from src.decision.context_engine import REGIME_MULTIPLIERS
    regime_mult = REGIME_MULTIPLIERS.get(ctx.regime, {})
    weighted_agree = 0.0
    weighted_total = 0.0
    for ev in evidence:
        if not ev.enabled or ev.action not in ("BUY", "SELL"):
            continue
        w = regime_mult.get(ev.engine_id, 1.0)
        weighted_total += w
        if ev.action == best:
            weighted_agree += w
    if weighted_total <= 0:
        return 0.5
    return weighted_agree / weighted_total
