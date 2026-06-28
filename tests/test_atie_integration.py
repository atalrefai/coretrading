"""Integration smoke test for ATIE report v3."""

import numpy as np
import pandas as pd

from src.advanced_trading_intelligence import AdvancedTradingIntelligenceEngine


def _sample_df(n=120):
    rng = np.random.default_rng(42)
    c = 100 + rng.standard_normal(n).cumsum() * 0.1
    df = pd.DataFrame({
        "open": c,
        "high": c + 0.5,
        "low": c - 0.5,
        "close": c,
        "tick_volume": rng.integers(100, 1000, n),
    })
    df["EMA_9"] = df["close"]
    df["EMA_21"] = df["close"]
    df["EMA_50"] = df["close"]
    df["RSI"] = 55.0
    df["ATR"] = 1.2
    df["Trend"] = 1
    df["ADX"] = 28.0
    df["MACD_Hist"] = 0.1
    df["Volume_Ratio"] = 1.1
    df["MFI"] = 52.0
    df["OBV"] = 1000.0
    df["Momentum"] = 0.05
    df["BB_Pos"] = 0.55
    df["Volatility"] = 0.01
    return df


def test_atie_report_v4_sections():
    df = _sample_df()
    engine = AdvancedTradingIntelligenceEngine({"intelligence_engine": {"enabled": True}})
    report = engine.analyze(
        df, df.iloc[-2], "XAUUSD", "H1", "trending_up",
        mtf_data={"timeframes": {}, "confluence_score": 70, "recommended_action": "BUY"},
        tick={"bid": 2000.0, "ask": 2000.5},
    )
    assert report["report_version"] == 4
    assert "20_expected_value" in report
    assert "21_calibration" in report
    assert "23_session" in report
    assert "24_position_sizing" in report
    assert report["20_expected_value"].get("expected_value_r") is not None
    assert report["23_session"].get("available") is True
    assert len(report.get("17_layer_breakdown", [])) == 7


def test_signal_fusion_with_mediator():
    from src.signal_fusion import fuse_signals
    llm = {"signal": "BUY", "confidence": 7, "reason": "test"}
    atie = {
        "enabled": True,
        "12_trading_decision": {"action": "BUY"},
        "10_confidence_score": {"overall": 0.65},
        "15_reasons_behind_decision": [{"reason": "r"}],
        "21_calibration": {"raw": 0.65, "calibrated": 0.65, "calibrated_available": False},
    }
    fused = fuse_signals(llm, atie, config={"intelligence_engine": {"min_confidence": 0.55}})
    assert fused["signal"] == "BUY"
    assert fused.get("fusion", {}).get("mediator_audit") or fused.get("22_mediator_audit")
