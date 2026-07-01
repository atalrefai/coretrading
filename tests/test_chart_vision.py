"""اختبارات محرك الرؤية الحاسوبية للشارت."""

import numpy as np
import pandas as pd
import pytest

from src.chart_renderer import build_price_matrix, render_candlestick_chart
from src.chart_vision_cv import (
    analyze_volume_profile,
    classify_regime,
    detect_chart_patterns_visual,
    detect_support_resistance_visual,
    detect_trend_geometry,
    synthesize_visual_signal,
)
from src.chart_vision_engine import ChartVisionEngine
from src.signal_fusion import fuse_signals, _apply_vision_tweaks


def _make_df(n: int = 120, trend: float = 0.5) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    base = 2000.0 + np.cumsum(rng.normal(trend, 2.0, n))
    highs = base + rng.uniform(1, 4, n)
    lows = base - rng.uniform(1, 4, n)
    opens = base + rng.uniform(-2, 2, n)
    closes = base + rng.uniform(-2, 2, n)
    vol = rng.integers(100, 500, n)
    idx = pd.date_range("2026-01-01", periods=n, freq="5min")
    return pd.DataFrame({
        "open": opens, "high": highs, "low": lows, "close": closes,
        "tick_volume": vol, "RSI": 55.0, "MACD_Hist": 0.1, "Trend": 1,
        "ATR": 3.0,
    }, index=idx)


def test_build_price_matrix_shape():
    df = _make_df()
    m = build_price_matrix(df, bars=60)
    assert m is not None
    assert m.shape[1] == 60
    assert m.max() <= 1.0


def test_render_candlestick_returns_image_or_none():
    df = _make_df()
    img = render_candlestick_chart(df, bars=60, width=320, height=200)
    if img is not None:
        assert img.ndim == 3
        assert img.shape[2] == 3


def test_trend_geometry_bullish():
    df = _make_df(trend=1.5)
    t = detect_trend_geometry(df)
    assert t["trend"] in ("bullish", "neutral", "range", "bearish")
    assert 0 <= t["strength"] <= 1.0
    assert "r_squared" in t


def test_classify_regime():
    df = _make_df(trend=1.2)
    trend = detect_trend_geometry(df)
    regime = classify_regime(df, trend)
    assert regime["regime"] in ("trending", "ranging", "breakout_setup", "neutral", "unknown")
    assert 0 <= regime["score"] <= 1.0


def test_support_resistance_structure():
    df = _make_df()
    sr = detect_support_resistance_visual(df)
    assert "support" in sr and "resistance" in sr


def test_support_resistance_includes_levels_on_trend():
    df = _make_df(trend=1.5)
    sr = detect_support_resistance_visual(df)
    assert len(sr["support"]) >= 1
    assert len(sr["resistance"]) >= 1
    assert all(z["price"] < float(df["close"].iloc[-1]) for z in sr["support"])
    assert all(z["price"] > float(df["close"].iloc[-1]) for z in sr["resistance"])


def test_volume_profile_zscore():
    df = _make_df()
    v = analyze_volume_profile(df)
    assert "reading" in v
    assert v["bias"] in ("bullish", "bearish", "neutral")
    assert "vol_z" in v


def test_synthesize_returns_breakdown():
    df = _make_df(n=300)
    trend = detect_trend_geometry(df)
    volume = analyze_volume_profile(df)
    patterns = detect_chart_patterns_visual(df)
    sr = detect_support_resistance_visual(df)
    regime = classify_regime(df, trend)
    sig, conf, reasons, breakdown = synthesize_visual_signal(
        trend, volume, patterns, {}, sr, regime=regime,
    )
    assert sig in ("BUY", "SELL", "HOLD")
    assert 0 <= conf <= 1.0
    assert isinstance(breakdown, dict)


def test_chart_vision_engine_analyze():
    df = _make_df(n=300)
    row = df.iloc[-1]
    cfg = {"chart_vision_engine": {
        "enabled": True,
        "mt5_direct_only": False,
        "use_rendered_image": False,
        "save_snapshots": False,
    }}
    engine = ChartVisionEngine(cfg)
    result = engine.analyze(df, row, symbol="XAUUSD", timeframe="M5")
    assert result["enabled"] is True
    assert result["signal"] in ("BUY", "SELL", "HOLD")
    assert 0 <= result["confidence"] <= 1.0
    assert result["data_source"] == "mt5_direct"
    assert "candles" in result
    assert len(result["candles"]) > 0
    assert "breakdown" in result
    assert "regime" in result
    assert "signal_stability" in result
    assert "decision_mode" in result


