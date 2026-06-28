"""
mtf_analyzer.py — تحليل Multi-Timeframe (H4 + H1 + M15 + M5)
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

import MetaTrader5 as mt5
import pandas as pd
from loguru import logger

from src.data_fetcher import fetch_historical_data
from src.indicators import (
    add_technical_indicators,
    detect_candle_patterns,
    find_support_resistance,
    get_closed_candle_row,
)


class MTFAnalyzer:
    """يجمع تحليل عدة إطارات زمنية في قرار واحد متسق."""

    TIMEFRAMES = {
        "H4":  "H4",
        "H1":  "H1",
        "M15": "M15",
        "M5":  "M5",
    }

    def __init__(self, symbol: str = "XAUUSD"):
        self.symbol = symbol

    def analyze_all_timeframes(self, bars: int = 200) -> dict:
        results = {}
        with ThreadPoolExecutor(max_workers=len(self.TIMEFRAMES), thread_name_prefix="MTF") as pool:
            futures = {
                pool.submit(self._analyze_single_timeframe, tf_name, bars): tf_name
                for tf_name in self.TIMEFRAMES
            }
            for future in as_completed(futures):
                tf_name = futures[future]
                try:
                    results[tf_name] = future.result()
                except Exception as e:
                    logger.warning(f"MTF {tf_name} فشل: {e}")
                    results[tf_name] = self._neutral_tf_result()

        confluence = self._calculate_confluence(results)
        return {
            "symbol": self.symbol,
            "timeframes": results,
            "confluence_score": confluence,
            "recommended_action": self._get_consensus(results, confluence),
            "entry_timeframe": "M15",
            "trend_timeframe": "H4",
        }

    def _analyze_single_timeframe(self, tf_name: str, bars: int) -> dict:
        df = fetch_historical_data(self.symbol, tf_name, bars=bars)
        df = add_technical_indicators(df)
        row = get_closed_candle_row(df)
        levels = find_support_resistance(df)
        patterns = detect_candle_patterns(df)
        return {
            "trend": self._get_trend(row),
            "rsi": round(float(row["RSI"]), 1),
            "macd_signal": self._get_macd_signal(row),
            "adx": round(float(row.get("ADX", 0)), 1),
            "key_levels": levels,
            "candle_pattern": patterns[-1] if patterns else "None",
            "close": round(float(row["close"]), 2),
            "candle_closed": True,
        }

    @staticmethod
    def _neutral_tf_result() -> dict:
        return {
            "trend": "NEUTRAL",
            "rsi": 50,
            "macd_signal": "NEUTRAL",
            "adx": 0,
            "key_levels": {"support": [], "resistance": []},
            "candle_pattern": "None",
            "close": 0,
        }

    def _get_trend(self, row: pd.Series) -> str:
        trend = int(row.get("Trend", 0))
        ema9, ema21, ema50 = row.get("EMA_9"), row.get("EMA_21"), row.get("EMA_50")
        if ema9 > ema21 > ema50:
            return "BULLISH"
        if ema9 < ema21 < ema50:
            return "BEARISH"
        if trend > 0:
            return "BULLISH"
        if trend < 0:
            return "BEARISH"
        return "NEUTRAL"

    def _get_macd_signal(self, row: pd.Series) -> str:
        hist = float(row.get("MACD_Hist", 0))
        if hist > 0:
            return "BULLISH"
        if hist < 0:
            return "BEARISH"
        return "NEUTRAL"

    def _calculate_confluence(self, results: dict) -> float:
        signals = [r["trend"] for r in results.values() if r["trend"] != "NEUTRAL"]
        if not signals:
            return 0.0
        bullish = signals.count("BULLISH")
        bearish = signals.count("BEARISH")
        max_agreement = max(bullish, bearish)
        return round((max_agreement / len(results)) * 100, 1)

    def _get_consensus(self, results: dict, confluence: float) -> str:
        if confluence < 50:
            return "HOLD — No Confluence"

        h4 = results.get("H4", {})
        m15 = results.get("M15", {})
        h4_trend = h4.get("trend", "NEUTRAL")
        m15_signal = m15.get("macd_signal", "NEUTRAL")

        if h4_trend == "BULLISH" and m15_signal == "BULLISH":
            return "BUY"
        if h4_trend == "BEARISH" and m15_signal == "BEARISH":
            return "SELL"
        return "HOLD — Wait for M15 Confirmation"
