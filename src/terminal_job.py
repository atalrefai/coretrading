"""
terminal_job.py — إطلاق workers في terminals منفصلة.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from src.job_state import JOBS_DIR, JobStateStore
from src.process_launcher import spawn_in_terminal

ROOT = Path(__file__).parent.parent

WORKER_TITLES = {
    "worker-backtest-llm": "Backtest LLM",
    "worker-backtest-ml": "Backtest ML",
    "worker-backtest-atie": "Backtest ATIE",
    "worker-ml-train": "ML Train",
    "worker-atie-engine": "ATIE Engine",
    "worker-vision-engine": "Chart Vision",
    "worker-ml-engine": "ML Engine",
}

JOB_KEY_BY_MODE = {
    "worker-backtest-llm": "llm_backtest",
    "worker-backtest-ml": "ml_backtest",
    "worker-backtest-atie": "atie_backtest",
    "worker-ml-train": "ml_train",
    "worker-atie-engine": "atie_engine",
    "worker-vision-engine": "vision_engine",
    "worker-ml-engine": "ml_engine",
}


def use_separate_terminals(config: Optional[dict] = None) -> bool:
    cfg = config or {}
    return bool(cfg.get("workers", {}).get("separate_terminals", True))


class TerminalJob:
    """واجهة موحّدة لمهمة تعمل في terminal منفصل."""

    def __init__(self, job_key: str, worker_mode: str, *, default_state: Optional[dict] = None) -> None:
        self.job_key = job_key
        self.worker_mode = worker_mode
        self.title = WORKER_TITLES.get(worker_mode, job_key)
        self._store = JobStateStore(job_key)
        self._default_state = default_state or {}

    @property
    def state(self) -> dict:
        return self.get_status()

    def get_status(self) -> dict:
        """قراءة الحالة — بدون كتابة (لا تتعارض مع worker على Windows)."""
        st = self._store.load()
        st.update(self._default_state)
        return st

    def is_running(self) -> bool:
        return self._store.peek_running()

    def spawn(self, params: dict, config: Optional[dict] = None) -> tuple[bool, str]:
        if self._store.peek_running():
            return False, f"{self.title} قيد التشغيل"
        self._store.cleanup_stale()

        cfg_path = params.get("config_path", "config.yaml")
        pending = JOBS_DIR / "pending"
        pending.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        job_file = pending / f"{self.job_key}_{ts}.json"
        payload = {"job_key": self.job_key, "config_path": cfg_path, **params}
        job_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        cmd = [
            sys.executable,
            str(ROOT / "main.py"),
            "--mode", self.worker_mode,
            "--job-file", str(job_file),
            "--config", cfg_path,
        ]
        pid = spawn_in_terminal(self.title, cmd, ROOT)
        if pid is None:
            return False, f"فشل فتح terminal لـ {self.title}"

        self._store.clear_stop()
        self._store.init_spawned(
            pid=pid,
            job_type=self.job_key,
            engine=self._default_state.get("engine"),
            command=" ".join(cmd),
            **{k: v for k, v in params.items() if k in ("walk_forward", "bars", "capital")},
        )
        logger.info(f"🖥️ {self.title} → terminal (PID wrapper {pid})")
        return True, f"بدأ {self.title} في terminal منفصل"

    def request_stop(self) -> tuple[bool, str]:
        if not self.is_running():
            self._store.request_stop()
            return True, f"{self.title} متوقف"
        self._store.request_stop()
        return True, f"طُلب إيقاف {self.title}"


def spawn_engine_if_needed(worker_mode: str, config: dict) -> None:
    """تشغيل محرك خدمة إذا مفعّل وغير شغّال."""
    if not use_separate_terminals(config):
        return
    if not config.get("workers", {}).get("auto_start_engines", False):
        return
    job_key = JOB_KEY_BY_MODE.get(worker_mode)
    if not job_key:
        return
    job = TerminalJob(job_key, worker_mode)
    if job.is_running():
        return
    job.spawn({"config_path": "config.yaml"}, config)
