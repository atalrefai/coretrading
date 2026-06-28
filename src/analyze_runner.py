"""
analyze_runner.py — مسار تحليل متزامن موحّد (CLI + مشاركة منطق اللوحة).
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Optional

from loguru import logger


def run_sync_market_analysis(
    config: dict,
    get_model: Callable[[], tuple[Any, Optional[str]]],
    *,
    symbol: Optional[str] = None,
    use_cache: bool = False,
) -> dict[str, Any]:
    """
    تحليل سوق كامل متزامن — نفس منطق لوحة التحكم بدون AnalysisJob.
    يتطلب MT5 متصلاً مسبقاً.
    """
    from src.analysis_pipeline import (
        _enrich_signal_from_atie,
        _latest_news_for_decision,
    )
    from src.atie_runner import ATIERunner
    from src.decision_engine import append_news_quant_logic, finalize_decision
    from src.ensemble_engine import EnsembleEngine
    from src.learning_bridge import build_unified_prompt_context
    from src.market_intelligence import build_decision_logic, build_market_summary
    from src.market_snapshot import load_market_snapshot, run_auxiliary_engines
    from src.prompt_builder import convert_to_text_prompt
    from src.quant_analysis import QuantAnalysisEngine
    from src.trade_memory import TradeMemoryEngine
    from src.economic_calendar import EconomicCalendar

    t0 = time.time()
    if symbol:
        cfg = dict(config)
        cfg.setdefault("trading", {})["symbol"] = symbol
        config = cfg

    snapshot = load_market_snapshot(config, use_cache=use_cache)
    df, row = snapshot.df, snapshot.row
    symbol = snapshot.symbol
    tf = snapshot.timeframe
    condition, session = snapshot.condition, snapshot.session
    mtf_data = snapshot.mtf_data
    precomputed = snapshot.precomputed

    memory = TradeMemoryEngine()
    calendar = EconomicCalendar()
    model_cfg = config.get("model", {})
    memory_ctx = build_unified_prompt_context(row, condition, memory, config) or memory.format_for_prompt()
    prompt = convert_to_text_prompt(
        row, df, symbol=symbol,
        use_few_shot=model_cfg.get("use_few_shot", False),
        mtf_data=mtf_data,
        trade_memory_context=memory_ctx,
        calendar_context=calendar.format_for_prompt(),
        compact=model_cfg.get("compact_prompt", True),
        precomputed=precomputed,
    )

    model, model_err = get_model()
    if model is None:
        raise RuntimeError(model_err or "النموذج غير متاح")

    atie_runner = ATIERunner.get(config)

    def _run_atie():
        return atie_runner.analyze_sync(
            df=df, row=row, symbol=symbol, timeframe=tf,
            condition=condition, mtf_data=mtf_data, precomputed=precomputed,
        )

    def _run_llm():
        if config.get("upgrades", {}).get("ensemble", False):
            return EnsembleEngine(model).get_consensus_signal(prompt)
        return model.analyze_market(prompt, entry_price=float(row["close"]))

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="SyncAnalyze") as pool:
        futures = {pool.submit(_run_atie): "atie", pool.submit(_run_llm): "llm"}
        results: dict[str, Any] = {}
        for fut in as_completed(futures, timeout=300):
            name = futures[fut]
            try:
                results[name] = fut.result()
            except Exception as e:
                if name == "atie":
                    results["atie"] = {"enabled": False, "error": str(e)}
                else:
                    raise

    atie_report = results.get("atie") or {"enabled": False}
    llm_signal = results.get("llm")
    if llm_signal is None:
        raise RuntimeError("فشل استدلال LLM")

    atie_runner.schedule_knowledge_update(atie_report)

    quant_report = None
    historical_accuracy = None
    try:
        perf = memory.get_performance_stats(50)
        knowledge_stats = None
        if perf.get("total_trades", 0) >= 5:
            wr = perf.get("win_rate", 0) / 100.0
            tot = perf["total_trades"]
            knowledge_stats = {"wins": round(wr * tot), "losses": tot - round(wr * tot)}
            historical_accuracy = wr
        quant_report = QuantAnalysisEngine().analyze(
            df, signal=llm_signal,
            atie_report=atie_report if atie_report.get("enabled") else None,
            knowledge=knowledge_stats,
        )
    except Exception as e:  # noqa: BLE001
        logger.debug(f"Quant sync: {e}")

    news_dir = _latest_news_for_decision()
    aux = run_auxiliary_engines(config, snapshot, llm_signal=llm_signal, atie_report=atie_report)

    signal, decision_meta = finalize_decision(
        llm_signal=llm_signal,
        atie_report=atie_report,
        snapshot=snapshot,
        config=config,
        quant_report=quant_report,
        news_context=news_dir,
        historical_accuracy=historical_accuracy,
        ml_signal=aux.get("ml_signal"),
        rl_signal=aux.get("rl_signal"),
        vision_signal=aux.get("vision_signal"),
        anomaly_report=aux.get("anomaly_report"),
        external_ctx=aux.get("external_data"),
        anomaly_pause=aux.get("anomaly_pause", False),
    )

    if atie_report.get("enabled"):
        signal = _enrich_signal_from_atie(signal, atie_report)
        signal["_atie_report"] = atie_report

    summary = build_market_summary(row, df, symbol, condition)
    logic = build_decision_logic(signal, row, condition, summary)
    if atie_report.get("enabled"):
        for r in (atie_report.get("15_reasons_behind_decision") or [])[:4]:
            logic.append({
                "rule": f"ATIE: {r.get('source', '')}",
                "value": r.get("reason", "")[:100],
                "weight": r.get("weight", 0),
            })
    logic = append_news_quant_logic(signal, logic, news_dir, quant_report)

    duration_ms = int((time.time() - t0) * 1000)
    return {
        "signal": signal,
        "llm_signal": llm_signal,
        "atie_report": atie_report,
        "market_condition": condition,
        "session": session,
        "decision_logic": logic,
        "decision_meta": decision_meta,
        "market_quality": decision_meta.get("market_quality"),
        "market_regime": decision_meta.get("market_regime"),
        "ml_signal": aux.get("ml_signal"),
        "rl_signal": aux.get("rl_signal"),
        "vision_signal": aux.get("vision_signal"),
        "anomaly_report": aux.get("anomaly_report"),
        "fusion": signal.get("fusion"),
        "prompt_preview": prompt,
        "prompt_length": len(prompt),
        "total_duration_ms": duration_ms,
    }
