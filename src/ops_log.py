"""
ops_log.py — سجل الرسائل والأحداث التشغيلية الدائم
"""

import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).parent.parent
OPS_LOG_PATH = ROOT / "data" / "ops_messages.json"
MAX_MESSAGES = 10000
logger = logging.getLogger(__name__)

CATEGORIES = frozenset({
    "information", "analysis", "signal", "trading", "warning", "error", "system",
})

# توافق مع أنواع toast القديمة
_TYPE_MAP = {
    "info": "information",
    "ok": "signal",
    "err": "error",
    "warn": "warning",
}


class OpsLog:
    """مخزن رسائل تشغيلية thread-safe مع أرشفة دائمة."""

    def __init__(self, path: Path = OPS_LOG_PATH) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {"messages": [], "analyses": [], "signals": [], "trades": []}
        self._load()

    def _load(self) -> None:
        if self._path.exists():
            try:
                with open(self._path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            except (json.JSONDecodeError, OSError):
                self._data = {"messages": [], "analyses": [], "signals": [], "trades": []}
        for key in ("messages", "analyses", "signals", "trades"):
            self._data.setdefault(key, [])

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(
            f"{self._path.stem}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        )
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2, default=str)
                f.flush()
                os.fsync(f.fileno())
            for attempt in range(6):
                try:
                    os.replace(tmp, self._path)
                    return
                except PermissionError:
                    if attempt >= 5:
                        raise
                    time.sleep(0.05 * (attempt + 1))
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def _normalize_category(self, category: str) -> str:
        cat = _TYPE_MAP.get(category, category)
        return cat if cat in CATEGORIES else "information"

    def log(
        self,
        message: str,
        category: str = "information",
        source: str = "system",
        detail: Optional[dict] = None,
    ) -> dict:
        entry = {
            "id": str(uuid.uuid4())[:12],
            "ts": datetime.now().isoformat(),
            "category": self._normalize_category(category),
            "source": source,
            "message": message,
            "detail": detail or {},
        }
        with self._lock:
            self._data["messages"].append(entry)
            if len(self._data["messages"]) > MAX_MESSAGES:
                self._data["messages"] = self._data["messages"][-MAX_MESSAGES:]
            try:
                self._save()
            except OSError as e:
                logger.warning("تعذّر حفظ رسالة ops على القرص (تبقى في الذاكرة): %s", e)
        return entry

    def log_analysis(self, analysis_id: str, mode: str, summary: dict) -> dict:
        entry = {
            "id": analysis_id,
            "ts": datetime.now().isoformat(),
            "mode": mode,
            "summary": summary,
        }
        with self._lock:
            self._data["analyses"].append(entry)
            if len(self._data["analyses"]) > 2000:
                self._data["analyses"] = self._data["analyses"][-2000:]
            self._save()
        return entry

    def log_signal(self, signal: dict, fused: bool = False) -> dict:
        entry = {
            "id": str(uuid.uuid4())[:12],
            "ts": datetime.now().isoformat(),
            "signal": signal.get("signal", "HOLD"),
            "confidence": signal.get("confidence"),
            "fused": fused,
            "llm": signal.get("llm_decision"),
            "atie": signal.get("atie_decision"),
            "reason": (signal.get("reason") or "")[:300],
        }
        with self._lock:
            self._data["signals"].append(entry)
            if len(self._data["signals"]) > 2000:
                self._data["signals"] = self._data["signals"][-2000:]
            self._save()
        return entry

    def log_trade(self, trade_result: dict) -> dict:
        entry = {
            "id": str(uuid.uuid4())[:12],
            "ts": datetime.now().isoformat(),
            **{k: trade_result.get(k) for k in ("success", "signal", "reason", "ticket", "dry_run")},
        }
        with self._lock:
            self._data["trades"].append(entry)
            if len(self._data["trades"]) > 2000:
                self._data["trades"] = self._data["trades"][-2000:]
            self._save()
        return entry

    def get_messages(
        self,
        since: Optional[str] = None,
        category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 500,
    ) -> list[dict]:
        with self._lock:
            msgs = list(self._data["messages"])
        if since:
            msgs = [m for m in msgs if m.get("ts", "") > since]
        if category and category != "all":
            cat = self._normalize_category(category)
            msgs = [m for m in msgs if m.get("category") == cat]
        if search:
            q = search.lower()
            msgs = [m for m in msgs if q in m.get("message", "").lower() or q in m.get("source", "").lower()]
        return msgs[-limit:]

    def get_analyses(self, limit: int = 100) -> list[dict]:
        with self._lock:
            return list(self._data["analyses"][-limit:])

    def get_signals(self, limit: int = 100) -> list[dict]:
        with self._lock:
            return list(self._data["signals"][-limit:])

    def get_trades(self, limit: int = 100) -> list[dict]:
        with self._lock:
            return list(self._data["trades"][-limit:])

    def get_timeline(self, limit: int = 200) -> list[dict]:
        """خط زمني موحّد من جميع الأحداث."""
        with self._lock:
            events = []
            for m in self._data["messages"][-limit:]:
                events.append({**m, "event_type": "message"})
            for a in self._data["analyses"][-50:]:
                events.append({
                    "id": a["id"], "ts": a["ts"], "event_type": "analysis",
                    "category": "analysis", "message": f"تحليل {a.get('mode', '')}",
                    "detail": a.get("summary", {}),
                })
            for s in self._data["signals"][-50:]:
                events.append({
                    "id": s["id"], "ts": s["ts"], "event_type": "signal",
                    "category": "signal",
                    "message": f"إشارة {s.get('signal')} — ثقة {s.get('confidence')}",
                    "detail": s,
                })
            for t in self._data["trades"][-50:]:
                events.append({
                    "id": t["id"], "ts": t["ts"], "event_type": "trade",
                    "category": "trading",
                    "message": f"صفقة {'نجحت' if t.get('success') else 'رفضت'}: {t.get('signal', '')}",
                    "detail": t,
                })
        events.sort(key=lambda e: e.get("ts", ""))
        return events[-limit:]

    def clear(self, scope: str = "messages") -> int:
        with self._lock:
            if scope == "all":
                count = sum(len(self._data[k]) for k in ("messages", "analyses", "signals", "trades"))
                for k in ("messages", "analyses", "signals", "trades"):
                    self._data[k] = []
            else:
                count = len(self._data.get("messages", []))
                self._data["messages"] = []
            self._save()
        return count

    def export_all(self) -> dict:
        with self._lock:
            return dict(self._data)

    def get_stats(self) -> dict:
        with self._lock:
            stats = {k: len(self._data.get(k, [])) for k in ("messages", "analyses", "signals", "trades")}
        path = self._path
        file_kb = round(path.stat().st_size / 1024, 1) if path.exists() else 0
        return {**stats, "file_kb": file_kb, "path": str(path)}

    def trim(self, keep_messages: int = 2000) -> dict:
        """أرشفة الرسائل القديمة — الإبقاء على آخر N رسالة."""
        keep = max(100, min(int(keep_messages), MAX_MESSAGES))
        with self._lock:
            before = len(self._data.get("messages", []))
            if before > keep:
                self._data["messages"] = self._data["messages"][-keep:]
            removed = before - len(self._data["messages"])
            remaining = len(self._data["messages"])
            if removed > 0:
                self._save()
        return {"removed": removed, "remaining": remaining, "kept": keep}


_log: Optional[OpsLog] = None
_log_lock = threading.Lock()


def get_ops_log() -> OpsLog:
    global _log
    with _log_lock:
        if _log is None:
            _log = OpsLog()
        return _log
