"""
explainable_decision.py — شجرة تفسير نصية للقرار الموحّد.
"""

from __future__ import annotations

from typing import Any, Optional


def build_explainable_tree(
    signal: dict,
    votes: list[dict],
    decision_meta: dict[str, Any],
    snapshot: Any,
) -> dict[str, Any]:
    """بناء شجرة تفسير هيكلية للعرض في اللوحة."""
    action = signal.get("signal", "HOLD")
    conf = signal.get("adjusted_confidence", signal.get("confidence", 0))
    probs = (decision_meta.get("confidence_breakdown") or {}).get("probabilities", {})
    mqs = decision_meta.get("market_quality") or {}
    regime = decision_meta.get("market_regime") or {}

    nodes = []

    # جذر
    nodes.append({
        "id": "root",
        "label": f"القرار النهائي: {action}",
        "detail": f"ثقة {conf}/10",
        "level": 0,
    })

    # مصادر الأصوات
    for i, v in enumerate(votes):
        nodes.append({
            "id": f"vote_{v['source']}",
            "parent": "root",
            "label": f"{v['source'].upper()} → {v['action']}",
            "detail": f"وزن {v.get('weight', 0):.0%}",
            "level": 1,
            "agrees": v["action"] == action,
        })

    # احتمالات
    if probs:
        prob_txt = " | ".join(f"{k}: {v:.0%}" for k, v in probs.items() if v > 0.05)
        nodes.append({
            "id": "probs",
            "parent": "root",
            "label": "التوزيع الاحتمالي",
            "detail": prob_txt,
            "level": 1,
        })

    # جودة السوق
    if mqs.get("enabled"):
        nodes.append({
            "id": "mqs",
            "parent": "root",
            "label": f"جودة السوق MQS {mqs.get('score')}",
            "detail": "، ".join(mqs.get("factors", [])[:3]) or mqs.get("grade", ""),
            "level": 1,
            "warn": mqs.get("score", 100) < 45,
        })

    # نظام السوق
    if regime.get("ar"):
        nodes.append({
            "id": "regime",
            "parent": "root",
            "label": f"نظام: {regime.get('ar')}",
            "detail": snapshot.condition if snapshot else "",
            "level": 1,
        })

    # معايرة
    cal = signal.get("calibration")
    if cal and cal.get("enabled"):
        nodes.append({
            "id": "calibration",
            "parent": "root",
            "label": "معايرة الثقة",
            "detail": f"WR {cal.get('win_rate')}% × {cal.get('multiplier')}",
            "level": 1,
        })

    # مستويات ديناميكية
    dl = signal.get("dynamic_levels")
    if dl and dl.get("enabled"):
        nodes.append({
            "id": "levels",
            "parent": "root",
            "label": f"SL/TP ديناميكي (RR {dl.get('risk_reward')})",
            "detail": f"ATR×{dl.get('sl_multiplier')} / ×{dl.get('tp_multiplier')}",
            "level": 1,
        })

    # تحذيرات
    for i, w in enumerate(decision_meta.get("pre_trade_warnings") or []):
        nodes.append({
            "id": f"warn_{i}",
            "parent": "root",
            "label": w.get("text", "")[:60],
            "detail": w.get("level", "info"),
            "level": 1,
            "warn": w.get("level") in ("high", "medium"),
        })

    # استقرار
    if signal.get("stability_hold"):
        nodes.append({
            "id": "stability",
            "parent": "root",
            "label": "تثبيت الاتجاه",
            "detail": f"انتظار تأكيد {signal.get('pending_direction', '')}",
            "level": 1,
            "warn": True,
        })

    summary_lines = _build_summary_lines(signal, votes, decision_meta)
    return {
        "enabled": True,
        "nodes": nodes,
        "summary_lines": summary_lines,
        "headline": summary_lines[0] if summary_lines else f"{action} بثقة {conf}/10",
    }


def _build_summary_lines(
    signal: dict,
    votes: list[dict],
    decision_meta: dict,
) -> list[str]:
    lines = []
    action = signal.get("signal", "HOLD")
    agreeing = [v["source"].upper() for v in votes if v.get("action") == action and action != "HOLD"]
    conflicting = [v["source"].upper() for v in votes if v.get("action") not in (action, "HOLD") and v.get("action") != "HOLD"]

    if action == "HOLD":
        lines.append("القرار: انتظار — لا اتفاق كافٍ أو جودة سوق ضعيفة.")
    elif agreeing:
        lines.append(f"القرار: {action} — اتفاق من: {', '.join(agreeing)}.")
    else:
        lines.append(f"القرار: {action} — بدون اتفاق مصادر واضح.")

    if conflicting:
        lines.append(f"تعارض مع: {', '.join(conflicting)}.")

    if signal.get("atie_conflict"):
        lines.append("تعارض LLM و ATIE — تم تطبيق حل احتمالي أو تخفيض ثقة.")
    if signal.get("vision_override"):
        lines.append("تجاوز بصري نشط — الرؤية غيّرت الاتجاه.")
    if signal.get("mqs_hold"):
        lines.append("MQS منخفض — أُجبر القرار على HOLD.")

    delta = decision_meta.get("decision_delta") or {}
    if delta.get("has_previous") and delta.get("signal_changed"):
        lines.append(
            f"تغيّر من {delta.get('previous_signal')} إلى {delta.get('current_signal')} "
            f"(Δثقة {delta.get('confidence_delta', 0):+.1f})."
        )

    return lines
