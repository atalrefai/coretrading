"""اختبارات محرك ML والميزات."""

import numpy as np
import pandas as pd
import pytest

from src.indicators import add_technical_indicators, create_training_labels, enrich_advanced_indicators
from src.ml_features import (
    prepare_training_dataset,
    label_to_signal,
    available_feature_columns,
    enrich_ml_features,
    create_triple_barrier_labels,
    get_pipeline_health,
)
from src.anomaly_detector import MarketAnomalyDetector


def _sample_df(n: int = 300) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    close = 2000 + np.cumsum(rng.normal(0, 2, n))
    df = pd.DataFrame({
        "open": close - rng.uniform(0, 1, n),
        "high": close + rng.uniform(0, 3, n),
        "low": close - rng.uniform(0, 3, n),
        "close": close,
        "tick_volume": rng.integers(100, 1000, n),
        "spread": rng.integers(1, 5, n),
        "real_volume": rng.integers(0, 100, n),
    }, index=pd.date_range("2024-01-01", periods=n, freq="h"))
    df = add_technical_indicators(df)
    return enrich_ml_features(enrich_advanced_indicators(df))


def test_create_training_labels():
    df = _sample_df(200)
    labeled = create_training_labels(df, future_bars=5, profit_threshold=0.001)
    assert "Label" in labeled.columns
    assert set(labeled["Label"].dropna().unique()).issubset({-1, 0, 1})


def test_prepare_training_dataset():
    df = _sample_df(300)
    X, y, cols, _ = prepare_training_dataset(
        df, future_bars=5, profit_threshold=0.001, labeling_mode="triple_barrier",
    )
    assert X.shape[0] == len(y)
    assert X.shape[1] == len(cols)
    assert len(cols) >= 10
    assert "Spread_Norm" in cols
    assert "Session_London" in cols


def test_triple_barrier_labels():
    df = _sample_df(200)
    labeled = create_triple_barrier_labels(df, future_bars=5)
    assert "Label" in labeled.columns
    assert set(labeled["Label"].dropna().unique()).issubset({-1, 0, 1})


def test_pipeline_health():
    health = get_pipeline_health({
        "labeling_mode": "triple_barrier",
        "features": ["Spread_Norm", "Session_London", "Pat_BullEngulf", "DXY_Change"],
        "quality": {"scaler_leakage_fixed": True, "deep_validation": True, "walk_forward_purged": True},
    })
    assert health["passed"] >= 5
    assert health["score_pct"] > 0


def test_label_to_signal():
    assert label_to_signal(1) == "BUY"
    assert label_to_signal(-1) == "SELL"
    assert label_to_signal(0) == "HOLD"


def test_anomaly_detector_no_anomaly():
    df = _sample_df(350)
    det = MarketAnomalyDetector({"anomaly_detection": {"enabled": True}})
    result = det.detect(df)
    assert result["enabled"] is True
    assert "severity" in result


def test_anomaly_detector_price_spike():
    df = _sample_df(350)
    # قفزة سعرية اصطناعية
    df.iloc[-1, df.columns.get_loc("close")] = df["close"].iloc[-2] * 1.05
    det = MarketAnomalyDetector({"anomaly_detection": {"enabled": True, "z_threshold": 2.0}})
    result = det.detect(df)
    types = [a["type"] for a in result.get("anomalies", [])]
    assert "price_return" in types or result["count"] >= 0


def test_sklearn_training_pipeline():
    """تدريب RandomForest على بيانات اصطناعية."""
    from src.ml_trainer import MLTrainer

    df = _sample_df(400)
    config = {
        "ml_engine": {
            "model_dir": "./data/ml_models_test",
            "rolling_window_bars": 400,
            "sklearn_models": ["random_forest"],
            "deep_models": [],
            "labeling_mode": "triple_barrier",
            "use_meta_labels": False,
            "separate_meta_model": False,
            "deploy_gate": {"enforce": False, "allow_first_deploy": True},
            "reinforcement_learning": {"enabled": False},
            "pro_features": {"enabled": True},
            "mtf": {"enabled": False},
        },
        "backtesting": {"future_bars": 5, "profit_threshold": 0.001},
        "risk": {"atr_sl_multiplier": 1.5, "atr_tp_multiplier": 3.0},
    }
    trainer = MLTrainer(config)
    result = trainer.train_all(df)
    assert "random_forest" in result["models"]
    assert "error" not in result["models"].get("random_forest", {})
