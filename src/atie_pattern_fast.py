"""
atie_pattern_fast.py — اكتشاف أنماط ATIE بسرعة (NumPy vectorized)
يستبدل حلقات iloc البطيئة بمسح متجهّي على نافذة تاريخية محدودة.
"""

from __future__ import annotations

from typing import Callable, Optional

import numpy as np
import pandas as pd


def pattern_layer_config(config: Optional[dict]) -> dict:
    """إعدادات طبقة الأنماط من intelligence_engine.patterns."""
    cfg = (config or {}).get("intelligence_engine", {}).get("patterns", {})
    return {
        "fast_mode": cfg.get("fast_mode", True),
        "backtest_lookback": int(cfg.get("backtest_lookback", 320)),
        "horizon_bars": int(cfg.get("horizon_bars", 2)),
        "min_samples": int(cfg.get("min_samples", 8)),
        "similar_limit": int(cfg.get("similar_search_limit", 40)),
    }


def _slice_df(df: pd.DataFrame, lookback: int) -> pd.DataFrame:
    if len(df) <= lookback:
        return df
    return df.iloc[-lookback:]


def _arrays(df: pd.DataFrame) -> dict[str, np.ndarray]:
    close = df["close"].to_numpy(dtype=float)
    open_ = df["open"].to_numpy(dtype=float)
    n = len(close)
    rsi = df["RSI"].to_numpy(dtype=float) if "RSI" in df.columns else np.full(n, 50.0)
    bb = df["BB_Pos"].to_numpy(dtype=float) if "BB_Pos" in df.columns else np.full(n, 0.5)
    vol = (
        df["Volume_Ratio"].to_numpy(dtype=float)
        if "Volume_Ratio" in df.columns
        else np.ones(n, dtype=float)
    )
    bull = close > open_
    bear = close < open_
    consec_bull = bull & np.roll(bull, 1) & np.roll(bull, 2)
    consec_bear = bear & np.roll(bear, 1) & np.roll(bear, 2)
    consec_bull[:2] = False
    consec_bear[:2] = False
    return {
        "close": close,
        "bull": bull,
        "bear": bear,
        "consec_bull": consec_bull,
        "consec_bear": consec_bear,
        "rsi": rsi,
        "bb": bb,
        "vol": vol,
        "n": n,
    }


def vector_backtest(
    mask: np.ndarray,
    closes: np.ndarray,
    *,
    direction: str = "BUY",
    horizon: int = 2,
    min_idx: int = 10,
    min_samples: int = 8,
) -> tuple[float, int]:
    """معدّل نجاح وعدّ التكرارات لقناع منطقي."""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return 0.5, 0
    valid = (idx >= min_idx) & (idx < len(closes) - horizon)
    idx = idx[valid]
    if idx.size == 0:
        return 0.5, 0
    future = closes[idx + horizon] - closes[idx]
    want_up = direction != "SELL"
    wins = int(np.sum(((future > 0) == want_up) & (future != 0)))
    total = int(idx.size)
    if total < min_samples:
        rate = (wins + 1) / (total + 2)
    else:
        rate = wins / total
    return round(float(rate), 3), total


def discover_patterns_fast(
    df: pd.DataFrame,
    features: dict,
    *,
    lookback: int = 320,
    horizon: int = 2,
    min_samples: int = 8,
) -> list[dict]:
    """اكتشاف أنماط مخفية — مسح متجهّي سريع."""
    sliced = _slice_df(df, lookback)
    if len(sliced) < 30:
        return []

    ar = _arrays(sliced)
    sig = features
    discovered: list[dict] = []
    n = int(ar["n"])

    candidates: list[tuple[str, str, float, np.ndarray]] = []

    if sig.get("consecutive_bull", 0) >= 3 and sig.get("rsi", 50) > 60:
        candidates.append((
            "زخم صاعد متصاعد مع RSI مرتفع",
            "BUY",
            0.6,
            ar["consec_bull"] & (ar["rsi"] > 60),
        ))
    if sig.get("consecutive_bear", 0) >= 3 and sig.get("rsi", 50) < 40:
        candidates.append((
            "زخم هابط متصاعد مع RSI منخفض",
            "SELL",
            0.6,
            ar["consec_bear"] & (ar["rsi"] < 40),
        ))
    if sig.get("bb_pos", 0.5) < 0.1 and sig.get("volume_ratio", 1) > 1.3:
        candidates.append((
            "ارتداد من حافة بولنجر السفلى مع حجم مرتفع",
            "BUY",
            0.65,
            (ar["bb"] < 0.15) & (ar["vol"] > 1.2),
        ))
    if sig.get("bb_pos", 0.5) > 0.9 and sig.get("volume_ratio", 1) > 1.3:
        candidates.append((
            "رفض من حافة بولنجر العليا مع حجم مرتفع",
            "SELL",
            0.65,
            (ar["bb"] > 0.85) & (ar["vol"] > 1.2),
        ))
    if sig.get("volatility", 0) > 0 and sig.get("momentum", 0) > 0 and sig.get("macd_hist_sign") == 1:
        candidates.append((
            "انفجار تذبذب مع زخم وMACD متوافقين",
            "BUY",
            0.55,
            np.zeros(n, dtype=bool),
        ))

    for name, direction, confidence, mask in candidates:
        if name.endswith("MACD متوافقين"):
            discovered.append({
                "name": name,
                "direction": direction,
                "confidence": confidence,
                "success_rate": 0.5,
                "historical_count": 1,
                "examples": [],
            })
            continue
        rate, count = vector_backtest(
            mask, ar["close"],
            direction=direction,
            horizon=horizon,
            min_samples=min_samples,
        )
        if count == 0 and not np.any(mask[-3:]):
            continue
        discovered.append({
            "name": name,
            "direction": direction,
            "confidence": confidence,
            "success_rate": rate,
            "historical_count": max(count, 1),
            "examples": [],
        })

    vol_corr = volume_price_correlation_fast(sliced)
    if abs(vol_corr) > 0.5:
        discovered.append({
            "name": f"ارتباط سعر-حجم {'إيجابي' if vol_corr > 0 else 'سلبي'} قوي",
            "direction": "BUY" if vol_corr > 0 else "SELL",
            "confidence": min(0.75, 0.5 + abs(vol_corr) * 0.3),
            "success_rate": round(0.5 + vol_corr * 0.1, 3),
            "historical_count": len(sliced),
            "examples": [],
        })

    return discovered


