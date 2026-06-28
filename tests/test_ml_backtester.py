"""اختبارات ML Backtester."""

import numpy as np
import pandas as pd
import pytest

from src.indicators import add_technical_indicators
from tests.test_ml_engine import _sample_df


@pytest.fixture
def ml_backtest_config(tmp_path):
    return {
        "trading": {"symbol": "XAUUSD", "timeframe": "H1", "risk_percent": 0.5},
        "backtesting": {"initial_capital": 1000, "future_bars": 5, "step": 10, "start_idx": 50},
        "ml_engine": {
            "enabled": True,
            "min_confidence": 0.4,
            "model_dir": str(tmp_path / "models"),
            "sklearn_models": ["random_forest"],
            "deep_models": [],
            "backtest": {
                "step": 15,
                "start_idx": 50,
                "min_confidence": 0.4,
                "retrain_if_missing": True,
                "train_split": 0.6,
            },
            "use_meta_labels": False,
            "separate_meta_model": False,
            "deploy_gate": {"enforce": False, "allow_first_deploy": True},
            "mtf": {"enabled": False},
            "pro_features": {"enabled": True},
        },
        "risk": {},
        "upgrades": {},
    }


def test_ml_backtester_run(ml_backtest_config):
    from src.ml_backtester import MLBacktester

    df = _sample_df(400)
    bt = MLBacktester(ml_backtest_config)
    bt.output_dir = str(ml_backtest_config["ml_engine"]["model_dir"])
    report = bt.run(df, save=False)
    assert "advanced_metrics" in report
    assert report["backtest_type"] == "ml"


def test_bars_per_day():
    from src.ml_backtester import _bars_per_day
    assert _bars_per_day("H1") == 24
    assert _bars_per_day("M5") == 288
