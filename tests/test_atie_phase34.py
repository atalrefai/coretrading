"""اختبارات المرحلة 3–4: جلسة ATIE، Kelly، backtest، تعلّم الصفقات."""

from __future__ import annotations

import pandas as pd
import pytest

from src.adaptive_knowledge import AdaptiveKnowledgeStore
from src.atie_decision import spread_cost_in_r_units, compute_expected_value
from src.atie_session import analyze_session, _session_score
from src.risk_manager import RiskConfig, RiskManager


def test_spread_cost_in_r_units():
    cost = spread_cost_in_r_units(spread=0.5, entry=2000.0, stop_loss=1990.0)
    assert cost == pytest.approx(0.05, rel=1e-3)


def test_ev_with_spread_reduces_edge():
    base = compute_expected_value(0.6, 2.0, spread_cost_pct=0.0)
    with_spread = compute_expected_value(0.6, 2.0, spread_cost_pct=0.1)
    assert with_spread["expected_value_r"] < base["expected_value_r"]


def test_session_analysis_structure():
    df = pd.DataFrame({
        "close": [100.0] * 25,
        "volume": [1000 + i * 10 for i in range(25)],
    })
    row = df.iloc[-1]
    out = analyze_session(df, row, config={"upgrades": {"session_filter": True}})
    assert out["available"] is True
    assert "session_score" in out
    assert out["recommendation"] in ("trade", "caution", "avoid")


def test_session_score_overlap_highest():
    score = _session_score("London-NewYork Overlap (BEST)", True, 1.3)
    off = _session_score("Off-Hours (Avoid)", False, 0.5)
    assert score > off


def test_kelly_risk_resolution():
    rm = RiskManager(RiskConfig(kelly_sizing_enabled=True, kelly_max_risk_pct=1.5, max_risk_per_trade=2.0))
    signal = {
        "_atie_report": {
            "20_expected_value": {"recommended_risk_pct": 0.8},
        },
    }
    resolved = rm.resolve_risk_percent(signal, default_risk=0.5)
    assert resolved == 0.8


def test_kelly_disabled_uses_default():
    rm = RiskManager(RiskConfig(kelly_sizing_enabled=False, max_risk_per_trade=2.0))
    signal = {"_atie_report": {"20_expected_value": {"recommended_risk_pct": 1.2}}}
    assert rm.resolve_risk_percent(signal, 0.5) == 0.5


def test_learn_from_trade_sl_outcome(tmp_path):
    store = AdaptiveKnowledgeStore(config={"storage_path": str(tmp_path / "k.json")})
    pred_id = store.record_prediction({
        "signal": "BUY",
        "confidence": 0.7,
        "price": 100.0,
        "layers_used": ["statistical"],
    })
    result = store.learn_from_trade({
        "signal": "BUY",
        "profit": -50,
        "entry_price": 100.0,
        "exit_price": 98.0,
        "stop_loss": 98.0,
        "close_reason": "sl",
        "prediction_id": pred_id,
    })
    assert result["outcome_type"] == "stop_loss_hit"
    assert result["is_win"] is False
    assert result["prediction_resolved"] is True


def test_atie_backtester_simulate_trade():
    from src.atie_backtester import ATIEBacktester

    bt = ATIEBacktester({"trading": {"symbol": "XAUUSD", "timeframe": "H1"}, "backtesting": {}})
    df = pd.DataFrame({
        "open": [100, 101, 102],
        "high": [101, 103, 104],
        "low": [99, 100, 101],
        "close": [100.5, 102, 103],
    })
    res = bt._simulate_trade(df, 0, "BUY", 100.0, 99.0, 103.0, 1000.0)
    assert res["result"] in ("win", "loss")
