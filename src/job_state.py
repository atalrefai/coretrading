"""
job_state.py — حالة المهام عبر ملفات JSON (للعمليات في terminals منفصلة).
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_HEARTBEAT_GRACE_SEC = 120
_SAVE_RETRIES = 10

ROOT = Path(__file__).parent.parent
JOBS_DIR = ROOT / "data" / "job_status"
STOP_DIR = JOBS_DIR / "stop"


def _default_state(job_key: str, **extra: Any) -> dict:
    return {
        "job_key": job_key,
        "running": False,
        "progress": 0,
        "message": "",
        "error": None,
        "result": None,
        "pid": None,
        "started_at": None,
        "finished_at": None,
        "updated_at": None,
        **extra,
    }


class JobStateStore:
    """قراءة/كتابة حالة مهمة واحدة."""

    def __init__(self, job_key: str) -> None:
        self.job_key = job_key
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        STOP_DIR.mkdir(parents=True, exist_ok=True)
        self.path = JOBS_DIR / f"{job_key}.json"
        self.stop_path = STOP_DIR / f"{job_key}.stop"

    def load(self) -> dict:
        if not self.path.exists():
            return _default_state(self.job_key)
        for attempt in range(3):
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("job_key", self.job_key)
                    return data
            except (json.JSONDecodeError, OSError):
                if attempt < 2:
                    time.sleep(0.03)
        return _default_state(self.job_key)

    def save(self, state: dict) -> None:
        state = dict(state)
        state["job_key"] = self.job_key
        state["updated_at"] = datetime.now().isoformat()
        payload = json.dumps(state, ensure_ascii=False, indent=2, default=str)
        last_err: Optional[Exception] = None
        for attempt in range(_SAVE_RETRIES):
            tmp = self.path.with_suffix(f".{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
            try:
                tmp.write_text(payload, encoding="utf-8")
                os.replace(str(tmp), str(self.path))
                return
            except OSError as exc:
                last_err = exc
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                time.sleep(0.04 * (attempt + 1))
        try:
            self.path.write_text(payload, encoding="utf-8")
        except OSError:
            if last_err:
                raise last_err
            raise

    def update(self, **fields: Any) -> dict:
        state = self.load()
        state.update(fields)
        self.save(state)
        return state

    def init_spawned(self, **fields: Any) -> dict:
        return self.update(
            running=True,
            progress=0,
            message="جاري التحضير...",
            error=None,
            result=None,
            started_at=datetime.now().isoformat(),
            finished_at=None,
            **fields,
        )

    def finish(self, *, error: Optional[str] = None, result: Any = None, message: str = "اكتمل") -> dict:
        state = self.load()
        if error and state.get("result") and not state.get("error"):
            return state
        return self.update(
            running=False,
            progress=100 if not error else state.get("progress", 0),
            message=message if not error else message,
            error=error,
            result=result if result is not None else state.get("result"),
            finished_at=state.get("finished_at") or datetime.now().isoformat(),
        )

    def request_stop(self) -> None:
        self.stop_path.write_text(datetime.now().isoformat(), encoding="utf-8")

    def clear_stop(self) -> None:
        if self.stop_path.exists():
            self.stop_path.unlink(missing_ok=True)

    def stop_requested(self) -> bool:
        return self.stop_path.exists()

    @staticmethod
    def pid_alive(pid: Optional[int]) -> bool:
        if not pid:
            return False
        try:
            pid_int = int(pid)
        except (ValueError, TypeError):
            return False
        if sys.platform == "win32":
            try:
                import ctypes
                access = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
                handle = ctypes.windll.kernel32.OpenProcess(access, False, pid_int)
                if handle:
                    ctypes.windll.kernel32.CloseHandle(handle)
                    return True
                return False
            except Exception:
                pass
        try:
            os.kill(pid_int, 0)
        except (OSError, ValueError, TypeError):
            return False
        return True

    @staticmethod
    def _seconds_since(iso_ts: Optional[str]) -> Optional[float]:
        if not iso_ts:
            return None
        try:
            return (datetime.now() - datetime.fromisoformat(iso_ts)).total_seconds()
        except (ValueError, TypeError):
            return None

    def peek_running(self) -> bool:
        """قراءة فقط — لا يكتب (آمن مع polling اللوحة + worker)."""
        state = self.load()
        if not state.get("running"):
            return False
        if state.get("finished_at") or state.get("result"):
            return False
        if self.pid_alive(state.get("pid")):
            return True
        age = self._seconds_since(state.get("updated_at"))
        return age is not None and age < _HEARTBEAT_GRACE_SEC

    def cleanup_stale(self) -> None:
        state = self.load()
        if state.get("running") and not self.peek_running():
            self.finish(error="توقفت العملية بشكل غير متوقع", message="توقف")

    def is_running(self) -> bool:
        return self.peek_running()


def load_job_params(job_file: Path) -> dict:
    return json.loads(job_file.read_text(encoding="utf-8"))
