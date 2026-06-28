"""Unit tests for ATIE decision engine (direction-aware scoring)."""

import pytest

from src.atie_decision import (
    build_layer_breakdown,
    directional_prob_score,
    fuse_llm_atie_signals,
    mtf_layer_score,
    pattern_layer_score,
    score_layers,
    score_to_signal,
    statistical_layer_score,
)


def test_directional_prob_bearish_continuation():
    # احتمال حدث بيع 80% → score 0.2 (بيع قوي على مقياس 0–1)
    assert directional_prob_score(0.8, "SELL") == pytest.approx(0.2)
    assert directional_prob_score(0.8, "BUY") == pytest.approx(0.8)


def test_statistical_layer_bearish_trend():
    statistical = {
        "_trend": -1,
        "trend_continuation_probability": 0.85,
        "reversal_probability": 0.2,
    }
    score = statistical_layer_score(statistical)
    assert score < 0.5, "اتجاه هابط + استمرار عالٍ يجب أن يُنتج score بيع"


def test_statistical_layer_bullish_trend():
    statistical = {
        "_trend": 1,
        "trend_continuation_probability": 0.85,
        "reversal_probability": 0.2,
    }
    score = statistical_layer_score(statistical)
    assert score > 0.5


def test_pattern_layer_sell_direction():
    patterns = {
        "discovered_patterns": [
            {"success_rate": 0.8, "direction": "SELL"},
        ]
    }
    assert pattern_layer_score(patterns) == pytest.approx(0.2)


def test_pattern_layer_buy_direction():
    patterns = {
        "discovered_patterns": [
            {"success_rate": 0.75, "direction": "BUY"},
        ]
    }
    assert pattern_layer_score(patterns) == pytest.approx(0.75)


def test_mtf_layer_directional():
    mtf = {
        "available": True,
        "bias": "SELL",
        "signal_alignment": 0.8,
        "confluence_score": 75,
    }
    assert mtf_layer_score(mtf) < 0.5


def test_score_to_signal_thresholds():
    assert score_to_signal(0.65) == "BUY"
    assert score_to_signal(0.35) == "SELL"
    assert score_to_signal(0.5) == "HOLD"


def test_build_layer_breakdown_has_contributions():
    scores = {
        "candlestick": 0.8,
        "statistical": 0.3,
        "behavioral": 0.5,
        "structural": 0.7,
        "mtf": 0.6,
        "patterns": 0.5,
        "knowledge": 0.5,
    }
    weights = {k: 0.14 for k in scores}
    rows = build_layer_breakdown(scores, weights)
    assert len(rows) == 7
    assert all("contribution_pct" in r for r in rows)


def test_fuse_agreement_boosts_once():
    llm = {"signal": "BUY", "confidence": 7}
    atie = {
        "enabled": True,
        "12_trading_decision": {"action": "BUY"},
        "10_confidence_score": {"overall": 0.7},
        "15_reasons_behind_decision": [{"reason": "test"}],
    }
    fused = fuse_llm_atie_signals(llm, atie)
    assert fused["signal"] == "BUY"
    assert fused.get("atie_boost") is True
    assert fused["confidence"] > 7


def test_fuse_atie_override_on_hold():
    llm = {"signal": "HOLD", "confidence": 5}
    atie = {
        "enabled": True,
        "12_trading_decision": {"action": "SELL"},
        "10_confidence_score": {"overall": 0.65},
        "15_reasons_behind_decision": [{"reason": "هيكل هابط"}],
    }
    fused = fuse_llm_atie_signals(llm, atie, min_atie_confidence=0.55)
    assert fused["signal"] == "SELL"
    assert fused.get("atie_override") is True


def test_score_layers_integration():
    candle = {"bias": "BUY"}
    statistical = {"_trend": 1, "trend_continuation_probability": 0.7, "reversal_probability": 0.25}
    behavioral = {"bias": "NEUTRAL"}
    structural = {"bias": "BUY"}
    mtf = {"available": True, "bias": "BUY", "signal_alignment": 0.75}
    patterns = {"discovered_patterns": [{"success_rate": 0.6, "direction": "BUY"}]}
    scores = score_layers(candle, statistical, behavioral, structural, mtf, patterns, {})
    composite = sum(scores.values()) / len(scores)
    assert composite > 0.55
