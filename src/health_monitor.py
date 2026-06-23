"""
health_monitor.py — مراقبة صحة المنظومة
"""

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import psutil
from loguru import logger

ROOT = Path(__file__).parent.parent


class SystemHealthMonitor:
    """فحص دوري لـ MT5 والنموذج وقاعدة البيانات."""

    def __init__(
        self,
        notifier=None,
        check_interval_sec: int = 300,
        mt5_check: Optional[Callable[[], bool]] = None,
        model_check: Optional[Callable[[], bool]] = None,
    ):
        self.notifier = notifier
        self.check_interval = check_interval_sec
        self._mt5_check = mt5_check
        self._model_check = model_check
        self._last_trade_time: Optional[str] = None
        self._bot_alive = False
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def record_trade(self) -> None:
        self._last_trade_time = datetime.now().isoformat()

    def set_bot_alive(self, alive: bool) -> None:
        self._bot_alive = alive

    def check_all(self) -> dict:
        return {
            "mt5_connected": self._check_mt5(),
            "model_loaded": self._check_model(),
            "db_accessible": self._check_db(),
            "memory_usage_mb": round(psutil.Process().memory_info().rss / 1024 / 1024, 1),
            "last_successful_trade": self._last_trade_time,
            "bot_heartbeat": self._bot_alive,
            "timestamp": datetime.now().isoformat(),
        }

    def _check_mt5(self) -> bool:
        if self._mt5_check:
            return self._mt5_check()
        try:
            import MetaTrader5 as mt5
            return bool(mt5.terminal_info())
        except Exception:
            return False

    def _check_model(self) -> bool:
        if self._model_check:
            return self._model_check()
        return False

    def _check_db(self) -> bool:
        db = ROOT / "data" / "trade_memory.db"
        if not db.exists():
            return True
        try:
            import sqlite3
            conn = sqlite3.connect(str(db))
            conn.execute("SELECT 1")
            conn.close()
            return True
        except Exception:
            return False

    def alert_if_issues(self, health: dict) -> None:
        if not self.notifier or not self.notifier.enabled:
            return
        if not health.get("mt5_connected"):
            self.notifier.send("⚠️ MT5 انقطع الاتصال! راجع المنصة.")
        if health.get("memory_usage_mb", 0) > 2000:
            self.notifier.send("⚠️ استهلاك ذاكرة عالٍ — أعد تشغيل النظام")

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="HealthMonitor")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                health = self.check_all()
                self.alert_if_issues(health)
            except Exception as e:
                logger.debug(f"Health check: {e}")
            self._stop.wait(self.check_interval)
