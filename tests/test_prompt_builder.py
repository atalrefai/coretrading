"""اختبارات بناء الـ Prompt."""

import numpy as np
import pandas as pd
import pytest

from src.indicators import add_technical_indicators
from src.prompt_builder import convert_to_text_prompt


@pytest.fixture
def sample_df():
    np.random.seed(0)
    n = 250
    close = 2350 + np.cumsum(np.random.randn(n))
    df = pd.DataFrame({
        "open":         close,
        "high":         close + 2,
        "low":          close - 2,
        "close":        close,
        "tick_volume":  np.full(n, 500),
        "spread":       np.full(n, 3),
    })
    df.index = pd.date_range("2024-01-01", periods=n, freq="h")
    return add_technical_indicators(df)


def test_prompt_contains_key_sections(sample_df):
    row = sample_df.iloc[-1]
    prompt = convert_to_text_prompt(row, sample_df, symbol="XAUUSD")
    assert "XAUUSD" in prompt
    assert "RSI" in prompt
    assert '"signal"' in prompt
    assert '"confidence"' in prompt


def test_prompt_few_shot(sample_df):
    row = sample_df.iloc[-1]
    prompt = convert_to_text_prompt(row, sample_df, use_few_shot=True)
    assert "مثال" in prompt
