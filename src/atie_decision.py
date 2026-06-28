"""
atie_decision.py — محرك تسجيل ودمج قرارات ATIE (direction-aware)
"""

from __future__ import annotations

from typing import Any, Optional


LAYER_LABELS = {
    "candlestick": "الشموع",
    "statistical": "إحصائي",
    "behavioral": "سلوكي",
    "structural": "هيكلي",
    "mtf": "MTF",
    "patterns": "الأنماط",
    "knowledge": "المعرفة",
}


def bias_score(bias: str) -> float:
    mapping = {
        "BUY": 0.8,
        "SELL": 0.2,
        "NEUTRAL": 0.5,
        "BULLISH": 0.75,
        "BEARISH": 0.25,
    }
    return mapping.get(str(bias or "NEUTRAL").upper(), 0.5)


def directional_prob_score(probability: float, event_direction: str) -> float:
    """تحويل احتمال حدث إلى score اتجاهي (0=بيع قوي، 1=شراء قوي)."""
    p = max(0.0, min(1.0, float(probability or 0.5)))
    d = str(event_direction or "NEUTRAL").upper()
    if d in ("BUY", "BULLISH", "UP", "LONG"):
        return p
    if d in ("SELL", "BEARISH", "DOWN", "SHORT"):
        return 1.0 - p
    return 0.5


def trend_to_direction(trend: int) -> str:
    if trend > 0:
        return "BUY"
    if trend < 0:
        return "SELL"
    return "NEUTRAL"


def pattern_layer_score(patterns: dict) -> float:
    discovered = patterns.get("discovered_patterns") or []
    if not discovered:
        return 0.5
    best_score = 0.5
    best_strength = 0.0
    for p in discovered:
        sr = float(p.get("success_rate", 0.5) or 0.5)
        d = str(p.get("direction", "NEUTRAL")).upper()
        if d in ("BUY", "BULLISH"):
            score = sr
        elif d in ("SELL", "BEARISH"):
            score = 1.0 - sr
        else:
            score = 0.5
        strength = abs(score - 0.5)
        if strength >= best_strength:
            best_strength = strength
            best_score = score
    return round(best_score, 3)


def mtf_layer_score(mtf: dict) -> float:
    if not mtf.get("available"):
        return 0.5
    alignment = float(mtf.get("signal_alignment", 0.5) or 0.5)
    direction_score = bias_score(mtf.get("bias", "NEUTRAL"))
    # مزج: الاتجاه 70% + قوة التوافق 30%
    blended = 0.7 * direction_score + 0.3 * (0.5 + (alignment - 0.5) * (1 if direction_score >= 0.5 else -1))
    return round(max(0.0, min(1.0, blended)), 3)


def knowledge_layer_score(knowledge_ctx: Optional[dict]) -> float:
    if not knowledge_ctx:
        return 0.5
    pats = list(knowledge_ctx.get("matching_patterns", [])) + list(knowledge_ctx.get("current_patterns", []))
    num = 0.0
    den = 0.0
    for p in pats:
        if isinstance(p, str):
            # أنماط نصية نشطة — تأثير محايد ضعيف
            continue
        if not isinstance(p, dict):
            continue
        direction = str(p.get("direction", "")).upper()
        if direction not in ("BUY", "SELL", "BULLISH", "BEARISH"):
            inferred = p.get("name", "")
            if any(k in str(inferred) for k in ("هابط", "Bearish", "بيع", "SELL")):
                direction = "SELL"
            elif any(k in str(inferred) for k in ("صاعد", "Bullish", "شراء", "BUY")):
                direction = "BUY"
            else:
                continue
        sr = float(p.get("success_rate", 0.5) or 0.5)
        conf = float(p.get("confidence", 0.5) or 0.5)
        bullish = direction in ("BUY", "BULLISH")
        layer_bias = 0.5 + (sr - 0.5) * (1 if bullish else -1)
        num += layer_bias * conf
        den += conf
    return round(num / den, 3) if den > 0 else 0.5


def statistical_layer_score(statistical: dict) -> float:
    trend = int(statistical.get("_trend", 0))
    cont = float(statistical.get("trend_continuation_probability", 0.5) or 0.5)
    rev = float(statistical.get("reversal_probability", 0.5) or 0.5)
    if trend == 0:
        return 0.5
    cont_score = directional_prob_score(cont, trend_to_direction(trend))
    # احتمال انعكاس يُعاكس اتجاه الاستمرار
    rev_score = directional_prob_score(rev, "SELL" if trend > 0 else "BUY")
    return round(0.65 * cont_score + 0.35 * rev_score, 3)


def score_layers(
    candle: dict,
    statistical: dict,
    behavioral: dict,
    structural: dict,
    mtf: dict,
    patterns: dict,
    knowledge_ctx: Optional[dict] = None,
) -> dict[str, float]:
    return {
        "candlestick": bias_score(candle.get("bias", "NEUTRAL")),
        "statistical": statistical_layer_score(statistical),
        "behavioral": bias_score(behavioral.get("bias", "NEUTRAL")),
        "structural": bias_score(structural.get("bias", "NEUTRAL")),
        "mtf": mtf_layer_score(mtf),
        "patterns": pattern_layer_score(patterns),
        "knowledge": knowledge_layer_score(knowledge_ctx),
    }


