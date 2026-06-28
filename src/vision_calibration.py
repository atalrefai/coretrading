"""
vision_calibration.py — معايرة ثقة Chart Vision من نتائج Backtest.
يدعم معايرة bins التقليدية و isotonic regression.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

_BIN_MID = {
    "0.52-0.60": 0.56,
    "0.60-0.70": 0.65,
    "0.70+": 0.75,
}

_isotonic_cache: dict = {}


def _confidence_bin(raw: float) -> str:
    if raw >= 0.70:
        return "0.70+"
    if raw >= 0.60:
        return "0.60-0.70"
    return "0.52-0.60"


def _extract_calibration_trades(backtest: Optional[dict]) -> list[dict]:
    if not backtest:
        return []
    trades = backtest.get("calibration_trades") or backtest.get("recent_trades") or []
    out: list[dict] = []
    for t in trades:
        conf = t.get("confidence")
        hit = t.get("hit")
        if conf is None or hit is None:
            continue
        out.append({"confidence": float(conf), "hit": bool(hit)})
    return out


def build_isotonic_calibrator(backtest: Optional[dict], min_samples: int = 30) -> Optional[object]:
    """بناء نموذج isotonic من صفقات backtest."""
    trades = _extract_calibration_trades(backtest)
    if len(trades) < min_samples:
        return None
    try:
        from sklearn.isotonic import IsotonicRegression
    except ImportError:
        return None

    xs = np.array([t["confidence"] for t in trades], dtype=float)
    ys = np.array([1.0 if t["hit"] else 0.0 for t in trades], dtype=float)
    model = IsotonicRegression(out_of_bounds="clip", y_min=0.05, y_max=0.95)
    model.fit(xs, ys)
    return model


def get_isotonic_calibrator(backtest: Optional[dict], min_samples: int = 30) -> Optional[object]:
    """Cache isotonic model per backtest ran_at."""
    if not backtest or not backtest.get("enabled"):
        return None
    key = backtest.get("ran_at") or str(backtest.get("samples", 0))
    if key in _isotonic_cache:
        return _isotonic_cache[key]
    model = build_isotonic_calibrator(backtest, min_samples=min_samples)
    if model is not None:
        _isotonic_cache[key] = model
    return model


def calibrate_confidence_isotonic(
    raw: float,
    backtest: Optional[dict],
    min_samples: int = 30,
) -> tuple[float, dict]:
    """معايرة isotonic — تحويل الثقة الخام إلى احتمال hit فعلي."""
    meta = {"applied": False, "raw": round(raw, 3), "method": "isotonic"}
    model = get_isotonic_calibrator(backtest, min_samples=min_samples)
    if model is None:
        meta["reason"] = "insufficient_samples_or_sklearn"
        return raw, meta

    calibrated = float(model.predict([raw])[0])
    calibrated = max(0.0, min(0.95, calibrated))
    meta.update({
        "applied": True,
        "calibrated": round(calibrated, 3),
        "samples": len(_extract_calibration_trades(backtest)),
    })
    return round(calibrated, 3), meta


def calibrate_confidence(raw: float, backtest: Optional[dict]) -> tuple[float, dict]:
    """
    ضبط الثقة الخام باستخدام hit_rate الفعلي من backtest لكل bin.
    """
    meta = {"applied": False, "raw": round(raw, 3), "bin": _confidence_bin(raw), "method": "bins"}
    if not backtest or not backtest.get("enabled"):
        meta["reason"] = "no_backtest"
        return raw, meta

    calibration = backtest.get("calibration") or {}
    if not calibration:
        meta["reason"] = "no_calibration_bins"
        return raw, meta

    bin_name = _confidence_bin(raw)
    bin_data = calibration.get(bin_name)
    if not bin_data or bin_data.get("count", 0) < 5:
        meta["reason"] = "insufficient_bin_samples"
        meta["bin"] = bin_name
        return raw, meta

    hit_rate = float(bin_data.get("hit_rate", 0.5))
    expected = float(bin_data.get("expected_mid", _BIN_MID.get(bin_name, 0.55)))
    scale = hit_rate / expected if expected > 0 else 1.0
    scale = max(0.75, min(1.15, scale))

    calibrated = max(0.0, min(0.95, raw * scale))
    meta.update({
        "applied": True,
        "bin": bin_name,
        "hit_rate": hit_rate,
        "scale": round(scale, 3),
        "calibrated": round(calibrated, 3),
        "samples_in_bin": bin_data.get("count", 0),
    })
    return round(calibrated, 3), meta


def apply_live_calibration(
    raw_confidence: float,
    backtest: Optional[dict],
    enabled: bool = True,
    mode: str = "auto",
    isotonic_min_samples: int = 30,
) -> tuple[float, dict]:
    """
    معايرة حية — auto يفضّل isotonic عند توفر عيّنات كافية.
    """
    if not enabled:
        return raw_confidence, {"applied": False, "reason": "disabled"}

    mode = str(mode or "auto").lower()
    if mode in ("isotonic", "auto"):
        iso_conf, iso_meta = calibrate_confidence_isotonic(
            raw_confidence, backtest, min_samples=isotonic_min_samples,
        )
        if iso_meta.get("applied"):
            return iso_conf, iso_meta
        if mode == "isotonic":
            return raw_confidence, iso_meta

    return calibrate_confidence(raw_confidence, backtest)
