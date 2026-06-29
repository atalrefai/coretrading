"""
calibration_store.py — تخزين دائم لمنحنيات معايرة الثقة per-engine.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent.parent
CALIBRATION_PATH = ROOT / "data" / "zcte_calibration.json"
_lock = threading.RLock()


def _default_store() -> dict:
    return {
        "version": 1,
        "engines": {},
        "updated_at": None,
    }


def load_calibration_store() -> dict:
    with _lock:
        if CALIBRATION_PATH.exists():
            try:
                with open(CALIBRATION_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        return _default_store()


def save_calibration_store(data: dict) -> None:
    with _lock:
        CALIBRATION_PATH.parent.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = datetime.now().isoformat()
        with open(CALIBRATION_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


def get_engine_curve(engine_id: str) -> dict:
    store = load_calibration_store()
    return store.get("engines", {}).get(engine_id, {"bias": 0.0, "scale": 1.0, "bins": [], "samples": []})


def get_calibration_samples(engine_id: str) -> list[dict]:
    curve = get_engine_curve(engine_id)
    return list(curve.get("samples") or [])


def append_calibration_sample(
    engine_id: str,
    confidence: float,
    outcome: float,
    max_samples: int = 400,
) -> None:
    """إضافة عينة لمعايرة isotonic."""
    store = load_calibration_store()
    engines = store.setdefault("engines", {})
    curve = engines.setdefault(engine_id, {"bias": 0.0, "scale": 1.0, "samples": []})
    samples = curve.setdefault("samples", [])
    samples.append({
        "confidence": round(max(0.0, min(1.0, float(confidence))), 4),
        "outcome": 1.0 if float(outcome) >= 0.5 else 0.0,
    })
    curve["samples"] = samples[-max_samples:]
    save_calibration_store(store)


def update_engine_curve(engine_id: str, bias_delta: float = 0.0, scale: float | None = None) -> dict:
    store = load_calibration_store()
    engines = store.setdefault("engines", {})
    curve = engines.setdefault(engine_id, {"bias": 0.0, "scale": 1.0, "samples": 0})
    curve["bias"] = round(float(curve.get("bias", 0)) + bias_delta, 5)
    if scale is not None:
        curve["scale"] = round(float(scale), 5)
    curve["samples"] = int(curve.get("samples", 0)) + 1
    save_calibration_store(store)
    return curve


def calibrate_with_store(engine_id: str, raw: float, config: dict) -> float:
    """معايرة من الملف + config + isotonic + atie/vision عند الحاجة."""
    from src.decision.evidence_normalizer import norm_confidence

    raw_n = norm_confidence(raw, scale_0_10=(engine_id == "analyze"))
    curve = get_engine_curve(engine_id)
    cfg_curves = (config.get("zcte") or {}).get("calibration_curves", {}).get(engine_id, {})
    bias = float(curve.get("bias", 0)) + float(cfg_curves.get("bias", 0))
    scale = float(curve.get("scale", 1.0)) * float(cfg_curves.get("scale", 1.0))
    calibrated = max(0.0, min(1.0, (raw_n + bias) * scale))

    zcte = (config or {}).get("zcte", {})
    cal_mode = str(zcte.get("calibration_mode", "auto")).lower()
    min_samples = int(zcte.get("isotonic_min_samples", 30))
    if cal_mode in ("auto", "isotonic"):
        try:
            from src.decision.zcte_isotonic import calibrate_isotonic
            iso_val, iso_meta = calibrate_isotonic(
                engine_id, calibrated, min_samples=min_samples,
            )
            if iso_meta.get("applied"):
                calibrated = iso_val
            elif cal_mode == "isotonic":
                pass
        except Exception:  # noqa: BLE001
            pass

    if engine_id == "atie":
        try:
            from src.adaptive_knowledge import AdaptiveKnowledgeStore
            from src.atie_calibration import calibrate_confidence as atie_cal
            ie = (config or {}).get("intelligence_engine", {})
            ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
            block = atie_cal(ak._data, raw_n)
            if block.get("calibrated_available"):
                calibrated = 0.5 * calibrated + 0.5 * float(block["calibrated"])
        except Exception:  # noqa: BLE001
            pass

    if engine_id == "vision":
        try:
            from src.vision_calibration import calibrate_confidence as vision_cal
            cal, _meta = vision_cal(raw_n, None)
            calibrated = 0.5 * calibrated + 0.5 * float(cal)
        except Exception:  # noqa: BLE001
            pass

    return round(calibrated, 4)
