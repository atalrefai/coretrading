"""
continuous_reanalysis.py — مراقبة البيانات الجديدة وإعادة التحليل التلقائي
"""

import hashlib
import json
import threading
import time
from datetime import datetime
from typing import Any, Callable, Optional

from loguru import logger


class ContinuousReanalysisWatcher:
    """
    يراقب الشموع والأخبار والمؤشرات؛ يُطلق إعادة تحليل عند تغيّر البيانات
    طالما أن السوق مفتوح.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_snapshot: dict[str, Any] = {}
        self._enabled = False
        self._interval_sec = 30.0
        self._on_trigger: Optional[Callable[[dict], None]] = None
        self._config: dict = {}
        self._ensure_mt5: Optional[Callable] = None
        self._stats = {
            "cycles": 0,
            "triggers": 0,
            "last_check": None,
            "last_trigger": None,
            "last_reason": "",
        }

    def configure(
        self,
        config: dict,
        ensure_mt5: Callable,
        on_trigger: Callable[[dict], None],
        interval_sec: float = 30.0,
    ) -> None:
        with self._lock:
            self._config = config
            self._ensure_mt5 = ensure_mt5
            self._on_trigger = on_trigger
            self._interval_sec = max(10.0, interval_sec)

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._enabled = True
            self._running = True
            self._thread = threading.Thread(target=self._loop, daemon=True, name="ReanalysisWatcher")
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._enabled = False
            self._running = False

    def is_active(self) -> bool:
        return self._enabled and self._running

    def get_status(self) -> dict:
        with self._lock:
            return {
                "active": self.is_active(),
                "stats": dict(self._stats),
                "last_snapshot": {k: v for k, v in self._last_snapshot.items() if k != "indicator_hash"},
            }

    def _loop(self) -> None:
        while True:
            with self._lock:
                if not self._enabled:
                    self._running = False
                    return
            try:
                self._check_once()
            except Exception as e:
                logger.debug(f"Reanalysis watcher: {e}")
            time.sleep(self._interval_sec)

    def _check_once(self) -> None:
        from src.ops_log import get_ops_log

        with self._lock:
            self._stats["cycles"] += 1
            self._stats["last_check"] = datetime.now().isoformat()
            ensure_mt5 = self._ensure_mt5
            config = self._config
            on_trigger = self._on_trigger

        if not ensure_mt5 or not on_trigger:
            return

        ok, err = ensure_mt5()
        if not ok:
            return

        trading = config.get("trading", {})
        symbol = trading.get("symbol", "XAUUSD")
        tf = trading.get("timeframe", "H1")

        snapshot = self._collect_snapshot(symbol, tf)
        if not snapshot:
            return

        from src.decision.zcte_wait import check_and_trigger_wait_reanalysis
        if check_and_trigger_wait_reanalysis(snapshot, config, on_trigger):
            with self._lock:
                self._stats["triggers"] += 1
                self._stats["last_trigger"] = datetime.now().isoformat()
                self._stats["last_reason"] = "zcte_wait_confirm"
                self._last_snapshot = snapshot
            get_ops_log().log(
                "إعادة تحليل ZCTE — تأكيد WAIT",
                category="analysis",
                source="zcte_wait",
                detail=snapshot,
            )
            return

        reason = self._detect_changes(snapshot)
        with self._lock:
            self._last_snapshot = snapshot

        if reason:
            with self._lock:
                self._stats["triggers"] += 1
                self._stats["last_trigger"] = datetime.now().isoformat()
                self._stats["last_reason"] = reason
            get_ops_log().log(
                f"إعادة تحليل تلقائي: {reason}",
                category="analysis",
                source="continuous_reanalysis",
                detail=snapshot,
            )
            on_trigger({"reason": reason, "snapshot": snapshot})

    def _collect_snapshot(self, symbol: str, tf: str) -> Optional[dict]:
        try:
            from src.data_fetcher import fetch_historical_data, fetch_live_tick
            from src.indicators import add_technical_indicators, get_market_condition

            df = fetch_historical_data(symbol, tf, bars=50)
            if df is None or len(df) < 5:
                return None
            df = add_technical_indicators(df)
            row = df.iloc[-1]
            tick = fetch_live_tick(symbol)

            ind_vals = {
                "RSI": round(float(row.get("RSI", 0) or 0), 2),
                "MACD": round(float(row.get("MACD", 0) or 0), 5),
                "close": round(float(row["close"]), 5),
            }
            ind_hash = hashlib.md5(json.dumps(ind_vals, sort_keys=True).encode()).hexdigest()[:12]

            news_hash = self._news_hash()

            return {
                "symbol": symbol,
                "timeframe": tf,
                "last_candle_time": str(df.index[-1]),
                "prev_candle_time": str(df.index[-2]) if len(df) > 1 else "",
                "close": ind_vals["close"],
                "condition": get_market_condition(df),
                "indicator_hash": ind_hash,
                "indicators": ind_vals,
                "tick_bid": tick.get("bid"),
                "tick_ask": tick.get("ask"),
                "news_hash": news_hash,
                "ts": datetime.now().isoformat(),
            }
        except Exception as e:
            logger.debug(f"Snapshot collect: {e}")
            return None

    def _news_hash(self) -> str:
        try:
            from pathlib import Path
            p = Path(__file__).parent.parent / "data" / "last_news_analysis.json"
            if p.exists():
                data = json.loads(p.read_text(encoding="utf-8"))
                return hashlib.md5(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:12]
        except Exception:
            pass
        return ""

    def _detect_changes(self, snapshot: dict) -> str:
        prev = self._last_snapshot
        if not prev:
            return ""

        reasons = []
        if snapshot.get("last_candle_time") != prev.get("last_candle_time"):
            reasons.append("شمعة جديدة")
        if snapshot.get("indicator_hash") != prev.get("indicator_hash"):
            reasons.append("تغيّر المؤشرات")
        if snapshot.get("news_hash") and snapshot.get("news_hash") != prev.get("news_hash"):
            reasons.append("تحديث الأخبار")
        tick_move = abs((snapshot.get("tick_bid") or 0) - (prev.get("tick_bid") or 0))
        if tick_move > 0 and prev.get("close"):
            pct = tick_move / prev["close"] * 100
            if pct > 0.15:
                reasons.append(f"تحرك سعري ({pct:.2f}%)")

        return " + ".join(reasons) if reasons else ""


_watcher: Optional[ContinuousReanalysisWatcher] = None
_watcher_lock = threading.Lock()


def get_reanalysis_watcher() -> ContinuousReanalysisWatcher:
    global _watcher
    with _watcher_lock:
        if _watcher is None:
            _watcher = ContinuousReanalysisWatcher()
        return _watcher
