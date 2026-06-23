"""
signal_fusion.py — طبقة دمج الإشارات بين LLM و ATIE
"""

from typing import Any, Optional


def fuse_signals(
    llm_signal: dict,
    atie_report: dict,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    historical_accuracy: Optional[float] = None,
) -> dict:
    """
    دمج نتائج LLM و ATIE مع مقارنة ودرجة ثقة نهائية.
    يُكمّل fuse_with_llm_signal في ATIE بمعلومات إضافية.
    """
    from src.atie_runner import ATIERunner

    if not atie_report or not atie_report.get("enabled"):
        fused = dict(llm_signal)
        fused["fusion"] = _build_fusion_meta(llm_signal, None, "llm_only")
        return fused

    runner = ATIERunner.get()
    fused = runner.engine.fuse_with_llm_signal(atie_report, llm_signal)

    atie_action = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
    atie_conf = float(atie_report.get("10_confidence_score", {}).get("overall", 0) or 0)
    llm_action = llm_signal.get("signal", "HOLD")
    llm_conf = float(llm_signal.get("confidence", 5))
    if llm_conf > 10:
        llm_conf = llm_conf / 10

    agreement = atie_action == llm_action and atie_action != "HOLD"
    conflict = (
        atie_action != llm_action
        and atie_action != "HOLD"
        and llm_action != "HOLD"
    )

    final_conf = _compute_final_confidence(
        llm_conf, atie_conf, agreement, conflict,
        quant_report, news_context, historical_accuracy,
    )
    fused["confidence"] = round(final_conf, 1)
    fused["adjusted_confidence"] = round(final_conf, 1)
    fused["llm_decision"] = llm_action
    fused["atie_decision"] = atie_action
    fused["fusion"] = _build_fusion_meta(
        fused, atie_report,
        "agreement" if agreement else "conflict" if conflict else "partial",
        final_conf, quant_report, news_context,
    )
    return fused


def _compute_final_confidence(
    llm_conf: float,
    atie_conf: float,
    agreement: bool,
    conflict: bool,
    quant_report: Optional[dict],
    news_context: Optional[dict],
    historical_accuracy: Optional[float],
) -> float:
    base = (llm_conf + atie_conf * 10) / 2
    if agreement:
        base *= 1.12
    elif conflict:
        base *= 0.65
    if quant_report and quant_report.get("enabled"):
        q_grade = quant_report.get("signal_quality", {}).get("grade", "")
        if q_grade in ("ممتازة", "جيدة"):
            base *= 1.05
        elif q_grade in ("ضعيفة",):
            base *= 0.9
    if news_context:
        nconf = float(news_context.get("confidence", 0) or 0)
        if nconf >= 6:
            base *= 1.03
    if historical_accuracy is not None and historical_accuracy > 0:
        base *= 0.95 + historical_accuracy * 0.1
    return min(10.0, max(0.0, base))


def _build_fusion_meta(
    fused_signal: dict,
    atie_report: Optional[dict],
    status: str,
    final_conf: float = 0,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
) -> dict:
    llm_action = fused_signal.get("llm_decision") or fused_signal.get("signal", "HOLD")
    atie_action = None
    atie_conf = 0
    if atie_report and atie_report.get("enabled"):
        atie_action = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
        atie_conf = atie_report.get("10_confidence_score", {}).get("overall", 0)

    comparison = {
        "llm": {"action": llm_action, "confidence": fused_signal.get("confidence")},
        "atie": {"action": atie_action, "confidence": round(atie_conf * 100, 1) if atie_conf else 0},
        "status": status,
        "unified_action": fused_signal.get("signal", "HOLD"),
    }

    factors = []
    if status == "agreement":
        factors.append("اتفاق LLM و ATIE")
    elif status == "conflict":
        factors.append("تعارض بين LLM و ATIE")
    if quant_report and quant_report.get("enabled"):
        factors.append(f"تحليل كمّي: {quant_report.get('summary', '')[:80]}")
    if news_context:
        factors.append(f"سياق إخباري: {news_context.get('direction_label', '')}")

    return {
        "comparison": comparison,
        "final_confidence": final_conf,
        "factors": factors,
        "method": "weighted_fusion_v2",
    }
