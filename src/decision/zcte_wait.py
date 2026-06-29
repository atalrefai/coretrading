"""
zcte_wait.py — إدارة وضع WAIT وإعادة التحليل.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).parent.parent.parent
WAIT_STATE_PATH = ROOT / "data" / "zcte_wait_state.json"
_lock = threading.RLock()


def save_wait_state(
    pending_direction: str,
    symbol: str,
    timeframe: str,
    bar_time: str,
    decision_score: int,
) -> None:
    with _lock:
        WAIT_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(WAIT_STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({
                "pending_direction": pending_direction,
                "symbol": symbol,
                "timeframe": timeframe,
                "bar_time": bar_time,
                "decision_score": decision_score,
                "created_at": datetime.now().isoformat(),
            }, f, ensure_ascii=False, indent=2)


def load_wait_state() -> Optional[dict]:
    if not WAIT_STATE_PATH.exists():
        return None
    try:
        with open(WAIT_STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def clear_wait_state() -> None:
    with _lock:
        if WAIT_STATE_PATH.exists():
            WAIT_STATE_PATH.unlink(missing_ok=True)


def should_trigger_reanalysis(current_bar_time: str, config: dict) -> bool:
    """هل حان وقت إعادة التحليل بعد WAIT؟"""
    if not config.get("zcte", {}).get("wait_reanalysis_enabled", True):
        return False
    state = load_wait_state()
    if not state:
        return False
    return state.get("bar_time") != current_bar_time


def register_wait_trigger(on_trigger: Callable[[dict], None], config: dict) -> None:
    """ربط مع continuous_reanalysis عند الحاجة."""
    state = load_wait_state()
    if state and on_trigger:
        on_trigger({"reason": "zcte_wait_confirm", **state})


def check_and_trigger_wait_reanalysis(
    snapshot: dict,
    config: dict,
    on_trigger: Callable[[dict], None],
) -> bool:
    """
    إذا كان ZCTE في وضع WAIT وظهرت شمعة جديدة — يُطلق إعادة تحليل.
    يُرجع True إذا تم التشغيل.
    """
    if not config.get("zcte", {}).get("enabled", False):
        return False
    if not config.get("zcte", {}).get("wait_reanalysis_enabled", True):
        return False

    state = load_wait_state()
    if not state:
        return False

    trading = config.get("trading", {})
    sym = trading.get("symbol", "XAUUSD")
    tf = trading.get("timeframe", "H1")
    if state.get("symbol") and state.get("symbol") != sym:
        return False
    if state.get("timeframe") and state.get("timeframe") != tf:
        return False

    current_bar = snapshot.get("last_candle_time") or snapshot.get("bar_time") or ""
    if not current_bar or current_bar == state.get("bar_time"):
        return False

    on_trigger({
        "reason": "zcte_wait_confirm",
        "pending_direction": state.get("pending_direction"),
        "decision_score": state.get("decision_score"),
        "snapshot": snapshot,
        **state,
    })
    return True
