"""اختبارات مستويات SL/TP الديناميكية."""

from types import SimpleNamespace

import pandas as pd

from src.dynamic_levels import enrich_signal_levels


def _snapshot(close=2350.0, atr=10.0):
    df = pd.DataFrame({"close": [close] * 60, "ATR": [atr] * 60})
    row = df.iloc[-1].copy()
    row["close"] = close
    row["ATR"] = atr
    return SimpleNamespace(df=df, row=row)


def test_enrich_signal_levels_buy():
    signal = {"signal": "BUY", "confidence": 8}
    config = {"decision_engine": {"dynamic_levels_enabled": True}, "risk": {}}
    out = enrich_signal_levels(signal, _snapshot(), config)
    assert out["stop_loss"] < 2350.0
    assert out["take_profit"] > 2350.0
    assert out["dynamic_levels"]["enabled"] is True
    assert out["dynamic_levels"]["risk_reward"] > 0


def test_enrich_skips_hold():
    signal = {"signal": "HOLD", "confidence": 5}
    out = enrich_signal_levels(signal, _snapshot(), {"decision_engine": {}})
    assert "dynamic_levels" not in out


def test_enrich_disabled_by_config():
    signal = {"signal": "BUY", "confidence": 8}
    config = {"decision_engine": {"dynamic_levels_enabled": False}}
    out = enrich_signal_levels(signal, _snapshot(), config)
    assert "stop_loss" not in out


def test_atie_tp2_tp3_merged():
    signal = {"signal": "BUY", "confidence": 8}
    atie = {
        "enabled": True,
        "14_trade_management_plan": {"take_profit_2": 2400.0, "take_profit_3": 2450.0},
    }
    config = {"decision_engine": {"dynamic_levels_enabled": True}, "risk": {}}
    out = enrich_signal_levels(signal, _snapshot(), config, atie_report=atie)
    assert out.get("take_profit_2") == 2400.0
    assert out.get("take_profit_3") == 2450.0
