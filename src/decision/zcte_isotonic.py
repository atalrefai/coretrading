"""
zcte_isotonic.py — معايرة Isotonic لجميع محركات ZCTE.
"""

from __future__ import annotations

import threading
from typing import Optional

_lock = threading.RLock()
_models: dict[str, object] = {}


def record_sample(engine_id: str, confidence: float, outcome: float, max_samples: int = 400) -> None:
    """تسجيل عينة (ثقة، نتيجة 0/1) لبناء منحنى isotonic."""
    from src.decision.calibration_store import append_calibration_sample

    append_calibration_sample(engine_id, float(confidence), float(outcome), max_samples=max_samples)
    with _lock:
        _models.pop(engine_id, None)


def _build_model(engine_id: str, min_samples: int) -> Optional[object]:
    from src.decision.calibration_store import get_calibration_samples

    samples = get_calibration_samples(engine_id)
    if len(samples) < min_samples:
        return None
    try:
        from sklearn.isotonic import IsotonicRegression
    except ImportError:
        return None

    xs = [s["confidence"] for s in samples]
    ys = [s["outcome"] for s in samples]
    model = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    model.fit(xs, ys)
    return model


def get_isotonic_model(engine_id: str, min_samples: int = 30) -> Optional[object]:
    with _lock:
        if engine_id in _models:
            return _models[engine_id]
    model = _build_model(engine_id, min_samples)
    if model is not None:
        with _lock:
            _models[engine_id] = model
    return model


def calibrate_isotonic(
    engine_id: str,
    raw: float,
    *,
    min_samples: int = 30,
) -> tuple[float, dict]:
    """تطبيق isotonic إن توفرت عيّنة كافية."""
    meta = {"applied": False, "method": "isotonic", "engine_id": engine_id, "samples": 0}
    model = get_isotonic_model(engine_id, min_samples=min_samples)
    from src.decision.calibration_store import get_calibration_samples

    meta["samples"] = len(get_calibration_samples(engine_id))
    if model is None:
        return raw, meta
    try:
        calibrated = float(model.predict([raw])[0])
        meta["applied"] = True
        return max(0.0, min(1.0, calibrated)), meta
    except Exception as exc:  # noqa: BLE001
        meta["error"] = str(exc)
        return raw, meta


def invalidate_cache(engine_id: Optional[str] = None) -> None:
    with _lock:
        if engine_id:
            _models.pop(engine_id, None)
        else:
            _models.clear()
