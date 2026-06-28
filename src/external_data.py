"""
external_data.py — بيانات خارجية: DXY، سبريد العقود الآجلة (GC).
مع تخزين مؤقت لتقليل طلبات Yahoo (429).
"""

from __future__ import annotations

import time
from typing import Any, Optional

import numpy as np
import pandas as pd
import requests
from loguru import logger

from src.feed_cache import get_stale_payload, load_entry, save_entry

YAHOO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; TR-Bot/1.0; +https://localhost)",
    "Accept": "application/json,text/plain,*/*",
}

_MEM: dict[str, tuple[float, Any]] = {}
_MEM_LOCK = __import__("threading").Lock()
_YAHOO_FAIL: dict[str, float] = {}


class ExternalDataFetcher:
    """جلب مؤشرات مرتبطة بالذهب من مصادر مجانية."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        ext_cfg = config.get("external_data", {})
        self.dxy_enabled = ext_cfg.get("dxy_enabled", True)
        self.gc_enabled = ext_cfg.get("gc_futures_enabled", True)
        self.timeout = int(ext_cfg.get("timeout_sec", 12))
        self.cache_ttl_sec = int(ext_cfg.get("cache_ttl_sec", 900))
        self.stale_ok_sec = int(ext_cfg.get("stale_ok_sec", 86400))
        self.yahoo_range = str(ext_cfg.get("yahoo_range", "1mo"))
        self.yahoo_fail_cooldown_sec = int(ext_cfg.get("yahoo_fail_cooldown_sec", 900))

    def _mem_get(self, key: str) -> Optional[Any]:
        with _MEM_LOCK:
            item = _MEM.get(key)
            if item and time.time() - item[0] < self.cache_ttl_sec:
                return item[1]
        return None

    def _mem_set(self, key: str, value: Any) -> None:
        with _MEM_LOCK:
            _MEM[key] = (time.time(), value)

    def _yahoo_on_cooldown(self, key: str) -> bool:
        last = _YAHOO_FAIL.get(key, 0.0)
        return time.time() - last < self.yahoo_fail_cooldown_sec

    def _mark_yahoo_fail(self, key: str) -> None:
        _YAHOO_FAIL[key] = time.time()

    def _series_from_disk(self, key: str, length: int) -> Optional[pd.Series]:
        disk = self._disk_get_series(key)
        if not disk:
            return None
        series, meta = disk
        logger.debug(f"{key} من cache قديم ({meta.get('age_sec')}s, {meta.get('source')})")
        return series.tail(length)

    def _disk_get_series(self, key: str) -> Optional[tuple[pd.Series, dict]]:
        from src.feed_cache import get_age_sec
        entry = load_entry("external", key)
        if not entry or not entry.get("payload"):
            return None
        age = get_age_sec(entry)
        if age is None or age > self.stale_ok_sec:
            return None
        try:
            payload = entry["payload"]
            idx = pd.to_datetime(payload["index"])
            series = pd.Series(payload["values"], index=idx, dtype=float)
            meta = {
                "stale": age > self.cache_ttl_sec,
                "age_sec": round(age, 1),
                "source": payload.get("source", "cache"),
            }
            return series, meta
        except (KeyError, ValueError, TypeError):
            return None

    def _disk_save_series(self, key: str, series: pd.Series, source: str) -> None:
        save_entry(
            "external",
            key,
            {
                "index": [str(t) for t in series.index],
                "values": [float(v) for v in series.values],
                "source": source,
            },
            meta={"source": source},
        )

    def fetch_dxy_latest(self) -> Optional[float]:
        series = self.fetch_dxy_series(5)
        if series is not None and not series.empty:
            return float(series.iloc[-1])
        return None

    def fetch_dxy_series(self, length: int = 100) -> Optional[pd.Series]:
        if not self.dxy_enabled:
            return None

        cache_key = f"dxy_{length}"
        cached = self._mem_get(cache_key)
        if cached is not None:
            return cached

        stale_payload, _ = get_stale_payload("external", cache_key, self.stale_ok_sec)
        if stale_payload:
            try:
                idx = pd.to_datetime(stale_payload["index"])
                series = pd.Series(stale_payload["values"], index=idx, dtype=float).tail(length)
                self._mem_set(cache_key, series)
                return series
            except (KeyError, ValueError, TypeError):
                pass

        series = self._series_from_disk(cache_key, length)
        if series is not None and not series.empty:
            self._mem_set(cache_key, series)
            return series

        if not self._yahoo_on_cooldown("dxy"):
            series, source = self._fetch_dxy_live(length)
            if series is not None and not series.empty:
                self._mem_set(cache_key, series)
                self._disk_save_series(cache_key, series, source or "live")
                return series
            self._mark_yahoo_fail("dxy")
        else:
            logger.debug("DXY Yahoo في فترة تهدئة — استخدام الكاش فقط")

        return self._series_from_disk(cache_key, length)

    def _fetch_dxy_live(self, length: int) -> tuple[Optional[pd.Series], Optional[str]]:
        try:
            import MetaTrader5 as mt5
            from src.data_fetcher import _mt5_api_lock

            with _mt5_api_lock:
                for sym in ("USDX", "DXY", "USDIndex", "DX"):
                    if not mt5.symbol_select(sym, True):
                        continue
                    rates = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_H1, 0, max(length, 50))
                    if rates is not None and len(rates) > 10:
                        df = pd.DataFrame(rates)
                        df["time"] = pd.to_datetime(df["time"], unit="s")
                        df.set_index("time", inplace=True)
                        logger.debug(f"DXY من MT5: {sym}")
                        return df["close"].tail(length), f"mt5:{sym}"
        except Exception as e:
            logger.debug(f"DXY MT5: {e}")

        try:
            url = "https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB"
            params = {"interval": "1h", "range": self.yahoo_range}
            resp = requests.get(url, params=params, headers=YAHOO_HEADERS, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            result = data["chart"]["result"][0]
            timestamps = result["timestamp"]
            closes = result["indicators"]["quote"][0]["close"]
            idx = pd.to_datetime(timestamps, unit="s")
            series = pd.Series(closes, index=idx).dropna().tail(length)
            if not series.empty:
                logger.debug(f"DXY من Yahoo: {len(series)} نقطة")
                return series, "yahoo"
        except Exception as e:
            logger.debug(f"تعذّر جلب DXY مباشرة: {e}")

        return None, None

    def fetch_gc_spot_spread(self, spot_price: float) -> Optional[float]:
        if not self.gc_enabled or spot_price <= 0:
            return None

        cache_key = f"gc_spread_{round(spot_price, 0)}"
        cached = self._mem_get(cache_key)
        if cached is not None:
            return cached

        if self._yahoo_on_cooldown("gc"):
            stale, _ = get_stale_payload("external", cache_key, self.stale_ok_sec)
            if stale is not None:
                return float(stale)
            return None

        spread = self._fetch_gc_spread_live(spot_price)
        if spread is not None:
            self._mem_set(cache_key, spread)
            save_entry("external", cache_key, spread, meta={"source": "yahoo"})
            return spread
        self._mark_yahoo_fail("gc")

        stale, _ = get_stale_payload("external", cache_key, self.stale_ok_sec)
        if stale is not None:
            return float(stale)

        return None

    def _fetch_gc_spread_live(self, spot_price: float) -> Optional[float]:
        try:
            url = "https://query1.finance.yahoo.com/v8/finance/chart/GC=F"
            params = {"interval": "1h", "range": "5d"}
            resp = requests.get(url, params=params, headers=YAHOO_HEADERS, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            result = data["chart"]["result"][0]
            fut = result["meta"].get("regularMarketPrice")
            if fut:
                spread = float(fut) - spot_price
                logger.debug(f"GC spread: {spread:.2f}")
                return spread
        except Exception as e:
            logger.debug(f"GC futures: {e}")
        return None

    def fetch_gc_spread_series(
        self,
        length: int = 100,
        spot_series: Optional[pd.Series] = None,
    ) -> Optional[pd.Series]:
        if not self.gc_enabled:
            return None

        cache_key = f"gc_series_{length}"
        cached = self._mem_get(cache_key)
        if cached is not None:
            return cached

        if self._yahoo_on_cooldown("gc"):
            series = self._series_from_disk(cache_key, length)
            if series is not None and not series.empty:
                return series
        else:
            try:
                url = "https://query1.finance.yahoo.com/v8/finance/chart/GC=F"
                params = {"interval": "1h", "range": self.yahoo_range}
                resp = requests.get(url, params=params, headers=YAHOO_HEADERS, timeout=self.timeout)
                resp.raise_for_status()
                data = resp.json()
                result = data["chart"]["result"][0]
                timestamps = result["timestamp"]
                closes = result["indicators"]["quote"][0]["close"]
                idx = pd.to_datetime(timestamps, unit="s")
                fut = pd.Series(closes, index=idx).dropna().tail(length)
                if spot_series is not None and not spot_series.empty:
                    aligned_spot = spot_series.reindex(fut.index, method="ffill")
                    spread = (fut - aligned_spot).dropna()
                else:
                    spread = fut
                if not spread.empty:
                    self._mem_set(cache_key, spread)
                    self._disk_save_series(cache_key, spread, "yahoo")
                    return spread
            except Exception as e:
                logger.debug(f"GC spread series: {e}")
                self._mark_yahoo_fail("gc")

        series = self._series_from_disk(cache_key, length)
        if series is not None and not series.empty:
            return series
        return None

    def build_context(self, spot_price: float) -> dict:
        """سياق خارجي للـ prompt ودمج الإشارات."""
        dxy = self.fetch_dxy_latest()
        gc_spread = self.fetch_gc_spot_spread(spot_price)
        ctx: dict[str, Any] = {"enabled": True, "cache_ttl_sec": self.cache_ttl_sec}
        if dxy is not None:
            ctx["dxy"] = round(dxy, 3)
            ctx["dxy_bias"] = "bearish_gold" if dxy > 104 else "bullish_gold" if dxy < 100 else "neutral"
            ctx["dxy_ok"] = True
        else:
            ctx["dxy_ok"] = False
        if gc_spread is not None:
            ctx["gc_spot_spread"] = round(gc_spread, 2)
            ctx["gc_contango"] = gc_spread > 0
            ctx["gc_ok"] = True
        else:
            ctx["gc_ok"] = False
        return ctx

    def get_cache_status(self) -> dict[str, Any]:
        """حالة التخزين المؤقت على القرص للمصادر الخارجية."""
        from src.feed_cache import get_age_sec, load_entry

        status: dict[str, Any] = {}
        for key, label in (("dxy_5", "dxy"), ("gc_series_100", "gc")):
            entry = load_entry("external", key)
            if not entry:
                continue
            age = get_age_sec(entry)
            payload = entry.get("payload") or {}
            status[label] = {
                "cached": True,
                "age_sec": round(age, 1) if age is not None else None,
                "stale": age is None or age > self.cache_ttl_sec,
                "source": (entry.get("meta") or {}).get("source") or payload.get("source", "cache"),
            }
        return status

    def format_for_prompt(self, spot_price: float) -> str:
        ctx = self.build_context(spot_price)
        if not ctx.get("enabled"):
            return ""
        parts = []
        if "dxy" in ctx:
            parts.append(f"DXY={ctx['dxy']} ({ctx.get('dxy_bias', '')})")
        if "gc_spot_spread" in ctx:
            parts.append(f"GC-Spot spread={ctx['gc_spot_spread']}")
        return " | ".join(parts)