def volume_price_correlation_fast(df: pd.DataFrame, window: int = 20) -> float:
    if len(df) < window:
        return 0.0
    returns = df["close"].pct_change().tail(window).to_numpy(dtype=float)
    vol = df["tick_volume"].pct_change().tail(window).to_numpy(dtype=float)
    mask = np.isfinite(returns) & np.isfinite(vol)
    returns, vol = returns[mask], vol[mask]
    if returns.size < 5:
        return 0.0
    corr = np.corrcoef(returns, vol)[0, 1]
    return float(corr) if np.isfinite(corr) else 0.0


def discover_patterns_legacy(
    df: pd.DataFrame,
    features: dict,
    *,
    backtest_fn: Callable,
    count_fn: Callable,
    is_bull_momentum: Callable,
    is_bear_momentum: Callable,
    is_bb_bounce_low: Callable,
    is_bb_bounce_high: Callable,
    vol_corr_fn: Callable,
) -> list[dict]:
    """مسار قديم — يُستخدم عند fast_mode=false."""
    discovered = []
    sig = features
    n = len(df)
    if n < 30:
        return discovered

    if sig["consecutive_bull"] >= 3 and sig["rsi"] > 60:
        discovered.append({
            "name": "زخم صاعد متصاعد مع RSI مرتفع",
            "direction": "BUY",
            "confidence": 0.6,
            "success_rate": backtest_fn(df, lambda i: is_bull_momentum(df, i), "BUY"),
            "historical_count": count_fn(df, lambda i: is_bull_momentum(df, i)),
            "examples": [],
        })
    if sig["consecutive_bear"] >= 3 and sig["rsi"] < 40:
        discovered.append({
            "name": "زخم هابط متصاعد مع RSI منخفض",
            "direction": "SELL",
            "confidence": 0.6,
            "success_rate": backtest_fn(df, lambda i: is_bear_momentum(df, i), "SELL"),
            "historical_count": count_fn(df, lambda i: is_bear_momentum(df, i)),
            "examples": [],
        })
    if sig["bb_pos"] < 0.1 and sig["volume_ratio"] > 1.3:
        discovered.append({
            "name": "ارتداد من حافة بولنجر السفلى مع حجم مرتفع",
            "direction": "BUY",
            "confidence": 0.65,
            "success_rate": backtest_fn(df, lambda i: is_bb_bounce_low(df, i), "BUY"),
            "historical_count": count_fn(df, lambda i: is_bb_bounce_low(df, i)),
            "examples": [],
        })
    if sig["bb_pos"] > 0.9 and sig["volume_ratio"] > 1.3:
        discovered.append({
            "name": "رفض من حافة بولنجر العليا مع حجم مرتفع",
            "direction": "SELL",
            "confidence": 0.65,
            "success_rate": backtest_fn(df, lambda i: is_bb_bounce_high(df, i), "SELL"),
            "historical_count": count_fn(df, lambda i: is_bb_bounce_high(df, i)),
            "examples": [],
        })
    if sig["volatility"] > 0 and sig["momentum"] > 0 and sig["macd_hist_sign"] == 1:
        discovered.append({
            "name": "انفجار تذبذب مع زخم وMACD متوافقين",
            "direction": "BUY",
            "confidence": 0.55,
            "success_rate": 0.5,
            "historical_count": 1,
            "examples": [],
        })

    vol_price_corr = vol_corr_fn(df)
    if abs(vol_price_corr) > 0.5:
        discovered.append({
            "name": f"ارتباط سعر-حجم {'إيجابي' if vol_price_corr > 0 else 'سلبي'} قوي",
            "direction": "BUY" if vol_price_corr > 0 else "SELL",
            "confidence": min(0.75, 0.5 + abs(vol_price_corr) * 0.3),
            "success_rate": 0.5 + vol_price_corr * 0.1,
            "historical_count": n,
            "examples": [],
        })
    return discovered
