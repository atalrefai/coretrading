"""
market_snapshot.py — جلب وتحضير بيانات السوق مرة واحدة لمسار التحليل.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

import pandas as pd

_SNAPSHOT_CACHE: dict[str, "MarketSnapshot"] = {}


@dataclass
class MarketSnapshot:
    """لقطة سوق موحّدة — مصدر واحد للحقيقة لكل محركات التحليل."""

    df: pd.DataFrame
    row: pd.Series
    condition: str
    session: str
    symbol: str
    timeframe: str
    tick: dict
    mtf_data: dict
    precomputed: dict
    quality_ok: bool
    data_sources: list
    bar_time: str
    fetched_at: str


def clear_snapshot_cache() -> None:
    """مسح ذاكرة اللقطات — عند تغيير الرمز أو الإطار."""
    _SNAPSHOT_CACHE.clear()


def load_market_snapshot(
    config: dict,
    *,
    bars: int = 500,
    min_bars: Optional[int] = None,
    on_fetch: Optional[Callable[[str, str], None]] = None,
    on_indicators: Optional[Callable[[str], None]] = None,
    use_cache: bool = False,
    include_mtf: bool = True,
) -> MarketSnapshot:
    """
    جلب البيانات، حساب المؤشرات، وإعداد precomputed لمحركات ATIE/LLM/Vision.
    """
    from src.data_fetcher import fetch_historical_data, fetch_live_tick, validate_data_quality
    from src.indicators import (
        add_technical_indicators,
        calculate_fibonacci_levels,
        dedupe_columns,
        detect_candle_patterns,
        detect_rsi_divergence,
        enrich_advanced_indicators,
        find_support_resistance,
        get_closed_candle_row,
        get_market_condition,
        get_market_session,
        column_series,
    )
    from src.mtf_analyzer import MTFAnalyzer
    from src.parallel_utils import is_threading_enabled, run_parallel

    trading = config.get("trading", {})
    symbol = trading.get("symbol", "XAUUSD")
    tf = trading.get("timeframe", "H1")
    analysis_cfg = config.get("analysis", {})
    quality_min = min_bars if min_bars is not None else int(analysis_cfg.get("min_bars", 50))

    if on_fetch:
        on_fetch(symbol, tf)

    def _load_primary():
        _df = fetch_historical_data(symbol, tf, bars=bars)
        _tick = fetch_live_tick(symbol)
        return _df, _tick

    from src.mtf_analyzer import is_mtf_globally_enabled

    include_mtf = include_mtf and is_mtf_globally_enabled(config)
    if include_mtf and is_threading_enabled(config):
        loaded = run_parallel(
            {"primary": _load_primary, "mtf": lambda: MTFAnalyzer(symbol).analyze_all_timeframes()},
            config=config,
            prefix="MarketSnapshot",
        )
        df, tick = loaded["primary"]
        mtf_data = loaded["mtf"]
    elif include_mtf:
        df, tick = _load_primary()
        mtf_data = MTFAnalyzer(symbol).analyze_all_timeframes()
    else:
        df, tick = _load_primary()
        mtf_data = {}

    quality_ok = validate_data_quality(df, min_bars=quality_min)
    data_sources = [
        {
            "name": "MT5 Historical",
            "symbol": symbol,
            "timeframe": tf,
            "bars": len(df),
            "from": str(df.index[0]),
            "to": str(df.index[-1]),
            "quality_ok": quality_ok,
        },
        {
            "name": "MT5 Live Tick",
            "bid": tick.get("bid"),
            "ask": tick.get("ask"),
            "spread": round(tick.get("ask", 0) - tick.get("bid", 0), 5),
        },
    ]

    df = dedupe_columns(enrich_advanced_indicators(add_technical_indicators(df)))
    row = get_closed_candle_row(df)
    condition = get_market_condition(df, row=row)
    session = get_market_session()

    if on_indicators:
        on_indicators(condition)

    from src.indicators import row_scalar

    daily_high = float(df["high"].tail(24).max()) if len(df) >= 24 else row_scalar(row, "high")
    daily_low = float(df["low"].tail(24).min()) if len(df) >= 24 else row_scalar(row, "low")

    if is_threading_enabled(config):
        pre_parts = run_parallel(
            {
                "levels": lambda: find_support_resistance(df),
                "patterns": lambda: detect_candle_patterns(df),
                "rsi_div": lambda: detect_rsi_divergence(column_series(df, "close"), column_series(df, "RSI")),
            },
            config=config,
            prefix="SnapshotPrecompute",
        )
        precomputed = {
            **pre_parts,
            "daily_high": daily_high,
            "daily_low": daily_low,
            "fib": calculate_fibonacci_levels(daily_high, daily_low),
        }
    else:
        precomputed = {
            "levels": find_support_resistance(df),
            "patterns": detect_candle_patterns(df),
            "rsi_div": detect_rsi_divergence(column_series(df, "close"), column_series(df, "RSI")),
            "daily_high": daily_high,
            "daily_low": daily_low,
            "fib": calculate_fibonacci_levels(daily_high, daily_low),
        }

    bar_time = str(row.name) if row.name is not None else str(df.index[-2] if len(df) >= 2 else df.index[-1])
    cache_key = f"{symbol}:{tf}:{bar_time}:mtf={int(include_mtf)}"

    dec_cfg = config.get("decision_engine", {})
    cache_enabled = use_cache or dec_cfg.get("snapshot_cache", False)
    if cache_enabled and cache_key in _SNAPSHOT_CACHE:
        return _SNAPSHOT_CACHE[cache_key]

    snap = MarketSnapshot(
        df=df,
        row=row,
        condition=condition,
        session=session,
        symbol=symbol,
        timeframe=tf,
        tick=tick,
        mtf_data=mtf_data,
        precomputed=precomputed,
        quality_ok=quality_ok,
        data_sources=data_sources,
        bar_time=bar_time,
        fetched_at=datetime.now().isoformat(),
    )
    if cache_enabled:
        _SNAPSHOT_CACHE[cache_key] = snap
    return snap


def run_auxiliary_engines(
    config: dict,
    snapshot: MarketSnapshot,
    llm_signal: Optional[dict] = None,
    atie_report: Optional[dict] = None,
) -> dict[str, Any]:
    """تشغيل ML / RL / Anomaly / External / Vision بالتوازي."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    import numpy as np

    results: dict[str, Any] = {
        "ml_signal": None,
        "rl_signal": None,
        "anomaly_report": None,
        "external_data": None,
        "vision_signal": None,
        "anomaly_pause": False,
    }
    ml_cfg = config.get("ml_engine", {})
    vc_cfg = config.get("chart_vision_engine", {})

    def _ml():
        if not ml_cfg.get("enabled", True):
            return None
        from src.ml_predictor import MLPredictorEngine
        return MLPredictorEngine.get(config).predict(snapshot.row, snapshot.df)

    def _rl():
        if not ml_cfg.get("enabled", True):
            return None
        from src.ml_features import available_feature_columns
        from src.ml_rl_agent import RLTradingAgent
        feat_cols = available_feature_columns(snapshot.df)
        state_vec = np.array(
            [float(snapshot.row.get(c, 0) or 0) for c in feat_cols], dtype=np.float32,
        )
        return RLTradingAgent(config).predict(state_vec)

    def _anomaly():
        from src.anomaly_detector import MarketAnomalyDetector
        from src.spread_utils import resolve_spread_from_row
        spread_pts = resolve_spread_from_row(
            snapshot.symbol, snapshot.row, tick=snapshot.tick,
        )
        return MarketAnomalyDetector(config).detect(
            snapshot.df, spread_pts, symbol=snapshot.symbol,
        )

    def _external():
        from src.external_data import ExternalDataFetcher
        return ExternalDataFetcher(config).build_context(float(snapshot.row["close"]))

    def _vision(anomaly_result=None):
        if not vc_cfg.get("enabled", True):
            return None
        from src.chart_vision_engine import ChartVisionEngine
        crowd_ctx = {
            "llm_signal": llm_signal,
            "atie_report": atie_report,
            "mtf_data": snapshot.mtf_data,
            "anomaly_report": anomaly_result,
        }
        return ChartVisionEngine.get(config).analyze(
            snapshot.df,
            snapshot.row,
            symbol=snapshot.symbol,
            timeframe=snapshot.timeframe,
            crowd_context=crowd_ctx,
        )

    # Anomaly أولاً (سريع) ثم Vision لاستخدام نتيجة الشذوذ
    try:
        results["anomaly_report"] = _anomaly()
        if results["anomaly_report"] and results["anomaly_report"].get("should_pause"):
            results["anomaly_pause"] = True
    except Exception:
        pass

    try:
        results["vision_signal"] = _vision(results.get("anomaly_report"))
    except Exception:
        pass

    tasks = {
        "ml_signal": _ml,
        "rl_signal": _rl,
        "external_data": _external,
    }

    with ThreadPoolExecutor(max_workers=5, thread_name_prefix="AuxEngines") as pool:
        futures = {pool.submit(fn): key for key, fn in tasks.items()}
        for future in as_completed(futures, timeout=120):
            key = futures[future]
            try:
                results[key] = future.result()
            except Exception:  # noqa: BLE001
                results[key] = None

    anomaly = results.get("anomaly_report")
    if anomaly and anomaly.get("should_pause"):
        results["anomaly_pause"] = True

    return results
