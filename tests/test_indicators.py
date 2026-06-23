"""اختبارات المؤشرات الفنية."""

import numpy as np
import pandas as pd
import pytest

from src.indicators import add_technical_indicators, get_market_condition


@pytest.fixture
def sample_ohlcv():
    """بيانات شموع اصطناعية."""
    np.random.seed(42)
    n = 300
    close = 2300 + np.cumsum(np.random.randn(n) * 2)
    df = pd.DataFrame({
        "open":         close + np.random.randn(n) * 0.5,
        "high":         close + abs(np.random.randn(n)),
        "low":          close - abs(np.random.randn(n)),
        "close":        close,
        "tick_volume":  np.random.randint(100, 1000, n),
        "spread":       np.random.randint(1, 5, n),
    })
    df.index = pd.date_range("2024-01-01", periods=n, freq="h")
    return df


def test_add_technical_indicators_columns(sample_ohlcv):
    result = add_technical_indicators(sample_ohlcv)
    expected = ["EMA_9", "RSI", "MACD", "ATR", "BB_Pos", "Trend"]
    for col in expected:
        assert col in result.columns


def test_indicators_no_nan_in_last_row(sample_ohlcv):
    result = add_technical_indicators(sample_ohlcv)
    assert not result.iloc[-1].isnull().any()


def test_rsi_range(sample_ohlcv):
    result = add_technical_indicators(sample_ohlcv)
    rsi = result["RSI"].dropna()
    assert rsi.min() >= 0
    assert rsi.max() <= 100


def test_market_condition(sample_ohlcv):
    result = add_technical_indicators(sample_ohlcv)
    condition = get_market_condition(result)
    assert condition in ("trending_up", "trending_down", "ranging", "volatile")
