"""
ml_meta_labels.py — Meta-labeling: هل الصفقة المقترحة ستكون مربحة؟
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from loguru import logger

from src.ml_features import _path_barrier_result


def create_meta_labels(
    df: pd.DataFrame,
    side_labels: pd.Series,
    future_bars: int = 10,
    atr_sl_mult: float = 1.5,
    atr_tp_mult: float = 3.0,
) -> pd.Series:
    """
    Meta-label: 1 إذا تحقق TP قبل SL للاتجاه المقترح، 0 otherwise.
    side_labels: 1=BUY, -1=SELL, 0=HOLD (HOLD → meta 0)
    """
    meta = np.zeros(len(df), dtype=np.int64)
    for i in range(len(df)):
        if i >= len(side_labels):
            break
        side_val = side_labels.iloc[i]
        side_num = pd.to_numeric(side_val, errors="coerce")
        if pd.isna(side_num):
            continue
        side = int(side_num)
        if side not in (-1, 1):
            continue
        row = df.iloc[i]
        atr_val = row["ATR"] if "ATR" in row.index else None
        if isinstance(atr_val, pd.Series):
            atr_val = atr_val.iloc[0] if len(atr_val) else None
        if pd.isna(atr_val) or float(atr_val) <= 0:
            continue
        entry = float(row["close"] if "close" in row.index else row.get("Close", 0))
        sl_dist = float(atr_val) * atr_sl_mult
        tp_dist = float(atr_val) * atr_tp_mult
        end = min(i + 1 + future_bars, len(df))
        future = df.iloc[i + 1: end]
        if future.empty:
            continue
        if side == 1:
            tp, sl = entry + tp_dist, entry - sl_dist
            res, _ = _path_barrier_result(future, entry, tp, sl, "BUY")
        else:
            tp, sl = entry - tp_dist, entry + sl_dist
            res, _ = _path_barrier_result(future, entry, tp, sl, "SELL")
        meta[i] = 1 if res == "win" else 0

    pos = int(meta.sum())
    logger.info(f"Meta-labels: profitable={pos} / {len(meta)} ({pos / max(len(meta), 1):.1%})")
    return pd.Series(meta, index=df.index, name="MetaLabel")
