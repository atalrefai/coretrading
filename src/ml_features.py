"""
ml_features.py — استخراج الميزات، Triple-Barrier، Meta-labels، وبناء مجموعات التدريب.
"""

from __future__ import annotations

from typing import Optional, Tuple

import numpy as np
import pandas as pd
from loguru import logger

from src.indicators import create_training_labels
from src.ml_pro_features import PRO_FEATURE_COLUMNS, enrich_pro_features

FEATURE_COLUMNS = [
    "RSI", "MACD", "MACD_Signal", "MACD_Hist",
    "BB_Upper", "BB_Middle", "BB_Lower", "BB_Width", "BB_Pos",
    "ATR", "Stoch_K", "Stoch_D", "Volume_Ratio",
    "ADX", "CCI", "MFI", "Momentum", "Volatility",
    "Liquidity_Flow", "Trend_Strength", "Price_Position",
    "EMA_9", "EMA_21", "EMA_50", "SMA_200",
    "Body_Size", "Upper_Shadow", "Lower_Shadow", "Is_Bullish",
    "Trend", "OBV_Norm", "VWAP_Dist",
    "Spread_Norm",
    "Session_London", "Session_NY", "Session_Tokyo", "Session_Overlap",
    "Pat_BullEngulf", "Pat_BearEngulf", "Pat_Hammer", "Pat_ShootingStar", "Pat_Doji",
] + PRO_FEATURE_COLUMNS

EXTERNAL_FEATURE_COLUMNS = ["DXY_Change", "Gold_DXY_Corr", "GC_Spot_Spread"]

PIPELINE_VERSION = "3.4.0"


def available_feature_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in FEATURE_COLUMNS + EXTERNAL_FEATURE_COLUMNS if c in df.columns]


def enrich_ml_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if isinstance(out.index, pd.DatetimeIndex):
        h = out.index.hour
        out["Session_London"] = ((h >= 7) & (h < 16)).astype(np.float32)
        out["Session_NY"] = ((h >= 13) & (h < 22)).astype(np.float32)
        out["Session_Tokyo"] = ((h >= 0) & (h < 9)).astype(np.float32)
        out["Session_Overlap"] = ((h >= 13) & (h < 16)).astype(np.float32)
    if "spread" in out.columns and "ATR" in out.columns:
        atr_safe = out["ATR"].replace(0, np.nan)
        out["Spread_Norm"] = (out["spread"] / atr_safe).fillna(0)
    if "VWAP" in out.columns and "ATR" in out.columns:
        atr_safe = out["ATR"].replace(0, np.nan)
        out["VWAP_Dist"] = ((out["close"] - out["VWAP"]) / atr_safe).fillna(0)
    if len(out) >= 2:
        prev_open = out["open"].shift(1)
        prev_close = out["close"].shift(1)
        body = (out["close"] - out["open"]).abs()
        lower_wick = out[["open", "close"]].min(axis=1) - out["low"]
        upper_wick = out["high"] - out[["open", "close"]].max(axis=1)
        rng = (out["high"] - out["low"]).replace(0, np.nan)
        out["Pat_BullEngulf"] = ((out["close"] > prev_open) & (out["open"] < prev_close)).astype(np.float32)
        out["Pat_BearEngulf"] = ((out["close"] < prev_open) & (out["open"] > prev_close)).astype(np.float32)
        out["Pat_Hammer"] = ((body > 0) & (lower_wick > body * 2)).astype(np.float32)
        out["Pat_ShootingStar"] = ((body > 0) & (upper_wick > body * 2)).astype(np.float32)
        out["Pat_Doji"] = ((rng > 0) & (body < rng * 0.1)).astype(np.float32)
    return out


def add_external_features(
    df: pd.DataFrame,
    dxy_series: Optional[pd.Series] = None,
    gc_spread: Optional[float] = None,
    gc_spread_series: Optional[pd.Series] = None,
) -> pd.DataFrame:
    out = df.copy()
    if dxy_series is not None and not dxy_series.empty:
        aligned = dxy_series.reindex(out.index, method="ffill")
        out["DXY"] = aligned
        out["DXY_Change"] = out["DXY"].pct_change().fillna(0)
        out["Gold_DXY_Corr"] = (
            out["close"].pct_change().rolling(20).corr(out["DXY"].pct_change())
        ).fillna(0)
    if gc_spread_series is not None and not gc_spread_series.empty:
        aligned = gc_spread_series.reindex(out.index, method="ffill")
        if aligned.notna().any():
            out["GC_Spot_Spread"] = aligned
            out["GC_Spread_Change"] = aligned.pct_change().fillna(0)
    elif gc_spread is not None:
        out["GC_Spot_Spread"] = gc_spread
    return out


