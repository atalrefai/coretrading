"""
reliability_engine.py — تتبع موثوقية كل محرك وتعديل الأوزان ديناميكياً.
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).parent.parent.parent
RELIABILITY_PATH = ROOT / "data" / "reliability_store.json"

DEFAULT_BASE_WEIGHTS = {
    "analyze": 0.20,
    "atie": 0.24,
    "ml": 0.12,
    "cnn": 0.08,
    "rl": 0.06,
    "vision": 0.10,
    "indicators": 0.12,
    "quant": 0.05,
    "news": 0.03,
}

PRIOR_RELIABILITY = 0.55
MIN_SAMPLES = 15


def _load_store() -> dict:
    if RELIABILITY_PATH.exists():
        try:
            with open(RELIABILITY_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {
        "version": 1,
        "engines": {},
        "contexts": {},
        "updated_at": None,
    }


def _save_store(data: dict) -> None:
    RELIABILITY_PATH.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = datetime.now().isoformat()
    with open(RELIABILITY_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _context_key(symbol: str, timeframe: str, regime: str) -> str:
    return f"{symbol}|{timeframe}|{regime}"


def _default_engine_stats() -> dict:
    return {
        "wins": 0,
        "losses": 0,
        "total": 0,
        "skipped": 0,
        "buy_correct": 0,
        "buy_total": 0,
        "sell_correct": 0,
        "sell_total": 0,
        "profit_factor": 1.0,
        "gross_profit": 0.0,
        "gross_loss": 0.0,
        "max_dd_contrib": 0.0,
        "brier_sum": 0.0,
        "brier_n": 0,
        "correct_direction": 0,
        "predictions": 0,
        "sharpe_rolling": 0.0,
        "returns": [],
        "time_to_validity": [],
    }


def bayesian_shrinkage(observed: float, n: int, prior: float = PRIOR_RELIABILITY, strength: int = 20) -> float:
    """تقليل تأثير العينات القليلة."""
    if n <= 0:
        return prior
    return (observed * n + prior * strength) / (n + strength)


def compute_reliability_score(stats: dict) -> float:
    total = int(stats.get("total", 0))
    if total == 0:
        return PRIOR_RELIABILITY

    wins = int(stats.get("wins", 0))
    wr = wins / total if total else 0.5
    wr_adj = bayesian_shrinkage(wr, total)

    gp = float(stats.get("gross_profit", 0))
    gl = abs(float(stats.get("gross_loss", 0))) or 1.0
    pf = min(3.0, gp / gl) / 3.0

    preds = int(stats.get("predictions", 0)) or 1
    precision = int(stats.get("correct_direction", 0)) / preds

    brier_n = int(stats.get("brier_n", 0))
    brier = float(stats.get("brier_sum", 0)) / brier_n if brier_n else 0.25
    brier_score = 1.0 - min(1.0, brier)

    returns = stats.get("returns", [])[-30:]
    sharpe = 0.0
    if len(returns) >= 5:
        mean_r = sum(returns) / len(returns)
        var = sum((r - mean_r) ** 2 for r in returns) / len(returns)
        std = math.sqrt(var) if var > 0 else 1e-6
        sharpe = max(-1.0, min(2.0, mean_r / std)) / 2.0 + 0.5

    f1_buy = f1_sell = 0.5
    if int(stats.get("buy_total", 0)) > 0:
        p = int(stats.get("buy_correct", 0)) / stats["buy_total"]
        f1_buy = p
    if int(stats.get("sell_total", 0)) > 0:
        p = int(stats.get("sell_correct", 0)) / stats["sell_total"]
        f1_sell = p
    f1 = (f1_buy + f1_sell) / 2

    mdd = min(1.0, float(stats.get("max_dd_contrib", 0)))

    score = (
        0.22 * wr_adj
        + 0.18 * pf
        + 0.12 * precision
        + 0.12 * f1
        + 0.13 * brier_score
        + 0.13 * sharpe
        + 0.10 * (1.0 - mdd)
    )
    return round(max(0.1, min(1.0, score)), 4)


def get_engine_reliability(
    engine_id: str,
    symbol: str = "",
    timeframe: str = "",
    regime: str = "",
) -> float:
    store = _load_store()
    ctx_key = _context_key(symbol, timeframe, regime)
    ctx_stats = store.get("contexts", {}).get(ctx_key, {}).get(engine_id)
    global_stats = store.get("engines", {}).get(engine_id, _default_engine_stats())

    if ctx_stats and int(ctx_stats.get("total", 0)) >= MIN_SAMPLES:
        return compute_reliability_score(ctx_stats)
    return compute_reliability_score(global_stats)


def get_merged_base_weights(config: dict) -> dict[str, float]:
    """دمج base_weights من config مع المتعلّمة في reliability_store."""
    zcte = config.get("zcte", {})
    base = {**DEFAULT_BASE_WEIGHTS, **zcte.get("base_weights", {})}
    store = _load_store()
    learned = store.get("base_weights") or {}
    if learned:
        for eid, w in learned.items():
            if eid in base:
                base[eid] = float(w)
        total = sum(base.values()) or 1.0
        base = {k: round(v / total, 4) for k, v in base.items()}
    return base


def merge_learned_weights_into_config(config: dict) -> dict:
    """تحميل الأوزان المتعلّمة إلى config عند بدء التشغيل."""
    zcte = config.setdefault("zcte", {})
    merged = get_merged_base_weights(config)
    zcte["base_weights"] = merged
    return config


def get_dynamic_weights(
    engine_ids: list[str],
    symbol: str,
    timeframe: str,
    regime: str,
    context_multipliers: dict[str, float],
    config: dict,
) -> dict[str, float]:
    """أوزان ديناميكية = base × reliability × context."""
    base = get_merged_base_weights(config)
    weights: dict[str, float] = {}

    for eid in engine_ids:
        b = float(base.get(eid, 0.1))
        r = get_engine_reliability(eid, symbol, timeframe, regime)
        c = float(context_multipliers.get(eid, 1.0))
        weights[eid] = b * r * c

    total = sum(weights.values()) or 1.0
    return {k: round(v / total, 4) for k, v in weights.items()}


def record_engine_attribution(
    engine_votes: list[dict],
    trade_outcome: str,
    profit: float,
    symbol: str,
    timeframe: str,
    regime: str,
    final_action: str,
) -> None:
    """تحديث Reliability بعد إغلاق صفقة."""
    store = _load_store()
    engines = store.setdefault("engines", {})
    contexts = store.setdefault("contexts", {})
    ctx_key = _context_key(symbol, timeframe, regime)
    ctx_bucket = contexts.setdefault(ctx_key, {})

    win = trade_outcome == "WIN" or profit > 0

    for vote in engine_votes or []:
        eid = vote.get("engine_id") or vote.get("source") or vote.get("engine")
        if not eid:
            continue
        action = vote.get("action", "HOLD")
        conf = float(vote.get("calibrated_confidence", vote.get("confidence", 0.5)) or 0.5)

        for bucket in (engines.setdefault(eid, _default_engine_stats()), ctx_bucket.setdefault(eid, _default_engine_stats())):
            bucket["total"] = int(bucket.get("total", 0)) + 1
            bucket["predictions"] = int(bucket.get("predictions", 0)) + 1
            if win and action == final_action and action in ("BUY", "SELL"):
                bucket["wins"] = int(bucket.get("wins", 0)) + 1
                bucket["correct_direction"] = int(bucket.get("correct_direction", 0)) + 1
            elif not win:
                bucket["losses"] = int(bucket.get("losses", 0)) + 1

            if profit > 0:
                bucket["gross_profit"] = float(bucket.get("gross_profit", 0)) + profit
            else:
                bucket["gross_loss"] = float(bucket.get("gross_loss", 0)) + abs(profit)

            rets = bucket.setdefault("returns", [])
            rets.append(profit)
            bucket["returns"] = rets[-200:]

            correct = 1.0 if action == final_action and win else 0.0
            bucket["brier_sum"] = float(bucket.get("brier_sum", 0)) + (conf - correct) ** 2
            bucket["brier_n"] = int(bucket.get("brier_n", 0)) + 1

            if action == "BUY":
                bucket["buy_total"] = int(bucket.get("buy_total", 0)) + 1
                if win and final_action == "BUY":
                    bucket["buy_correct"] = int(bucket.get("buy_correct", 0)) + 1
            elif action == "SELL":
                bucket["sell_total"] = int(bucket.get("sell_total", 0)) + 1
                if win and final_action == "SELL":
                    bucket["sell_correct"] = int(bucket.get("sell_correct", 0)) + 1

            if profit < 0:
                bucket["max_dd_contrib"] = round(
                    min(1.0, float(bucket.get("max_dd_contrib", 0)) + abs(profit) / 500.0),
                    4,
                )

            ttv = vote.get("time_to_validity_bars")
            if ttv is not None:
                ttv_list = bucket.setdefault("time_to_validity", [])
                ttv_list.append(float(ttv))
                bucket["time_to_validity"] = ttv_list[-100:]

    _save_store(store)


def record_skipped_decision(
    evidence: list,
    symbol: str,
    timeframe: str,
    regime: str,
    decision_score: int,
) -> None:
    """تسجيل قرار SKIP/HOLD لتقليل Survivorship Bias."""
    store = _load_store()
    skipped = store.setdefault("skipped_decisions", [])
    skipped.insert(0, {
        "at": datetime.now().isoformat(),
        "symbol": symbol,
        "timeframe": timeframe,
        "regime": regime,
        "decision_score": decision_score,
        "votes": [
            {"engine_id": getattr(e, "engine_id", e.get("engine_id") if isinstance(e, dict) else ""), "action": getattr(e, "action", "")}
            for e in (evidence or [])
        ][:8],
    })
    store["skipped_decisions"] = skipped[:100]
    for e in evidence or []:
        eid = getattr(e, "engine_id", None)
        if not eid:
            continue
        bucket = store.setdefault("engines", {}).setdefault(eid, _default_engine_stats())
        bucket["skipped"] = int(bucket.get("skipped", 0)) + 1
    _save_store(store)


def update_dynamic_base_weights(config: dict, engine_performance: dict[str, float], ema: float = 0.03) -> dict:
    """تحديث أوزان base_weights تدريجياً حسب الأداء."""
    zcte = config.setdefault("zcte", {})
    base = {**DEFAULT_BASE_WEIGHTS, **zcte.get("base_weights", {})}
    for eid, perf in engine_performance.items():
        if eid not in base:
            continue
        delta = (perf - 0.55) * ema
        base[eid] = round(max(0.03, min(0.45, base[eid] + delta)), 4)
    total = sum(base.values()) or 1.0
    zcte["base_weights"] = {k: round(v / total, 4) for k, v in base.items()}
    store = _load_store()
    store["base_weights"] = zcte["base_weights"]
    _save_store(store)
    return zcte["base_weights"]


def get_reliability_report() -> dict:
    store = _load_store()
    report = {
        "engines": {},
        "updated_at": store.get("updated_at"),
        "base_weights": store.get("base_weights") or {},
    }
    for eid, stats in store.get("engines", {}).items():
        ttv = stats.get("time_to_validity") or []
        avg_ttv = round(sum(ttv) / len(ttv), 2) if ttv else None
        report["engines"][eid] = {
            "reliability": compute_reliability_score(stats),
            "total": stats.get("total", 0),
            "skipped": stats.get("skipped", 0),
            "win_rate": round(stats.get("wins", 0) / max(1, stats.get("total", 1)) * 100, 1),
            "profit_factor": round(float(stats.get("gross_profit", 0)) / max(1, abs(float(stats.get("gross_loss", 0)))), 2),
            "buy_f1": round(stats.get("buy_correct", 0) / max(1, stats.get("buy_total", 1)), 3),
            "sell_f1": round(stats.get("sell_correct", 0) / max(1, stats.get("sell_total", 1)), 3),
            "avg_time_to_validity": avg_ttv,
        }
    return report
