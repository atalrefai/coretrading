"""
vision_backtester.py — اختبار خلفي لمحرك Chart Vision على بيانات OHLCV تاريخية.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from loguru import logger

from src.chart_vision_cv import (
    analyze_volume_profile,
    classify_regime,
    detect_chart_patterns_visual,
    detect_support_resistance_visual,
    detect_trend_geometry,
    synthesize_visual_signal,
)

ROOT = Path(__file__).parent.parent
DEFAULT_OUTPUT = ROOT / "data" / "vision_backtest.json"

_backtest_lock = threading.Lock()
_last_backtest: Optional[dict] = None


def _signal_direction(sig: str) -> int:
    if sig == "BUY":
        return 1
    if sig == "SELL":
        return -1
    return 0


def _evaluate_outcome(
    df: pd.DataFrame,
    idx: int,
    signal: str,
    future_bars: int,
    profit_threshold: float,
) -> dict:
    """تقييم نتيجة الإشارة بعد future_bars بدون look-ahead."""
    if signal == "HOLD" or idx + future_bars >= len(df):
        return {"hit": None, "return_pct": 0.0, "skipped": True}

    entry = float(df["close"].iloc[idx])
    future = df.iloc[idx + 1: idx + 1 + future_bars]
    if future.empty or entry <= 0:
        return {"hit": None, "return_pct": 0.0, "skipped": True}

    ret = (float(future["close"].iloc[-1]) - entry) / entry
    direction = _signal_direction(signal)

    if direction == 1:
        hit = ret >= profit_threshold
    elif direction == -1:
        hit = ret <= -profit_threshold
    else:
        hit = None

    return {
        "hit": hit,
        "return_pct": round(ret * 100, 4),
        "skipped": False,
    }


def _vision_signal_at_bar(df: pd.DataFrame, idx: int, render_bars: int) -> tuple[str, float, str]:
    """إشارة بصرية عند شمعة idx باستخدام البيانات السابقة فقط."""
    start = max(0, idx - render_bars + 1)
    chunk = df.iloc[start: idx + 1]
    if len(chunk) < 30:
        return "HOLD", 0.0, "unknown"

    trend = detect_trend_geometry(chunk, min(render_bars, len(chunk)))
    volume = analyze_volume_profile(chunk)
    sr = detect_support_resistance_visual(chunk)
    patterns = detect_chart_patterns_visual(chunk, sr=sr)
    regime = classify_regime(chunk, trend, lookback=min(80, len(chunk)))

    sig, conf, _, _ = synthesize_visual_signal(
        trend, volume, patterns, {}, sr, regime=regime,
    )
    return sig, conf, regime.get("regime", "unknown")


class VisionBacktester:
    """Backtest لإشارات Chart Vision — walk-forward على OHLCV."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        vc = config.get("chart_vision_engine", {})
        bt = vc.get("backtest", {})
        trading = config.get("trading", {})

        self.symbol = trading.get("symbol", "XAUUSD")
        self.timeframe = vc.get("timeframe", trading.get("timeframe", "M5"))
        self.render_bars = int(bt.get("render_bars", vc.get("render_bars", 120)))
        self.future_bars = int(bt.get("future_bars", 10))
        self.profit_threshold = float(bt.get("profit_threshold", 0.0015))
        self.step = int(bt.get("step", 5))
        self.warmup = int(bt.get("warmup_bars", self.render_bars + 30))
        self.max_bars = int(bt.get("max_bars", 2000))
        self.min_confidence = float(bt.get("min_confidence", vc.get("min_confidence", 0.52)))
        self.output_path = Path(bt.get("output_path", str(DEFAULT_OUTPUT)))
        self._config = config

    def run(self, df: Optional[pd.DataFrame] = None) -> dict:
        global _last_backtest
        with _backtest_lock:
            try:
                result = self._run_locked(df)
                _last_backtest = result
                self._persist(result)
                if result.get("enabled"):
                    try:
                        from src.vision_rl_bridge import sync_vision_backtest_to_knowledge
                        sync_vision_backtest_to_knowledge(result, self._config)
                    except Exception as e:
                        logger.debug(f"vision rl bridge: {e}")
                return result
            except Exception as e:
                logger.warning(f"Vision backtest: {e}")
                err = {"enabled": False, "error": str(e), "ran_at": datetime.now().isoformat()}
                _last_backtest = err
                return err

    def _run_locked(self, df: Optional[pd.DataFrame] = None) -> dict:
        if df is None:
            from src.data_fetcher import fetch_historical_data
            df = fetch_historical_data(self.symbol, self.timeframe, bars=self.max_bars)

        if df is None or len(df) < self.warmup + self.future_bars + 10:
            return {
                "enabled": False,
                "error": "بيانات غير كافية للاختبار الخلفي",
                "bars": len(df) if df is not None else 0,
            }

        if "tick_volume" not in df.columns:
            df = df.copy()
            df["tick_volume"] = 100

        trades: list[dict] = []
        by_signal: dict[str, list[bool]] = {"BUY": [], "SELL": []}
        by_regime: dict[str, list[bool]] = {}
        conf_bins: dict[str, list[bool]] = {
            "0.52-0.60": [], "0.60-0.70": [], "0.70+": [],
        }

        end = len(df) - self.future_bars - 1
        for idx in range(self.warmup, end, self.step):
            sig, conf, regime = _vision_signal_at_bar(df, idx, self.render_bars)
            if sig == "HOLD" or conf < self.min_confidence:
                continue

            outcome = _evaluate_outcome(
                df, idx, sig, self.future_bars, self.profit_threshold,
            )
            if outcome["skipped"] or outcome["hit"] is None:
                continue

            hit = bool(outcome["hit"])
            trades.append({
                "idx": idx,
                "signal": sig,
                "confidence": round(conf, 3),
                "regime": regime,
                "hit": hit,
                "return_pct": outcome["return_pct"],
            })
            by_signal.setdefault(sig, []).append(hit)
            by_regime.setdefault(regime, []).append(hit)

            if conf >= 0.70:
                conf_bins["0.70+"].append(hit)
            elif conf >= 0.60:
                conf_bins["0.60-0.70"].append(hit)
            else:
                conf_bins["0.52-0.60"].append(hit)

        total = len(trades)
        wins = sum(1 for t in trades if t["hit"])
        win_rate = wins / total if total else 0.0

        calibration = {}
        for bin_name, hits in conf_bins.items():
            if hits:
                calibration[bin_name] = {
                    "count": len(hits),
                    "hit_rate": round(sum(hits) / len(hits), 3),
                    "expected_mid": {"0.52-0.60": 0.56, "0.60-0.70": 0.65, "0.70+": 0.75}.get(bin_name, 0.5),
                }

        return {
            "enabled": True,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "bars_used": len(df),
            "samples": total,
            "wins": wins,
            "losses": total - wins,
            "win_rate": round(win_rate, 3),
            "future_bars": self.future_bars,
            "profit_threshold_pct": round(self.profit_threshold * 100, 3),
            "by_signal": {
                k: {"count": len(v), "hit_rate": round(sum(v) / len(v), 3) if v else 0}
                for k, v in by_signal.items()
            },
            "by_regime": {
                k: {"count": len(v), "hit_rate": round(sum(v) / len(v), 3) if v else 0}
                for k, v in by_regime.items()
            },
            "calibration": calibration,
            "calibration_trades": [
                {"confidence": t["confidence"], "hit": t["hit"]}
                for t in trades[:500]
            ],
            "recent_trades": trades[-15:],
            "ran_at": datetime.now().isoformat(),
        }

    def _persist(self, result: dict) -> None:
        try:
            self.output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.output_path, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.debug(f"vision backtest save: {e}")

    @staticmethod
    def get_last() -> Optional[dict]:
        global _last_backtest
        if _last_backtest:
            return _last_backtest
        if DEFAULT_OUTPUT.is_file():
            try:
                with open(DEFAULT_OUTPUT, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        return None


def compute_calibration_from_history(history: list[dict]) -> dict:
    """معايرة مبسطة من سجل التحليلات (توزيع الثقة والإشارات)."""
    if not history:
        return {"enabled": False, "samples": 0}

    signals = {"BUY": 0, "SELL": 0, "HOLD": 0}
    confs: list[float] = []
    modes: dict[str, int] = {}
    for h in history:
        sig = h.get("signal", "HOLD")
        signals[sig] = signals.get(sig, 0) + 1
        if h.get("confidence") is not None:
            confs.append(float(h["confidence"]))
        mode = h.get("decision_mode", "unknown")
        modes[mode] = modes.get(mode, 0) + 1

    return {
        "enabled": True,
        "samples": len(history),
        "signal_distribution": signals,
        "confidence_mean": round(float(np.mean(confs)), 3) if confs else 0,
        "confidence_std": round(float(np.std(confs)), 3) if confs else 0,
        "decision_modes": modes,
        "note": "للدقة استخدم backtest — السجل لا يتضمن نتائج مستقبلية",
    }
