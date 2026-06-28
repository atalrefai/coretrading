"""اختبارات طبقة القرار ودمج الإشارات."""

from src.decision_engine import (
    apply_stability_filter,
    collect_votes,
    compute_market_quality_score,
    fuse_probabilistic,
    resolve_conflict_direction,
)
from src.signal_fusion import fuse_signals
from src.decision_mediator import mediate_decision


def test_fuse_probabilistic_weighted():
    votes = [
        {"source": "llm", "weight": 0.25, "probs": {"BUY": 0.7, "SELL": 0.1, "HOLD": 0.2}, "action": "BUY"},
        {"source": "atie", "weight": 0.30, "probs": {"BUY": 0.6, "SELL": 0.2, "HOLD": 0.2}, "action": "BUY"},
    ]
    fused = fuse_probabilistic(votes)
    assert fused["action"] == "BUY"
    assert fused["confidence"] > 0.5


def test_resolve_conflict_uses_probabilistic():
    signal = {"signal": "BUY", "atie_conflict": True, "confidence": 7, "reason": "test"}
    votes = [
        {"source": "llm", "weight": 0.25, "probs": {"BUY": 0.3, "SELL": 0.6, "HOLD": 0.1}, "action": "SELL"},
        {"source": "atie", "weight": 0.30, "probs": {"BUY": 0.2, "SELL": 0.65, "HOLD": 0.15}, "action": "SELL"},
    ]
    config = {"decision_engine": {"probabilistic_conflict_resolution": True}}
    out = resolve_conflict_direction(signal, votes, config)
    assert out["signal"] == "SELL"
    assert out.get("probabilistic_resolution") is True


def test_stability_filter_blocks_quick_flip():
    signal = {"signal": "SELL", "confidence": 8, "reason": "flip"}
    config = {"decision_engine": {"stability_enabled": True, "direction_change_threshold": 0.2}}
    probs = {"probabilities": {"BUY": 0.2, "SELL": 0.35, "HOLD": 0.45}}
    # simulate previous BUY in last_analyze — use monkeypatch
    import src.decision_engine as de
    original = de._load_previous_signal
    de._load_previous_signal = lambda: {"signal": "BUY", "confidence": 7}
    try:
        out = apply_stability_filter(signal, config, probs)
        assert out["signal"] in ("BUY", "HOLD")
        assert out.get("stability_hold") is True
    finally:
        de._load_previous_signal = original


def test_vision_override_requires_min_confidence():
    base = {"signal": "BUY", "confidence": 8, "fusion": {"factors": []}}
    vision = {
        "enabled": True,
        "signal": "SELL",
        "confidence": 0.65,
        "autonomous_override": True,
        "reason": "weak override",
    }
    out = mediate_decision(base, vision_signal=vision, config={"decision_engine": {"vision_override_min_conf": 0.72}})
    assert out["signal"] == "BUY"
    assert out.get("mediator_method") != "vision_override"


def test_vision_override_applies_above_threshold():
    base = {"signal": "BUY", "confidence": 8, "fusion": {"factors": []}}
    vision = {
        "enabled": True,
        "signal": "SELL",
        "confidence": 0.8,
        "autonomous_override": True,
        "reason": "strong override",
    }
    out = mediate_decision(base, vision_signal=vision, config={"decision_engine": {"vision_override_min_conf": 0.72}})
    assert out["signal"] == "SELL"
    assert out.get("mediator_method") == "vision_override"


def test_collect_votes_includes_sources():
    llm = {"signal": "BUY", "confidence": 8}
    atie = {
        "enabled": True,
        "12_trading_decision": {"action": "HOLD"},
        "10_confidence_score": {"overall": 0.55},
    }
    votes = collect_votes(llm, atie)
    sources = {v["source"] for v in votes}
    assert "llm" in sources
    assert "atie" in sources


def test_market_quality_score_penalizes_volatile():
    class Snap:
        quality_ok = True
        condition = "volatile"
        tick = {"bid": 1.0, "ask": 1.1}

    mqs = compute_market_quality_score(Snap(), None, Snap.tick)
    assert mqs["score"] < 70
