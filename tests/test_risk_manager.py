"""اختبارات إدارة المخاطر."""

import pytest

from src.risk_manager import RiskManager, RiskConfig


def test_validate_signal_hold():
    rm = RiskManager()
    ok, reason = rm.validate_signal({"signal": "HOLD", "confidence": 10})
    assert not ok
    assert "HOLD" in reason


def test_validate_signal_low_confidence():
    rm = RiskManager(RiskConfig(min_model_confidence=7))
    ok, reason = rm.validate_signal({"signal": "BUY", "confidence": 5})
    assert not ok
    assert "ثقة" in reason


def test_validate_signal_valid():
    rm = RiskManager(RiskConfig(min_model_confidence=7))
    ok, _ = rm.validate_signal({"signal": "BUY", "confidence": 8})
    assert ok


def test_calculate_sl_tp_buy():
    rm = RiskManager()
    sl, tp = rm.calculate_sl_tp("BUY", entry_price=2350.0, atr=10.0)
    assert sl < 2350.0
    assert tp > 2350.0


def test_calculate_sl_tp_sell():
    rm = RiskManager()
    sl, tp = rm.calculate_sl_tp("SELL", entry_price=2350.0, atr=10.0)
    assert sl > 2350.0
    assert tp < 2350.0


def test_validate_sl_tp_levels_buy():
    rm = RiskManager()
    ok, _ = rm.validate_sl_tp_levels("BUY", 2350.0, 2340.0, 2360.0)
    assert ok


def test_validate_sl_tp_levels_rejects_missing():
    rm = RiskManager()
    ok, reason = rm.validate_sl_tp_levels("BUY", 2350.0, 0, 2360.0)
    assert not ok
    assert "SL" in reason


def test_validate_sl_tp_levels_rejects_invalid_buy():
    rm = RiskManager()
    ok, reason = rm.validate_sl_tp_levels("BUY", 2350.0, 2360.0, 2340.0)
    assert not ok
    assert "BUY" in reason


def test_daily_loss_check():
    rm = RiskManager(RiskConfig(max_daily_loss=5.0))
    rm.set_initial_balance(1000.0)
    ok, _ = rm.check_daily_loss(940.0)
    assert not ok

    ok, _ = rm.check_daily_loss(980.0)
    assert ok


def test_mtf_filter_low_confluence():
    rm = RiskManager(RiskConfig(mtf_filter_enabled=True, mtf_min_confluence=60))
    ok, reason = rm.check_mtf_filter({"confluence_score": 40, "recommended_action": "BUY"})
    assert not ok
    assert "confluence" in reason.lower() or "MTF" in reason


def test_mtf_filter_hold_action():
    rm = RiskManager(RiskConfig(mtf_filter_enabled=True, mtf_min_confluence=50))
    ok, reason = rm.check_mtf_filter({"confluence_score": 80, "recommended_action": "HOLD — Wait"})
    assert not ok
    assert "HOLD" in reason


def test_mtf_filter_pass():
    rm = RiskManager(RiskConfig(mtf_filter_enabled=True, mtf_min_confluence=50))
    ok, _ = rm.check_mtf_filter({"confluence_score": 75, "recommended_action": "BUY"})
    assert ok
