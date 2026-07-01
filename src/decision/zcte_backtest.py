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
    rl_signal: Optional[dict] = None,
    vision_signal: Optional[dict] = None,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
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
        rl_signal=rl_signal,
        vision_signal=vision_signal,
        quant_report=quant_report,
        news_context=news_context,
        row=row,
        df=df,
        condition=condition,
        mtf_data=mtf_data,
    )
    signal["_decision_meta"] = meta
    return signal


def collect_backtest_aux_signals(
    *,
    llm_signal: dict,
    row: Any,
    df: Any,
    config: dict,
    atie_report: Optional[dict] = None,
    ml_pred: Optional[dict] = None,
) -> dict[str, Any]:
    """جمع إشارات ML/RL/Quant للـ backtest (خفيف — بدون Vision)."""
    bt_cfg = config.get("backtesting", {})
    full = bt_cfg.get("full_pipeline", True)
    ml_cfg = config.get("ml_engine", {})

    out: dict[str, Any] = {
        "ml_signal": None,
        "rl_signal": None,
        "quant_report": None,
        "news_context": None,
    }

    if ml_pred is not None:
        out["ml_signal"] = ml_pred
    elif full and bt_cfg.get("use_ml_in_backtest", True) and ml_cfg.get("enabled", True):
        try:
            from src.ml_predictor import MLPredictorEngine
            out["ml_signal"] = MLPredictorEngine.get(config).predict(row, df)
        except Exception:  # noqa: BLE001
            pass

    if full and bt_cfg.get("use_rl_in_backtest", True) and ml_cfg.get("enabled", True):
        try:
            import numpy as np
            from src.ml_features import available_feature_columns
            from src.ml_rl_agent import RLTradingAgent
            feat_cols = available_feature_columns(df)
            state_vec = np.array(
                [float(row.get(c, 0) or 0) for c in feat_cols], dtype=np.float32,
            )
            out["rl_signal"] = RLTradingAgent(config).predict(state_vec)
        except Exception:  # noqa: BLE001
            pass

    if full and bt_cfg.get("use_quant_in_backtest", True):
        try:
            from src.quant_analysis import QuantAnalysisEngine
            out["quant_report"] = QuantAnalysisEngine().analyze(
                df,
                signal=llm_signal,
                atie_report=atie_report if atie_report and atie_report.get("enabled") else None,
            )
        except Exception:  # noqa: BLE001
            pass

    if full and bt_cfg.get("use_news_in_backtest", True):
        try:
            from src.analysis_pipeline import _latest_news_for_decision
            out["news_context"] = _latest_news_for_decision()
        except Exception:  # noqa: BLE001
            pass

    return out


def enrich_backtest_bar_decision(
    *,
    llm_signal: dict,
    row: Any,
    df: Any,
    condition: str,
    config: dict,
    atie_report: Optional[dict] = None,
    mtf_data: Optional[dict] = None,
    ml_pred: Optional[dict] = None,
) -> dict[str, Any]:
    """مسار backtest كامل: aux signals + ZCTE."""
    aux = collect_backtest_aux_signals(
        llm_signal=llm_signal,
        row=row,
        df=df,
        config=config,
        atie_report=atie_report,
        ml_pred=ml_pred,
    )
    return evaluate_bar_decision(
        llm_signal=llm_signal,
        atie_report=atie_report,
        row=row,
        df=df,
        condition=condition,
        config=config,
        ml_signal=aux.get("ml_signal"),
        rl_signal=aux.get("rl_signal"),
        vision_signal=None,
        quant_report=aux.get("quant_report"),
        news_context=aux.get("news_context"),
        mtf_data=mtf_data,
    )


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
    mtf_data: Optional[dict] = None,
) -> tuple[dict, Optional[str]]:
    """
    تطبيق ZCTE على إشارة backtest — يُرجع (signal, skip_reason).
    """
    if not config.get("zcte", {}).get("enabled", False):
        return signal_data, None

    bt_cfg = config.get("backtesting", {})
    if bt_cfg.get("full_pipeline", True):
        out = enrich_backtest_bar_decision(
            llm_signal=signal_data,
            row=row,
            df=df,
            condition=condition,
            config=config,
            atie_report=atie_report,
            mtf_data=mtf_data,
            ml_pred=ml_signal,
        )
    else:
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
            mtf_data=mtf_data,
        )
    if not zcte_allows_trade(out, config):
        return out, "ZCTE: SKIP"
    return out, None
