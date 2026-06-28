"""
ml_hpo.py — Optuna hyperparameter optimization (اختياري).
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from loguru import logger
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score


def is_optuna_available() -> bool:
    try:
        import optuna  # noqa: F401
        return True
    except ImportError:
        return False


def optimize_sklearn_model(
    model_name: str,
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: np.ndarray,
    y_val: np.ndarray,
    config: Optional[dict] = None,
) -> dict:
    """بحث Optuna عن أفضل hyperparameters."""
    cfg = (config or {}).get("ml_engine", {}).get("hpo", {})
    if not cfg.get("enabled", False):
        return {"enabled": False}

    if not is_optuna_available():
        logger.warning("Optuna غير مثبت — pip install optuna")
        return {"enabled": True, "error": "optuna_not_installed"}

    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    n_trials = int(cfg.get("n_trials", 20))
    timeout = cfg.get("timeout_sec")

    def objective(trial):
        if model_name == "random_forest":
            model = RandomForestClassifier(
                n_estimators=trial.suggest_int("n_estimators", 80, 300),
                max_depth=trial.suggest_int("max_depth", 4, 16),
                min_samples_leaf=trial.suggest_int("min_samples_leaf", 2, 20),
                class_weight="balanced",
                random_state=42,
                n_jobs=-1,
            )
        elif model_name == "gradient_boosting":
            model = GradientBoostingClassifier(
                n_estimators=trial.suggest_int("n_estimators", 80, 250),
                max_depth=trial.suggest_int("max_depth", 3, 8),
                learning_rate=trial.suggest_float("learning_rate", 0.01, 0.15, log=True),
                random_state=42,
            )
        else:
            return 0.0
        model.fit(X_train, y_train)
        preds = model.predict(X_val)
        return accuracy_score(y_val, preds) if len(y_val) else 0.0

    study = optuna.create_study(direction="maximize")
    study.optimize(objective, n_trials=n_trials, timeout=timeout, show_progress_bar=False)
    best = study.best_params
    best_score = float(study.best_value)
    logger.info(f"HPO {model_name}: acc={best_score:.2%} params={best}")
    return {
        "enabled": True,
        "model": model_name,
        "best_score": round(best_score, 4),
        "best_params": best,
        "n_trials": len(study.trials),
    }


def build_model_from_hpo(model_name: str, params: dict):
    """إنشاء نموذج sklearn من نتائج HPO."""
    if model_name == "random_forest":
        return RandomForestClassifier(
            class_weight="balanced", random_state=42, n_jobs=-1, **params,
        )
    if model_name == "gradient_boosting":
        return GradientBoostingClassifier(random_state=42, **params)
    raise ValueError(f"unsupported model: {model_name}")
