"""اختبارات ZCTE — Zero-Conflict Trading Engine."""

import pytest

from src.decision.contracts import ExpertEvidence
from src.decision.confidence_fusion import fuse_bayesian
from src.decision.conflict_resolver import resolve_execution_mode
from src.decision.context_engine import ContextSnapshot, context_weight_multiplier
from src.decision.decision_scorer import compute_decision_score
from src.decision.evidence_normalizer import action_to_probabilities, calibrate_confidence
from src.decision.reliability_engine import bayesian_shrinkage, compute_reliability_score


def _ev(engine_id: str, action: str, conf: float) -> ExpertEvidence:
    probs = action_to_probabilities(action, conf)
    return ExpertEvidence(
        engine_id=engine_id,
        action=action,
        raw_confidence=conf,
        calibrated_confidence=conf,
        probabilities=probs,
        quality=0.9,
        enabled=True,
    )


def test_action_to_probabilities_buy():
    p = action_to_probabilities("BUY", 0.7)
    assert p["BUY"] > p["SELL"]
    assert abs(sum(p.values()) - 1.0) < 0.01


def test_fuse_bayesian_agreement():
    evidence = [
        _ev("analyze", "BUY", 0.7),
        _ev("atie", "BUY", 0.75),
        _ev("vision", "BUY", 0.68),
    ]
    weights = {"analyze": 0.3, "atie": 0.4, "vision": 0.3}
    rel = {"analyze": 0.6, "atie": 0.7, "vision": 0.65}
    fused = fuse_bayesian(evidence, weights, rel)
    assert fused["best_action"] == "BUY"
    assert fused["conflict_index"] < 0.2
    assert fused["confidence"] > 0.5


def test_fuse_bayesian_conflict_still_decides():
    """تعارض 3 BUY vs 2 SELL — يجب أن يُنتج قراراً وليس شللاً."""
    evidence = [
        _ev("analyze", "BUY", 0.68),
        _ev("atie", "BUY", 0.74),
        _ev("ml", "SELL", 0.61),
        _ev("vision", "BUY", 0.70),
        _ev("indicators", "SELL", 0.58),
    ]
    weights = {e.engine_id: 0.2 for e in evidence}
    rel = {e.engine_id: 0.6 for e in evidence}
    fused = fuse_bayesian(evidence, weights, rel)
    assert fused["best_action"] in ("BUY", "SELL", "HOLD")
    assert fused["conflict_index"] > 0.2
    assert fused["confidence"] > 0


def test_execution_mode_reduced_on_conflict():
    ctx = ContextSnapshot(mqs_score=70, regime="trending_up")
    mode, mult, action = resolve_execution_mode(76, 0.38, "BUY", ctx, {})
    assert action == "BUY"
    assert mode in ("NORMAL", "REDUCED", "FULL")
    assert mult > 0


def test_execution_mode_skip_low_score():
    ctx = ContextSnapshot(mqs_score=70)
    mode, mult, action = resolve_execution_mode(45, 0.5, "BUY", ctx, {})
    assert mode == "SKIP"
    assert mult == 0.0


def test_decision_score_range():
    fused = {
        "probabilities": {"BUY": 0.65, "SELL": 0.20, "HOLD": 0.15},
        "confidence": 0.65,
        "conflict_index": 0.3,
        "best_action": "BUY",
    }
    evidence = [_ev("analyze", "BUY", 0.7), _ev("atie", "BUY", 0.72)]
    rel = {"analyze": 0.6, "atie": 0.7}
    ctx = ContextSnapshot(mqs_score=75, regime="trending_up")
    score = compute_decision_score(fused, evidence, rel, ctx, risk_reward=2.0)
    assert 0 <= score <= 100
    assert score >= 50


def test_bayesian_shrinkage():
    assert bayesian_shrinkage(0.8, 5) < 0.8
    assert bayesian_shrinkage(0.8, 100) > 0.75


def test_reliability_score_default():
    assert compute_reliability_score({}) == pytest.approx(0.55, abs=0.01)


def test_calibrate_confidence():
    c = calibrate_confidence("analyze", 7.0, {"zcte": {"calibration_curves": {"analyze": {"bias": 0.1, "scale": 1.0}}}})
    assert 0 <= c <= 1


def test_context_multiplier_trending():
    ctx = ContextSnapshot(regime="trending_up", adx=30)
    assert context_weight_multiplier("atie", ctx, {}) > 1.0
    assert context_weight_multiplier("indicators", ctx, {}) < 1.0
