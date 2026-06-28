"""
atie_calibration.py — معايرة ثقة ATIE من نتائج التوقّعات الفعلية
"""

from __future__ import annotations

import math
from typing import Optional


CALIBRATION_BINS = [
    (0.0, 0.35),
    (0.35, 0.50),
    (0.50, 0.65),
    (0.65, 0.80),
    (0.80, 1.01),
]


def _bin_index(confidence: float) -> int:
    c = max(0.0, min(1.0, float(confidence or 0)))
    for i, (lo, hi) in enumerate(CALIBRATION_BINS):
        if lo <= c < hi:
            return i
    return len(CALIBRATION_BINS) - 1


def ensure_calibration_store(data: dict) -> dict:
    if "calibration_bins" not in data:
        data["calibration_bins"] = [
            {"lo": lo, "hi": hi, "predicted_sum": 0.0, "actual_sum": 0.0, "count": 0}
            for lo, hi in CALIBRATION_BINS
        ]
    if "calibration_history" not in data:
        data["calibration_history"] = []
    if "performance_snapshots" not in data:
        data["performance_snapshots"] = []
    return data


def record_calibration_sample(data: dict, confidence: float, is_correct: bool) -> None:
    """تسجيل عيّنة لمعايرة الثقة."""
    ensure_calibration_store(data)
    idx = _bin_index(confidence)
    b = data["calibration_bins"][idx]
    b["predicted_sum"] = b.get("predicted_sum", 0.0) + float(confidence)
    b["actual_sum"] = b.get("actual_sum", 0.0) + (1.0 if is_correct else 0.0)
    b["count"] = b.get("count", 0) + 1
    data["calibration_history"].append({
        "confidence": round(float(confidence), 3),
        "correct": bool(is_correct),
    })
    if len(data["calibration_history"]) > 300:
        data["calibration_history"] = data["calibration_history"][-300:]


def calibrate_confidence(data: dict, raw_confidence: float, min_samples: int = 8) -> dict:
    """تعديل الثقة الخام وفق معدّل النجاح التاريخي في نفس الح bucket."""
    ensure_calibration_store(data)
    raw = max(0.0, min(1.0, float(raw_confidence or 0)))
    idx = _bin_index(raw)
    b = data["calibration_bins"][idx]
    count = int(b.get("count", 0))
    if count < min_samples:
        return {
            "raw": round(raw, 3),
            "calibrated": round(raw, 3),
            "adjustment": 0.0,
            "bin": idx,
            "samples": count,
            "calibrated_available": False,
        }
    actual_rate = b["actual_sum"] / count
    predicted_avg = b["predicted_sum"] / count
    # Platt-like shrinkage toward empirical rate
    calibrated = 0.55 * raw + 0.45 * actual_rate
    calibrated = max(0.05, min(0.95, calibrated))
    return {
        "raw": round(raw, 3),
        "calibrated": round(calibrated, 3),
        "adjustment": round(calibrated - raw, 3),
        "bin": idx,
        "samples": count,
        "actual_rate_in_bin": round(actual_rate, 3),
        "predicted_avg_in_bin": round(predicted_avg, 3),
        "calibrated_available": True,
    }


def compute_brier_score(history: list[dict], limit: int = 100) -> Optional[float]:
    recent = [h for h in history[-limit:] if h.get("confidence") is not None]
    if len(recent) < 5:
        return None
    total = 0.0
    for h in recent:
        p = float(h["confidence"])
        y = 1.0 if h.get("correct") else 0.0
        total += (p - y) ** 2
    return round(total / len(recent), 4)


def build_reliability_diagram(data: dict) -> list[dict]:
    ensure_calibration_store(data)
    rows = []
    for i, b in enumerate(data["calibration_bins"]):
        count = int(b.get("count", 0))
        if count == 0:
            rows.append({
                "bin": i,
                "lo": b["lo"],
                "hi": b["hi"],
                "count": 0,
                "predicted": None,
                "actual": None,
            })
            continue
        rows.append({
            "bin": i,
            "lo": b["lo"],
            "hi": b["hi"],
            "count": count,
            "predicted": round(b["predicted_sum"] / count, 3),
            "actual": round(b["actual_sum"] / count, 3),
            "gap": round(abs(b["predicted_sum"] - b["actual_sum"]) / count, 3),
        })
    return rows


def detect_concept_drift(data: dict, window: int = 30, threshold: float = 0.15) -> dict:
    """كشف تدهور الدقة في الدفعة الأخيرة مقارنة بالتاريخ."""
    history = data.get("calibration_history", [])
    if len(history) < window * 2:
        return {"detected": False, "reason": "عيّنة غير كافية"}
    recent = history[-window:]
    prior = history[-window * 2:-window]
    r_acc = sum(1 for h in recent if h.get("correct")) / len(recent)
    p_acc = sum(1 for h in prior if h.get("correct")) / len(prior)
    drop = p_acc - r_acc
    detected = drop >= threshold
    return {
        "detected": detected,
        "recent_accuracy": round(r_acc, 3),
        "prior_accuracy": round(p_acc, 3),
        "drop": round(drop, 3),
        "threshold": threshold,
        "recommendation": "إعادة ضبط الأوزان" if detected else "مستقر",
    }


def append_performance_snapshot(data: dict, accuracy: float, brier: Optional[float]) -> None:
    ensure_calibration_store(data)
    from datetime import datetime
    data["performance_snapshots"].append({
        "timestamp": datetime.now().isoformat(),
        "accuracy": round(float(accuracy), 3),
        "brier": brier,
    })
    if len(data["performance_snapshots"]) > 120:
        data["performance_snapshots"] = data["performance_snapshots"][-120:]
