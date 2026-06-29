"""
meta_ai_layer.py — توليد سرد تفسيري للقرار (قواعد + LLM اختياري).
"""

from __future__ import annotations

from typing import Any, Callable, Optional

ExplainFn = Callable[[str], str]
_explain_fn: Optional[ExplainFn] = None


def register_meta_llm(fn: ExplainFn) -> None:
    """تسجيل دالة شرح LLM (مثلاً model.explain_signal)."""
    global _explain_fn
    _explain_fn = fn


def build_meta_narrative(brief: dict, meta: Any = None) -> str:
    """فقرة عربية تلخص لماذا اتُخذ القرار."""
    if not brief:
        return ""

    action = brief.get("display_action") or brief.get("action", "HOLD")
    score = brief.get("decision_score", 0)
    mode = brief.get("execution_mode", "SKIP")
    conflict = brief.get("conflict_index", 0)

    parts = [
        f"القرار النهائي: {action} بدرجة {score}/100 في وضع {mode}.",
    ]

    supporters = brief.get("supporters") or []
    opposers = brief.get("opposers") or []
    if supporters:
        names = ", ".join(s["engine_label"] for s in supporters[:4])
        parts.append(f"المحركات الداعمة: {names}.")
    if opposers:
        names = ", ".join(o["engine_label"] for o in opposers[:3])
        parts.append(f"محركات معارضة (تم احتواؤها): {names}.")

    if conflict > 0.35:
        parts.append(
            f"التعارض {conflict:.0%} — تم تخفيض الحجم بدل إيقاف التداول."
        )

    for line in brief.get("rationale") or []:
        if line not in parts:
            parts.append(line)

    return " ".join(parts)


def _build_llm_prompt(brief: dict) -> str:
    engines = brief.get("engines") or []
    votes = "\n".join(
        f"- {e.get('engine_label', e.get('engine'))}: {e.get('action')} "
        f"(ثقة {e.get('confidence')}%, وزن {e.get('weight_pct')}%)"
        for e in engines[:8]
    )
    return (
        "أنت محلل تداول. لخّص قرار ZCTE في 2-3 جمل عربية واضحة بدون توصية جديدة.\n"
        f"القرار: {brief.get('display_action') or brief.get('action')} | "
        f"Score: {brief.get('decision_score')}/100 | "
        f"وضع: {brief.get('execution_mode')} | "
        f"تعارض: {round((brief.get('conflict_index') or 0) * 100)}%\n"
        f"أصوات المحركات:\n{votes}\n"
        f"أسباب: {'; '.join((brief.get('rationale') or [])[:4])}"
    )


def try_llm_meta_narrative(
    brief: dict,
    config: Optional[dict] = None,
    explain_fn: Optional[ExplainFn] = None,
) -> str:
    """محاولة توليد سرد عبر LLM — يُرجع نصاً فارغاً عند الفشل."""
    cfg = (config or {}).get("zcte", {})
    if not cfg.get("meta_ai_llm_enabled"):
        return ""

    fn = explain_fn or _explain_fn
    if not fn:
        return ""

    max_tokens = int(cfg.get("meta_ai_max_tokens", 120))
    prompt = _build_llm_prompt(brief)
    try:
        text = fn(prompt, max_tokens=max_tokens) if _accepts_max_tokens(fn) else fn(prompt)
        return str(text or "").strip()[:600]
    except Exception:  # noqa: BLE001
        return ""


def _accepts_max_tokens(fn: ExplainFn) -> bool:
    import inspect
    try:
        sig = inspect.signature(fn)
        return "max_tokens" in sig.parameters
    except (TypeError, ValueError):
        return False


def enrich_brief_with_meta(
    brief: dict,
    meta: Any = None,
    config: Optional[dict] = None,
    explain_fn: Optional[ExplainFn] = None,
) -> dict:
    """إضافة narrative وتوصية تنفيذ."""
    brief = dict(brief)
    rule_narrative = build_meta_narrative(brief, meta)
    brief["meta_narrative_rule"] = rule_narrative
    brief["meta_recommendation"] = _execution_recommendation(brief)

    llm_narrative = try_llm_meta_narrative(brief, config, explain_fn=explain_fn)
    if llm_narrative:
        brief["meta_narrative_llm"] = llm_narrative
        brief["meta_narrative"] = llm_narrative
    else:
        brief["meta_narrative"] = rule_narrative

    return brief


def _execution_recommendation(brief: dict) -> str:
    mode = brief.get("execution_mode", "SKIP")
    mapping = {
        "FULL": "تنفيذ بالحجم الكامل — إجماع قوي",
        "NORMAL": "تنفيذ عادي",
        "REDUCED": "تنفيذ بحجم مخفّض بسبب تعارض معتدل",
        "PROBE": "صفقة تجريبية صغيرة",
        "WAIT": "انتظار شمعة تأكيد ثم إعادة تحليل",
        "SKIP": "عدم الدخول — الثقة الكلية غير كافية",
    }
    return mapping.get(mode, mode)
