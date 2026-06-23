"""
live_feed.py — تحديث حي منفصل للربح العائم ومخطط السعر (خيوط خلفية)
"""

import threading
import time
from datetime import datetime
from typing import Any, Callable, Optional


class LiveFeedManager:
    """يحدّث بيانات الحساب والسعر في خيوط منفصلة دون حجب طلبات الويب."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mt5_lock = threading.Lock()
        self._running = False
        self._symbol = "XAUUSD"
        self._timeframe = "H1"
        self._is_connected: Callable[[], bool] = lambda: False
        self._account_thread: Optional[threading.Thread] = None
        self._chart_thread: Optional[threading.Thread] = None
        self._account_interval = 1.0
        self._chart_interval = 1.0
        self._last_bar_time: Optional[int] = None
        self._account_state: dict[str, Any] = _empty_account_state()
        self._chart_state: dict[str, Any] = _empty_chart_state()

    def configure(
        self,
        symbol: str,
        timeframe: str,
        is_connected: Callable[[], bool],
        account_interval: float = 1.0,
        chart_interval: float = 1.0,
    ) -> None:
        with self._lock:
            self._symbol = symbol or self._symbol
            self._timeframe = timeframe or self._timeframe
            self._is_connected = is_connected
            self._account_interval = max(0.5, float(account_interval))
            self._chart_interval = max(0.5, float(chart_interval))
            self._last_bar_time = None

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._account_thread = threading.Thread(
                target=self._account_loop,
                daemon=True,
                name="LiveAccountFeed",
            )
            self._chart_thread = threading.Thread(
                target=self._chart_loop,
                daemon=True,
                name="LiveChartFeed",
            )
            self._account_thread.start()
            self._chart_thread.start()

    def stop(self) -> None:
        with self._lock:
            self._running = False
            self._last_bar_time = None
            self._account_state = _empty_account_state()
            self._chart_state = _empty_chart_state()

    def get_account_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._account_state)

    def get_chart_snapshot(self, timeframe: Optional[str] = None) -> dict[str, Any]:
        with self._lock:
            connected = self._is_connected()
            symbol = self._symbol
            configured_tf = self._timeframe
            if not connected:
                return dict(self._chart_state)

            requested_tf = (timeframe or configured_tf).upper()
            if requested_tf == configured_tf.upper():
                return dict(self._chart_state)

        try:
            payload, _ = self._fetch_chart(symbol, requested_tf, None)
            return payload
        except Exception as e:
            return {
                **_empty_chart_state(),
                "symbol": symbol,
                "timeframe": requested_tf,
                "error": str(e),
            }

    def _account_loop(self) -> None:
        while True:
            with self._lock:
                if not self._running:
                    break
                interval = self._account_interval
                connected = self._is_connected()

            if not connected:
                with self._lock:
                    self._account_state = _empty_account_state()
                time.sleep(interval)
                continue

            try:
                payload = self._fetch_account()
                with self._lock:
                    self._account_state = payload
            except Exception as e:
                with self._lock:
                    self._account_state = {
                        **_empty_account_state(),
                        "error": str(e),
                    }
            time.sleep(interval)

    def _chart_loop(self) -> None:
        while True:
            with self._lock:
                if not self._running:
                    break
                interval = self._chart_interval
                connected = self._is_connected()
                symbol = self._symbol
                timeframe = self._timeframe

            if not connected:
                with self._lock:
                    self._chart_state = _empty_chart_state()
                    self._last_bar_time = None
                time.sleep(interval)
                continue

            with self._lock:
                prev_bar_time = self._last_bar_time

            try:
                payload, bar_time = self._fetch_chart(symbol, timeframe, prev_bar_time)
                with self._lock:
                    self._chart_state = payload
                    self._last_bar_time = bar_time
            except Exception as e:
                with self._lock:
                    self._chart_state = {
                        **_empty_chart_state(),
                        "symbol": symbol,
                        "timeframe": timeframe,
                        "error": str(e),
                    }
            time.sleep(interval)

    def _fetch_account(self) -> dict[str, Any]:
        with self._mt5_lock:
            from src.data_fetcher import get_account_info, get_open_positions

            account = get_account_info()
            df = get_open_positions()
            positions_profit = round(float(df["profit"].sum()), 2) if not df.empty else 0.0
            return {
                "connected": True,
                "ts": datetime.now().isoformat(),
                "account": account,
                "positions_profit": positions_profit,
                "error": None,
            }

    def _fetch_chart(self, symbol: str, timeframe: str, prev_bar_time: Optional[int]) -> tuple[dict[str, Any], int]:
        with self._mt5_lock:
            import MetaTrader5 as mt5
            from src.data_fetcher import TIMEFRAME_MAP, fetch_live_tick

            tf = TIMEFRAME_MAP.get(timeframe.upper())
            if tf is None:
                raise ValueError(f"إطار زمني غير مدعوم: {timeframe}")

            tick = fetch_live_tick(symbol)
            rates = mt5.copy_rates_from_pos(symbol, tf, 0, 2)
            if rates is None or len(rates) == 0:
                raise RuntimeError("تعذر جلب آخر الشموع")

            bar = rates[-1]
            bar_time = int(bar["time"])
            price = float(tick["bid"])
            new_bar = prev_bar_time is not None and bar_time != prev_bar_time

            candle = {
                "datetime": datetime.fromtimestamp(bar_time).strftime("%Y-%m-%d %H:%M:%S"),
                "time": bar_time,
                "open": float(bar["open"]),
                "high": max(float(bar["high"]), price),
                "low": min(float(bar["low"]), price),
                "close": price,
                "volume": int(bar["tick_volume"]),
            }

            return {
                "connected": True,
                "ts": datetime.now().isoformat(),
                "symbol": symbol,
                "timeframe": timeframe,
                "tick": {
                    "bid": float(tick["bid"]),
                    "ask": float(tick["ask"]),
                    "last": float(tick["last"]),
                    "spread": float(tick.get("spread", 0)),
                    "time": tick["time"].isoformat() if hasattr(tick["time"], "isoformat") else str(tick["time"]),
                },
                "price": price,
                "latest_candle": candle,
                "new_bar": new_bar,
                "error": None,
            }, bar_time


def _empty_account_state() -> dict[str, Any]:
    return {
        "connected": False,
        "ts": None,
        "account": None,
        "positions_profit": 0.0,
        "error": None,
    }


def _empty_chart_state() -> dict[str, Any]:
    return {
        "connected": False,
        "ts": None,
        "symbol": None,
        "timeframe": None,
        "tick": None,
        "price": None,
        "latest_candle": None,
        "new_bar": False,
        "error": None,
    }


_live_feed = LiveFeedManager()


def get_live_feed() -> LiveFeedManager:
    return _live_feed