def _bar_price(bar, key: str) -> float:
    """قراءة عمود OHLC مع دعم اختلاف حالة الأحرف."""
    for k in (key, key.capitalize(), key.upper()):
        if k in bar.index:
            return float(bar[k])
    raise KeyError(key)


def _path_barrier_result(future, entry, tp, sl, direction):
    for j, (_, bar) in enumerate(future.iterrows()):
        if direction == "BUY":
            if _bar_price(bar, "low") <= sl:
                return "loss", j
            if _bar_price(bar, "high") >= tp:
                return "win", j
        else:
            if _bar_price(bar, "high") >= sl:
                return "loss", j
            if _bar_price(bar, "low") <= tp:
                return "win", j
    return "timeout", len(future)


def create_triple_barrier_labels(
    df,
    future_bars=10,
    atr_sl_mult=1.5,
    atr_tp_mult=3.0,
    config=None,
):
    from src.ml_costs import min_profit_pct_to_win

    min_move = min_profit_pct_to_win(config)
    out = df.copy()
    labels = np.full(len(out), np.nan)
    for i in range(len(out)):
        if i + 1 >= len(out):
            break
        row = out.iloc[i]
        atr = row.get("ATR")
        if pd.isna(atr) or float(atr) <= 0:
            continue
        entry = float(row["close"])
        sl_dist = float(atr) * atr_sl_mult
        tp_dist = float(atr) * atr_tp_mult
        end = min(i + 1 + future_bars, len(out))
        future = out.iloc[i + 1: end]
        if future.empty:
            continue
        buy_tp, buy_sl = entry + tp_dist, entry - sl_dist
        sell_tp, sell_sl = entry - tp_dist, entry + sl_dist
        if tp_dist / entry < min_move:
            continue
        buy_res, buy_bar = _path_barrier_result(future, entry, buy_tp, buy_sl, "BUY")
        sell_res, sell_bar = _path_barrier_result(future, entry, sell_tp, sell_sl, "SELL")
        if buy_res == "win" and sell_res != "win":
            labels[i] = 1
        elif sell_res == "win" and buy_res != "win":
            labels[i] = -1
        elif buy_res == "win" and sell_res == "win":
            labels[i] = 1 if buy_bar <= sell_bar else -1
        else:
            labels[i] = 0
    out["Label"] = labels
    valid = out["Label"].dropna()
    if not valid.empty:
        counts = valid.value_counts()
        logger.info(f"Triple-Barrier: BUY={counts.get(1,0)} SELL={counts.get(-1,0)} HOLD={counts.get(0,0)}")
    return out


def apply_ml_feature_pipeline(
    df: pd.DataFrame,
    config: Optional[dict] = None,
    dxy_series: Optional[pd.Series] = None,
    gc_spread: Optional[float] = None,
    gc_spread_series: Optional[pd.Series] = None,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
) -> pd.DataFrame:
    out = enrich_ml_features(df)
    trading = (config or {}).get("trading", {})
    sym = symbol or trading.get("symbol", "XAUUSD")
    tf = timeframe or trading.get("timeframe", "H1")
    out = enrich_pro_features(out, config, symbol=sym, timeframe=tf, gc_spread_series=gc_spread_series)

    if dxy_series is not None or gc_spread is not None or gc_spread_series is not None:
        out = add_external_features(out, dxy_series=dxy_series, gc_spread=gc_spread, gc_spread_series=gc_spread_series)
    elif config:
        try:
            from src.external_data import ExternalDataFetcher
            ext = ExternalDataFetcher(config)
            dxy = ext.fetch_dxy_series(len(out))
            gc_series = ext.fetch_gc_spread_series(len(out), out["close"])
            spot = float(out["close"].iloc[-1]) if len(out) else 0.0
            gc = ext.fetch_gc_spot_spread(spot) if spot > 0 and gc_series is None else None
            out = add_external_features(out, dxy_series=dxy, gc_spread=gc, gc_spread_series=gc_series)
        except Exception as e:
            logger.debug(f"external features: {e}")
    from src.indicators import dedupe_columns
    return dedupe_columns(out)


