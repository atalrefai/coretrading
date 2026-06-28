"""اختبارات معايرة الثقة وبوابة التنفيذ."""

from src.confidence_calibration import apply_confidence_calibration, calibration_multiplier
from src.decision_engine import should_allow_auto_trade


def test_calibration_multiplier_neutral():
    assert abs(calibration_multiplier(0.5) - 1.0) < 0.01


def test_calibration_multiplier_high_wr():
    assert calibration_multiplier(0.65) > 1.0


def test_apply_calibration_disabled():
    sig = {"signal": "BUY", "confidence": 8}
    out = apply_confidence_calibration(sig, {"decision_engine": {"calibration_enabled": False}})
    assert out["confidence"] == 8


def test_should_block_low_mqs():
    signal = {"signal": "BUY", "confidence": 7}
    meta = {"market_quality": {"enabled": True, "score": 30}}
    config = {"decision_engine": {"auto_trade_gate_enabled": True, "mqs_trade_threshold": 35}}
    allowed, reason = should_allow_auto_trade(signal, meta, config)
    assert allowed is False
    assert "MQS" in reason


def test_should_allow_good_signal():
    signal = {"signal": "BUY", "confidence": 7}
    meta = {"market_quality": {"enabled": True, "score": 70}, "pre_trade_warnings": []}
    config = {"decision_engine": {"auto_trade_gate_enabled": True, "mqs_trade_threshold": 35}}
    allowed, _ = should_allow_auto_trade(signal, meta, config)
    assert allowed is True


def test_should_block_anomaly_pause():
    signal = {"signal": "BUY", "anomaly_pause": True}
    allowed, reason = should_allow_auto_trade(signal, {}, {"decision_engine": {}})
    assert allowed is False
    assert "شذوذ" in reason
