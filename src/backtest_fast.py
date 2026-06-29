"""
backtest_fast.py — إعدادات وعيّنة سريعة للاختبار الخلفي (LLM / ML).
"""

from __future__ import annotations

from typing import Optional


def fast_settings(config: dict) -> dict:
    return (config.get("backtesting") or {}).get("fast") or {}


def resolve_backtest_params(
    config: dict,
    *,
    engine: str = "llm",
    fast_mode: bool = False,
    bars_override: Optional[int] = None,
    walk_forward: bool = False,
) -> dict:
    """دمج إعدادات full/fast لمهمة backtest."""
    bt = config.get("backtesting") or {}
    ml_bt = (config.get("ml_engine") or {}).get("backtest") or {}
    fast = fast_settings(config)
    use_fast = fast_mode or (not walk_forward and fast.get("default_fast", False))

    src = ml_bt if engine == "ml" else bt
    profile = fast if use_fast else {}

    bars = bars_override or profile.get("bars_history") or src.get("bars_history") or bt.get("bars_history", 5000)
    step = int(profile.get("step") or src.get("step") or bt.get("step", 5))
    start_idx = int(profile.get("start_idx") or src.get("start_idx") or bt.get("start_idx", 50))
    future_bars = int(profile.get("future_bars") or src.get("future_bars") or bt.get("future_bars", 10))

    max_samples = profile.get("max_samples")
    if max_samples is not None:
        max_samples = int(max_samples)
    elif engine == "llm":
        max_samples = int(profile.get("max_llm_calls") or 0) or None
    elif engine == "ml":
        max_samples = int(profile.get("max_ml_bars") or 0) or None

    return {
        "fast_mode": use_fast,
        "bars": int(bars),
        "step": max(1, step),
        "start_idx": start_idx,
        "future_bars": future_bars,
        "max_samples": max_samples,
        "compact_prompt": bool(profile.get("compact_prompt", True)),
        "skip_memory": bool(profile.get("skip_memory", use_fast)),
        "skip_calendar": bool(
            profile.get("skip_calendar", src.get("skip_calendar", True)),
        ),
        "technical_prefilter": bool(profile.get("technical_prefilter", use_fast)),
        "llm_max_tokens": int(profile.get("llm_max_tokens") or 0) or None,
        "lightweight_context": bool(profile.get("lightweight_context", use_fast)),
        "batch_ml": bool(profile.get("batch_ml", True)),
    }


def build_sample_indices(
    start_idx: int,
    end_idx: int,
    step: int,
    max_samples: Optional[int] = None,
) -> list[int]:
    """بناء قائمة مؤشرات — مع عيّنة متساوية عند وجود حد أقصى."""
    if end_idx <= start_idx:
        return []
    full = list(range(start_idx, end_idx, max(1, step)))
    if not max_samples or len(full) <= max_samples:
        return full
    if max_samples <= 1:
        return [full[len(full) // 2]]
    stride = (len(full) - 1) / (max_samples - 1)
    picked: list[int] = []
    seen: set[int] = set()
    for k in range(max_samples):
        idx = full[int(round(k * stride))]
        if idx not in seen:
            seen.add(idx)
            picked.append(idx)
    return sorted(picked)


def technical_prefilter_pass(row, min_confluence: float = 50.0) -> bool:
    """فلتر سريع قبل استدعاء LLM — يقلّل عدد الاستدعاءات."""
    try:
        adx = float(row.get("ADX") or 0)
        rsi = float(row.get("RSI") or 50)
    except (TypeError, ValueError):
        return True
    if adx >= 18:
        return True
    if rsi <= 32 or rsi >= 68:
        return True
    ema9 = float(row.get("EMA_9") or 0)
    ema21 = float(row.get("EMA_21") or 0)
    ema50 = float(row.get("EMA_50") or 0)
    if ema9 > ema21 > ema50 or ema9 < ema21 < ema50:
        return True
    return False


def live_preview(trades: list, equity_curve: list, done: int, total: int, *, fast_mode: bool = False) -> dict:
    """ملخص مباشر للوحة التحكم أثناء التشغيل."""
    wins = sum(1 for t in trades if t.get("result") == "win")
    n = len(trades)
    wr = (wins / n * 100) if n else 0.0
    capital = equity_curve[-1] if equity_curve else 0.0
    return {
        "trades": n,
        "wins": wins,
        "win_rate": round(wr, 1),
        "capital": round(capital, 2),
        "points_done": done,
        "points_total": total,
        "progress_pct": round(100 * done / max(total, 1), 1),
        "fast_mode": fast_mode,
    }
