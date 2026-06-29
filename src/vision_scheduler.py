"""
vision_scheduler.py — جدولة backtest دوري لمحرك Chart Vision.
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


class VisionBacktestScheduler:
    """مُجدوِل backtest دوري + مزامنة المعرفة التكيفية."""

    def __init__(
        self,
        backtest_fn: Callable[[], dict],
        config: Optional[dict] = None,
    ):
        config = config or {}
        vc = config.get("chart_vision_engine", {})
        sched_cfg = vc.get("backtest_schedule", {})
        self.enabled = bool(sched_cfg.get("enabled", False))
        self.interval_hours = max(1, int(sched_cfg.get("interval_hours", 24)))
        self.auto_apply_feedback = bool(sched_cfg.get("auto_apply_feedback", False))
        self.backtest_fn = backtest_fn
        self.config = config
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._last_run: Optional[str] = None
        self._last_result: Optional[dict] = None
        self._running = False

    def _run_job(self) -> None:
        if self._running:
            logger.warning("Vision backtest قيد التشغيل — تخطي")
            return
        self._running = True
        try:
            logger.info("🔄 بدء Vision backtest المجدول...")
            result = self.backtest_fn()
            self._last_result = result
            self._last_run = datetime.now().isoformat()

            if self.auto_apply_feedback and result.get("enabled"):
                try:
                    from src.vision_feedback import apply_feedback_thresholds
                    from src.chart_vision_engine import ChartVisionEngine

                    applied = apply_feedback_thresholds(self.config, result)
                    if applied.get("applied"):
                        ChartVisionEngine.get(self.config)
                        logger.info(
                            f"✅ طُبّقت توصيات Vision: min={applied.get('min_confidence')} "
                            f"override={applied.get('override_threshold')}"
                        )
                except Exception as e:
                    logger.debug(f"vision auto_apply_feedback: {e}")

            logger.info(
                f"✅ Vision backtest: Win Rate {result.get('win_rate', 0):.0%} "
                f"({result.get('samples', 0)} عيّنة)"
            )
        except Exception as e:
            logger.error(f"فشل Vision backtest المجدول: {e}")
            self._last_result = {"error": str(e), "enabled": False}
        finally:
            self._running = False

    def _schedule_job(self) -> None:
        sched = _schedule_mod()
        if sched is None:
            return
        sched.every(self.interval_hours).hours.do(self._run_job).tag("vision_backtest")

    def _loop(self) -> None:
        sched = _schedule_mod()
        while not self._stop.is_set():
            if sched is not None:
                sched.run_pending()
            self._stop.wait(30)

    def start(self) -> None:
        if not self.enabled:
            logger.info("جدولة Vision backtest معطّلة")
            return
        sched = _schedule_mod()
        if sched is None:
            logger.warning("schedule غير مثبت — جدولة Vision backtest معطّلة")
            return
        sched.clear("vision_backtest")
        self._schedule_job()
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="VisionBacktestScheduler")
        self._thread.start()
        logger.info(f"📅 جدولة Vision backtest: كل {self.interval_hours} ساعة")

    def stop(self) -> None:
        self._stop.set()

    def run_now(self) -> dict:
        self._run_job()
        return self._last_result or {}

    def get_status(self) -> dict:
        return {
            "enabled": self.enabled,
            "interval_hours": self.interval_hours,
            "auto_apply_feedback": self.auto_apply_feedback,
            "last_run": self._last_run,
            "running": self._running,
            "last_result": self._last_result,
        }


_scheduler_instance: Optional[VisionBacktestScheduler] = None


def start_vision_backtest_scheduler(config: dict) -> VisionBacktestScheduler:
    """بدء مُجدوِل backtest مع MT5."""
    global _scheduler_instance

    def _backtest_job() -> dict:
        from src.vision_backtester import VisionBacktester
        from src.vision_rl_bridge import sync_vision_backtest_to_knowledge

        result = VisionBacktester(config).run()
        if result.get("enabled"):
            sync_vision_backtest_to_knowledge(result, config)
        return result

    _scheduler_instance = VisionBacktestScheduler(_backtest_job, config)
    _scheduler_instance.start()
    return _scheduler_instance


def get_vision_scheduler() -> Optional[VisionBacktestScheduler]:
    return _scheduler_instance
