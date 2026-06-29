"""
ml_scheduler.py — جدولة إعادة التدريب الأسبوعي (Rolling Window).
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Callable, Optional

from loguru import logger


def _schedule_mod():
    try:
        import schedule
        return schedule
    except ImportError:
        return None


class MLRetrainScheduler:
    """مُجدوِل إعادة تدريب أسبوعي مع نافذة زمنية متجددة."""

    def __init__(
        self,
        train_fn: Callable[[], dict],
        config: Optional[dict] = None,
    ):
        config = config or {}
        ml_cfg = config.get("ml_engine", {})
        self.enabled = ml_cfg.get("auto_retrain", True)
        self.retrain_mode = str(ml_cfg.get("retrain_mode", "full")).lower()
        self.day_of_week = ml_cfg.get("retrain_day", "sunday").lower()
        self.hour = int(ml_cfg.get("retrain_hour", 2))
        self.minute = int(ml_cfg.get("retrain_minute", 0))
        self.train_fn = train_fn
        self.config = config or {}
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._last_run: Optional[str] = None
        self._last_result: Optional[dict] = None
        self._running = False

    def _run_training(self) -> None:
        if self._running:
            logger.warning("إعادة تدريب ML قيد التشغيل — تخطي")
            return
        self._running = True
        try:
            logger.info("🔄 بدء إعادة التدريب الأسبوعي (Rolling Window)...")
            result = self.train_fn()
            self._last_result = result
            self._last_run = datetime.now().isoformat()
            logger.info(f"✅ اكتمل التدريب: {len(result.get('models', {}))} نموذج")
            # إعادة تحميل النماذج في المحرك
            try:
                from src.ml_predictor import MLPredictorEngine
                MLPredictorEngine.get(self.config if hasattr(self, "config") else None).load_models(force=True)
            except Exception as e:
                logger.debug(f"إعادة تحميل النماذج: {e}")
        except Exception as e:
            logger.error(f"فشل إعادة التدريب: {e}")
            self._last_result = {"error": str(e)}
        finally:
            self._running = False

    def _schedule_job(self) -> None:
        sched = _schedule_mod()
        if sched is None:
            return
        day_map = {
            "monday": sched.every().monday,
            "tuesday": sched.every().tuesday,
            "wednesday": sched.every().wednesday,
            "thursday": sched.every().thursday,
            "friday": sched.every().friday,
            "saturday": sched.every().saturday,
            "sunday": sched.every().sunday,
        }
        day_sched = day_map.get(self.day_of_week, sched.every().sunday)
        day_sched.at(f"{self.hour:02d}:{self.minute:02d}").do(self._run_training).tag("ml_retrain")

    def _loop(self) -> None:
        sched = _schedule_mod()
        while not self._stop.is_set():
            if sched is not None:
                sched.run_pending()
            self._stop.wait(30)

    def start(self) -> None:
        if not self.enabled:
            logger.info("جدولة إعادة تدريب ML معطّلة")
            return
        sched = _schedule_mod()
        if sched is None:
            logger.warning("schedule غير مثبت — جدولة إعادة تدريب ML معطّلة")
            return
        sched.clear("ml_retrain")
        self._schedule_job()
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="MLRetrainScheduler")
        self._thread.start()
        logger.info(
            f"📅 جدولة ML: كل {self.day_of_week} الساعة {self.hour:02d}:{self.minute:02d}"
        )

    def stop(self) -> None:
        self._stop.set()

    def run_now(self) -> dict:
        """تشغيل فوري لإعادة التدريب."""
        self._run_training()
        return self._last_result or {}

    def get_status(self) -> dict:
        return {
            "enabled": self.enabled,
            "schedule": f"{self.day_of_week} {self.hour:02d}:{self.minute:02d}",
            "last_run": self._last_run,
            "running": self._running,
            "last_result": self._last_result,
        }


_scheduler_instance: Optional[MLRetrainScheduler] = None


def start_ml_retrain_scheduler(config: dict) -> MLRetrainScheduler:
    """بدء المُجدوِل مع دالة تدريب مربوطة بـ MT5."""
    global _scheduler_instance

    def _train_job():
        from src.data_fetcher import fetch_historical_data, initialize_mt5, shutdown_mt5
        from src.indicators import add_technical_indicators, enrich_advanced_indicators
        from src.ml_trainer import MLTrainer
        from src.external_data import ExternalDataFetcher
        from src.credentials import get_mt5_password

        symbol = config.get("trading", {}).get("symbol", "XAUUSD")
        tf = config.get("trading", {}).get("timeframe", "H1")
        bars = config.get("ml_engine", {}).get("rolling_window_bars", 5000)
        mt5_cfg = config.get("mt5", {})

        if not initialize_mt5(
            login=mt5_cfg.get("login", 0),
            password=get_mt5_password(
                mt5_cfg.get("password", ""),
                use_keyring=config.get("security", {}).get("use_keyring", False),
            ),
            server=mt5_cfg.get("server", ""),
        ):
            raise RuntimeError("فشل الاتصال بـ MT5 للتدريب")

        try:
            df = fetch_historical_data(symbol, tf, bars=bars)
            df = add_technical_indicators(df)
            df = enrich_advanced_indicators(df)
            from src.ml_features import apply_ml_feature_pipeline

            ext = ExternalDataFetcher(config)
            dxy = ext.fetch_dxy_series(len(df))
            spot = float(df["close"].iloc[-1]) if len(df) else 0.0
            gc_spread = ext.fetch_gc_spot_spread(spot) if spot > 0 else None
            gc_series = ext.fetch_gc_spread_series(len(df), df["close"])
            df = apply_ml_feature_pipeline(
                df, config=config, dxy_series=dxy, gc_spread=gc_spread,
                gc_spread_series=gc_series,
                symbol=config.get("trading", {}).get("symbol", "XAUUSD"),
                timeframe=config.get("trading", {}).get("timeframe", "H1"),
            )

            trainer = MLTrainer(config)
            mode = config.get("ml_engine", {}).get("retrain_mode", "full").lower()
            if mode == "incremental":
                inc_bars = config.get("ml_engine", {}).get("incremental", {}).get("bars", 800)
                return trainer.incremental_update(
                    df, dxy_series=dxy, gc_spread=gc_spread, gc_spread_series=gc_series, bars=inc_bars,
                )
            return trainer.train_all(df, dxy_series=dxy, gc_spread=gc_spread, gc_spread_series=gc_series)
        finally:
            shutdown_mt5()

    _scheduler_instance = MLRetrainScheduler(_train_job, config)
    _scheduler_instance.start()

    drift_cfg = config.get("ml_engine", {}).get("drift", {})
    if drift_cfg.get("auto_retrain_on_drift", False):
        try:
            from src.ml_drift_monitor import start_drift_monitor
            start_drift_monitor(config, _train_job)
        except Exception as e:
            logger.debug(f"drift monitor: {e}")

    return _scheduler_instance


def get_ml_scheduler() -> Optional[MLRetrainScheduler]:
    return _scheduler_instance
