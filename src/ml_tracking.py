"""
ml_tracking.py — تتبع تجارب ML (MLflow اختياري + JSONL fallback).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from loguru import logger


def is_mlflow_available() -> bool:
    try:
        import mlflow  # noqa: F401
        return True
    except ImportError:
        return False


def log_training_run(
    config: Optional[dict],
    metrics: dict[str, Any],
    params: Optional[dict] = None,
    tags: Optional[dict] = None,
    model_dir: Optional[Path] = None,
) -> dict:
    """تسجيل تجربة — MLflow إن وُجد، وإلا experiment log فقط."""
    cfg = (config or {}).get("ml_engine", {}).get("tracking", {})
    result: dict[str, Any] = {"enabled": bool(cfg.get("enabled", True))}
    params = params or {}
    tags = tags or {}

    if model_dir:
        from src.ml_experiment_log import log_experiment
        log_experiment(model_dir, {"type": "tracked_run", "metrics": metrics, "params": params, **tags})
        result["jsonl"] = True

    if not cfg.get("enabled", True) or not cfg.get("mlflow", True):
        return result

    if not is_mlflow_available():
        result["mlflow"] = False
        result["message"] = "mlflow_not_installed"
        return result

    import mlflow

    tracking_uri = cfg.get("tracking_uri") or str(Path(model_dir or ".") / "mlruns")
    experiment = cfg.get("experiment_name", "tr_ml_engine")
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)

    try:
        with mlflow.start_run(run_name=tags.get("run_name", "train")):
            for k, v in params.items():
                mlflow.log_param(k, v)
            for k, v in metrics.items():
                if isinstance(v, (int, float)):
                    mlflow.log_metric(k, float(v))
            if model_dir and cfg.get("log_artifacts", False):
                for pattern in ("training_meta.json", "feature_importance.json", "deploy_status.json"):
                    p = Path(model_dir) / pattern
                    if p.exists():
                        mlflow.log_artifact(str(p))
        result["mlflow"] = True
        result["tracking_uri"] = tracking_uri
        result["experiment"] = experiment
    except Exception as e:
        logger.debug(f"mlflow: {e}")
        result["mlflow"] = False
        result["error"] = str(e)
    return result
