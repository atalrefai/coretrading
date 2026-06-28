"""اختبارات ML v3.2 — HPO, PSI, experiment log, incremental."""

import numpy as np
import pytest

from tests.test_ml_engine import _sample_df


def test_compute_psi():
    from src.ml_drift import compute_psi
    expected = np.random.default_rng(1).normal(0, 1, 500)
    actual = np.random.default_rng(2).normal(0, 1, 500)
    psi = compute_psi(expected, actual)
    assert psi >= 0
    same = compute_psi(expected, expected)
    assert same < 0.05


def test_experiment_log(tmp_path):
    from src.ml_experiment_log import log_experiment, list_experiments, latest_experiment
    log_experiment(tmp_path, {"type": "test", "samples": 100})
    log_experiment(tmp_path, {"type": "test2", "samples": 200})
    exps = list_experiments(tmp_path, limit=10)
    assert len(exps) == 2
    assert latest_experiment(tmp_path)["samples"] == 200


def test_hpo_disabled():
    from src.ml_hpo import optimize_sklearn_model
    X = np.random.randn(80, 5).astype(np.float32)
    y = np.random.choice([-1, 0, 1], 80)
    r = optimize_sklearn_model("random_forest", X, y, X[-20:], y[-20:], {"ml_engine": {"hpo": {"enabled": False}}})
    assert r.get("enabled") is False


def test_incremental_update(tmp_path):
    from src.ml_trainer import MLTrainer

    df = _sample_df(400)
    config = {
        "ml_engine": {
            "model_dir": str(tmp_path / "models"),
            "rolling_window_bars": 400,
            "sklearn_models": ["random_forest"],
            "deep_models": [],
            "labeling_mode": "triple_barrier",
            "use_meta_labels": False,
            "separate_meta_model": False,
            "deploy_gate": {"enforce": False},
            "reinforcement_learning": {"enabled": False},
            "mtf": {"enabled": False},
            "pro_features": {"enabled": True},
            "incremental": {"bars": 300},
        },
        "backtesting": {"future_bars": 5},
        "risk": {"atr_sl_multiplier": 1.5, "atr_tp_multiplier": 3.0},
    }
    trainer = MLTrainer(config)
    trainer.train_all(df)
    result = trainer.incremental_update(df, bars=250)
    assert result["type"] == "incremental"
    assert "random_forest" in result["models"]
