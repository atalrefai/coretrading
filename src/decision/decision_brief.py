"""
decision_brief.py — ملخص تفسيري لأساس اتخاذ القرار (للوحة التحكم).
"""

from __future__ import annotations

from typing import Any


def build_decision_brief(meta: Any, config: dict) -> dict[str, Any]:
    """قائمة منظمة: على أي أساس تم اتخاذ القرار."""
    audit = meta.audit_trail or {}
    weights = audit.get("weights", {})
    reliabilities = audit.get("reliabilities", {})
    votes = audit.get("votes", [])
    fused = audit.get("fused", {})

    engines = []
    for v in votes:
        eid = v.get("engine_id", "")
        engines.append({
            "engine": eid,
            "engine_label": _label(eid),
            "action": v.get("action", "HOLD"),
            "confidence": round(float(v.get("calibrated_confidence", 0)) * 100, 1),
            "weight_pct": round(float(weights.get(eid, 0)) * 100, 1),
            "reliability_pct": round(float(reliabilities.get(eid, 0.55)) * 100, 1),
            "reason": _engine_reason(meta, eid),
        })

    supporters = [e for e in engines if e["action"] == meta.action and meta.action in ("BUY", "SELL")]
    opposers = [e for e in engines if e["action"] in ("BUY", "SELL") and e["action"] != meta.action]

    axes = [
        {"axis": "جودة الاتجاه", "score": _axis_score(fused, "direction"), "detail": _prob_detail(fused, meta.action)},
        {"axis": "توافق المحركات", "score": round((1 - meta.conflict_index) * 100), "detail": f"{len(supporters)} مؤيد / {len(opposers)} معارض"},
        {"axis": "قوة الإشارة", "score": round(meta.fused_confidence * 100), "detail": f"ثقة مدمجة {meta.fused_confidence:.0%}"},
        {"axis": "Decision Score", "score": meta.decision_score, "detail": f"وضع التنفيذ: {meta.execution_mode}"},
    ]

    rationale = []
    if supporters:
        names = ", ".join(s["engine_label"] for s in supporters[:4])
        rationale.append(f"الأغلبية الموزونة تدعم {meta.action} عبر: {names}")
    if opposers:
        names = ", ".join(o["engine_label"] for o in opposers[:3])
        rationale.append(f"محركات معارضة: {names} — تم تخفيض الحجم بدل الإيقاف")
    if meta.conflict_index > 0.4:
        rationale.append(f"تعارض {meta.conflict_index:.0%} → حجم {meta.position_size_multiplier:.0%} من الطبيعي")
    if meta.execution_mode == "WAIT":
        rationale.append("انتظار شمعة تأكيد — إعادة تحليل تلقائية عند الشمعة التالية")
    if meta.execution_mode == "PROBE":
        rationale.append("صفقة تجريبية صغيرة لاختبار الاتجاه")

    return {
        "action": meta.action,
        "display_action": "HOLD" if meta.action == "WAIT" else meta.action,
        "decision_score": meta.decision_score,
        "execution_mode": meta.execution_mode,
        "position_size_multiplier": meta.position_size_multiplier,
        "conflict_index": meta.conflict_index,
        "fused_probabilities": meta.fused_probabilities,
        "engines": engines,
        "supporters": supporters,
        "opposers": opposers,
        "axes": axes,
        "rationale": rationale,
        "warnings": meta.warnings,
        "method": "ZCTE Meta Decision v1.1",
    }


def _label(engine_id: str) -> str:
    labels = {
        "analyze": "Analyze (LLM)",
        "atie": "ATIE",
        "ml": "Machine Learning",
        "rl": "Reinforcement Learning",
        "vision": "Chart Vision",
        "indicators": "المؤشرات الفنية",
        "quant": "Quant",
        "news": "الأخبار",
        "session_bias": "انحياز الجلسة",
    }
    return labels.get(engine_id, engine_id)


def _engine_reason(meta, engine_id: str) -> str:
    for ev in meta.evidence or []:
        if ev.engine_id == engine_id and ev.reasons:
            return ev.reasons[0].get("reason", "")[:120]
    return ""


def _axis_score(fused: dict, kind: str) -> int:
    if kind == "direction":
        probs = fused.get("probabilities", {})
        best = fused.get("best_action", "HOLD")
        p_best = float(probs.get(best, 0))
        p_opp = float(probs.get("SELL" if best == "BUY" else "BUY", 0))
        return int(max(0, min(100, (p_best - p_opp) * 100)))
    return 0


def _prob_detail(fused: dict, action: str) -> str:
    probs = fused.get("probabilities", {})
    return f"P({action})={float(probs.get(action, 0)):.0%}"