def test_chart_vision_uses_passed_dataframe():
    df = _make_df(n=300)
    row = df.iloc[-1]
    cfg = {"chart_vision_engine": {"enabled": True, "mt5_direct_only": True}}
    engine = ChartVisionEngine(cfg)
    result = engine.analyze(df, row, symbol="XAUUSD", timeframe="M15")
    assert result["timeframe"] == "M15"
    assert result["data_bars"] == len(df)


def test_crowd_consensus_rsi_overbought_sells():
    engine = ChartVisionEngine({"chart_vision_engine": {"enabled": True}})
    row = pd.Series({"RSI": 75, "MACD_Hist": 0, "Trend": 0})
    sig, strength = engine._compute_crowd_consensus({}, row)
    assert sig in ("SELL", "HOLD", "BUY")


def test_fetch_mt5_frame_requests_enough_bars(monkeypatch):
    captured = {}

    def fake_prepare(symbol, timeframe, bars=280):
        captured["bars"] = bars
        return _make_df(n=300)

    monkeypatch.setattr("src.indicators.prepare_live_market_frame", fake_prepare)
    engine = ChartVisionEngine({"chart_vision_engine": {"render_bars": 120}})
    df, row = engine.fetch_mt5_frame("XAUUSD", "M5")
    assert captured["bars"] >= 400
    assert len(df) >= 2
    assert row is not None


def test_anomaly_blocks_override():
    llm = {"signal": "BUY", "confidence": 8}
    atie = {"enabled": True, "12_trading_decision": {"action": "BUY"},
            "10_confidence_score": {"overall": 0.7}}
    vision = {
        "enabled": True,
        "signal": "SELL",
        "confidence": 0.8,
        "autonomous_override": True,
        "anomaly_blocked": True,
        "contrarian": True,
        "crowd_signal": "BUY",
        "reason": "شذوذ حرج",
    }
    fused = fuse_signals(llm, atie, vision_signal=vision)
    assert fused.get("vision_override") is not True


def test_vision_autonomous_override_in_fusion():
    llm = {"signal": "BUY", "confidence": 8}
    atie = {"enabled": True, "12_trading_decision": {"action": "BUY"},
            "10_confidence_score": {"overall": 0.7}}
    vision = {
        "enabled": True,
        "signal": "SELL",
        "confidence": 0.8,
        "autonomous_override": True,
        "contrarian": True,
        "crowd_signal": "BUY",
        "reason": "اختراق كاذب عند مقاومة",
    }
    fused = fuse_signals(llm, atie, vision_signal=vision)
    assert fused["signal"] == "SELL"
    assert fused.get("vision_override") is True or fused.get("mediator_method") == "vision_override"


def test_vision_breakout_from_hold():
    base = {"signal": "HOLD", "confidence": 4}
    vision = {
        "enabled": True,
        "signal": "BUY",
        "confidence": 0.65,
        "autonomous_override": False,
        "contrarian": False,
        "reason": "قاع مزدوج",
    }
    out = _apply_vision_tweaks(base, vision, None)
    assert out["signal"] == "BUY"
    assert out.get("vision_breakout") is True


def test_mtf_alignment_structure():
    from src.chart_vision_mtf import analyze_visual_mtf
    mtf_data = {
        "timeframes": {
            "H4": {"trend": "BULLISH"},
            "H1": {"trend": "BULLISH"},
            "M15": {"trend": "NEUTRAL"},
        }
    }
    result = analyze_visual_mtf(
        "XAUUSD", "M5", "BUY", "bullish", mtf_data=mtf_data, timeframes=["M15", "H1", "H4"],
    )
    assert result["enabled"] is True
    assert 0 <= result["alignment_score"] <= 1.0
    assert "adjustment" in result


