"""Tests for ATIE Phase 2: calibration, EV, mediator."""

import pytest

from src.atie_calibration import (
    calibrate_confidence,
    compute_brier_score,
    detect_concept_drift,
    record_calibration_sample,
)
from src.atie_decision import compute_expected_value, dedupe_layer_scores, kelly_fraction
from src.decision_mediator import mediate_decision


def test_ev_positive_edge():
    ev = compute_expected_value(0.6, 2.0)
    assert ev["positive_edge"] is True
    assert ev["expected_value_r"] > 0


def test_kelly_capped():
    k = kelly_fraction(0.6, 2.0, fraction_cap=0.25)
    assert k["full_kelly"] <= 0.25


def test_dedupe_reduces_behavioral():
    scores = {"statistical": 0.75, "behavioral": 0.72, "candlestick": 0.5, "patterns": 0.5,
              "structural": 0.5, "mtf": 0.5, "knowledge": 0.5}
    out = dedupe_layer_scores(scores)
    assert out["behavioral"] < scores["behavioral"]


def test_calibration_adjusts_after_samples():
    data = {}
    for _ in range(10):
        record_calibration_sample(data, 0.7, False)
    cal = calibrate_confidence(data, 0.7, min_samples=8)
    assert cal["calibrated_available"] is True
    assert cal["calibrated"] < 0.7


def test_brier_score():
    hist = [{"confidence": 0.8, "correct": True}, {"confidence": 0.8, "correct": False}] * 5
    assert compute_brier_score(hist) is not None


def test_concept_drift_detection():
    data = {"calibration_history": [{"correct": True}] * 30 + [{"correct": False}] * 30}
    drift = detect_concept_drift(data, window=30, threshold=0.15)
    assert drift["detected"] is True


def test_mediator_unified_vote():
    llm = {"signal": "BUY", "confidence": 7}
    atie = {
        "enabled": True,
        "12_trading_decision": {"action": "BUY"},
        "10_confidence_score": {"overall": 0.7},
        "15_reasons_behind_decision": [{"reason": "x"}],
    }
    fused = mediate_decision(llm, atie_report=atie)
    assert fused["signal"] == "BUY"
    assert fused.get("22_mediator_audit")


def test_mediator_conflict_reduces_confidence():
    llm = {"signal": "BUY", "confidence": 8}
    atie = {
        "enabled": True,
        "12_trading_decision": {"action": "SELL"},
        "10_confidence_score": {"overall": 0.7},
        "15_reasons_behind_decision": [{"reason": "x"}],
    }
    ml = {"enabled": True, "signal": "SELL", "confidence": 0.8}
    fused = mediate_decision(llm, atie_report=atie, ml_signal=ml)
    assert fused.get("22_mediator_audit", {}).get("conflicts")
