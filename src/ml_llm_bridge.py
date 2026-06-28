"""
ml_llm_bridge.py — حقن سياق ML/RL في prompt الـ LLM (بدون fine-tuning).
"""

from __future__ import annotations

from typing import Optional

import pandas as pd


def format_ml_for_prompt(ml_signal: Optional[dict], rl_signal: Optional[dict] = None) -> str:
    """نص مختصر لسياق ML يُضاف لـ LLM."""
    parts = []
    if ml_signal and ml_signal.get("enabled"):
        sig = ml_signal.get("signal", "HOLD")
        conf = int(float(ml_signal.get("confidence", 0)) * 100)
        parts.append(f"ML ensemble: {sig} ({conf}%)")
        meta = ml_signal.get("meta_filter") or {}
        if meta.get("enabled") and not meta.get("take_trade", True):
            parts.append(f"Meta-model: skip (p={meta.get('probability', 0)})")
        votes = ml_signal.get("votes") or []
        if votes:
            vote_str = ", ".join(f"{v.get('model')}:{v.get('signal')}" for v in votes[:5])
            parts.append(f"Votes: {vote_str}")
    if rl_signal and rl_signal.get("enabled"):
        parts.append(
            f"RL ({rl_signal.get('method', 'rl')}): {rl_signal.get('signal')} "
            f"({int(float(rl_signal.get('confidence', 0)) * 100)}%)"
        )
    if not parts:
        return ""
    return "=== ML ENGINE CONTEXT ===\n" + " | ".join(parts) + "\nUse as confluence — not override H4 trend alone."


def get_ml_prompt_context(
    config: dict,
    row: pd.Series,
    df: pd.DataFrame,
) -> str:
    """تشغيل ML+RL وإرجاع نص للـ prompt."""
    ml_cfg = config.get("ml_engine", {})
    if not ml_cfg.get("enabled", True):
        return ""
    if not ml_cfg.get("inject_llm_prompt", True):
        return ""

    ml_signal = None
    rl_signal = None
    try:
        from src.ml_predictor import MLPredictorEngine
        engine = MLPredictorEngine.get(config)
        engine.load_models()
        ml_signal = engine.predict(row, df)
    except Exception:
        pass

    try:
        import numpy as np
        from src.ml_features import available_feature_columns
        from src.ml_rl_agent import RLTradingAgent
        cols = available_feature_columns(df)
        state = np.array([float(row.get(c, 0) or 0) for c in cols], dtype=np.float32)
        rl_signal = RLTradingAgent(config).predict(state)
    except Exception:
        pass

    return format_ml_for_prompt(ml_signal, rl_signal)
