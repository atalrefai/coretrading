"""
ml_drift_monitor.py — مراقبة drift وإطلاق إعادة تدريب تلقائية.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Callable, Optional

from loguru import logger


class MLDriftMonitor:
    """فحص drift دوري → trigger retrain عند الحاجة."""

    def __init__(
        self,
        config: dict,
        retrain_fn: Callable[[], dict],
        check_interval_sec: int = 3600,
    ):
        self.config = config
        ml_cfg = config.get("ml_engine", {})
        drift_cfg = ml_cfg.get("drift", {})
        self.enabled = drift_cfg.get("auto_retrain_on_drift", False)
        self.z_threshold = float(drift_cfg.get("z_threshold", 2.5))
        self.min_drift_features = int(drift_cfg.get("min_features_for_retrain", 3))
        self.retrain_mode = str(drift_cfg.get("retrain_mode", "full")).lower()
        self.check_interval_sec = int(drift_cfg.get("check_interval_sec", check_interval_sec))
        self.retrain_fn = retrain_fn
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._retraining = False
        self._last_check: Optional[str] = None
        self._last_drift: Optional[dict] = None

    def check_once(self) -> dict:
        from pathlib import Path
        from src.ml_drift import detect_drift, load_baseline
        from src.indicators import prepare_live_market_frame

        cfg = self.config
        symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
        tf = cfg.get("trading", {}).get("timeframe", "H1")
        model_dir = Path(cfg.get("ml_engine", {}).get("model_dir", "./data/ml_models"))
        baseline = load_baseline(model_dir)
        if not baseline:
            return {"drift_detected": False, "message": "no baseline"}

        try:
            from src.data_fetcher import initialize_mt5, shutdown_mt5
            from src.credentials import get_mt5_password

            mt5_cfg = cfg.get("mt5", {})
            if not initialize_mt5(
                login=mt5_cfg.get("login", 0),
                password=get_mt5_password(
                    mt5_cfg.get("password", ""),
                    use_keyring=cfg.get("security", {}).get("use_keyring", False),
                ),
                server=mt5_cfg.get("server", ""),
            ):
                return {"drift_detected": False, "error": "mt5_offline"}
            try:
                df = prepare_live_market_frame(symbol, tf)
                from src.ml_features import apply_ml_feature_pipeline
                df = apply_ml_feature_pipeline(df, config=cfg, symbol=symbol, timeframe=tf)
            finally:
                shutdown_mt5()
        except Exception as e:
            return {"drift_detected": False, "error": str(e)}

        report = detect_drift(df, list(baseline.keys()), baseline, self.z_threshold)
        self._last_check = datetime.now().isoformat()
        self._last_drift = report
        return report

    def _maybe_retrain(self, report: dict) -> None:
        if not report.get("should_retrain") and report.get("count", 0) < self.min_drift_features:
            return
        if self._retraining:
            return
        self._retraining = True
        try:
            mode = self.retrain_mode
            logger.warning(f"🔄 Drift retrain ({mode}): {report.get('count')} features")
            if mode == "incremental":
                from src.data_fetcher import fetch_historical_data, initialize_mt5, shutdown_mt5
                from src.indicators import add_technical_indicators, enrich_advanced_indicators
                from src.ml_features import apply_ml_feature_pipeline
                from src.ml_trainer import MLTrainer
                from src.external_data import ExternalDataFetcher
                from src.credentials import get_mt5_password
                cfg = self.config
                symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
                tf = cfg.get("trading", {}).get("timeframe", "H1")
                bars = cfg.get("ml_engine", {}).get("incremental", {}).get("bars", 800)
                mt5_cfg = cfg.get("mt5", {})
                if initialize_mt5(
                    login=mt5_cfg.get("login", 0),
                    password=get_mt5_password(
                        mt5_cfg.get("password", ""),
                        use_keyring=cfg.get("security", {}).get("use_keyring", False),
                    ),
                    server=mt5_cfg.get("server", ""),
                ):
                    try:
                        df = fetch_historical_data(symbol, tf, bars=max(bars + 200, 1000))
                        df = add_technical_indicators(df)
                        df = enrich_advanced_indicators(df)
                        ext = ExternalDataFetcher(cfg)
                        dxy = ext.fetch_dxy_series(len(df))
                        gc_series = ext.fetch_gc_spread_series(len(df), df["close"])
                        df = apply_ml_feature_pipeline(
                            df, config=cfg, dxy_series=dxy, gc_spread_series=gc_series,
                            symbol=symbol, timeframe=tf,
                        )
                        MLTrainer(cfg).incremental_update(df, dxy_series=dxy, gc_spread_series=gc_series, bars=bars)
                    finally:
                        shutdown_mt5()
            else:
                self.retrain_fn()
        except Exception as e:
            logger.error(f"Drift retrain failed: {e}")
        finally:
            self._retraining = False

    def _loop(self) -> None:
        # انتظار الدورة الأولى حتى لا يُثقّل الإقلاع ويُجمّد اللوحة
        self._stop.wait(self.check_interval_sec)
        while not self._stop.is_set():
            try:
                report = self.check_once()
                if report.get("drift_detected") or report.get("should_retrain"):
                    self._maybe_retrain(report)
            except Exception as e:
                logger.debug(f"drift monitor: {e}")
            self._stop.wait(self.check_interval_sec)

    def start(self) -> None:
        if not self.enabled:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="MLDriftMonitor")
        self._thread.start()
        logger.info(f"📡 ML Drift Monitor: every {self.check_interval_sec}s")

    def stop(self) -> None:
        self._stop.set()

    def get_status(self) -> dict:
        return {
            "enabled": self.enabled,
            "check_interval_sec": self.check_interval_sec,
            "last_check": self._last_check,
            "last_drift": self._last_drift,
            "retraining": self._retraining,
        }


_monitor: Optional[MLDriftMonitor] = None


def start_drift_monitor(config: dict, retrain_fn: Callable[[], dict]) -> MLDriftMonitor:
    global _monitor
    _monitor = MLDriftMonitor(config, retrain_fn)
    _monitor.start()
    return _monitor


def get_drift_monitor() -> Optional[MLDriftMonitor]:
    return _monitor
