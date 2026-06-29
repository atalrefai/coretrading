"""
meta_decision_layer.py — الطبقة العليا: دمج الأدلة وإصدار القرار النهائي.
"""

from __future__ import annotations

from src.decision.confidence_fusion import fuse_bayesian
from src.decision.conflict_resolver import build_conflict_warnings, resolve_execution_mode
from src.decision.context_engine import build_context_snapshot, context_weight_multiplier
from src.decision.contracts import DecisionContext, ExpertEvidence, MetaDecision
from src.decision.decision_scorer import compute_decision_score
from src.decision.mtf_tiebreaker import apply_mtf_tiebreaker
from src.decision.reliability_engine import get_dynamic_weights, get_engine_reliability
from src.decision.risk_orchestrator import apply_staged_entry, fuse_sl_tp


def build_meta_decision_core(
    evidence: list[ExpertEvidence],
    ctx_snapshot,
    config: dict,
    risk_reward: float = 1.5,
    mtf_data=None,
    atie_report=None,
    row=None,
) -> MetaDecision:
    zcte = config.get("zcte", {})
    conflict_alpha = float(zcte.get("conflict_penalty_alpha", 0.35))

    engine_ids = [e.engine_id for e in evidence if e.enabled]
    context_mults = {eid: context_weight_multiplier(eid, ctx_snapshot, config) for eid in engine_ids}
    weights = get_dynamic_weights(
        engine_ids, ctx_snapshot.symbol, ctx_snapshot.timeframe, ctx_snapshot.regime, context_mults, config,
    )
    reliabilities = {
        eid: get_engine_reliability(eid, ctx_snapshot.symbol, ctx_snapshot.timeframe, ctx_snapshot.regime)
        for eid in engine_ids
    }

    fused = fuse_bayesian(evidence, weights, reliabilities, conflict_alpha=conflict_alpha)
    probs = apply_mtf_tiebreaker(fused["probabilities"], fused["conflict_index"], mtf_data, config)
    fused["probabilities"] = probs
    best = max(probs, key=probs.get)
    fused["best_action"] = best

    if probs.get(best, 0) < float(zcte.get("min_direction_prob", 0.42)):
        best = "HOLD"

    score = compute_decision_score(fused, evidence, reliabilities, ctx_snapshot, risk_reward)
    mode, lot_mult, final_action = resolve_execution_mode(
        score, fused["conflict_index"], best, ctx_snapshot, config,
    )

    staged = apply_staged_entry(mode, lot_mult, config)
    if staged.get("staged"):
        lot_mult = staged["immediate_mult"]

    action_for_levels = final_action if final_action != "WAIT" else best
    sl, tp, rr = fuse_sl_tp(evidence, atie_report, row, action_for_levels or "HOLD")

    warnings = build_conflict_warnings(fused["conflict_index"], evidence)
    if ctx_snapshot.mqs_score < 40:
        warnings.append({"level": "medium", "text": f"جودة سوق منخفضة MQS={ctx_snapshot.mqs_score:.0f}"})
    if mtf_data and fused["conflict_index"] >= float(zcte.get("mtf_tiebreaker_conflict", 0.45)):
        from src.decision.mtf_tiebreaker import mtf_direction
        mtf_act, _ = mtf_direction(mtf_data)
        warnings.append({"level": "info", "text": f"MTF tie-breaker: {mtf_act}"})

    audit = {
        "method": "zcte_meta_v1.1",
        "weights": weights,
        "reliabilities": reliabilities,
        "context_multipliers": context_mults,
        "fused": fused,
        "staged_entry": staged,
        "votes": [
            {
                "engine_id": e.engine_id,
                "action": e.action,
                "raw_confidence": e.raw_confidence,
                "calibrated_confidence": e.calibrated_confidence,
                "effective_weight": weights.get(e.engine_id, 0),
            }
            for e in evidence if e.enabled
        ],
    }

    return MetaDecision(
        action=final_action,
        decision_score=score,
        execution_mode=mode,
        position_size_multiplier=lot_mult,
        fused_probabilities=probs,
        fused_confidence=fused["confidence"],
        conflict_index=fused["conflict_index"],
        tp=tp,
        sl=sl,
        evidence=evidence,
        audit_trail=audit,
        warnings=warnings,
    )


def run_meta_layer(ctx: DecisionContext, evidence: list[ExpertEvidence]) -> MetaDecision:
    snapshot = ctx.snapshot
    ctx_snap = build_context_snapshot(
        snapshot=snapshot,
        condition=ctx.condition,
        session=ctx.session,
        symbol=ctx.symbol,
        timeframe=ctx.timeframe,
        news_context=ctx.news_context,
        anomaly_pause=ctx.anomaly_pause,
        row=ctx.row,
    )

    rr = 1.5
    atie = ctx.atie_report or {}
    ev_block = atie.get("20_expected_value") or {}
    if ev_block.get("risk_reward"):
        rr = float(ev_block["risk_reward"])

    mtf = ctx.mtf_data or getattr(snapshot, "mtf_data", None)

    return build_meta_decision_core(
        evidence, ctx_snap, ctx.config, risk_reward=rr,
        mtf_data=mtf, atie_report=atie, row=ctx.row,
    )
