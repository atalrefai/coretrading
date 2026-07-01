"""
decision_engine.py — طبقة القرار الموحّدة: دمج، استقرار، جودة السوق، تحذيرات.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).parent.parent
DECISION_MEMORY_PATH = ROOT / "data" / "decision_memory.json"
LAST_ANALYZE_PATH = ROOT / "data" / "last_analyze.json"

ACTIONS = ("BUY", "SELL", "HOLD")

DEFAULT_WEIGHTS = {
    "atie": 0.30,
    "llm": 0.25,
    "ml": 0.20,
    "vision": 0.15,
    "rl": 0.05,
    "quant": 0.05,
}


def _norm_conf(conf: float, scale_0_10: bool = False) -> float:
    c = float(conf or 0)
    if scale_0_10 and c > 1.0:
        c = c / 10.0
    return max(0.0, min(1.0, c))


def _action_probs(action: str, confidence: float) -> dict[str, float]:
    """تحويل إشارة + ثقة إلى توزيع احتمالي بسيط."""
    act = str(action or "HOLD").upper()
    if act not in ACTIONS:
        act = "HOLD"
    conf = _norm_conf(confidence, scale_0_10=True)
    hold_p = max(0.05, 1.0 - conf) if act != "HOLD" else max(0.4, conf)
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


def collect_votes(
    llm_signal: dict,
    atie_report: Optional[dict],
    ml_signal: Optional[dict] = None,
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    quant_report: Optional[dict] = None,
    config: Optional[dict] = None,
) -> list[dict]:
    """جمع أصوات المصادر كتوزيعات احتمالية."""
    cfg = config or {}
    dec = cfg.get("decision_engine", {})
    weights = {**DEFAULT_WEIGHTS, **dec.get("engine_weights", dec.get("weights", {}))}
    votes: list[dict] = []

    if llm_signal:
        votes.append({
            "source": "llm",
            "weight": weights["llm"],
            "probs": _action_probs(llm_signal.get("signal", "HOLD"), llm_signal.get("confidence", 5)),
            "action": llm_signal.get("signal", "HOLD"),
        })

    if atie_report and atie_report.get("enabled"):
        act = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
        conf = atie_report.get("10_confidence_score", {}).get("overall", 0)
        votes.append({
            "source": "atie",
            "weight": weights["atie"],
            "probs": _action_probs(act, conf),
            "action": act,
        })

    if ml_signal and ml_signal.get("enabled"):
        votes.append({
            "source": "ml",
            "weight": weights["ml"],
            "probs": _action_probs(ml_signal.get("signal", "HOLD"), ml_signal.get("confidence", 0)),
            "action": ml_signal.get("signal", "HOLD"),
        })

    if rl_signal and rl_signal.get("enabled"):
        votes.append({
            "source": "rl",
            "weight": weights["rl"],
            "probs": _action_probs(rl_signal.get("signal", "HOLD"), rl_signal.get("confidence", 0)),
            "action": rl_signal.get("signal", "HOLD"),
        })

    if vision_signal and vision_signal.get("enabled"):
        votes.append({
            "source": "vision",
            "weight": weights["vision"],
            "probs": _action_probs(vision_signal.get("signal", "HOLD"), vision_signal.get("confidence", 0)),
            "action": vision_signal.get("signal", "HOLD"),
        })

    if quant_report and quant_report.get("enabled"):
        q_dir = quant_report.get("quant_direction", "HOLD")
        q_conf = 0.6 if quant_report.get("signal_quality", {}).get("grade") in ("ممتازة", "جيدة") else 0.45
        votes.append({
            "source": "quant",
            "weight": weights["quant"],
            "probs": _action_probs(q_dir, q_conf),
            "action": q_dir,
        })

    return votes


def fuse_probabilistic(votes: list[dict]) -> dict[str, Any]:
    """دمج الأصوات بأوزان → اتجاه + توزيع."""
    if not votes:
        return {"action": "HOLD", "probabilities": {"BUY": 0.0, "SELL": 0.0, "HOLD": 1.0}, "confidence": 0.0}

    combined = {"BUY": 0.0, "SELL": 0.0, "HOLD": 0.0}
    total_w = sum(v["weight"] for v in votes) or 1.0
    for v in votes:
        w = v["weight"] / total_w
        for act, p in v["probs"].items():
            combined[act] += w * p

    best = max(combined, key=combined.get)
    return {
        "action": best,
        "probabilities": {k: round(v, 4) for k, v in combined.items()},
        "confidence": round(combined[best], 4),
    }


def compute_market_quality_score(
    snapshot: Any,
    anomaly_report: Optional[dict] = None,
    tick: Optional[dict] = None,
) -> dict[str, Any]:
    """درجة جودة السوق 0–100."""
    score = 70
    factors: list[str] = []

    if not snapshot.quality_ok:
        score -= 25
        factors.append("جودة بيانات ضعيفة")

    spread = 0.0
    if tick:
        spread = float(tick.get("ask", 0) or 0) - float(tick.get("bid", 0) or 0)
    if spread > 0.5:
        score -= 15
        factors.append("سبريد مرتفع")
    elif spread > 0.2:
        score -= 5
        factors.append("سبريد معتدل")

    if snapshot.condition == "volatile":
        score -= 12
        factors.append("تذبذب عالٍ")
    elif snapshot.condition == "ranging":
        score -= 5
        factors.append("سوق عرضي")

    if anomaly_report and anomaly_report.get("enabled"):
        sev = str(anomaly_report.get("severity", "")).lower()
        if sev in ("critical", "حرج", "high", "عالي"):
            score -= 30
            factors.append("شذوذ حرج")
        elif sev in ("medium", "متوسط"):
            score -= 12
            factors.append("شذوذ متوسط")

    score = max(0, min(100, score))
    grade = "ممتاز" if score >= 75 else "جيد" if score >= 55 else "ضعيف" if score >= 35 else "سيء"
    return {"score": score, "grade": grade, "factors": factors, "enabled": True}


def compute_regime_label(condition: str) -> dict[str, str]:
    """تسمية نظام السوق للعرض."""
    mapping = {
        "trending_up": {"ar": "اتجاه صاعد", "en": "Trending Up", "class": "regime-trending-up"},
        "trending_down": {"ar": "اتجاه هابط", "en": "Trending Down", "class": "regime-trending-down"},
        "ranging": {"ar": "عرضي", "en": "Ranging", "class": "regime-ranging"},
        "volatile": {"ar": "متذبذب", "en": "High Volatility", "class": "regime-volatile"},
    }
    return mapping.get(condition, {"ar": condition, "en": condition, "class": "regime-neutral"})


def build_confidence_breakdown(
    votes: list[dict],
    fused_probs: dict[str, Any],
    final_signal: dict,
) -> dict[str, Any]:
    """توزيع مساهمة المصادر في القرار."""
    sources = []
    for v in votes:
        act = v["action"]
        sources.append({
            "source": v["source"],
            "action": act,
            "weight_pct": round(v["weight"] * 100, 1),
            "prob_action": round(v["probs"].get(act, 0) * 100, 1),
        })
    return {
        "sources": sources,
        "probabilities": fused_probs.get("probabilities", {}),
        "final_confidence_10": final_signal.get("confidence"),
        "method": final_signal.get("fusion", {}).get("method", "weighted_fusion"),
    }


def build_pre_trade_warnings(
    signal: dict,
    snapshot: Any,
    mqs: dict,
    news_context: Optional[dict] = None,
    votes: Optional[list[dict]] = None,
) -> list[dict]:
    """تحذيرات قبل الدخول."""
    warnings: list[dict] = []
    action = signal.get("signal", "HOLD")
    if action not in ("BUY", "SELL"):
        return warnings

    if mqs.get("score", 100) < 40:
        warnings.append({"level": "high", "text": f"جودة سوق منخفضة (MQS={mqs.get('score')})"})

    if signal.get("atie_conflict") and not signal.get("zcte_enabled"):
        warnings.append({"level": "high", "text": "تعارض بين LLM و ATIE — حذر قبل التنفيذ"})

    if signal.get("ml_confirms") is False:
        warnings.append({"level": "medium", "text": "ML يعارض القرار الموحّد"})

    if signal.get("vision_confirms") is False:
        warnings.append({"level": "medium", "text": "الرؤية البصرية تعارض الاتجاه"})

    if news_context and signal.get("news_confirms") is False:
        warnings.append({"level": "medium", "text": "تعارض مع السياق الإخباري"})

    if signal.get("stability_hold"):
        warnings.append({"level": "info", "text": "القرار مُثبّت لاستقرار الإشارة"})

    if votes:
        actions = {v["source"]: v["action"] for v in votes if v["action"] != "HOLD"}
        unique = set(actions.values())
        if len(unique) > 1:
            warnings.append({"level": "medium", "text": "مصادر متعددة باتجاهات مختلفة"})

    return warnings


def _load_decision_memory() -> list[dict]:
    if not DECISION_MEMORY_PATH.exists():
        return []
    try:
        with open(DECISION_MEMORY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else data.get("decisions", [])
    except (json.JSONDecodeError, OSError):
        return []


def _save_decision_memory(entry: dict, max_items: int = 20) -> None:
    try:
        DECISION_MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        history = _load_decision_memory()
        history.insert(0, entry)
        history = history[:max_items]
        with open(DECISION_MEMORY_PATH, "w", encoding="utf-8") as f:
            json.dump({"decisions": history, "updated_at": datetime.now().isoformat()}, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _load_previous_signal() -> Optional[dict]:
    if not LAST_ANALYZE_PATH.exists():
        return None
    try:
        with open(LAST_ANALYZE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("signal")
    except (json.JSONDecodeError, OSError):
        return None


def apply_stability_filter(signal: dict, config: dict, fused_probs: dict[str, Any]) -> dict:
    """
    منع قفزات الاتجاه: يتطلب فارق احتمالي كافٍ أو تأكيد Vision بثقة عالية.
    """
    dec_cfg = config.get("decision_engine", {})
    if not dec_cfg.get("stability_enabled", True):
        return signal

    prev = _load_previous_signal()
    if not prev:
        return signal

    prev_action = prev.get("signal", "HOLD")
    new_action = signal.get("signal", "HOLD")
    if prev_action == new_action or new_action == "HOLD":
        return signal

    probs = fused_probs.get("probabilities", {})
    threshold = float(dec_cfg.get("direction_change_threshold", 0.12))
    new_p = float(probs.get(new_action, 0))
    old_p = float(probs.get(prev_action, 0))

    vision_high = (
        signal.get("vision_override")
        and float(signal.get("vision_confidence", 0) or 0) >= float(dec_cfg.get("vision_override_min_conf", 0.72))
    )

    if vision_high:
        signal["vision_stability_confirmed"] = True
        return signal

    if (new_p - old_p) < threshold:
        signal["signal"] = prev_action if prev_action != "HOLD" else "HOLD"
        signal["stability_hold"] = True
        signal["pending_direction"] = new_action
        signal["reason"] = (
            (signal.get("reason") or "")
            + f" | استقرار: انتظار تأكيد {new_action} (Δp={new_p - old_p:.2f})"
        ).strip(" |")
        conf = float(signal.get("confidence", 5))
        signal["confidence"] = round(min(conf, 5.5), 1)
        signal["adjusted_confidence"] = signal["confidence"]

    return signal


def resolve_conflict_direction(
    signal: dict,
    votes: list[dict],
    config: dict,
) -> dict:
    """
    عند تعارض LLM/ATIE: استخدم الدمج الاحتمالي بدل bias LLM التلقائي.
    """
    if not signal.get("atie_conflict"):
        return signal

    dec_cfg = config.get("decision_engine", {})
    if not dec_cfg.get("probabilistic_conflict_resolution", True):
        return signal

    core_votes = [v for v in votes if v["source"] in ("llm", "atie", "ml")]
    if len(core_votes) < 2:
        return signal

    fused = fuse_probabilistic(core_votes)
    best = fused["action"]
    if best == "HOLD":
        signal["signal"] = "HOLD"
        signal["reason"] = (signal.get("reason", "") + " | تعارض — احتمال HOLD أعلى").strip()
    else:
        signal["signal"] = best
        signal["probabilistic_resolution"] = True
        signal["reason"] = (signal.get("reason", "") + f" | حل احتمالي: {best}").strip()

    conf10 = round(fused["confidence"] * 10, 1)
    signal["confidence"] = conf10
    signal["adjusted_confidence"] = conf10
    return signal


def build_decision_delta(signal: dict, snapshot: Any) -> dict[str, Any]:
    """مقارنة القرار الحالي بالسابق."""
    prev = _load_previous_signal()
    if not prev:
        return {"has_previous": False}

    prev_action = prev.get("signal", "HOLD")
    new_action = signal.get("signal", "HOLD")
    prev_conf = float(prev.get("confidence", 0) or 0)
    new_conf = float(signal.get("confidence", 0) or 0)

    return {
        "has_previous": True,
        "signal_changed": prev_action != new_action,
        "previous_signal": prev_action,
        "current_signal": new_action,
        "confidence_delta": round(new_conf - prev_conf, 1),
        "bar_time": snapshot.bar_time,
    }


def append_news_quant_logic(
    signal: dict,
    logic: list,
    news_context: Optional[dict],
    quant_report: Optional[dict],
) -> list:
    """إضافة منطق الأخبار/الكمّي للعرض فقط — بدون تعديل ثقة مكرر."""
    if news_context and signal.get("signal") in ("BUY", "SELL"):
        nd = news_context.get("direction")
        nconf = float(news_context.get("confidence", 0) or 0)
        sig_up = signal["signal"] == "BUY"
        news_up = nd == "UP"
        news_down = nd == "DOWN"
        if (sig_up and news_up) or ((not sig_up) and news_down):
            logic.append({
                "rule": "تأكيد إخباري",
                "value": news_context.get("summary", "")[:110],
                "weight": round(0.1 + nconf / 100, 2),
            })
            signal["news_confirms"] = True
        elif (sig_up and news_down) or ((not sig_up) and news_up):
            if nconf >= 6:
                logic.append({
                    "rule": "تحذير: تعارض إخباري",
                    "value": news_context.get("summary", "")[:110],
                    "weight": -round(0.1 + nconf / 100, 2),
                })
            signal["news_confirms"] = False

    if quant_report and quant_report.get("enabled") and signal.get("signal") in ("BUY", "SELL"):
        q_dir = quant_report.get("quant_direction")
        q_grade = quant_report.get("signal_quality", {}).get("grade", "")
        ev = quant_report.get("monte_carlo", {}).get("expected_value_R", 0) if quant_report.get("monte_carlo", {}).get("enabled") else 0
        signal["quant_confirms"] = q_dir == signal["signal"]
        if q_dir == signal["signal"] and ev > 0.1:
            logic.append({
                "rule": "تأكيد كمّي (Quant)",
                "value": quant_report.get("summary", "")[:110],
                "weight": 0.2,
            })
        elif q_dir != signal["signal"] and q_grade in ("جيدة", "ممتازة"):
            logic.append({
                "rule": "تحذير: تعارض كمّي",
                "value": quant_report.get("summary", "")[:110],
                "weight": -0.2,
            })

    return logic


def finalize_decision(
    *,
    llm_signal: dict,
    atie_report: Optional[dict],
    snapshot: Any,
    config: dict,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    historical_accuracy: Optional[float] = None,
    ml_signal: Optional[dict] = None,
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    anomaly_report: Optional[dict] = None,
    external_ctx: Optional[dict] = None,
    anomaly_pause: bool = False,
    row: Any = None,
    df: Any = None,
    condition: str = "",
    session: str = "",
    mtf_data: Optional[dict] = None,
    llm_model: Any = None,
) -> tuple[dict, dict[str, Any]]:
    """
    بناء القرار النهائي: ZCTE إن مُفعّل، وإلا المسار الكلاسيكي.
    يُرجع (signal, decision_meta).
    """
    if config.get("zcte", {}).get("enabled", False):
        from src.decision.orchestrator import build_meta_decision
        from src.signal_fusion import fuse_signals
        cond = condition or getattr(snapshot, "condition", "ranging")
        sess = session or getattr(snapshot, "session", "")
        signal, decision_meta = build_meta_decision(
            llm_signal=llm_signal,
            atie_report=atie_report,
            snapshot=snapshot,
            config=config,
            quant_report=quant_report,
            news_context=news_context,
            ml_signal=ml_signal,
            rl_signal=rl_signal,
            vision_signal=vision_signal,
            anomaly_report=anomaly_report,
            anomaly_pause=anomaly_pause,
            row=row,
            df=df,
            condition=cond,
            session=sess,
            mtf_data=mtf_data or getattr(snapshot, "mtf_data", None),
            llm_model=llm_model,
        )
        if config.get("zcte", {}).get("shadow_mode"):
            try:
                from src.decision.shadow_mode import run_shadow_comparison
                leg = fuse_signals(
                    llm_signal, atie_report or {},
                    config=config, quant_report=quant_report, news_context=news_context,
                    ml_signal=ml_signal, rl_signal=rl_signal, vision_signal=vision_signal,
                )
                decision_meta["shadow"] = run_shadow_comparison(
                    llm_signal=llm_signal, atie_report=atie_report, snapshot=snapshot,
                    config=config, legacy_signal=leg, zcte_signal=signal,
                )
            except Exception:  # noqa: BLE001
                pass
        if historical_accuracy is not None and historical_accuracy > 0 and signal.get("signal") in ("BUY", "SELL"):
            boost = 0.96 + historical_accuracy * 0.08
            signal["confidence"] = round(min(10.0, float(signal.get("confidence", 5)) * boost), 1)
            signal["adjusted_confidence"] = signal["confidence"]
        from src.explainable_decision import build_explainable_tree
        votes = [
            {"source": v.get("engine_id"), "action": v.get("action"), "weight": v.get("effective_weight", 0)}
            for v in (signal.get("engine_votes") or [])
        ]
        decision_meta["explainable_tree"] = build_explainable_tree(signal, votes, decision_meta, snapshot)
        return signal, decision_meta

    from src.signal_fusion import fuse_signals

    if anomaly_pause:
        signal = dict(llm_signal)
        signal["signal"] = "HOLD"
        signal["reason"] = "إيقاف مؤقت — شذوذ حرج في البيانات"
        signal["anomaly_pause"] = True
    elif atie_report and atie_report.get("enabled"):
        signal = fuse_signals(
            llm_signal,
            atie_report,
            config=config,
            quant_report=quant_report,
            news_context=news_context,
            historical_accuracy=historical_accuracy,
            ml_signal=ml_signal,
            rl_signal=rl_signal,
            vision_signal=vision_signal,
        )
    else:
        signal = fuse_signals(
            llm_signal,
            atie_report or {},
            config=config,
            quant_report=quant_report,
            news_context=news_context,
            historical_accuracy=historical_accuracy,
            ml_signal=ml_signal,
            rl_signal=rl_signal,
            vision_signal=vision_signal,
        )

    votes = collect_votes(
        llm_signal, atie_report, ml_signal, rl_signal, vision_signal, quant_report, config,
    )
    fused_probs = fuse_probabilistic(votes)

    signal = resolve_conflict_direction(signal, votes, config)
    signal = apply_stability_filter(signal, config, fused_probs)

    mqs = compute_market_quality_score(snapshot, anomaly_report, snapshot.tick)
    regime = compute_regime_label(snapshot.condition)

    if mqs["score"] < int(config.get("decision_engine", {}).get("mqs_hold_threshold", 25)):
        if signal.get("signal") in ("BUY", "SELL"):
            signal["signal"] = "HOLD"
            signal["mqs_hold"] = True
            signal["reason"] = (signal.get("reason", "") + f" | MQS منخفض ({mqs['score']})").strip()

    breakdown = build_confidence_breakdown(votes, fused_probs, signal)
    signal["confidence_breakdown"] = breakdown

    warnings = build_pre_trade_warnings(signal, snapshot, mqs, news_context, votes)
    delta = build_decision_delta(signal, snapshot)

    decision_meta = {
        "market_quality": mqs,
        "market_regime": regime,
        "confidence_breakdown": breakdown,
        "pre_trade_warnings": warnings,
        "decision_delta": delta,
        "votes_summary": [{"source": v["source"], "action": v["action"]} for v in votes],
    }

    _save_decision_memory({
        "signal": signal.get("signal"),
        "confidence": signal.get("confidence"),
        "bar_time": snapshot.bar_time,
        "at": datetime.now().isoformat(),
        "mqs": mqs.get("score"),
    })

    if quant_report:
        signal["_quant"] = quant_report
    if news_context:
        signal["news_context"] = news_context

    from src.confidence_calibration import apply_confidence_calibration
    signal = apply_confidence_calibration(signal, config)

    from src.dynamic_levels import enrich_signal_levels
    atie_for_levels = atie_report if atie_report and atie_report.get("enabled") else None
    signal = enrich_signal_levels(signal, snapshot, config, atie_report=atie_for_levels)

    from src.explainable_decision import build_explainable_tree
    explain_tree = build_explainable_tree(signal, votes, decision_meta, snapshot)
    decision_meta["explainable_tree"] = explain_tree

    return signal, decision_meta


def finalize_atie_decision(
    *,
    atie_report: dict,
    snapshot: Any,
    config: dict,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    historical_accuracy: Optional[float] = None,
    ml_signal: Optional[dict] = None,
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    anomaly_report: Optional[dict] = None,
    anomaly_pause: bool = False,
    row: Any = None,
    df: Any = None,
    condition: str = "",
    session: str = "",
    mtf_data: Optional[dict] = None,
) -> tuple[dict, dict[str, Any]]:
    """مسار ATIE فقط — LLM placeholder = HOLD."""
    placeholder = {
        "signal": "HOLD",
        "confidence": 5.0,
        "reason": "مسار ATIE — بدون استدلال LLM",
    }
    return finalize_decision(
        llm_signal=placeholder,
        atie_report=atie_report,
        snapshot=snapshot,
        config=config,
        quant_report=quant_report,
        news_context=news_context,
        historical_accuracy=historical_accuracy,
        ml_signal=ml_signal,
        rl_signal=rl_signal,
        vision_signal=vision_signal,
        anomaly_report=anomaly_report,
        anomaly_pause=anomaly_pause,
        row=row if row is not None else getattr(snapshot, "row", None),
        df=df if df is not None else getattr(snapshot, "df", None),
        condition=condition or getattr(snapshot, "condition", "ranging"),
        session=session or getattr(snapshot, "session", ""),
        mtf_data=mtf_data or getattr(snapshot, "mtf_data", None),
    )


def should_allow_auto_trade(
    signal: dict,
    decision_meta: Optional[dict],
    config: dict,
) -> tuple[bool, str]:
    """
    فحص ما إذا يُسمح بتنفيذ الصفقة تلقائياً.
    يُرجع (مسموح, سبب الرفض).
    """
    dec = config.get("decision_engine", {})
    zcte = config.get("zcte", {})

    if signal.get("zcte_enabled") or zcte.get("enabled"):
        action = signal.get("signal", "HOLD")
        if action not in ("BUY", "SELL"):
            if signal.get("pending_direction"):
                return False, f"انتظار تأكيد {signal.get('pending_direction')}"
            return False, "إشارة HOLD"

        if signal.get("anomaly_pause"):
            return False, "شذوذ حرج في البيانات"

        mode = signal.get("execution_mode", "SKIP")
        if mode in ("SKIP", "WAIT"):
            return False, f"وضع ZCTE: {mode}"

        min_score = int(zcte.get("min_trade_score", 60))
        score = int(signal.get("decision_score") or (decision_meta or {}).get("decision_score", 0))
        if score < min_score:
            return False, f"Decision Score {score} أقل من العتبة ({min_score})"

        mqs = (decision_meta or {}).get("market_quality") or {}
        trade_floor = int(zcte.get("mqs_trade_threshold", dec.get("mqs_trade_threshold", 35)))
        if mqs.get("enabled") and mqs.get("score", 100) < trade_floor:
            return False, f"MQS {mqs.get('score')} أقل من عتبة التنفيذ ({trade_floor})"

        return True, ""

    if not dec.get("auto_trade_gate_enabled", True):
        return True, ""

    action = signal.get("signal", "HOLD")
    if action not in ("BUY", "SELL"):
        return False, "إشارة HOLD"

    if signal.get("anomaly_pause"):
        return False, "شذوذ حرج في البيانات"

    if signal.get("mqs_hold"):
        return False, "جودة سوق منخفضة (MQS gate)"

    if signal.get("stability_hold"):
        return False, "القرار غير مستقر — انتظار تأكيد"

    mqs = (decision_meta or {}).get("market_quality") or {}
    trade_floor = int(dec.get("mqs_trade_threshold", 35))
    if mqs.get("enabled") and mqs.get("score", 100) < trade_floor:
        return False, f"MQS {mqs.get('score')} أقل من عتبة التنفيذ ({trade_floor})"

    high_warnings = [
        w for w in (decision_meta or {}).get("pre_trade_warnings", [])
        if w.get("level") == "high"
    ]
    if high_warnings and dec.get("block_on_high_warnings", True):
        return False, high_warnings[0].get("text", "تحذير عالي الخطورة")

    return True, ""
