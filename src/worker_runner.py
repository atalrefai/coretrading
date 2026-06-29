"""
worker_runner.py — تنفيذ المهام في عمليات worker منفصلة.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
from loguru import logger

from src.job_state import JobStateStore, load_job_params

ROOT = Path(__file__).parent.parent


def _load_config(config_path: str) -> dict:
    import yaml
    path = ROOT / config_path
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    try:
        from src.decision.zcte_bootstrap import bootstrap_zcte
        cfg = bootstrap_zcte(cfg)
    except Exception:  # noqa: BLE001
        pass
    return cfg


def _setup_worker_logging(config: dict) -> None:
    from src.io_encoding import configure_loguru, ensure_utf8_stdio
    ensure_utf8_stdio()
    log_cfg = config.get("logging", {})
    configure_loguru(
        level=log_cfg.get("level", "INFO"),
        trading_log=log_cfg.get("trading_log", "./logs/trading.log"),
        errors_log=log_cfg.get("errors_log", "./logs/errors.log"),
    )


def run_from_job_file(job_file: Path, config_path: str) -> None:
    """نقطة دخول worker — يُستدعى من main.py."""
    params = load_job_params(job_file)
    job_key = params.get("job_key", "unknown")
    store = JobStateStore(job_key)
    store.clear_stop()
    config = _load_config(params.get("config_path", config_path))
    _setup_worker_logging(config)
    store.update(running=True, progress=1, message="بدء Worker...", pid=os.getpid())

    runners: dict[str, Callable[..., None]] = {
        "llm_backtest": run_llm_backtest,
        "ml_backtest": run_ml_backtest,
        "atie_backtest": run_atie_backtest,
        "ml_train": run_ml_train,
        "atie_engine": run_atie_engine,
        "vision_engine": run_vision_engine,
        "ml_engine": run_ml_engine,
    }
    fn = runners.get(job_key)
    if not fn:
        store.finish(error=f"worker غير معروف: {job_key}", message="فشل")
        raise SystemExit(1)
    try:
        fn(config, store, params)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception(f"Worker {job_key} فشل: {exc}")
        store.finish(error=str(exc), message=f"فشل: {exc}")
        raise SystemExit(1) from exc


def run_llm_backtest(config: dict, store: JobStateStore, params: dict) -> None:
    from src.backtester import LLMBacktester
    from src.backtest_fast import resolve_backtest_params
    from src.credentials import get_mt5_password
    from src.data_fetcher import ensure_mt5_connected, fetch_historical_data, validate_data_quality
    from src.economic_calendar import EconomicCalendar
    from src.indicators import add_technical_indicators, enrich_advanced_indicators
    from src.ml_backtester import _bars_per_day
    from src.trade_memory import TradeMemoryEngine
    from src.trading_llm import TradingLLM

    trading = config.get("trading", {})
    bt_cfg = config.get("backtesting", {})
    mt5_cfg = config.get("mt5", {})
    symbol = trading.get("symbol", "XAUUSD")
    tf = trading.get("timeframe", "H1")
    fast_mode = bool(params.get("fast", False))
    profile = resolve_backtest_params(
        config, engine="llm", fast_mode=fast_mode,
        bars_override=params.get("bars"), walk_forward=bool(params.get("walk_forward", False)),
    )
    bars = profile["bars"]
    capital = params.get("capital") or bt_cfg.get("initial_capital", 1000.0)
    walk_forward = bool(params.get("walk_forward", False))

    store.update(
        job_type="llm_backtest", engine="llm", walk_forward=walk_forward,
        fast_mode=profile["fast_mode"],
        message="اتصال MT5...", progress=5,
    )

    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", True),
    )
    if not ensure_mt5_connected(login=mt5_cfg.get("login", 0), password=password, server=mt5_cfg.get("server", "")):
        store.finish(error="فشل الاتصال بـ MT5", message="فشل")
        return

    store.update(message="جلب البيانات...", progress=10)
    df = fetch_historical_data(symbol, tf, bars=bars)
    if not validate_data_quality(df):
        store.finish(error="جودة البيانات غير كافية", message="فشل")
        return

    df = enrich_advanced_indicators(add_technical_indicators(df))
    model_cfg = config.get("model", {})
    model = TradingLLM(
        model_path=model_cfg.get("path", "./models/model.gguf"),
        n_gpu_layers=model_cfg.get("n_gpu_layers", 0),
        n_ctx=model_cfg.get("n_ctx", 4096),
        n_threads=model_cfg.get("n_threads", 8),
        n_batch=model_cfg.get("n_batch", 512),
        temperature=model_cfg.get("temperature", 0.1),
        max_tokens=model_cfg.get("max_tokens", 500),
        analysis_max_tokens=model_cfg.get("analysis_max_tokens"),
        explain_max_tokens=model_cfg.get("explain_max_tokens", 100),
        analysis_temperature=model_cfg.get("analysis_temperature"),
    )
    backtester = LLMBacktester(
        model=model, initial_capital=capital,
        risk_per_trade=trading.get("risk_percent", 1.0),
        min_confidence=trading.get("min_confidence", 7),
        start_idx=profile["start_idx"],
        future_bars=profile["future_bars"],
        step=profile["step"],
        symbol=symbol,
        timeframe=tf,
        trade_memory=TradeMemoryEngine(),
        calendar=EconomicCalendar(),
    )
    backtester.config = config
    backtester.apply_run_profile(profile)

    def on_progress(pct: int, msg: str, preview: Optional[dict] = None) -> None:
        fields: dict = {"progress": pct, "message": msg}
        if preview:
            fields["live_preview"] = preview
        store.update(**fields)

    store.update(message="تشغيل Backtest LLM...", progress=40)
    if walk_forward:
        wf = backtester.run_with_walk_forward(
            df,
            window_days=bt_cfg.get("window_days", 30),
            test_days=bt_cfg.get("test_days", 7),
            bars_per_day=_bars_per_day(tf),
        )
        report = {
            "backtest_type": "llm_walk_forward",
            "walk_forward": True,
            "segment_count": wf.get("segment_count", 0),
            "segments": wf.get("segments", []),
        }
        if wf.get("segments"):
            avg_wr = np.mean([s.get("metrics", {}).get("win_rate", 0) for s in wf["segments"]])
            avg_sharpe = np.mean([s.get("metrics", {}).get("sharpe_ratio", 0) for s in wf["segments"]])
            report["نسبة الربح %"] = f"{avg_wr:.1f}%"
            report["Sharpe Ratio"] = f"{avg_sharpe:.2f}"
        report["html_report"] = backtester.generate_walk_forward_html(report)
        backtester._save_report(report)
    else:
        report = backtester.run(df, on_progress=on_progress)

    result = {k: v for k, v in report.items() if k not in ("trades", "equity_curve")}
    store.finish(result=result, message="اكتمل Backtest LLM")


def run_ml_backtest(config: dict, store: JobStateStore, params: dict) -> None:
    from src.backtest_fast import resolve_backtest_params
    from src.credentials import get_mt5_password
    from src.data_fetcher import ensure_mt5_connected, fetch_historical_data, validate_data_quality
    from src.external_data import ExternalDataFetcher
    from src.indicators import add_technical_indicators, enrich_advanced_indicators
    from src.ml_backtester import MLBacktester
    from src.ml_features import apply_ml_feature_pipeline

    trading = config.get("trading", {})
    bt_cfg = config.get("backtesting", {})
    ml_bt = config.get("ml_engine", {}).get("backtest", {})
    mt5_cfg = config.get("mt5", {})
    symbol = trading.get("symbol", "XAUUSD")
    tf = trading.get("timeframe", "H1")
    fast_mode = bool(params.get("fast", False))
    profile = resolve_backtest_params(
        config, engine="ml", fast_mode=fast_mode,
        bars_override=params.get("bars"), walk_forward=bool(params.get("walk_forward", False)),
    )
    bars = profile["bars"]
    walk_forward = bool(params.get("walk_forward", False))

    store.update(
        job_type="ml_backtest", engine="ml", walk_forward=walk_forward,
        fast_mode=profile["fast_mode"],
        message="اتصال MT5...", progress=5,
    )
    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", False),
    )
    if not ensure_mt5_connected(login=mt5_cfg.get("login", 0), password=password, server=mt5_cfg.get("server", "")):
        store.finish(error="فشل MT5", message="فشل")
        return

    store.update(message="جلب البيانات...", progress=15)
    df = fetch_historical_data(symbol, tf, bars=bars)
    if not validate_data_quality(df, min_bars=300):
        store.finish(error="جودة البيانات غير كافية", message="فشل")
        return

    df = enrich_advanced_indicators(add_technical_indicators(df))
    ext = ExternalDataFetcher(config)
    dxy = ext.fetch_dxy_series(len(df))
    spot = float(df["close"].iloc[-1]) if len(df) else 0.0
    gc_spread = ext.fetch_gc_spot_spread(spot) if spot > 0 else None
    gc_series = ext.fetch_gc_spread_series(len(df), df["close"])
    df = apply_ml_feature_pipeline(
        df, config=config, dxy_series=dxy, gc_spread=gc_spread,
        gc_spread_series=gc_series, symbol=symbol, timeframe=tf,
    )

    backtester = MLBacktester(config)
    backtester.apply_run_profile(profile)
    min_needed = backtester.min_bars_after_indicators()
    if len(df) < min_needed:
        store.finish(
            error=f"بيانات غير كافية بعد المؤشرات ({len(df)}<{min_needed})",
            message="فشل",
        )
        return

    def on_progress(pct: int, msg: str, preview: Optional[dict] = None) -> None:
        fields: dict = {"progress": pct, "message": msg}
        if preview:
            fields["live_preview"] = preview
        store.update(**fields)

    store.update(message="ML Walk-Forward..." if walk_forward else "ML Backtest...", progress=40)
    report = (
        backtester.run_with_walk_forward(df)
        if walk_forward
        else backtester.run(df, on_progress=on_progress)
    )
    result = {k: v for k, v in report.items() if k not in ("trades", "equity_curve")}
    store.finish(result=result, message="اكتمل ML Backtest")


def run_atie_backtest(config: dict, store: JobStateStore, params: dict) -> None:
    from src.atie_backtester import ATIEBacktester
    from src.credentials import get_mt5_password
    from src.data_fetcher import ensure_mt5_connected, fetch_historical_data, validate_data_quality
    from src.indicators import add_technical_indicators, enrich_advanced_indicators

    trading = config.get("trading", {})
    bt_cfg = config.get("backtesting", {})
    atie_bt = config.get("intelligence_engine", {}).get("backtest", {})
    mt5_cfg = config.get("mt5", {})
    symbol = trading.get("symbol", "XAUUSD")
    tf = trading.get("timeframe", "H1")
    bars = params.get("bars") or atie_bt.get("bars_history", bt_cfg.get("bars_history", 3000))
    walk_forward = bool(params.get("walk_forward", False))

    store.update(job_type="atie_backtest", engine="atie", walk_forward=walk_forward, message="اتصال MT5...", progress=5)
    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", False),
    )
    if not ensure_mt5_connected(login=mt5_cfg.get("login", 0), password=password, server=mt5_cfg.get("server", "")):
        store.finish(error="فشل MT5", message="فشل")
        return

    store.update(message="جلب البيانات...", progress=15)
    df = fetch_historical_data(symbol, tf, bars=bars)
    if not validate_data_quality(df, min_bars=300):
        store.finish(error="جودة البيانات غير كافية", message="فشل")
        return

    df = enrich_advanced_indicators(add_technical_indicators(df))
    backtester = ATIEBacktester(config)
    min_needed = backtester.min_bars_after_indicators()
    if len(df) < min_needed:
        store.finish(
            error=(
                f"بيانات غير كافية بعد المؤشرات ({len(df)}<{min_needed}) — "
                "زِد intelligence_engine.backtest.bars_history أو خفّض start_idx"
            ),
            message="فشل",
        )
        return

    def on_progress(pct: int, msg: str) -> None:
        store.update(progress=pct, message=msg)

    store.update(message="ATIE Walk-Forward..." if walk_forward else "ATIE Backtest...", progress=40)
    report = backtester.run_with_walk_forward(df) if walk_forward else backtester.run(df, on_progress=on_progress)
    result = {k: v for k, v in report.items() if k not in ("trades", "equity_curve", "analysis_samples")}
    store.finish(result=result, message="اكتمل ATIE Backtest")


def run_ml_train(config: dict, store: JobStateStore, params: dict) -> None:
    import importlib
    trading = config.get("trading", {})
    symbol = trading.get("symbol", "XAUUSD")
    bars = params.get("bars")
    store.update(job_type="ml_train", engine="ml", message="تدريب ML...", progress=10)
    try:
        main_mod = importlib.import_module("main")
        main_mod.run_train_ml(config, symbol, bars=bars)
        from src.ml_train_job import MLTrainJob
        result = MLTrainJob._load_training_meta()
        store.finish(result=result, message="اكتمل تدريب ML")
    except SystemExit as exc:
        store.finish(error=str(exc) or "فشل التدريب", message="فشل")
        raise


def run_atie_engine(config: dict, store: JobStateStore, params: dict) -> None:
    """حلقة ATIE مستمرة في terminal منفصل."""
    from src.credentials import get_mt5_password
    from src.data_fetcher import ensure_mt5_connected, fetch_historical_data
    from src.indicators import add_technical_indicators, enrich_advanced_indicators, get_market_condition
    from src.atie_runner import ATIERunner

    ie = config.get("intelligence_engine", {})
    trading = config.get("trading", {})
    mt5_cfg = config.get("mt5", {})
    symbol = trading.get("symbol", "XAUUSD")
    tf = trading.get("timeframe", "H1")
    interval = max(15, int(ie.get("worker_interval_sec", 60)))

    store.update(
        job_type="atie_engine", engine="atie",
        message="ATIE Engine — جاري التشغيل...", progress=5,
    )
    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", False),
    )
    if not ensure_mt5_connected(login=mt5_cfg.get("login", 0), password=password, server=mt5_cfg.get("server", "")):
        store.finish(error="فشل MT5", message="فشل")
        return

    runner = ATIERunner.get(config)
    cycle = 0
    while not store.stop_requested():
        cycle += 1
        try:
            store.update(message=f"ATIE دورة #{cycle}...", progress=min(95, 10 + cycle % 85))
            df = fetch_historical_data(symbol, tf, bars=500)
            df = enrich_advanced_indicators(add_technical_indicators(df))
            row = df.iloc[-2]
            condition = get_market_condition(df)
            report = runner.analyze_sync(
                df=df, row=row, symbol=symbol, timeframe=tf,
                condition=condition, mtf_data={}, precomputed={},
            )
            sig = report.get("12_trading_decision", {}).get("action", "HOLD")
            conf = report.get("10_confidence_score", {}).get("overall", 0)
            out_path = ROOT / "data" / "last_atie_worker.json"
            import json
            out_path.write_text(json.dumps({
                "cycle": cycle,
                "signal": sig,
                "confidence": conf,
                "report": report,
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }, ensure_ascii=False, default=str), encoding="utf-8")
            store.update(
                message=f"ATIE #{cycle}: {sig} (ثقة {conf})",
                last_cycle=cycle,
                last_signal=sig,
            )
            logger.info(f"ATIE Engine #{cycle}: {sig} conf={conf}")
        except Exception as exc:  # noqa: BLE001
            logger.error(f"ATIE Engine cycle: {exc}")
            store.update(error=str(exc), message=f"خطأ ATIE: {exc}")
        for _ in range(interval):
            if store.stop_requested():
                break
            time.sleep(1)

    store.finish(message="ATIE Engine متوقف")


def run_vision_engine(config: dict, store: JobStateStore, params: dict) -> None:
    """Chart Vision — تحديث دوري + backtest مجدول في terminal منفصل."""
    from src.chart_vision_engine import ChartVisionEngine
    from src.credentials import get_mt5_password
    from src.data_fetcher import ensure_mt5_connected

    vc = config.get("chart_vision_engine", {})
    mt5_cfg = config.get("mt5", {})
    refresh_sec = max(30, int(vc.get("refresh_interval_sec", 60)))
    bt_hours = max(1, int(vc.get("backtest_schedule", {}).get("interval_hours", 24)))
    last_bt = 0.0

    store.update(job_type="vision_engine", engine="vision", message="Chart Vision — تشغيل...", progress=5)
    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", False),
    )
    if not ensure_mt5_connected(login=mt5_cfg.get("login", 0), password=password, server=mt5_cfg.get("server", "")):
        store.finish(error="فشل MT5", message="فشل")
        return

    engine = ChartVisionEngine.get(config)
    cycle = 0
    while not store.stop_requested():
        cycle += 1
        try:
            store.update(message=f"Vision تحديث #{cycle}...", progress=min(90, 10 + cycle % 80))
            result = engine.analyze_from_mt5()
            store.update(
                message=f"Vision #{cycle}: {result.get('signal', '—')}",
                last_cycle=cycle,
                last_signal=result.get("signal"),
            )
            logger.info(f"Vision Engine #{cycle}: {result.get('signal')}")
        except Exception as exc:  # noqa: BLE001
            logger.error(f"Vision cycle: {exc}")
            store.update(error=str(exc))

        now = time.time()
        if now - last_bt >= bt_hours * 3600:
            try:
                store.update(message="Vision backtest مجدول...")
                from src.vision_backtester import VisionBacktester
                from src.vision_rl_bridge import sync_vision_backtest_to_knowledge
                bt = VisionBacktester(config).run()
                if bt.get("enabled"):
                    sync_vision_backtest_to_knowledge(bt, config)
                last_bt = now
                logger.info(f"Vision backtest: WR {bt.get('win_rate', 0):.0%}")
            except Exception as exc:  # noqa: BLE001
                logger.error(f"Vision backtest: {exc}")

        for _ in range(refresh_sec):
            if store.stop_requested():
                break
            time.sleep(1)

    store.finish(message="Chart Vision متوقف")


def run_ml_engine(config: dict, store: JobStateStore, params: dict) -> None:
    """ML Engine — تنبؤ دوري + إعادة تدريب مجدولة في terminal منفصل."""
    from src.credentials import get_mt5_password
    from src.data_fetcher import ensure_mt5_connected
    from src.indicators import get_closed_candle_row, prepare_live_market_frame
    from src.ml_features import apply_ml_feature_pipeline
    from src.ml_predictor import MLPredictorEngine

    ml_cfg = config.get("ml_engine", {})
    trading = config.get("trading", {})
    mt5_cfg = config.get("mt5", {})
    symbol = trading.get("symbol", "XAUUSD")
    tf = trading.get("timeframe", "H1")
    predict_sec = max(30, int(ml_cfg.get("worker_predict_interval_sec", 120)))
    retrain_day = str(ml_cfg.get("retrain_day", "sunday")).lower()
    retrain_hour = int(ml_cfg.get("retrain_hour", 2))

    store.update(job_type="ml_engine", engine="ml", message="ML Engine — تشغيل...", progress=5)
    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", False),
    )
    if not ensure_mt5_connected(login=mt5_cfg.get("login", 0), password=password, server=mt5_cfg.get("server", "")):
        store.finish(error="فشل MT5", message="فشل")
        return

    predictor = MLPredictorEngine.get(config)
    predictor.load_models()
    cycle = 0
    last_retrain_check = ""

    while not store.stop_requested():
        cycle += 1
        try:
            store.update(message=f"ML تنبؤ #{cycle}...", progress=min(85, 10 + cycle % 75))
            df = prepare_live_market_frame(symbol, tf)
            df = apply_ml_feature_pipeline(df, config=config, symbol=symbol, timeframe=tf)
            row = get_closed_candle_row(df)
            pred = predictor.predict(row, df)
            import json
            out = ROOT / "data" / "last_ml_worker.json"
            out.write_text(json.dumps({"cycle": cycle, "prediction": pred, "at": time.strftime("%Y-%m-%dT%H:%M:%S")},
                                      ensure_ascii=False, default=str), encoding="utf-8")
            store.update(
                message=f"ML #{cycle}: {pred.get('signal', 'HOLD')} ({pred.get('confidence', 0):.2f})",
                last_cycle=cycle,
            )
            logger.info(f"ML Engine #{cycle}: {pred.get('signal')}")
        except Exception as exc:  # noqa: BLE001
            logger.error(f"ML predict cycle: {exc}")
            store.update(error=str(exc))

        # فحص إعادة التدريب المجدول (مرة يومياً)
        day_key = time.strftime("%A %H").lower()
        if ml_cfg.get("auto_retrain", True) and day_key != last_retrain_check:
            last_retrain_check = day_key
            if time.strftime("%A").lower() == retrain_day and int(time.strftime("%H")) == retrain_hour:
                try:
                    store.update(message="ML إعادة تدريب مجدولة...")
                    import importlib
                    main_mod = importlib.import_module("main")
                    main_mod.run_train_ml(config, symbol)
                    predictor.load_models(force=True)
                    logger.info("ML Engine: اكتمل التدريب المجدول")
                except Exception as exc:  # noqa: BLE001
                    logger.error(f"ML retrain: {exc}")

        for _ in range(predict_sec):
            if store.stop_requested():
                break
            time.sleep(1)

    store.finish(message="ML Engine متوقف")