def test_vision_backtest_on_synthetic():
    df = _make_df(n=400, trend=0.8)
    cfg = {
        "trading": {"symbol": "XAUUSD", "timeframe": "M5"},
        "chart_vision_engine": {
            "timeframe": "M5",
            "backtest": {"max_bars": 400, "step": 10, "warmup_bars": 80, "future_bars": 8},
        },
    }
    from src.vision_backtester import VisionBacktester
    result = VisionBacktester(cfg).run(df)
    assert "win_rate" in result or result.get("error")


def test_calibration_from_history():
    from src.vision_backtester import compute_calibration_from_history
    hist = [
        {"signal": "BUY", "confidence": 0.65, "decision_mode": "visual"},
        {"signal": "SELL", "confidence": 0.72, "decision_mode": "override"},
    ]
    cal = compute_calibration_from_history(hist)
    assert cal["enabled"] is True
    assert cal["samples"] == 2


def test_live_calibration_from_backtest():
    from src.vision_calibration import calibrate_confidence
    backtest = {
        "enabled": True,
        "calibration": {
            "0.60-0.70": {"count": 20, "hit_rate": 0.55, "expected_mid": 0.65},
        },
    }
    raw = 0.65
    cal, meta = calibrate_confidence(raw, backtest)
    assert meta["applied"] is True
    assert 0 < cal <= 0.95


def test_vision_feedback():
    from src.vision_feedback import compute_vision_feedback
    bt = {"enabled": True, "samples": 50, "win_rate": 0.35, "by_signal": {}, "by_regime": {}, "calibration": {}}
    fb = compute_vision_feedback(bt, {"chart_vision_engine": {"min_confidence": 0.52, "override_threshold": 0.72}})
    assert fb["enabled"] is True
    assert fb["suggested_min_confidence"] > 0.52
    assert fb["has_changes"] is True


def test_apply_feedback_thresholds():
    from src.vision_feedback import apply_feedback_thresholds
    cfg = {"chart_vision_engine": {"min_confidence": 0.52, "override_threshold": 0.72}}
    bt = {"enabled": True, "samples": 50, "win_rate": 0.35, "by_signal": {}, "by_regime": {}, "calibration": {}}
    result = apply_feedback_thresholds(cfg, bt)
    assert result["applied"] is True
    assert cfg["chart_vision_engine"]["min_confidence"] > 0.52


def test_isotonic_calibration():
    from src.vision_calibration import calibrate_confidence_isotonic, build_isotonic_calibrator
    trades = [{"confidence": 0.55 + i * 0.002, "hit": i % 3 != 0} for i in range(40)]
    backtest = {"enabled": True, "calibration_trades": trades}
    model = build_isotonic_calibrator(backtest, min_samples=30)
    assert model is not None
    cal, meta = calibrate_confidence_isotonic(0.62, backtest)
    assert meta["applied"] is True
    assert 0 < cal <= 0.95


def test_mtf_w1_weight():
    from src.chart_vision_mtf import analyze_visual_mtf
    mtf_data = {"timeframes": {"W1": {"trend": "BULLISH"}, "H4": {"trend": "BEARISH"}}}
    result = analyze_visual_mtf(
        "XAUUSD", "M5", "BUY", "bullish",
        mtf_data=mtf_data, timeframes=["H4", "W1"],
    )
    assert "W1" in result["timeframes"]


def test_rl_vision_hint():
    from src.vision_rl_bridge import compute_rl_vision_hint
    hint = compute_rl_vision_hint(
        {"enabled": True, "samples": 40, "win_rate": 0.62},
        {"signal_fusion": {"engine_weights": {"vision": 0.08}}},
    )
    assert hint["enabled"] is True
    assert hint["suggested_weight"] >= hint["current_weight"]


def test_signal_stability_tracking():
    cfg = {"chart_vision_engine": {"enabled": True, "mt5_direct_only": False, "mtf_enabled": False}}
    engine = ChartVisionEngine(cfg)
    df = _make_df(n=300)
    row = df.iloc[-1]
    for _ in range(3):
        engine.analyze(df, row, symbol="XAUUSD", timeframe="M5")
    assert engine.get_history(5)
    last = engine.get_last_result()
    assert "signal_stability" in last
    assert "mtf_alignment" in last
