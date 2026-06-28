"""
vision_feedback.py — توصيات ضبط العتبات من نتائج Backtest (حلقة feedback).
"""

from __future__ import annotations

from typing import Any, Optional


def compute_vision_feedback(
    backtest: Optional[dict],
    config: Optional[dict] = None,
) -> dict:
    """
    توصيات لضبط min_confidence / override_threshold بناءً على أداء backtest.
    """
    cfg = (config or {}).get("chart_vision_engine", {})
    min_conf = float(cfg.get("min_confidence", 0.52))
    override = float(cfg.get("override_threshold", 0.72))

    empty = {
        "enabled": False,
        "recommendations": [],
        "suggested_min_confidence": min_conf,
        "suggested_override_threshold": override,
        "has_changes": False,
        "summary": "شغّل Backtest لتوليد توصيات",
    }
    if not backtest or not backtest.get("enabled"):
        return empty

    samples = int(backtest.get("samples", 0))
    win_rate = float(backtest.get("win_rate", 0))
    recommendations: list[str] = []
    suggested_min = min_conf
    suggested_override = override

    if samples < 20:
        return {
            **empty,
            "enabled": True,
            "samples": samples,
            "win_rate": win_rate,
            "has_changes": False,
            "summary": f"عيّنات قليلة ({samples}) — تحتاج ≥20 لتوصيات موثوقة",
        }

    if win_rate < 0.42:
        suggested_min = min(0.62, min_conf + 0.06)
        suggested_override = min(0.82, override + 0.05)
        recommendations.append("Win Rate منخفض — ارفع min_confidence وoverride_threshold")
    elif win_rate < 0.48:
        suggested_min = min(0.58, min_conf + 0.03)
        recommendations.append("Win Rate دون 48% — ارفع min_confidence قليلاً")
    elif win_rate > 0.58:
        suggested_min = max(0.48, min_conf - 0.02)
        recommendations.append("Win Rate جيد — يمكن خفض min_confidence طفيفاً")

    by_signal = backtest.get("by_signal") or {}
    buy_hr = (by_signal.get("BUY") or {}).get("hit_rate")
    sell_hr = (by_signal.get("SELL") or {}).get("hit_rate")
    if buy_hr is not None and sell_hr is not None:
        if buy_hr > sell_hr + 0.12:
            recommendations.append("BUY أدق من SELL — فضّل إشارات الشراء البصرية")
        elif sell_hr > buy_hr + 0.12:
            recommendations.append("SELL أدق من BUY — فضّل إشارات البيع البصرية")

    by_regime = backtest.get("by_regime") or {}
    ranging = by_regime.get("ranging", {})
    if ranging.get("count", 0) >= 8 and ranging.get("hit_rate", 1) < 0.38:
        recommendations.append("ضعف في السوق العرضي — تجنّب override في ranging")

    calibration = backtest.get("calibration") or {}
    high_bin = calibration.get("0.70+")
    if high_bin and high_bin.get("count", 0) >= 5 and high_bin.get("hit_rate", 0) < 0.45:
        suggested_override = min(0.85, override + 0.08)
        recommendations.append("ثقة 70%+ غير موثوقة — ارفع override_threshold")

    changed = (
        round(suggested_min, 3) != round(min_conf, 3)
        or round(suggested_override, 3) != round(override, 3)
    )

    return {
        "enabled": True,
        "samples": samples,
        "win_rate": round(win_rate, 3),
        "recommendations": recommendations,
        "suggested_min_confidence": round(suggested_min, 3),
        "suggested_override_threshold": round(suggested_override, 3),
        "current_min_confidence": min_conf,
        "current_override_threshold": override,
        "has_changes": changed,
        "summary": recommendations[0] if recommendations else f"Win Rate {win_rate:.0%} — الإعدادات مناسبة",
        "by_signal": by_signal,
        "by_regime": by_regime,
    }


def apply_feedback_thresholds(
    config: dict,
    backtest: Optional[dict] = None,
    *,
    force: bool = False,
) -> dict:
    """
    تطبيق توصيات min_confidence / override_threshold على الإعدادات في الذاكرة.
    يُرجع dict يتضمن القيم الجديدة وما إذا تغيّر شيء.
    """
    cfg = config or {}
    vc = cfg.setdefault("chart_vision_engine", {})
    fb = compute_vision_feedback(backtest, cfg)

    if not fb.get("enabled"):
        return {"applied": False, "reason": fb.get("summary", "no_feedback"), "feedback": fb}

    if not fb.get("has_changes") and not force:
        return {
            "applied": False,
            "reason": "no_changes",
            "feedback": fb,
            "min_confidence": vc.get("min_confidence"),
            "override_threshold": vc.get("override_threshold"),
        }

    old_min = float(vc.get("min_confidence", 0.52))
    old_override = float(vc.get("override_threshold", 0.72))
    new_min = float(fb["suggested_min_confidence"])
    new_override = float(fb["suggested_override_threshold"])

    vc["min_confidence"] = round(new_min, 3)
    vc["override_threshold"] = round(new_override, 3)

    return {
        "applied": True,
        "feedback": fb,
        "min_confidence": round(new_min, 3),
        "override_threshold": round(new_override, 3),
        "previous_min_confidence": round(old_min, 3),
        "previous_override_threshold": round(old_override, 3),
    }
