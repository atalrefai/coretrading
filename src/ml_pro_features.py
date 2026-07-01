"""
ml_pro_features.py — MTF، SMC، إحصائيات، تقويم، tick microstructure، regime.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

PRO_FEATURE_COLUMNS = [
    "MTF_H4_Trend", "MTF_H4_RSI", "MTF_D1_Trend", "MTF_Confluence",
    "Swing_High_Dist", "Swing_Low_Dist", "Market_Structure",
    "VP_POC_Dist", "VP_Value_Area", "VP_HVN_Dist",
    "OB_Bull_Prox", "OB_Bear_Prox", "FVG_Bull", "FVG_Bear",
    "SMC_Liq_Sweep", "SMC_Mitigation", "SMC_BOS_Bull", "SMC_BOS_Bear", "SMC_CHoCH",
    "Stat_Skew", "Stat_Kurt", "Stat_ZScore", "Stat_Hurst_Proxy",
    "Regime_Vol", "Regime_Trend", "Regime_Cluster",
    "News_Impact_Prox", "Calendar_Minutes",
    "Tick_Spread_Vol", "Tick_Vol_Spike",
    "GC_Spread_Change",
]

TIMEFRAME_MAP = {"M15": 15, "H1": 60, "H4": 240, "D1": 1440}


def _safe_atr_norm(series: pd.Series, atr: pd.Series) -> pd.Series:
    return (series / atr.replace(0, np.nan)).fillna(0)


def add_market_structure(df: pd.DataFrame, lookback: int = 20) -> pd.DataFrame:
    out = df.copy()
    roll_high = out["high"].rolling(lookback).max()
    roll_low = out["low"].rolling(lookback).min()
    atr = out.get("ATR", out["close"].rolling(14).std()).replace(0, np.nan)
    out["Swing_High_Dist"] = _safe_atr_norm(roll_high - out["close"], atr)
    out["Swing_Low_Dist"] = _safe_atr_norm(out["close"] - roll_low, atr)
    hh = out["high"] > out["high"].shift(1)
    hl = out["low"] > out["low"].shift(1)
    lh = out["high"] < out["high"].shift(1)
    ll = out["low"] < out["low"].shift(1)
    out["Market_Structure"] = np.where(hh & hl, 1, np.where(lh & ll, -1, 0)).astype(np.float32)
    return out


def add_volume_profile_proxy(df: pd.DataFrame, window: int = 50) -> pd.DataFrame:
    out = df.copy()
    vol_col = "tick_volume" if "tick_volume" in out.columns else "real_volume" if "real_volume" in out.columns else None
    atr = out.get("ATR", out["close"].rolling(14).std()).replace(0, np.nan)

    def _vp_row(i):
        sl = max(0, i - window + 1)
        closes = out["close"].iloc[sl:i + 1].values
        if len(closes) < 5:
            return np.nan, np.nan
        weights = out[vol_col].iloc[sl:i + 1].values if vol_col else np.ones(len(closes))
        weights = np.maximum(weights.astype(float), 1e-9)
        bins = min(12, max(5, len(closes) // 4))
        hist, edges = np.histogram(closes, bins=bins, weights=weights)
        if hist.sum() <= 0:
            return np.nan, np.nan
        poc_idx = int(hist.argmax())
        poc = (edges[poc_idx] + edges[poc_idx + 1]) / 2
        hvn_idx = int(np.argsort(hist)[-2]) if len(hist) > 1 else poc_idx
        hvn = (edges[hvn_idx] + edges[hvn_idx + 1]) / 2
        return poc, hvn

    poc_vals, hvn_vals = [], []
    for i in range(len(out)):
        poc, hvn = _vp_row(i)
        poc_vals.append(poc)
        hvn_vals.append(hvn)
    out["VP_POC_Dist"] = _safe_atr_norm(out["close"] - pd.Series(poc_vals, index=out.index), atr)
    out["VP_HVN_Dist"] = _safe_atr_norm(out["close"] - pd.Series(hvn_vals, index=out.index), atr)
    va_high = out["close"].rolling(window).quantile(0.7)
    va_low = out["close"].rolling(window).quantile(0.3)
    out["VP_Value_Area"] = np.where(
        (out["close"] >= va_low) & (out["close"] <= va_high), 1.0, 0.0,
    ).astype(np.float32)
    return out


def add_smc_proxies(df: pd.DataFrame) -> pd.DataFrame:
    """Order Block / FVG / liquidity sweep proxies."""
    out = df.copy()
    atr = out.get("ATR", out["close"].rolling(14).std()).replace(0, np.nan)
    is_bull = out["Is_Bullish"] == 1 if "Is_Bullish" in out else out["close"] > out["open"]
    impulse_up = is_bull & (out["close"].pct_change() > 0.001)
    impulse_dn = (~is_bull) & (out["close"].pct_change() < -0.001)
    bull_ob = out["low"].where(impulse_up.shift(-1).fillna(False))
    bear_ob = out["high"].where(impulse_dn.shift(-1).fillna(False))
    out["OB_Bull_Prox"] = _safe_atr_norm(out["close"] - bull_ob.ffill(), atr)
    out["OB_Bear_Prox"] = _safe_atr_norm(bear_ob.ffill() - out["close"], atr)
    gap_up = out["low"] - out["high"].shift(2)
    gap_dn = out["low"].shift(2) - out["high"]
    out["FVG_Bull"] = (gap_up > 0).astype(np.float32)
    out["FVG_Bear"] = (gap_dn > 0).astype(np.float32)
    swing_low = out["low"].rolling(10).min().shift(1)
    swing_high = out["high"].rolling(10).max().shift(1)
    bull_sweep = (out["low"] < swing_low) & (out["close"] > swing_low)
    bear_sweep = (out["high"] > swing_high) & (out["close"] < swing_high)
    out["SMC_Liq_Sweep"] = np.where(bull_sweep, 1.0, np.where(bear_sweep, -1.0, 0.0)).astype(np.float32)
    fvg_mid_bull = (out["low"] + out["high"].shift(2)) / 2
    fvg_mid_bear = (out["high"] + out["low"].shift(2)) / 2
    mit_bull = out["FVG_Bull"].shift(1).fillna(0) * (out["close"] - fvg_mid_bull).abs()
    mit_bear = out["FVG_Bear"].shift(1).fillna(0) * (out["close"] - fvg_mid_bear).abs()
    out["SMC_Mitigation"] = _safe_atr_norm(mit_bull + mit_bear, atr)
    return out


def add_smc_bos_choch(df: pd.DataFrame, window: int = 15) -> pd.DataFrame:
    """BOS / CHoCH rolling features لكل شمعة."""
    out = df.copy()
    n = len(out)
    bos_bull = np.zeros(n, dtype=np.float32)
    bos_bear = np.zeros(n, dtype=np.float32)
    choch = np.zeros(n, dtype=np.float32)
    closes = out["close"].values
    highs = out["high"].values
    lows = out["low"].values

    for i in range(window + 2, n):
        sh = highs[i - window:i - 1].max()
        sl = lows[i - window:i - 1].min()
        c = closes[i]
        if c > sh:
            bos_bull[i] = 1.0
        elif c < sl:
            bos_bear[i] = 1.0
        mid = i - window // 2
        first_trend = 1 if closes[mid] > closes[i - window] else -1
        recent_trend = 1 if closes[i] > closes[i - 5] else -1
        if first_trend != recent_trend:
            choch[i] = 1.0 if recent_trend == 1 else -1.0

    out["SMC_BOS_Bull"] = bos_bull
    out["SMC_BOS_Bear"] = bos_bear
    out["SMC_CHoCH"] = choch
    return out


def add_statistical_features(df: pd.DataFrame, window: int = 30) -> pd.DataFrame:
    out = df.copy()
    ret = out["close"].pct_change()
    out["Stat_Skew"] = ret.rolling(window).skew().fillna(0)
    out["Stat_Kurt"] = ret.rolling(window).kurt().fillna(0)
    mu = ret.rolling(window).mean()
    sd = ret.rolling(window).std().replace(0, np.nan)
    out["Stat_ZScore"] = ((ret - mu) / sd).fillna(0)
    # Hurst proxy: autocorrelation lag-1
    out["Stat_Hurst_Proxy"] = ret.rolling(window).apply(
        lambda x: float(np.corrcoef(x[:-1], x[1:])[0, 1]) if len(x) > 2 else 0,
        raw=True,
    ).fillna(0)
    return out


def add_regime_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    atr = out.get("ATR", out["close"].rolling(14).std())
    atr_ma = atr.rolling(50).mean().replace(0, np.nan)
    out["Regime_Vol"] = np.clip((atr / atr_ma - 1).fillna(0), -2, 2)
    if "ADX" in out.columns:
        out["Regime_Trend"] = np.clip(out["ADX"] / 50.0, 0, 1)
    else:
        out["Regime_Trend"] = 0.0
    try:
        from sklearn.cluster import KMeans
        feats = pd.DataFrame({
            "v": out["Regime_Vol"].fillna(0),
            "t": out["Regime_Trend"].fillna(0),
            "m": out.get("Momentum", pd.Series(0, index=out.index)).fillna(0),
        })
        valid = feats.dropna()
        if len(valid) >= 50:
            km = KMeans(n_clusters=3, random_state=42, n_init=10)
            labels = np.zeros(len(out))
            labels[valid.index.get_indexer(valid.index)] = km.fit_predict(valid)
            out["Regime_Cluster"] = labels.astype(np.float32)
        else:
            out["Regime_Cluster"] = 0.0
    except Exception:
        out["Regime_Cluster"] = 0.0
    return out


def add_tick_microstructure(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "spread" in out.columns:
        out["Tick_Spread_Vol"] = out["spread"].rolling(20).std().fillna(0)
    else:
        out["Tick_Spread_Vol"] = 0.0
    if "tick_volume" in out.columns:
        vol_ma = out["tick_volume"].rolling(20).mean().replace(0, np.nan)
        out["Tick_Vol_Spike"] = (out["tick_volume"] / vol_ma).fillna(1).clip(0, 5)
    else:
        out["Tick_Vol_Spike"] = 1.0
    return out


def add_news_calendar_features(df: pd.DataFrame, config: Optional[dict] = None) -> pd.DataFrame:
    out = df.copy()
    out["News_Impact_Prox"] = 0.0
    out["Calendar_Minutes"] = 999.0
    if not isinstance(out.index, pd.DatetimeIndex):
        return out
    try:
        from src.economic_calendar import EconomicCalendar
        events = EconomicCalendar()._fetch_events()
        cal_col = out.columns.get_loc("Calendar_Minutes")
        news_col = out.columns.get_loc("News_Impact_Prox")
        for i, ts in enumerate(out.index):
            ts_utc = ts.tz_localize("UTC") if ts.tzinfo is None else ts
            nearby = []
            for e in events:
                edt = e.get("datetime")
                if edt is None:
                    continue
                diff_min = (edt - ts_utc).total_seconds() / 60
                if -120 <= diff_min <= 240:
                    nearby.append(abs(diff_min))
            if nearby:
                out.iloc[i, cal_col] = min(nearby)
                out.iloc[i, news_col] = min(len(nearby) / 5.0, 1.0)
    except Exception as e:
        logger.debug(f"news/calendar features: {e}")
    return out


def merge_mtf_features(
    df: pd.DataFrame,
    symbol: str,
    base_tf: str,
    config: Optional[dict] = None,
) -> pd.DataFrame:
    """دمج ميزات H4/D1 مع reindex forward-fill."""
    out = df.copy()
    mtf_cfg = (config or {}).get("ml_engine", {}).get("mtf", {})
    tfs = mtf_cfg.get("timeframes", ["H4", "D1"])
    out["MTF_H4_Trend"] = 0.0
    out["MTF_H4_RSI"] = 50.0
    out["MTF_D1_Trend"] = 0.0
    out["MTF_Confluence"] = 0.0

    try:
        from src.data_fetcher import fetch_historical_data
        from src.indicators import add_technical_indicators
    except ImportError:
        return out

    trends, rsis = [], []
    for tf in tfs:
        try:
            htf = fetch_historical_data(symbol, tf, bars=min(500, len(df) + 100))
            htf = add_technical_indicators(htf)
            if "Trend" not in htf.columns:
                continue
            aligned_t = htf["Trend"].reindex(out.index, method="ffill").fillna(0)
            if tf == "H4":
                out["MTF_H4_Trend"] = aligned_t.astype(np.float32)
                if "RSI" in htf.columns:
                    out["MTF_H4_RSI"] = htf["RSI"].reindex(out.index, method="ffill").fillna(50)
            elif tf == "D1":
                out["MTF_D1_Trend"] = aligned_t.astype(np.float32)
            trends.append(aligned_t)
            if "RSI" in htf.columns:
                rsis.append(htf["RSI"].reindex(out.index, method="ffill").fillna(50))
        except Exception as e:
            logger.debug(f"MTF {tf}: {e}")

    if trends:
        conf = sum(trends) / len(trends)
        out["MTF_Confluence"] = conf.astype(np.float32)
    return out


def enrich_pro_features(
    df: pd.DataFrame,
    config: Optional[dict] = None,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    gc_spread_series: Optional[pd.Series] = None,
) -> pd.DataFrame:
    """تطبيق كل الميزات الاحترافية."""
    pro_cfg = (config or {}).get("ml_engine", {}).get("pro_features", {})
    if pro_cfg.get("enabled", True) is False:
        return df

    out = add_market_structure(df)
    out = add_volume_profile_proxy(out)
    out = add_smc_proxies(out)
    out = add_smc_bos_choch(out)
    out = add_statistical_features(out)
    out = add_regime_features(out)
    out = add_tick_microstructure(out)
    out = add_news_calendar_features(out, config)

    if gc_spread_series is not None and not gc_spread_series.empty:
        aligned = gc_spread_series.reindex(out.index, method="ffill")
        if aligned.notna().any():
            out["GC_Spot_Spread"] = aligned
            out["GC_Spread_Change"] = aligned.pct_change().fillna(0)
    elif "GC_Spot_Spread" in out.columns:
        out["GC_Spread_Change"] = out["GC_Spot_Spread"].pct_change().fillna(0)

    if config and symbol and timeframe:
        from src.mtf_analyzer import is_mtf_globally_enabled
        mtf_on = is_mtf_globally_enabled(config) and config.get("ml_engine", {}).get("mtf", {}).get("enabled", True)
        if mtf_on:
            out = merge_mtf_features(out, symbol, timeframe, config)

    return out
