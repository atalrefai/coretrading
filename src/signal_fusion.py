"""
signal_fusion.py — طبقة دمج الإشارات عبر Decision Mediator
"""

from typing import Optional

from src.decision_mediator import mediate_decision


def fuse_signals(
    llm_signal: dict,
    atie_report: dict,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    historical_accuracy: Optional[float] = None,
    ml_signal: Optional[dict] = None,
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    config: Optional[dict] = None,
) -> dict:
    """دمج جميع المحركات عبر الوسيط الموحّد."""
    calibrated_atie = None
    if atie_report and atie_report.get("enabled"):
        cal = atie_report.get("21_calibration") or atie_report.get("10_confidence_score", {}).get("calibration")
        if cal and cal.get("calibrated_available"):
            calibrated_atie = cal.get("calibrated")
        elif atie_report.get("10_confidence_score", {}).get("overall") is not None:
            try:
                from src.adaptive_knowledge import AdaptiveKnowledgeStore
                from src.atie_calibration import calibrate_confidence
                ie = (config or {}).get("intelligence_engine", {})
                ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
                raw = float(atie_report["10_confidence_score"]["overall"])
                cal = calibrate_confidence(ak._data, raw)
                calibrated_atie = cal.get("calibrated")
            except Exception:
                pass

    fused = mediate_decision(
        llm_signal,
        atie_report=atie_report,
        quant_report=quant_report,
        news_context=news_context,
        ml_signal=ml_signal,
        rl_signal=rl_signal,
        vision_signal=vision_signal,
        config=config,
        calibrated_atie_conf=calibrated_atie,
    )

    if historical_accuracy is not None and historical_accuracy > 0 and fused.get("signal") in ("BUY", "SELL"):
        boost = 0.96 + historical_accuracy * 0.08
        fused["confidence"] = round(min(10.0, float(fused.get("confidence", 5)) * boost), 1)
        fused["adjusted_confidence"] = fused["confidence"]

    audit = fused.get("22_mediator_audit") or {}
    fused["fusion"] = {
        "comparison": {
            "llm": {"action": fused.get("llm_decision"), "confidence": fused.get("confidence")},
            "atie": {"action": fused.get("atie_decision"), "confidence": round((fused.get("atie_confidence") or 0) * 100, 1)},
            "unified_action": fused.get("signal"),
            "status": fused.get("fusion_source", audit.get("method", "mediator")),
        },
        "final_confidence": fused.get("confidence"),
        "factors": _build_factors(audit, quant_report, news_context, ml_signal, rl_signal, vision_signal),
        "method": audit.get("method", fused.get("mediator_method", "weighted_mediator_v1")),
        "mediator_audit": audit,
    }

    ctx = _atie_context_from_report(atie_report)
    if ctx:
        fused["_atie_context"] = ctx
    if quant_report and quant_report.get("enabled"):
        fused["_quant"] = quant_report

    fused = _apply_vision_tweaks(fused, vision_signal, config)
    return fused


def _atie_context_from_report(atie_report: Optional[dict]) -> dict:
    if not atie_report or not atie_report.get("enabled"):
        return {}
    patterns_used = []
    for p in atie_report.get("7_ai_discovered_patterns", []):
        pid = p.get("id") or p.get("hash") or p.get("name")
        if pid:
            patterns_used.append(str(pid))
    return {
        "atie_prediction_id": atie_report.get("prediction_id"),
        "patterns_used": patterns_used,
        "layer_scores": atie_report.get("layer_scores", {}),
        "layer_breakdown": atie_report.get("17_layer_breakdown", []),
        "expected_value": atie_report.get("20_expected_value"),
        "calibration": atie_report.get("21_calibration"),
        "atie_action": atie_report.get("12_trading_decision", {}).get("action"),
        "atie_confidence": atie_report.get("10_confidence_score", {}).get("overall"),
    }


def _build_factors(audit, quant_report, news_context, ml_signal, rl_signal, vision_signal) -> list:
    factors = []
    for c in audit.get("conflicts", []):
        factors.append(c.get("message", "تعارض"))
    for v in audit.get("votes", []):
        factors.append(f"{v.get('engine')}: {v.get('signal')} ({float(v.get('confidence', 0)):.0%})")
    if quant_report and quant_report.get("enabled"):
        factors.append(f"Quant: {quant_report.get('summary', '')[:60]}")
    if news_context:
        factors.append(f"News: {news_context.get('direction_label', '')}")
    if ml_signal and ml_signal.get("enabled"):
        factors.append(f"ML: {ml_signal.get('signal')}")
    if rl_signal and rl_signal.get("enabled"):
        factors.append(f"RL: {rl_signal.get('signal')}")
    if vision_signal and vision_signal.get("enabled"):
        factors.append(f"Vision: {vision_signal.get('signal')}")
    return factors[:12]


def _apply_vision_tweaks(fused: dict, vision_signal: Optional[dict], config: Optional[dict]) -> dict:
    """تعديلات بصرية غير تجاوزية (التجاوز يُعالَج في الوسيط)."""
    if not vision_signal or not vision_signal.get("enabled"):
        return fused
    if vision_signal.get("autonomous_override") and fused.get("vision_override"):
        return fused

    v_sig = vision_signal.get("signal", "HOLD")
    v_conf = float(vision_signal.get("confidence", 0))
    fused["vision_decision"] = v_sig
    fused["vision_confidence"] = v_conf
    unified = fused.get("signal", "HOLD")

    if v_sig != "HOLD" and v_conf >= 0.52:
        if v_sig == unified and unified != "HOLD":
            fused["confidence"] = round(min(10.0, float(fused.get("confidence", 5)) * (1 + (v_conf - 0.5) * 0.08)), 1)
            fused["vision_confirms"] = True
        elif v_sig != unified and unified != "HOLD" and v_conf >= 0.62:
            fused["confidence"] = round(float(fused.get("confidence", 5)) * 0.9, 1)
            fused["vision_confirms"] = False
        elif unified == "HOLD" and v_conf >= 0.58:
            fused["signal"] = v_sig
            fused["confidence"] = round(v_conf * 10, 1)
            fused["vision_breakout"] = True

    fused["adjusted_confidence"] = fused.get("confidence")
    return fused
