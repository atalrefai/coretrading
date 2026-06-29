"""Tests for fast ATIE pattern layer."""

import numpy as np
import pandas as pd
import pytest

from src.atie_pattern_fast import discover_patterns_fast, vector_backtest


def _sample_df(n: int = 400) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    close = 2000 + np.cumsum(rng.normal(0, 1, n))
    open_ = close + rng.normal(0, 0.5, n)
    high = np.maximum(open_, close) + rng.uniform(0.1, 2, n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 2, n)
    rsi = np.clip(50 + rng.normal(0, 10, n), 5, 95)
    bb = np.clip(rng.uniform(0, 1, n), 0, 1)
    vol = rng.uniform(0.5, 2.0, n)
    idx = pd.date_range("2024-01-01", periods=n, freq="h")
    return pd.DataFrame({
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "tick_volume": rng.integers(100, 1000, n),
        "RSI": rsi,
        "BB_Pos": bb,
        "Volume_Ratio": vol,
    }, index=idx)


def test_vector_backtest_returns_rate_and_count():
    closes = np.arange(100, dtype=float)
    mask = np.zeros(100, dtype=bool)
    mask[20:40] = True
    rate, count = vector_backtest(mask, closes, direction="BUY", horizon=2)
    assert 0 <= rate <= 1
    assert count == 20


def test_discover_patterns_fast_runs_quickly():
    df = _sample_df(500)
    row = df.iloc[-2]
    features = {
        "consecutive_bull": 3,
        "rsi": 65.0,
        "consecutive_bear": 0,
        "bb_pos": 0.05,
        "volume_ratio": 1.5,
        "volatility": 0.01,
        "momentum": 0.5,
        "macd_hist_sign": 1,
    }
    out = discover_patterns_fast(df, features, lookback=320)
    assert isinstance(out, list)
    for item in out:
        assert "name" in item
        assert "success_rate" in item


def test_discover_patterns_fast_empty_on_short_df():
    df = _sample_df(20)
    out = discover_patterns_fast(df, {"rsi": 50})
    assert out == []
