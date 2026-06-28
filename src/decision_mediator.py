"""
decision_mediator.py — وسيط قرار موحّد لجميع محركات الإشارة
"""

from __future__ import annotations

from typing import Any, Optional

from src.atie_decision import bias_score, fuse_llm_atie_signals


DEFAULT_ENGINE_WEIGHTS = {
    "atie": 0.30,
    "llm": 0.22,
    "quant": 0.14,
    "ml": 0.12,
    "rl": 0.06,
    "vision": 0.08,
    "news": 0.08,
}


def _signal_to_score(signal: str) -> float:
    s = str(signal or "HOLD").upper()
    if s == "BUY":
        return 0.8
    if s == "SELL":
        return 0.2
    return 0.5


def _collect_votes(
    llm_signal: dict,
    atie_report: Optional[dict],
    quant_report: Optional[dict],
    ml_signal: Optional[dict],
    rl_signal: Optional[dict],
    vision_signal: Optional[dict],
    news_context: Optional[dict],
) -> list[dict]:
    votes: list[dict] = []

    if atie_report and atie_report.get("enabled"):
        action = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
        conf = float(atie_report.get("10_confidence_score", {}).get("overall", 0) or 0)
        votes.append({
            "engine": "atie",
            "signal": action,
            "score": _signal_to_score(action),
            "confidence": conf,
            "weight_conf": conf,
        })

    if llm_signal:
        action = llm_signal.get("signal", "HOLD")
        conf = float(llm_signal.get("confidence", 5))
        if conf > 10:
            conf /= 10
        votes.append({
            "engine": "llm",
            "signal": action,
            "score": _signal_to_score(action),
            "confidence": conf,
            "weight_conf": conf,
        })

    if quant_report and quant_report.get("enabled"):
        q_dir = quant_report.get("quant_direction") or quant_report.get("signal_direction")
        q_conf = float(quant_report.get("direction_confidence", 0.5) or 0.5)
        if q_dir in ("BUY", "SELL"):
            votes.append({
                "engine": "quant",
                "signal": q_dir,
                "score": _signal_to_score(q_dir),
                "confidence": q_conf,
                "weight_conf": q_conf,
            })

    if ml_signal and ml_signal.get("enabled") and ml_signal.get("signal") in ("BUY", "SELL"):
        mc = float(ml_signal.get("confidence", 0))
        votes.append({
            "engine": "ml",
            "signal": ml_signal["signal"],
            "score": _signal_to_score(ml_signal["signal"]),
            "confidence": mc,
            "weight_conf": mc,
        })

    if rl_signal and rl_signal.get("enabled") and rl_signal.get("signal") in ("BUY", "SELL"):
        rc = float(rl_signal.get("confidence", 0))
        votes.append({
            "engine": "rl",
            "signal": rl_signal["signal"],
            "score": _signal_to_score(rl_signal["signal"]),
            "confidence": rc,
            "weight_conf": rc,
        })

    if vision_signal and vision_signal.get("enabled") and vision_signal.get("signal") in ("BUY", "SELL"):
        vc = float(vision_signal.get("confidence", 0))
        votes.append({
            "engine": "vision",
            "signal": vision_signal["signal"],
            "score": _signal_to_score(vision_signal["signal"]),
            "confidence": vc,
            "weight_conf": vc,
        })

    if news_context:
        nd = news_context.get("direction")
        nconf = float(news_context.get("confidence", 0) or 0) / 10.0 if float(news_context.get("confidence", 0) or 0) > 10 else float(news_context.get("confidence", 0) or 0)
        if nd == "UP":
            votes.append({"engine": "news", "signal": "BUY", "score": 0.75, "confidence": nconf, "weight_conf": nconf})
        elif nd == "DOWN":
            votes.append({"engine": "news", "signal": "SELL", "score": 0.25, "confidence": nconf, "weight_conf": nconf})

    return votes


