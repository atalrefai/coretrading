"""
ml_explain.py — SHAP feature importance + probability calibration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import joblib
import numpy as np
from loguru import logger


def compute_shap_importance(
    model,
    X_sample: np.ndarray,
    feature_names: list[str],
    max_samples: int = 200,
) -> dict:
    """أهمية الميزات عبر SHAP (TreeExplainer) أو fallback لـ feature_importances_."""
    if len(X_sample) > max_samples:
        rng = np.random.default_rng(42)
        idx = rng.choice(len(X_sample), max_samples, replace=False)
        X_sample = X_sample[idx]

    importance = {}
    try:
        import shap
        explainer = shap.TreeExplainer(model)
        shap_vals = explainer.shap_values(X_sample)
        if isinstance(shap_vals, list):
            vals = np.abs(np.array(shap_vals)).mean(axis=0).mean(axis=0)
        else:
            vals = np.abs(shap_vals).mean(axis=0)
        for name, val in zip(feature_names, vals):
            importance[name] = round(float(val), 6)
    except Exception as e:
        logger.debug(f"SHAP fallback: {e}")
        if hasattr(model, "feature_importances_"):
            for name, val in zip(feature_names, model.feature_importances_):
                importance[name] = round(float(val), 6)

    ranked = sorted(importance.items(), key=lambda x: x[1], reverse=True)
    return {
        "method": "shap" if importance else "none",
        "top_features": [{"name": n, "importance": v} for n, v in ranked[:20]],
        "all": importance,
    }


def calibrate_sklearn_model(model, X_train, y_train):
    """CalibratedClassifierCV للاحتمالات المعايرة."""
    try:
        from sklearn.calibration import CalibratedClassifierCV
        calibrated = CalibratedClassifierCV(model, cv=3, method="isotonic")
        calibrated.fit(X_train, y_train)
        return calibrated
    except Exception as e:
        logger.debug(f"calibration skip: {e}")
        return model


def save_explain_artifact(model_dir: Path, explain_data: dict) -> str:
    path = Path(model_dir) / "feature_importance.json"
    import json
    path.write_text(json.dumps(explain_data, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path)


def load_explain_artifact(model_dir: Path) -> dict:
    path = Path(model_dir) / "feature_importance.json"
    if not path.exists():
        return {}
    import json
    return json.loads(path.read_text(encoding="utf-8"))
