"""
backtest_job_hub.py — تشغيل Backtest (LLM / ML / ATIE) في terminal منفصل أو خيط خلفي.
"""

from __future__ import annotations

from typing import Any, Optional

from src.atie_backtest_job import ATIEBacktestJob
from src.ml_backtester import MLBacktestJob
from src.terminal_job import TerminalJob, use_separate_terminals
from src.trading_bot import BacktestJob


class BacktestJobHub:
    """واجهة موحّدة: process منفصل (افتراضي) أو thread داخل اللوحة."""

    _ENGINE_META = {
        "llm": {
            "job_key": "llm_backtest",
            "worker_mode": "worker-backtest-llm",
            "thread_cls": BacktestJob,
            "default_state": {"job_type": "llm_backtest", "engine": "llm"},
        },
        "ml": {
            "job_key": "ml_backtest",
            "worker_mode": "worker-backtest-ml",
            "thread_cls": MLBacktestJob,
            "default_state": {"job_type": "ml_backtest", "engine": "ml"},
        },
        "atie": {
            "job_key": "atie_backtest",
            "worker_mode": "worker-backtest-atie",
            "thread_cls": ATIEBacktestJob,
            "default_state": {"job_type": "atie_backtest", "engine": "atie"},
        },
    }

    def __init__(self) -> None:
        self._threads: dict[str, Any] = {}
        self._terminals: dict[str, TerminalJob] = {}
        for eng, meta in self._ENGINE_META.items():
            self._threads[eng] = meta["thread_cls"]()
            self._terminals[eng] = TerminalJob(
                meta["job_key"],
                meta["worker_mode"],
                default_state=dict(meta["default_state"]),
            )

    @staticmethod
    def _terminal_mode(config: Optional[dict]) -> bool:
        return use_separate_terminals(config or {})

    def is_running(self, engine: str, config: Optional[dict] = None) -> bool:
        if self._terminal_mode(config):
            return self._terminals[engine].is_running()
        return self._threads[engine].is_running()

    def get_status(self, engine: str, config: Optional[dict] = None) -> dict:
        if self._terminal_mode(config):
            st = self._terminals[engine].get_status()
        else:
            st = self._threads[engine].get_status()
        st.setdefault("engine", engine)
        st.setdefault("job_type", self._ENGINE_META[engine]["default_state"]["job_type"])
        return st

    def start(
        self,
        engine: str,
        config: dict,
        *,
        bars: Optional[int] = None,
        capital: Optional[float] = None,
        walk_forward: bool = False,
        fast: bool = False,
        config_path: str = "config.yaml",
    ) -> tuple[bool, str]:
        if self.is_running(engine, config):
            labels = {"llm": "Backtest LLM", "ml": "ML Backtest", "atie": "ATIE Backtest"}
            return False, f"{labels.get(engine, engine)} قيد التشغيل"

        if self._terminal_mode(config):
            params: dict[str, Any] = {
                "config_path": config_path,
                "walk_forward": walk_forward,
            }
            if bars is not None:
                params["bars"] = bars
            if capital is not None:
                params["capital"] = capital
            if engine in ("llm", "ml"):
                params["fast"] = fast
            return self._terminals[engine].spawn(params, config)

        thread = self._threads[engine]
        if engine == "llm":
            return thread.start(
                config, bars=bars, capital=capital, walk_forward=walk_forward,
                fast=fast, config_path=config_path,
            )
        if engine == "ml":
            return thread.start(
                config, bars=bars, walk_forward=walk_forward,
                fast=fast, config_path=config_path,
            )
        return thread.start(
            config, bars=bars, walk_forward=walk_forward, config_path=config_path,
        )

    def stop_all(self, config: Optional[dict] = None) -> None:
        """طلب إيقاف كل اختبارات Backtest الجارية."""
        for eng in self._ENGINE_META:
            try:
                if self._terminal_mode(config):
                    self._terminals[eng].request_stop()
                elif self._threads[eng].is_running():
                    self._threads[eng].state["_stop_requested"] = True
            except Exception:
                pass

    def combined_status(self, config: Optional[dict] = None) -> dict:
        llm = self.get_status("llm", config)
        ml = self.get_status("ml", config)
        atie = self.get_status("atie", config)
        any_running = llm.get("running") or ml.get("running") or atie.get("running")
        return {
            **llm,
            "engine": "llm",
            "running": llm.get("running"),
            "llm_job": llm,
            "ml_job": ml,
            "atie_job": atie,
            "any_running": any_running,
            "execution_mode": "terminal" if self._terminal_mode(config) else "thread",
        }
