"""
atie_backtest_job.py — تشغيل ATIE Backtest في خيط خلفي (متوازي).
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Optional


class ATIEBacktestJob:
    """إدارة مهمة ATIE Backtest."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self.state: dict = {
            "running": False,
            "progress": 0,
            "message": "",
            "result": None,
            "error": None,
            "started_at": None,
            "finished_at": None,
            "job_type": "atie_backtest",
            "engine": "atie",
            "walk_forward": False,
        }

    def get_status(self) -> dict:
        return dict(self.state)

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def start(
        self,
        config: dict,
        bars: Optional[int] = None,
        walk_forward: bool = False,
        config_path: str = "config.yaml",
    ) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "ATIE Backtest قيد التشغيل"

        self.state["walk_forward"] = walk_forward
        self._thread = threading.Thread(
            target=self._run,
            args=(config, bars, walk_forward),
            daemon=True,
            name="ATIEBacktestJob",
        )
        self._thread.start()
        return True, "بدأ ATIE Backtest"

    def _run(self, config: dict, bars: Optional[int], walk_forward: bool) -> None:
        from src.thread_job import DictJobState
        from src.worker_runner import run_atie_backtest

        store = DictJobState(self.state)
        self.state.update({
            "running": True,
            "progress": 0,
            "message": "جاري التحضير...",
            "result": None,
            "error": None,
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
        })
        try:
            run_atie_backtest(config, store, {"bars": bars, "walk_forward": walk_forward})
        except Exception as exc:  # noqa: BLE001
            if self.state.get("running"):
                store.finish(error=str(exc), message=f"فشل: {exc}")
