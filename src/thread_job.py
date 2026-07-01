"""
thread_job.py — تشغيل مهام في خيوط متوازية مع حالة في الذاكرة (للوحة التحكم).
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Callable, Optional


class DictJobState:
    """محول يجعل worker_runner يحدّث dict الحالة مباشرة."""

    def __init__(self, state: dict) -> None:
        self._state = state

    def update(self, **fields: Any) -> dict:
        self._state.update(fields)
        return self._state

    def finish(
        self,
        *,
        error: Optional[str] = None,
        result: Any = None,
        message: str = "اكتمل",
    ) -> dict:
        self._state.update(
            running=False,
            progress=100 if not error else self._state.get("progress", 0),
            message=message if not error else message,
            error=error,
            result=result,
            finished_at=datetime.now().isoformat(),
        )
        return self._state

    def clear_stop(self) -> None:
        self._state.pop("_stop_requested", None)

    def request_stop(self) -> None:
        self._state["_stop_requested"] = True

    def stop_requested(self) -> bool:
        return bool(self._state.get("_stop_requested"))


def run_in_thread(
    state: dict,
    target: Callable[..., None],
    *,
    name: str,
    args: tuple = (),
    kwargs: Optional[dict] = None,
) -> threading.Thread:
    """تشغيل دالة في خيط daemon مع تهيئة الحالة."""
    kwargs = kwargs or {}
    state.update({
        "running": True,
        "progress": 0,
        "message": "جاري التحضير...",
        "error": None,
        "result": None,
        "started_at": datetime.now().isoformat(),
        "finished_at": None,
    })

    def _wrapper() -> None:
        try:
            target(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            if state.get("running"):
                state.update(
                    running=False,
                    error=str(exc),
                    message=f"فشل: {exc}",
                    finished_at=datetime.now().isoformat(),
                )

    thread = threading.Thread(target=_wrapper, name=name, daemon=True)
    thread.start()
    return thread
