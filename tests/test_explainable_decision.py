"""اختبارات شجرة تفسير القرار."""

from types import SimpleNamespace

from src.explainable_decision import build_explainable_tree


def test_build_explainable_tree_basic():
    signal = {
        "signal": "BUY",
        "confidence": 7,
        "adjusted_confidence": 7.5,
        "dynamic_levels": {"enabled": True, "risk_reward": 2.0, "sl_multiplier": 1.5, "tp_multiplier": 3.0},
    }
    votes = [
        {"source": "llm", "action": "BUY", "weight": 0.25},
        {"source": "atie", "action": "BUY", "weight": 0.30},
    ]
    decision_meta = {
        "market_quality": {"enabled": True, "score": 72, "grade": "B", "factors": ["اتجاه واضح"]},
        "market_regime": {"ar": "اتجاه صاعد"},
        "confidence_breakdown": {"probabilities": {"BUY": 0.65, "SELL": 0.1, "HOLD": 0.25}},
        "pre_trade_warnings": [],
        "decision_delta": {},
    }
    snapshot = SimpleNamespace(condition="trending_up")

    tree = build_explainable_tree(signal, votes, decision_meta, snapshot)
    assert tree["enabled"] is True
    assert tree["headline"]
    assert any(n["id"] == "root" for n in tree["nodes"])
    assert any(n["id"] == "vote_llm" and n["agrees"] for n in tree["nodes"])
    assert any(n["id"] == "levels" for n in tree["nodes"])
    assert any("BUY" in line for line in tree["summary_lines"])


def test_explain_tree_shows_conflict():
    signal = {"signal": "SELL", "confidence": 6, "atie_conflict": True}
    votes = [
        {"source": "llm", "action": "BUY", "weight": 0.25},
        {"source": "atie", "action": "SELL", "weight": 0.30},
    ]
    decision_meta = {"market_quality": {}, "market_regime": {}, "pre_trade_warnings": [], "decision_delta": {}}
    tree = build_explainable_tree(signal, votes, decision_meta, None)
    joined = " ".join(tree["summary_lines"])
    assert "تعارض" in joined or "LLM" in joined
