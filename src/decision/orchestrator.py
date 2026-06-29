"""
orchestrator.py — نقطة الدخول الوحيدة لـ ZCTE.
"""

from __future__ import annotations

from typing import Any, Optional

from src.decision.contracts import DecisionContext
from src.decision.decision_brief import build_decision_brief
from src.decision.expert_registry import collect_expert_evidence
from src.decision.meta_decision_layer import run_meta_layer
from src.decision.reliability_engine import record_skipped_decision
from src.decision.zcte_wait import clear_wait_state, save_wait_state


def build_meta_decision(
    *,
    llm_signal: dict,
    atie_report: Optional[dict],
    snapshot: Any,
    config: dict,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    ml_signal: Optional[dict] = None,
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    anomaly_report: Optional[dict] = None,
    anomaly_pause: bool = False,
    row: Any = None,
    df: Any = None,
    condition: str = "ranging",
    session: str = "",
    mtf_data: Optional[dict] = None,
    llm_model: Any = None,
) -> tuple[dict, dict[str, Any]]:
    """
    بناء القرار عبر ZCTE — يُرجع (signal, decision_meta) متوافقين مع finalize_decision.
    """
    trading = config.get("trading", {})
    symbol = trading.get("symbol", "XAUUSD")
    timeframe = trading.get("timeframe", "H1")

    if anomaly_pause:
        return _hold_signal("إيقاف مؤقت — شذوذ حرج في البيانات", config, anomaly_pause=True)

    ctx = DecisionContext(
        llm_signal=llm_signal,
        atie_report=atie_report,
        ml_signal=ml_signal,
        rl_signal=rl_signal,
        vision_signal=vision_signal,
        quant_report=quant_report,
        news_context=news_context,
        anomaly_pause=anomaly_pause,
        row=row if row is not None else getattr(snapshot, "row", None),
        df=df if df is not None else getattr(snapshot, "df", None),
        snapshot=snapshot,
        config=config,
        condition=condition,
        session=session,
        symbol=symbol,
        timeframe=timeframe,
        mtf_data=mtf_data or getattr(snapshot, "mtf_data", None),
    )

    evidence = collect_expert_evidence(ctx)
    meta = run_meta_layer(ctx, evidence)

    brief = build_decision_brief(meta, config)

    from src.decision.meta_ai_layer import enrich_brief_with_meta

    explain_fn = None
    if llm_model and hasattr(llm_model, "explain_signal"):
        explain_fn = llm_model.explain_signal
    brief = enrich_brief_with_meta(brief, meta, config, explain_fn=explain_fn)

    zcte_cfg = config.get("zcte", {})
    if zcte_cfg.get("monte_carlo_enabled", True):
        try:
            from src.decision.zcte_monte_carlo import simulate_decision_scores
            brief["monte_carlo"] = simulate_decision_scores(brief)
        except Exception:  # noqa: BLE001
            pass

    signal = _meta_to_legacy_signal(meta, llm_signal, atie_report, config, brief)
    decision_meta = _build_decision_meta(meta, snapshot, anomaly_report, config, brief)

    if meta.action == "WAIT":
        save_wait_state(
            brief.get("action", meta.action),
            symbol, timeframe,
            getattr(snapshot, "bar_time", "") or "",
            meta.decision_score,
        )
    elif meta.action in ("BUY", "SELL"):
        clear_wait_state()
    elif meta.execution_mode == "SKIP":
        record_skipped_decision(evidence, symbol, timeframe, condition, meta.decision_score)

    from src.dynamic_levels import enrich_signal_levels
    atie_for_levels = atie_report if atie_report and atie_report.get("enabled") else None
    signal = enrich_signal_levels(signal, snapshot, config, atie_report=atie_for_levels)

    if meta.tp:
        signal.setdefault("take_profit_1", meta.tp)
    if meta.sl:
        signal.setdefault("stop_loss", meta.sl)

    return signal, decision_meta