def score_to_signal(score: float) -> str:
    if score >= 0.62:
        return "BUY"
    if score <= 0.38:
        return "SELL"
    return "HOLD"


def build_layer_breakdown(layer_scores: dict, weights: dict) -> list[dict]:
    """تفصيل مساهمة كل طبقة في القرار — للعرض في Dashboard."""
    total_weight = sum(float(weights.get(k, 0.1)) for k in layer_scores) or 1.0
    rows = []
    for layer, score in layer_scores.items():
        w = float(weights.get(layer, 0.1))
        contribution = (score * w) / total_weight
        rows.append({
            "layer": layer,
            "label": LAYER_LABELS.get(layer, layer),
            "score": round(score, 3),
            "weight": round(w, 3),
            "contribution": round(contribution, 4),
            "contribution_pct": round(contribution / max(total_weight, 1e-9) * 100, 1),
            "signal": score_to_signal(score),
            "direction": "BUY" if score >= 0.55 else "SELL" if score <= 0.45 else "NEUTRAL",
        })
    rows.sort(key=lambda r: abs(r["contribution"] - 0.5 / len(layer_scores)), reverse=True)
    return rows


def compute_composite(
    layer_scores: dict,
    weights: dict,
    llm_signal: Optional[dict] = None,
    llm_blend: float = 0.0,
) -> float:
    """مركّب direction-aware مع دمج LLM اختياري (يُستخدم فقط عند تمرير llm_signal)."""
    weighted_sum = 0.0
    total_weight = 0.0
    for layer, score in layer_scores.items():
        w = float(weights.get(layer, 0.1))
        weighted_sum += score * w
        total_weight += w
    composite = weighted_sum / total_weight if total_weight > 0 else 0.5

    if llm_signal and llm_blend > 0:
        llm_conf = float(llm_signal.get("confidence", 5))
        if llm_conf > 10:
            llm_conf /= 10
        llm_dir = llm_signal.get("signal", "HOLD")
        llm_score = 0.8 if llm_dir == "BUY" else 0.2 if llm_dir == "SELL" else 0.5
        composite = (1 - llm_blend) * composite + llm_blend * llm_score
    return round(composite, 4)


def fuse_llm_atie_signals(
    llm_signal: dict,
    atie_report: dict,
    min_atie_confidence: float = 0.55,
) -> dict:
    """دمج LLM + ATIE في مسار واحد بدون تضخيم مزدوج للثقة."""
    fused = dict(llm_signal)
    if not atie_report or not atie_report.get("enabled"):
        fused["fusion_source"] = "llm_only"
        return fused

    atie_action = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
    atie_conf = float(atie_report.get("10_confidence_score", {}).get("overall", 0) or 0)
    llm_action = llm_signal.get("signal", "HOLD")
    llm_conf = float(llm_signal.get("confidence", 5))
    if llm_conf > 10:
        llm_conf /= 10

    fused["llm_decision"] = llm_action
    fused["atie_decision"] = atie_action
    fused["atie_confidence"] = round(atie_conf, 3)

    if atie_action == llm_action and atie_action != "HOLD":
        fused["confidence"] = round(min(10.0, (atie_conf * 10 + llm_conf) / 2 * 1.08), 1)
        fused["atie_boost"] = True
        fused["fusion_source"] = "agreement"
        fused["reason"] = (fused.get("reason", "") + " | تأكيد ATIE+LLM.").strip()
    elif atie_action != "HOLD" and llm_action == "HOLD" and atie_conf >= min_atie_confidence:
        fused["signal"] = atie_action
        fused["confidence"] = round(atie_conf * 10, 1)
        fused["atie_override"] = True
        fused["fusion_source"] = "atie_override"
        reasons = atie_report.get("15_reasons_behind_decision") or [{}]
        fused["reason"] = reasons[0].get("reason", "إشارة ATIE") if reasons else "إشارة ATIE"
    elif atie_action != llm_action and atie_action != "HOLD" and llm_action != "HOLD":
        fused["confidence"] = round(min(llm_conf, atie_conf * 10) * 0.68, 1)
        fused["atie_conflict"] = True
        fused["fusion_source"] = "conflict"
        fused["reason"] = (fused.get("reason", "") + " | تعارض ATIE/LLM — حذر.").strip()
    else:
        fused["fusion_source"] = "partial"

    return fused


