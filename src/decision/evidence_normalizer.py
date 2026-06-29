"""
evidence_normalizer.py — تحويل الإشارات إلى توزيعات احتمالية معايرة.
"""

from __future__ import annotations

import math

ACTIONS = ("BUY", "SELL", "HOLD")


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(v or 0)))


def norm_confidence(conf: float, scale_0_10: bool = False) -> float:
    c = float(conf or 0)
    if scale_0_10 and c > 1.0:
        c /= 10.0
    return _clamp(c)


def action_to_probabilities(action: str, confidence: float, scale_0_10: bool = False) -> dict[str, float]:
    """تحويل إشارة + ثقة إلى توزيع احتمالي."""
    act = str(action or "HOLD").upper()
    if act not in ACTIONS:
        act = "HOLD"
    conf = norm_confidence(confidence, scale_0_10=scale_0_10)
    hold_p = max(0.05, 1.0 - conf) if act != "HOLD" else max(0.35, conf)
    dir_p = conf if act != "HOLD" else (1.0 - hold_p) / 2
    probs = {"BUY": 0.0, "SELL": 0.0, "HOLD": 0.0}
    if act == "BUY":
        probs["BUY"] = dir_p
        probs["SELL"] = (1.0 - hold_p - dir_p) * 0.5
        probs["HOLD"] = hold_p
    elif act == "SELL":
        probs["SELL"] = dir_p
        probs["BUY"] = (1.0 - hold_p - dir_p) * 0.5
        probs["HOLD"] = hold_p
    else:
        probs["HOLD"] = hold_p
        probs["BUY"] = (1.0 - hold_p) / 2
        probs["SELL"] = (1.0 - hold_p) / 2
    total = sum(probs.values()) or 1.0
    return {k: v / total for k, v in probs.items()}


def calibrate_confidence(engine_id: str, raw: float, config: dict) -> float:
    """
    معايرة بسيطة per-engine — تُستبدل بمنحنيات Isotonic لاحقاً.
    """
    raw = norm_confidence(raw, scale_0_10=engine_id == "analyze")
    curves = (config.get("zcte") or {}).get("calibration_curves", {})
    curve = curves.get(engine_id, {})
    bias = float(curve.get("bias", 0.0))
    scale = float(curve.get("scale", 1.0))
    calibrated = _clamp((raw + bias) * scale)
    return round(calibrated, 4)


def signal_to_score(action: str) -> float:
    s = str(action or "HOLD").upper()
    if s == "BUY":
        return 0.8
    if s == "SELL":
        return 0.2
    return 0.5


def log_odds_ratio(probs: dict[str, float], eps: float = 1e-6) -> float:
    """log P(BUY) - log P(SELL) للدمج البايزي."""
    pb = max(eps, probs.get("BUY", 0))
    ps = max(eps, probs.get("SELL", 0))
    return math.log(pb) - math.log(ps)