def mediate_decision(
    llm_signal: dict,
    atie_report: Optional[dict] = None,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    ml_signal: Optional[dict] = None,
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    config: Optional[dict] = None,
    calibrated_atie_conf: Optional[float] = None,
) -> dict:
    """
    دمج weighted vote + fuse LLM/ATIE + audit trail.
    يُرجع إشارة موحّدة مع 22_mediator_audit.
    """
    cfg = config or {}
    dec_cfg = cfg.get("decision_engine", {})
    weights = dict(DEFAULT_ENGINE_WEIGHTS)
    weights.update(dec_cfg.get("engine_weights", {}))
    min_conf = float(cfg.get("intelligence_engine", {}).get("min_confidence", 0.55))
    buy_threshold = float(dec_cfg.get("buy_threshold", 0.62))
    sell_threshold = float(dec_cfg.get("sell_threshold", 0.38))

    votes = _collect_votes(
        llm_signal, atie_report, quant_report, ml_signal, rl_signal, vision_signal, news_context,
    )

    # Vision autonomous override (pre-mediator)
    if (
        vision_signal
        and vision_signal.get("enabled")
        and vision_signal.get("autonomous_override")
        and not vision_signal.get("anomaly_blocked")
    ):
        v_sig = vision_signal.get("signal", "HOLD")
        v_conf = float(vision_signal.get("confidence", 0))
        override_min = float(
            dec_cfg.get("vision_override_min_conf")
            or cfg.get("chart_vision_engine", {}).get("override_threshold", 0.72)
        )
        if v_sig in ("BUY", "SELL") and v_conf >= override_min:
            fused = dict(llm_signal)
            fused["signal"] = v_sig
            fused["confidence"] = round(min(10.0, v_conf * 10), 1)
            fused["mediator_method"] = "vision_override"
            fused["22_mediator_audit"] = {
                "method": "vision_override",
                "votes": votes,
                "composite": _signal_to_score(v_sig),
                "conflicts": [],
            }
            return fused

    # Weighted composite from all engines
    num = den = 0.0
    vote_rows = []
    for v in votes:
        w = float(weights.get(v["engine"], 0.1))
        eff = w * (0.5 + float(v["weight_conf"]) * 0.5)
        num += v["score"] * eff
        den += eff
        vote_rows.append({**v, "effective_weight": round(eff, 4)})

    composite = num / den if den > 0 else 0.5

    # Base fusion LLM+ATIE for signal selection
    if atie_report and atie_report.get("enabled"):
        fused = fuse_llm_atie_signals(llm_signal, atie_report, min_atie_confidence=min_conf)
    else:
        fused = dict(llm_signal)
        fused["fusion_source"] = "llm_only"

    # Override action if mediator composite strongly disagrees with weak fusion
    mediator_action = "BUY" if composite >= buy_threshold else "SELL" if composite <= sell_threshold else "HOLD"
    fused_action = fused.get("signal", "HOLD")
    if mediator_action != "HOLD" and fused_action == "HOLD" and abs(composite - 0.5) > 0.15:
        fused["signal"] = mediator_action
        fused["mediator_breakout"] = True

    # Confidence from composite + calibrated ATIE if available
    raw_conf = abs(composite - 0.5) * 2
    if calibrated_atie_conf is not None:
        raw_conf = 0.6 * raw_conf + 0.4 * float(calibrated_atie_conf)
    fused["confidence"] = round(min(10.0, max(0.0, raw_conf * 10)), 1)
    fused["adjusted_confidence"] = fused["confidence"]

    # Conflicts
    active = [v for v in votes if v["signal"] in ("BUY", "SELL")]
    buy_v = sum(1 for v in active if v["signal"] == "BUY")
    sell_v = sum(1 for v in active if v["signal"] == "SELL")
    conflicts = []
    if buy_v > 0 and sell_v > 0:
        conflicts.append({
            "type": "direction_split",
            "buy_votes": buy_v,
            "sell_votes": sell_v,
            "message": f"تعارض: {buy_v} صاعد vs {sell_v} هابط",
        })
        if not fused.get("atie_conflict"):
            fused["confidence"] = round(float(fused["confidence"]) * 0.72, 1)
            fused["adjusted_confidence"] = fused["confidence"]
            fused["mediator_conflict"] = True

    fused["22_mediator_audit"] = {
        "method": "weighted_mediator_v1",
        "composite_score": round(composite, 4),
        "mediator_action": mediator_action,
        "votes": vote_rows,
        "conflicts": conflicts,
        "engine_weights": weights,
        "active_engines": len(votes),
    }
    fused["mediator_method"] = "weighted_mediator_v1"
    return fused