def prepare_training_dataset(
    df: pd.DataFrame,
    future_bars: int = 10,
    profit_threshold: float = 0.002,
    rolling_window: Optional[int] = None,
    dxy_series: Optional[pd.Series] = None,
    gc_spread: Optional[float] = None,
    gc_spread_series: Optional[pd.Series] = None,
    labeling_mode: str = "triple_barrier",
    atr_sl_mult: float = 1.5,
    atr_tp_mult: float = 3.0,
    use_meta_labels: bool = False,
    separate_meta_model: bool = True,
    config: Optional[dict] = None,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
) -> Tuple[np.ndarray, np.ndarray, list[str], pd.DataFrame]:
    ml_cfg = (config or {}).get("ml_engine", {})
    if ml_cfg.get("separate_meta_model", separate_meta_model):
        use_meta_labels = False
    trading = (config or {}).get("trading", {})
    enriched = apply_ml_feature_pipeline(
        df, config=config, dxy_series=dxy_series, gc_spread=gc_spread,
        gc_spread_series=gc_spread_series,
        symbol=symbol or trading.get("symbol"),
        timeframe=timeframe or trading.get("timeframe"),
    )

    if labeling_mode == "triple_barrier":
        labeled = create_triple_barrier_labels(
            enriched, future_bars, atr_sl_mult, atr_tp_mult, config=config,
        )
    else:
        labeled = create_training_labels(enriched, future_bars, profit_threshold)

    from src.indicators import dedupe_columns
    labeled = dedupe_columns(labeled)

    if use_meta_labels and "Label" in labeled.columns:
        from src.ml_meta_labels import create_meta_labels
        meta = create_meta_labels(labeled, labeled["Label"], future_bars, atr_sl_mult, atr_tp_mult)
        labeled["Label"] = np.where(labeled["Label"] != 0, meta, 0)

    if rolling_window and len(labeled) > rolling_window:
        labeled = labeled.iloc[-rolling_window:].copy()

    cols = available_feature_columns(labeled)
    cols = [c for c in cols if not labeled[c].isna().all()]
    valid = labeled[cols + ["Label"]].dropna()
    if valid.empty:
        raise ValueError("لا توجد بيانات كافية لبناء مجموعة التدريب")

    X = valid[cols].values.astype(np.float32)
    y = valid["Label"].values.astype(np.int64)
    ohlc_keep = [c for c in ("open", "high", "low", "close", "ATR") if c in labeled.columns]
    meta_df = labeled.loc[valid.index, cols + ["Label"] + ohlc_keep].copy()
    logger.info(f"Dataset ({labeling_mode}, meta={use_meta_labels}): {X.shape[0]}×{X.shape[1]}")
    return X, y, cols, meta_df


def label_to_signal(label: int) -> str:
    return {1: "BUY", -1: "SELL"}.get(int(label), "HOLD")


def build_live_feature_vector(row: pd.Series, feature_names: list[str]) -> np.ndarray:
    from src.indicators import row_scalar

    vals = [row_scalar(row, n, 0.0) for n in feature_names]
    return np.array(vals, dtype=np.float32).reshape(1, -1)


