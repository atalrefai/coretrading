"""اختبارات إدارة المخاطر التكيفية."""

from src.risk_manager import RiskManager, RiskConfig


def test_adaptive_multipliers_high_vol():
    rm = RiskManager(RiskConfig(volatility_adaptive_enabled=True))
    sl, tp, trail = rm.get_adaptive_multipliers(atr=30, atr_avg=15)
    assert sl == 2.0
    assert tp == 4.0
    assert trail == 2.0


def test_adaptive_multipliers_low_vol():
    rm = RiskManager(RiskConfig(volatility_adaptive_enabled=True))
    sl, tp, trail = rm.get_adaptive_multipliers(atr=5, atr_avg=10)
    assert sl == 1.2
    assert tp == 2.0


def test_adaptive_multipliers_normal():
    rm = RiskManager(RiskConfig(volatility_adaptive_enabled=True))
    sl, tp, _ = rm.get_adaptive_multipliers(atr=10, atr_avg=10)
    assert sl == 1.5
    assert tp == 3.0


def test_adaptive_risk_scale():
    rm = RiskManager(RiskConfig(volatility_adaptive_enabled=True))
    assert rm.get_adaptive_risk_scale(30, 15) == 0.5
    assert rm.get_adaptive_risk_scale(5, 10) == 1.1