def apply_fusion_modifiers(
    fused: dict,
    *,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    historical_accuracy: Optional[float] = None,
    ml_signal: Optional[dict] = None,
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    agreement: bool = False,
    conflict: bool = False,
) -> float:
    """تعديل ثقة واحد بعد دمج LLM+ATIE — بدون تكرار boosts."""
    llm_conf = float(fused.get("confidence", 5))
    if llm_conf > 10:
        llm_conf /= 10
    atie_conf = float(fused.get("atie_confidence", 0) or 0) * 10
    base = (llm_conf + atie_conf) / 2 if atie_conf else llm_conf

    src = fused.get("fusion_source", "")
    if src == "agreement":
        base *= 1.05
    elif src == "conflict" or conflict:
        base *= 0.68
    elif agreement:
        base *= 1.05
    elif conflict:
        base *= 0.68

    if quant_report and quant_report.get("enabled"):
        grade = quant_report.get("signal_quality", {}).get("grade", "")
        if grade in ("ممتازة", "جيدة"):
            base *= 1.04
        elif grade in ("ضعيفة",):
            base *= 0.92

    if news_context:
        nconf = float(news_context.get("confidence", 0) or 0)
        if nconf >= 6:
            base *= 1.02

    if historical_accuracy is not None and historical_accuracy > 0:
        base *= 0.96 + historical_accuracy * 0.08

    unified = fused.get("signal", "HOLD")
    if ml_signal and ml_signal.get("enabled") and ml_signal.get("signal") != "HOLD":
        mc = float(ml_signal.get("confidence", 0))
        if ml_signal["signal"] == unified and unified != "HOLD":
            base = min(10.0, base * (1.0 + mc * 0.08))
            fused["ml_confirms"] = True
        elif ml_signal["signal"] != unified and unified != "HOLD" and mc >= 0.6:
            base *= 0.86
            fused["ml_confirms"] = False
        fused["ml_decision"] = ml_signal["signal"]
        fused["ml_confidence"] = mc

    if rl_signal and rl_signal.get("enabled") and rl_signal.get("signal") != "HOLD":
        rc = float(rl_signal.get("confidence", 0))
        if rl_signal["signal"] == unified and unified != "HOLD":
            base = min(10.0, base * (1.0 + rc * 0.04))
        fused["rl_decision"] = rl_signal["signal"]

    # الرؤية تُدمج في signal_fusion._apply_vision_layer — لا تضخيم هنا

    return round(min(10.0, max(0.0, base)), 1)


def spread_cost_in_r_units(spread: float, entry: float, stop_loss: float) -> float:
    """تحويل السبريد إلى تكلفة بوحدات R (المسافة إلى SL)."""
    if spread <= 0 or entry <= 0:
        return 0.0
    risk_dist = abs(float(entry) - float(stop_loss or 0))
    if risk_dist <= 0:
        return spread / entry
    return spread / risk_dist


def compute_expected_value(
    win_prob: float,
    risk_reward: float,
    spread_cost_pct: float = 0.0,
) -> dict:
    """EV = p*R - (1-p)*1 - costs (وحدات R)."""
    p = max(0.01, min(0.99, float(win_prob or 0.5)))
    rr = max(0.1, float(risk_reward or 1.0))
    q = 1.0 - p
    ev = p * rr - q - float(spread_cost_pct or 0)
    edge = ev / rr if rr > 0 else ev
    return {
        "win_probability": round(p, 3),
        "risk_reward": round(rr, 2),
        "expected_value_r": round(ev, 3),
        "edge_ratio": round(edge, 3),
        "positive_edge": ev > 0,
        "spread_cost_pct": round(float(spread_cost_pct or 0), 4),
    }


def kelly_fraction(win_prob: float, risk_reward: float, fraction_cap: float = 0.25) -> dict:
    """Kelly = (p*b - q)/b مع cap للمخاطر."""
    p = max(0.01, min(0.99, float(win_prob or 0.5)))
    b = max(0.1, float(risk_reward or 1.0))
    q = 1.0 - p
    kelly = (p * b - q) / b
    kelly = max(0.0, min(float(fraction_cap), kelly))
    half_kelly = kelly * 0.5
    return {
        "full_kelly": round(kelly, 4),
        "half_kelly": round(half_kelly, 4),
        "recommended_risk_pct": round(half_kelly * 100, 2),
        "cap_applied": float(fraction_cap),
    }


def dedupe_layer_scores(layer_scores: dict[str, float]) -> dict[str, float]:
    """تخفيف double-counting بين طبقات مترابطة."""
    scores = dict(layer_scores)
    stat = scores.get("statistical", 0.5)
    beh = scores.get("behavioral", 0.5)
    if abs(stat - 0.5) > 0.12 and abs(beh - 0.5) > 0.12 and (stat - 0.5) * (beh - 0.5) > 0:
        scores["behavioral"] = round(0.5 + (beh - 0.5) * 0.65, 3)
    candle = scores.get("candlestick", 0.5)
    pat = scores.get("patterns", 0.5)
    if abs(candle - 0.5) > 0.1 and abs(pat - 0.5) > 0.1 and (candle - 0.5) * (pat - 0.5) > 0:
        scores["patterns"] = round(0.5 + (pat - 0.5) * 0.7, 3)
    return scores