def get_pipeline_health(meta: Optional[dict] = None) -> dict:
    meta = meta or {}
    q = meta.get("quality", {})
    feats = meta.get("features") or []

    def _has(prefix_or_name):
        return any(f.startswith(prefix_or_name) or f == prefix_or_name for f in feats)

    checks = [
        {"id": "scaler_leakage_fix", "name": "Scaler بدون تسريب", "ok": q.get("scaler_leakage_fixed", True), "impact": "critical", "category": "critical"},
        {"id": "triple_barrier", "name": "Triple-Barrier Labels", "ok": meta.get("labeling_mode") == "triple_barrier", "impact": "critical", "category": "critical"},
        {"id": "meta_labels", "name": "Meta-Labeling", "ok": q.get("meta_labels", False) or q.get("separate_meta_model", False), "impact": "high", "category": "critical"},
        {"id": "transaction_costs", "name": "Transaction Costs", "ok": q.get("transaction_costs", False), "impact": "critical", "category": "critical"},
        {"id": "deploy_enforced", "name": "Deploy Gate يمنع النشر", "ok": q.get("deploy_enforced", False) or q.get("production_promoted") is not None, "impact": "critical", "category": "critical"},
        {"id": "auto_drift_retrain", "name": "Auto-Retrain on Drift", "ok": q.get("auto_drift_retrain", False), "impact": "high", "category": "medium"},
        {"id": "mtf_features", "name": "Multi-Timeframe (H4/D1)", "ok": "MTF_H4_Trend" in feats, "impact": "high", "category": "critical"},
        {"id": "deploy_gate", "name": "Deploy Gate (Sharpe/PF)", "ok": q.get("deploy_gate_passed", False), "impact": "critical", "category": "critical"},
        {"id": "champion_challenger", "name": "Champion/Challenger", "ok": meta.get("champion_challenger") is not None, "impact": "high", "category": "critical"},
        {"id": "purged_kfold", "name": "Purged K-Fold CV", "ok": meta.get("purged_kfold") is not None, "impact": "high", "category": "critical"},
        {"id": "monte_carlo", "name": "Monte Carlo Bootstrap", "ok": meta.get("monte_carlo") is not None, "impact": "high", "category": "critical"},
        {"id": "deep_validation", "name": "Deep validation + early stop", "ok": q.get("deep_validation", False), "impact": "high", "category": "critical"},
        {"id": "walk_forward_purged", "name": "Walk-Forward purged", "ok": q.get("walk_forward_purged", False), "impact": "high", "category": "critical"},
        {"id": "shap_explain", "name": "SHAP Feature Importance", "ok": q.get("shap_computed", False), "impact": "medium", "category": "medium"},
        {"id": "calibration", "name": "Probability Calibration", "ok": q.get("calibrated", False), "impact": "medium", "category": "medium"},
        {"id": "drift_baseline", "name": "Drift Baseline", "ok": q.get("drift_baseline_saved", False), "impact": "medium", "category": "medium"},
        {"id": "regime_features", "name": "Regime Detection", "ok": "Regime_Cluster" in feats, "impact": "medium", "category": "medium"},
        {"id": "smc_features", "name": "SMC (OB/FVG/BOS/CHoCH)", "ok": "SMC_BOS_Bull" in feats or "SMC_Liq_Sweep" in feats, "impact": "medium", "category": "medium"},
        {"id": "volume_profile", "name": "Volume Profile (POC/HVN)", "ok": "VP_HVN_Dist" in feats or "VP_POC_Dist" in feats, "impact": "medium", "category": "medium"},
        {"id": "news_calendar", "name": "News/Calendar features", "ok": "Calendar_Minutes" in feats, "impact": "medium", "category": "medium"},
        {"id": "gc_spread_series", "name": "GC Spread series", "ok": "GC_Spread_Change" in feats, "impact": "low", "category": "polish"},
        {"id": "rl_eval_safe", "name": "RL load آمن", "ok": q.get("rl_eval_safe", True), "impact": "high", "category": "polish"},
        {"id": "rl_in_ensemble", "name": "RL في Ensemble", "ok": q.get("rl_in_ensemble", False), "impact": "high", "category": "medium"},
        {"id": "hpo_optuna", "name": "Optuna HPO", "ok": q.get("hpo_used", False), "impact": "medium", "category": "medium"},
        {"id": "experiment_log", "name": "Experiment Log", "ok": q.get("experiment_logged", False), "impact": "medium", "category": "medium"},
        {"id": "psi_drift", "name": "PSI Drift Detection", "ok": q.get("psi_drift_ready", True), "impact": "medium", "category": "medium"},
        {"id": "incremental_learning", "name": "Incremental Learning", "ok": q.get("incremental_done", False) or meta.get("incremental") is True, "impact": "medium", "category": "medium"},
        {"id": "mlflow_tracking", "name": "MLflow Tracking", "ok": q.get("mlflow_tracked", False), "impact": "low", "category": "polish"},
        {"id": "rl_ppo", "name": "RL PPO", "ok": q.get("rl_ppo", False), "impact": "medium", "category": "medium"},
        {"id": "rl_sac", "name": "RL SAC", "ok": q.get("rl_sac", False), "impact": "medium", "category": "medium"},
        {"id": "ml_llm_bridge", "name": "ML→LLM Prompt Bridge", "ok": q.get("ml_llm_bridge", False), "impact": "high", "category": "medium"},
    ]
    passed = sum(1 for c in checks if c["ok"])
    by_cat = {}
    for c in checks:
        by_cat.setdefault(c["category"], {"passed": 0, "total": 0})
        by_cat[c["category"]]["total"] += 1
        if c["ok"]:
            by_cat[c["category"]]["passed"] += 1

    return {
        "pipeline_version": meta.get("pipeline_version", PIPELINE_VERSION),
        "labeling_mode": meta.get("labeling_mode", "—"),
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "score_pct": round(passed / len(checks) * 100, 1) if checks else 0,
        "by_category": by_cat,
    }