def _meta_to_legacy_signal(
    meta,
    llm_signal: dict,
    atie_report: Optional[dict],
    config: dict,
    brief: Optional[dict] = None,
) -> dict:
    action = meta.action
    if action == "WAIT":
        display_action = "HOLD"
    else:
        display_action = action

    conf10 = round(min(10.0, meta.fused_confidence * 10), 1)
    if meta.decision_score >= 70:
        conf10 = max(conf10, round(meta.decision_score / 10, 1))

    signal = dict(llm_signal)
    signal["signal"] = display_action
    signal["confidence"] = conf10
    signal["adjusted_confidence"] = conf10
    signal["reason"] = _build_reason(meta)
    signal["zcte"] = meta.to_dict()
    signal["decision_score"] = meta.decision_score
    signal["execution_mode"] = meta.execution_mode
    signal["position_size_multiplier"] = meta.position_size_multiplier
    signal["conflict_index"] = meta.conflict_index
    signal["pending_direction"] = action if action == "WAIT" else None
    signal["zcte_enabled"] = True

    if atie_report and atie_report.get("enabled"):
        signal["atie_decision"] = atie_report.get("12_trading_decision", {}).get("action")
        signal["atie_confidence"] = atie_report.get("10_confidence_score", {}).get("overall")
    signal["llm_decision"] = llm_signal.get("signal")
    signal["fusion_source"] = "zcte_meta"
    signal["mediator_method"] = "zcte_meta_v1"
    signal["mediator_conflict"] = meta.conflict_index > 0.25
    signal["atie_conflict"] = False

    signal["fusion"] = {
        "method": "zcte_meta_v1",
        "final_confidence": conf10,
        "comparison": {
            "unified_action": display_action,
            "status": meta.execution_mode,
            "decision_score": meta.decision_score,
        },
        "mediator_audit": meta.audit_trail,
        "factors": [w.get("text", "") for w in meta.warnings][:8],
    }
    signal["22_mediator_audit"] = meta.audit_trail
    signal["engine_votes"] = meta.audit_trail.get("votes", [])
    signal["zcte_decision_brief"] = brief or {}
    staged = (meta.audit_trail or {}).get("staged_entry") or {}
    if staged.get("staged"):
        signal["staged_entry"] = staged
        signal["position_size_multiplier"] = staged.get("immediate_mult", signal["position_size_multiplier"])
    return signal


def _build_reason(meta) -> str:
    parts = [
        f"ZCTE: {meta.action} — Score {meta.decision_score}/100",
        f"وضع {meta.execution_mode}",
        f"تعارض {meta.conflict_index:.0%}",
    ]
    supporters = [e.engine_id for e in meta.evidence if e.enabled and e.action == meta.action]
    if supporters:
        parts.append(f"دعم: {', '.join(supporters)}")
    return " | ".join(parts)


def _build_decision_meta(meta, snapshot, anomaly_report, config, brief=None) -> dict:
    from src.decision_engine import (
        build_confidence_breakdown,
        build_decision_delta,
        compute_market_quality_score,
        compute_regime_label,
    )

    mqs = compute_market_quality_score(snapshot, anomaly_report, getattr(snapshot, "tick", None))
    regime = compute_regime_label(getattr(snapshot, "condition", "ranging"))

    votes_for_breakdown = [
        {
            "source": v.get("engine_id"),
            "weight": v.get("effective_weight", 0),
            "action": v.get("action"),
            "probs": {},
        }
        for v in meta.audit_trail.get("votes", [])
    ]
    fused_probs = {"probabilities": meta.fused_probabilities, "confidence": meta.fused_confidence}
    breakdown = {
        "sources": meta.audit_trail.get("votes", []),
        "probabilities": meta.fused_probabilities,
        "final_confidence_10": round(meta.fused_confidence * 10, 1),
        "method": "zcte_meta_v1",
        "decision_score": meta.decision_score,
    }

    signal_stub = {"signal": meta.action, "confidence": meta.fused_confidence * 10, "fusion": {"method": "zcte"}}
    delta = build_decision_delta(signal_stub, snapshot)

    return {
        "market_quality": mqs,
        "market_regime": regime,
        "confidence_breakdown": breakdown,
        "pre_trade_warnings": meta.warnings,
        "decision_delta": delta,
        "votes_summary": [{"source": v.get("engine_id"), "action": v.get("action")} for v in meta.audit_trail.get("votes", [])],
        "zcte": meta.to_dict(),
        "decision_score": meta.decision_score,
        "execution_mode": meta.execution_mode,
        "conflict_index": meta.conflict_index,
        "zcte_decision_brief": brief or {},
    }


def _hold_signal(reason: str, config: dict, anomaly_pause: bool = False) -> tuple[dict, dict]:
    signal = {
        "signal": "HOLD",
        "confidence": 0.0,
        "reason": reason,
        "zcte_enabled": True,
        "anomaly_pause": anomaly_pause,
    }
    return signal, {"pre_trade_warnings": [], "zcte": {"action": "HOLD", "decision_score": 0}}
