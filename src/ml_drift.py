"""
ml_drift.py — مراقبة انحراف الميزات (Feature Drift).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger


def compute_psi(expected: np.ndarray, actual: np.ndarray, buckets: int = 10) -> float:
    """Population Stability Index بين توزيعين."""
    expected = np.asarray(expected, dtype=float)
    actual = np.asarray(actual, dtype=float)
    expected = expected[~np.isnan(expected)]
    actual = actual[~np.isnan(actual)]
    if len(expected) < buckets or len(actual) < buckets:
        return 0.0
    breakpoints = np.percentile(expected, np.linspace(0, 100, buckets + 1))
    breakpoints = np.unique(breakpoints)
    if len(breakpoints) < 2:
        return 0.0
    exp_hist, _ = np.histogram(expected, bins=breakpoints)
    act_hist, _ = np.histogram(actual, bins=breakpoints)
    exp_pct = exp_hist / max(exp_hist.sum(), 1)
    act_pct = act_hist / max(act_hist.sum(), 1)
    eps = 1e-6
    psi = float(np.sum((act_pct - exp_pct) * np.log((act_pct + eps) / (exp_pct + eps))))
    return round(max(psi, 0.0), 4)


def detect_drift(
    current_df: pd.DataFrame,
    feature_names: list[str],
    baseline: dict,
    z_threshold: float = 2.5,
    psi_threshold: float = 0.2,
) -> dict:
    """كشف drift: Z-score + PSI للمتوسط والتوزيع."""
    drifts = []
    psi_drifts = []
    for name in feature_names:
        if name not in current_df.columns or name not in baseline:
            continue
        col = current_df[name].dropna()
        if col.empty:
            continue
        ref = baseline[name]
        live_window = col.iloc[-min(50, len(col)):]
        live_mean = float(live_window.mean())
        z = abs(live_mean - ref["mean"]) / ref["std"]
        psi = 0.0
        if "sample" in ref and ref["sample"]:
            psi = compute_psi(np.array(ref["sample"]), live_window.values)
        elif "p25" in ref and "p75" in ref:
            synthetic = np.random.default_rng(42).normal(ref["mean"], ref["std"], 200)
            psi = compute_psi(synthetic, live_window.values)

        if z >= z_threshold:
            drifts.append({
                "feature": name,
                "z_score": round(z, 2),
                "psi": psi,
                "baseline_mean": round(ref["mean"], 4),
                "live_mean": round(live_mean, 4),
                "severity": "critical" if z >= 4 or psi >= 0.5 else "warning",
            })
        elif psi >= psi_threshold:
            psi_drifts.append({
                "feature": name,
                "psi": psi,
                "z_score": round(z, 2),
                "severity": "warning",
            })

    combined = drifts + [d for d in psi_drifts if d["feature"] not in {x["feature"] for x in drifts}]
    return {
        "drift_detected": len(combined) > 0,
        "count": len(combined),
        "features": combined[:15],
        "should_retrain": len(combined) >= 3,
        "method": "z_score+psi",
    }


def compute_baseline_stats(X: np.ndarray, feature_names: list[str], sample_per_feature: int = 100) -> dict:
    """إحصائيات مرجعية للتدريب مع عينة للـ PSI."""
    stats = {}
    rng = np.random.default_rng(42)
    for i, name in enumerate(feature_names):
        col = X[:, i]
        sample = col
        if len(col) > sample_per_feature:
            idx = rng.choice(len(col), sample_per_feature, replace=False)
            sample = col[idx]
        stats[name] = {
            "mean": float(np.mean(col)),
            "std": float(np.std(col)) or 1e-9,
            "p25": float(np.percentile(col, 25)),
            "p75": float(np.percentile(col, 75)),
            "sample": [float(v) for v in sample[:sample_per_feature]],
        }
    return stats


def save_baseline(model_dir: Path, stats: dict) -> None:
    path = Path(model_dir) / "drift_baseline.json"
    path.write_text(json.dumps(stats, indent=2), encoding="utf-8")


def load_baseline(model_dir: Path) -> dict:
    path = Path(model_dir) / "drift_baseline.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))
