"""
feed_cache.py — تخزين مؤقت JSON على القرص للمصادر الخارجية (DXY، تقويم، إلخ).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).parent.parent
DEFAULT_CACHE_DIR = ROOT / "data" / "feed_cache"

_lock = threading.RLock()


def _cache_path(namespace: str, key: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in key)
    return DEFAULT_CACHE_DIR / namespace / f"{safe}.json"


def load_entry(namespace: str, key: str) -> Optional[dict[str, Any]]:
    path = _cache_path(namespace, key)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def save_entry(namespace: str, key: str, payload: Any, meta: Optional[dict] = None) -> None:
    path = _cache_path(namespace, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
        "meta": meta or {},
    }
    tmp = path.with_suffix(".tmp")
    with _lock:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(entry, f, ensure_ascii=False, default=str)
        tmp.replace(path)


def get_age_sec(entry: Optional[dict]) -> Optional[float]:
    if not entry or not entry.get("saved_at"):
        return None
    try:
        saved = datetime.fromisoformat(entry["saved_at"].replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - saved).total_seconds()
    except ValueError:
        return None


def get_stale_payload(
    namespace: str,
    key: str,
    max_stale_sec: float,
) -> tuple[Optional[Any], Optional[dict]]:
    entry = load_entry(namespace, key)
    if not entry:
        return None, None
    age = get_age_sec(entry)
    if age is None or age > max_stale_sec:
        return None, None
    meta = dict(entry.get("meta") or {})
    meta["age_sec"] = round(age, 1)
    meta["stale"] = True
    return entry.get("payload"), meta
