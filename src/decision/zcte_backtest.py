"""
zcte_backtest.py — جسر ZCTE للاختبار الخلفي.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Optional


def evaluate_bar_decision(
    *,
    llm_signal: dict,
    atie_report: Optional[dict],
    row: Any,
    df: Any,
    condition: str,
    config: dict,
    ml_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    quant_report: Optional[dict] = None,
    mtf_data: Optional[dict] = None,
) -> dict[str, Any]:
    """
    تقييم قرار ZCTE لشمعة واحدة في Backtest.
    يُرجع signal مبسطاً مع decision_score و execution_mode.
    """
    if not config.get("zcte", {}).get("enabled", False):
        return llm_signal

    from src.decision.orchestrator import build_meta_decision

    trading = config.get("trading", {})
    snapshot = SimpleNamespace(
        df=df, row=row, condition=condition, session="",
        symbol=trading.get("symbol", "XAUUSD"),
        timeframe=trading.get("timeframe", "H1"),
        tick={}, quality_ok=True,
        bar_time=str(df.index[-2]) if len(df) > 1 else "",
    )
    signal, meta = build_meta_decision(
        llm_signal=llm_signal,
        atie_report=atie_report,
        snapshot=snapshot,
        config=config,
        ml_signal=ml_signal,
        vision_signal=vision_signal,
        quant_report=quant_report,
        row=row,
        df=df,
        condition=condition,
        mtf_data=mtf_data,
    )
    signal["_decision_meta"] = meta
    return signal


def zcte_allows_trade(signal: dict, config: dict) -> bool:
    from src.decision_engine import should_allow_auto_trade
    allowed, _ = should_allow_auto_trade(signal, signal.get("_decision_meta"), config)
    return allowed


def gate_backtest_bar(
    signal_data: dict,
    *,
    atie_report: Optional[dict],
    row: Any,
    df: Any,
    condition: str,
    config: dict,
    ml_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    quant_report: Optional[dict] = None,
) -> tuple[dict, Optional[str]]:
    """
    تطبيق ZCTE على إشارة backtest — يُرجع (signal, skip_reason).
    """
    if not config.get("zcte", {}).get("enabled", False):
        return signal_data, None

    out = evaluate_bar_decision(
        llm_signal=signal_data,
        atie_report=atie_report,
        row=row,
        df=df,
        condition=condition,
        config=config,
        ml_signal=ml_signal,
        vision_signal=vision_signal,
        quant_report=quant_report,
    )
    if not zcte_allows_trade(out, config):
        return out, "ZCTE: SKIP"
    return out, None
