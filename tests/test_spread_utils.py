"""اختبارات تحويل السبريد وكاشف الشذوذ."""

import pandas as pd
import pytest

from src.anomaly_detector import MarketAnomalyDetector
from src.spread_utils import (
    max_spread_threshold,
    resolve_spread_points,
    spread_price_to_points,
)


def test_spread_price_to_points_gold():
    # ذهب: فرق 0.20 دولار، point=0.01 → 20 نقطة
    pts = spread_price_to_points(0.20, "XAUUSD@")
    assert pts == pytest.approx(20.0)


def test_resolve_spread_from_mt5_points_column():
    pts = resolve_spread_points("XAUUSD@", mt5_spread_points=25)
    assert pts == 25.0


def test_resolve_spread_from_price_diff():
    pts = resolve_spread_points("XAUUSD@", price_spread=0.25)
    assert pts == pytest.approx(25.0)


def test_max_spread_threshold_from_risk():
    cfg = {"risk": {"max_spread_pips": 30}, "anomaly_detection": {}}
    assert max_spread_threshold(cfg) == 30.0


def test_max_spread_threshold_anomaly_override():
    cfg = {
        "risk": {"max_spread_pips": 30},
        "anomaly_detection": {"max_spread_pips": 40},
    }
    assert max_spread_threshold(cfg) == 40.0


def test_anomaly_spread_within_limit_no_pause():
    df = pd.DataFrame({
        "close": [100.0] * 60,
        "ATR": [1.0] * 60,
        "Body_Size": [0.1] * 60,
        "Upper_Shadow": [0.05] * 60,
        "Lower_Shadow": [0.05] * 60,
    })
    det = MarketAnomalyDetector({
        "anomaly_detection": {"enabled": True, "max_spread_pips": 30},
        "risk": {"max_spread_pips": 30},
    })
    result = det.detect(df, spread_pips=20.0, symbol="XAUUSD@")
    spread_types = [a["type"] for a in result.get("anomalies", [])]
    assert "spread_anomaly" not in spread_types
    assert result["should_pause"] is False


def test_anomaly_spread_above_limit_triggers_pause():
    df = pd.DataFrame({
        "close": [100.0] * 60,
        "ATR": [1.0] * 60,
        "Body_Size": [0.1] * 60,
        "Upper_Shadow": [0.05] * 60,
        "Lower_Shadow": [0.05] * 60,
    })
    det = MarketAnomalyDetector({
        "anomaly_detection": {"enabled": True, "max_spread_pips": 30},
    })
    result = det.detect(df, spread_pips=35.0, symbol="XAUUSD@")
    assert any(a["type"] == "spread_anomaly" for a in result["anomalies"])
    assert result["should_pause"] is True
