"""
signal_presenter.py — عرض منظم لنتائج إشارة النموذج بالعربية
"""

from typing import Optional


SIGNAL_AR = {"BUY": "شراء", "SELL": "بيع", "HOLD": "انتظار (لا تداول)"}
TRADE_TYPE_AR = {
    "scalp": "سكالبينغ (صفقة سريعة)",
    "swing": "سوينغ (صفقة متوسطة)",
    "position": "مركز (صفقة طويلة)",
}


def _fmt_confidence(conf: Optional[float]) -> tuple[float, str]:
    """توحيد الثقة إلى مقياس /10 مع نص عربي."""
    if conf is None:
        return 0, "غير محددة"
    c = float(conf)
    if c > 10:
        c10 = round(c / 10, 1)
    else:
        c10 = round(c, 1)
    if c10 >= 8:
        label = "عالية — إشارة قوية"
    elif c10 >= 6:
        label = "متوسطة — مقبولة بحذر"
    elif c10 >= 4:
        label = "منخفضة — يُفضّل الانتظار"
    else:
        label = "ضعيفة جداً — لا تداول"
    return c10, label


def build_signal_display(
    signal: dict,
    market_condition: str = "",
    session: str = "",
) -> dict:
    """بطاقات منظمة لعرض نتيجة التحليل بدون انتظار استدلال إضافي."""
    sig = str(signal.get("signal", "HOLD")).upper()
    conf_raw = signal.get("adjusted_confidence", signal.get("confidence"))
    conf10, conf_label = _fmt_confidence(conf_raw)
    reason = signal.get("reason") or "لم يُقدّم النموذج سبباً واضحاً."
    invalidation = signal.get("invalidation") or "—"
    trade_type = TRADE_TYPE_AR.get(
        str(signal.get("trade_type", "")).lower(),
        signal.get("trade_type") or "—",
    )
    confluence = signal.get("timeframe_confluence") or []
    rr = signal.get("risk_reward")
    dl = signal.get("dynamic_levels") or {}

    action_hint = {
        "BUY": "النموذج يرى فرصة شراء — راقب نقطة الدخول ووقف الخسارة قبل التنفيذ.",
        "SELL": "النموذج يرى فرصة بيع — تأكد من توافق الاتجاه مع الإطارات الأعلى.",
        "HOLD": "النموذج يوصي بعدم الدخول الآن — انتظر إشارة أوضح أو انتهاء ضوضاء السوق.",
    }.get(sig, "")

    if sig == "HOLD" and ("session" in reason.lower() or "london" in reason.lower()):
        action_hint += " يبدو أن جلسة لندن نشطة والسوق يحتاج وضوحاً أكبر قبل الدخول."

    cards = [
        {
            "id": "decision",
            "title": "القرار",
            "value": SIGNAL_AR.get(sig, sig),
            "detail": action_hint,
            "tone": {"BUY": "positive", "SELL": "negative", "HOLD": "neutral"}.get(sig, "neutral"),
        },
        {
            "id": "confidence",
            "title": "مستوى الثقة",
            "value": f"{conf10}/10",
            "detail": conf_label,
            "tone": "positive" if conf10 >= 7 else "neutral" if conf10 >= 5 else "negative",
        },
        {
            "id": "reason",
            "title": "السبب",
            "value": reason,
            "detail": "تفسير النموذج لقراره",
            "tone": "neutral",
        },
        {
            "id": "invalidation",
            "title": "متى يُلغى القرار؟",
            "value": invalidation,
            "detail": "إذا تحقق هذا الشرط، تجاهل الإشارة",
            "tone": "neutral",
        },
        {
            "id": "trade_type",
            "title": "نوع الصفقة المقترح",
            "value": trade_type,
            "detail": "أسلوب التداول الذي يتناسب مع الإشارة",
            "tone": "neutral",
        },
    ]

    levels = []
    entry = signal.get("entry_zone")
    if entry:
        levels.append({"label": "منطقة الدخول", "value": str(entry)})
    if signal.get("stop_loss"):
        levels.append({"label": "وقف الخسارة (SL)", "value": f"{signal['stop_loss']}"})
    for key, label in (
        ("take_profit_1", "جني أرباح 1"),
        ("take_profit_2", "جني أرباح 2"),
        ("take_profit_3", "جني أرباح 3"),
        ("take_profit", "جني الأرباح"),
    ):
        if signal.get(key):
            levels.append({"label": label, "value": f"{signal[key]}"})
            break

    meta = []
    if confluence:
        meta.append({"label": "توافق الإطارات", "value": " + ".join(confluence)})
    if rr is not None:
        meta.append({"label": "نسبة المخاطرة/العائد", "value": f"1:{rr}"})
    elif dl.get("enabled") and dl.get("risk_reward"):
        meta.append({"label": "نسبة المخاطرة/العائد", "value": f"1:{dl['risk_reward']}"})
    if dl.get("enabled"):
        meta.append({
            "label": "SL/TP ديناميكي",
            "value": f"ATR×{dl.get('sl_multiplier', '—')} / ×{dl.get('tp_multiplier', '—')}",
        })
        if dl.get("method"):
            meta.append({"label": "طريقة المستويات", "value": dl["method"]})
    if session:
        meta.append({"label": "جلسة التداول", "value": session})
    if market_condition:
        meta.append({"label": "حالة السوق", "value": market_condition})

    summary_lines = [
        f"القرار: {SIGNAL_AR.get(sig, sig)} بثقة {conf10}/10 ({conf_label}).",
        f"السبب: {reason}",
    ]
    if sig == "HOLD":
        summary_lines.append("التوصية العملية: لا تفتح صفقة جديدة حتى تتغير المؤشرات أو يتحسن التوافق بين الإطارات.")
    elif levels:
        summary_lines.append("راجع مستويات SL/TP أدناه قبل التنفيذ.")

    return {
        "cards": cards,
        "levels": levels,
        "meta": meta,
        "summary": " ".join(summary_lines),
        "signal_ar": SIGNAL_AR.get(sig, sig),
        "confidence_10": conf10,
        "confidence_label": conf_label,
    }


def build_explain_prompt(signal: dict, market_condition: str = "", session: str = "") -> str:
    """Prompt قصير لشرح النتيجة بالعربية (استدلال سريع)."""
    import json
    payload = {
        "signal": signal.get("signal"),
        "confidence": signal.get("confidence"),
        "reason": signal.get("reason"),
        "invalidation": signal.get("invalidation"),
        "trade_type": signal.get("trade_type"),
        "timeframe_confluence": signal.get("timeframe_confluence"),
        "market_condition": market_condition,
        "session": session,
    }
    return (
        "أنت محلل تداول. اشرح للمتداول العربي نتيجة التحليل التالية بفقرتين قصيرتين فقط:\n"
        "1) ماذا يعني القرار عملياً؟\n"
        "2) ماذا يفعل الآن (يدخل / ينتظر / ماذا يراقب)؟\n"
        "لا تكرر JSON. لا تستخدم إنجليزية.\n\n"
        f"البيانات:\n{json.dumps(payload, ensure_ascii=False)}\n\n"
        "الشرح:"
    )
