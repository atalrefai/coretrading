"""
staged_entry.py — تتبع الدخول المرحلي (50% + 50%).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).parent.parent.parent
STAGED_PATH = ROOT / "data" / "zcte_staged_pending.json"
_lock = threading.RLock()


def _load() -> dict:
    if STAGED_PATH.exists():
        try:
            with open(STAGED_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {"pending": []}


def _save(data: dict) -> None:
    STAGED_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(STAGED_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def register_staged_entry(
    ticket: int,
    signal: str,
    pending_mult: float,
    entry_price: float,
    sl: float,
    tp: float,
    symbol: str,
    decision_score: int = 0,
    first_volume: float = 0.0,
    immediate_mult: float = 0.0,
) -> None:
    with _lock:
        data = _load()
        pending = [p for p in data.get("pending", []) if p.get("ticket") != ticket]
        pending.append({
            "ticket": ticket,
            "signal": signal,
            "pending_mult": pending_mult,
            "immediate_mult": immediate_mult,
            "first_volume": first_volume,
            "entry_price": entry_price,
            "sl": sl,
            "tp": tp,
            "symbol": symbol,
            "stage": 1,
            "decision_score": decision_score,
            "created_at": datetime.now().isoformat(),
        })
        data["pending"] = pending[-50:]
        _save(data)


def complete_staged_entry(ticket: int) -> None:
    with _lock:
        data = _load()
        data["pending"] = [p for p in data.get("pending", []) if p.get("ticket") != ticket]
        _save(data)


def get_pending_entries(symbol: Optional[str] = None) -> list[dict]:
    data = _load()
    items = data.get("pending", [])
    if symbol:
        items = [p for p in items if p.get("symbol") == symbol]
    return items


def find_pending(ticket: int) -> Optional[dict]:
    for p in get_pending_entries():
        if int(p.get("ticket", 0)) == int(ticket):
            return p
    return None
