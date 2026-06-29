"""اختبارات تكامل ZCTE."""

import pytest

from src.decision.decision_brief import build_decision_brief
from src.decision.contracts import ExpertEvidence, MetaDecision
from src.decision.evidence_normalizer import action_to_probabilities
from src.decision.adapters.analyze_adapter import analyze_expert
from src.decision.contracts import DecisionContext
from src.decision.calibration_store import calibrate_with_store, update_engine_curve, load_calibration_store


def _meta(action="BUY", score=76, conflict=0.35):
    ev = ExpertEvidence(
        engine_id="analyze", action=action, raw_confidence=0.7, calibrated_confidence=0.68,
        probabilities=action_to_probabilities(action, 0.68), enabled=True,
        reasons=[{"source": "Analyze", "reason": "test", "weight": 0.7}],
    )
    return MetaDecision(
        action=action,
        decision_score=score,
        execution_mode="REDUCED",
        position_size_multiplier=0.6,
        fused_probabilities={"BUY": 0.65, "SELL": 0.2, "HOLD": 0.15},
        fused_confidence=0.65,
        conflict_index=conflict,
        evidence=[ev],
        audit_trail={
            "weights": {"analyze": 0.3},
            "reliabilities": {"analyze": 0.6},
            "fused": {"probabilities": {"BUY": 0.65}, "best_action": action, "conflict_index": conflict},
            "votes": [{"engine_id": "analyze", "action": action, "calibrated_confidence": 0.68, "effective_weight": 0.3}],
        },
    )


def test_decision_brief_structure():
    brief = build_decision_brief(_meta(), {})
    assert brief["decision_score"] == 76
    assert brief["execution_mode"] == "REDUCED"
    assert len(brief["engines"]) >= 1
    assert len(brief["rationale"]) >= 1
    assert len(brief["axes"]) == 4


def test_analyze_adapter_normalizes_0_10():
    ctx = DecisionContext(
        llm_signal={"signal": "BUY", "confidence": 8.5, "reason": "test"},
        config={"zcte": {}},
    )
    ev = analyze_expert(ctx)
    assert ev.raw_confidence <= 1.0
    assert ev.calibrated_confidence <= 1.0
    assert ev.action == "BUY"


def test_calibration_store_persist(tmp_path, monkeypatch):
    from src.decision import calibration_store as cs
    monkeypatch.setattr(cs, "CALIBRATION_PATH", tmp_path / "cal.json")
    update_engine_curve("analyze", bias_delta=0.05)
    store = load_calibration_store()
    assert store["engines"]["analyze"]["bias"] == pytest.approx(0.05, abs=0.01)
