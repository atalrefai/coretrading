"""
parallel_utils.py — تشغيل متوازي للمهام المستقلة (I/O ومعالجة بيانات)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Optional

from loguru import logger


def is_threading_enabled(config: Optional[dict] = None) -> bool:
    cfg = (config or {}).get("performance", {})
    return bool(cfg.get("threading_enabled", True))


def get_max_workers(config: Optional[dict] = None, default: int = 4) -> int:
    if not is_threading_enabled(config):
        return 1
    cfg = (config or {}).get("performance", {})
    try:
        workers = int(cfg.get("max_workers", default))
    except (TypeError, ValueError):
        workers = default
    return max(1, min(workers, 16))


def run_parallel(
    tasks: dict[str, Callable[[], Any]],
    max_workers: Optional[int] = None,
    config: Optional[dict] = None,
    prefix: str = "Parallel",
) -> dict[str, Any]:
    """
    تشغيل عدة دوال مستقلة بالتوازي وإرجاع نتائجها في dict بنفس المفاتيح.
    عند تعطيل threading يُنفَّذ التسلسل بشكل متزامن.
    """
    if not tasks:
        return {}

    workers = max_workers or get_max_workers(config)
    if workers <= 1 or len(tasks) == 1:
        return {name: fn() for name, fn in tasks.items()}

    results: dict[str, Any] = {}
    errors: dict[str, Exception] = {}
    with ThreadPoolExecutor(
        max_workers=min(workers, len(tasks)),
        thread_name_prefix=prefix,
    ) as pool:
        futures = {pool.submit(fn): name for name, fn in tasks.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
            except Exception as e:
                errors[name] = e
                logger.warning(f"{prefix}: فشل مهمة '{name}': {e}")

    if errors and len(results) < len(tasks):
        first = next(iter(errors.values()))
        raise first
    return results


def run_in_thread(
    target: Callable[[], Any],
    name: str = "BGTask",
    daemon: bool = True,
) -> "threading.Thread":
    """تشغيل مهمة في خيط خلفي."""
    import threading

    thread = threading.Thread(target=target, name=name, daemon=daemon)
    thread.start()
    return thread
