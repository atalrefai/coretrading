"""
vision_rl_bridge.py — ربط نتائج Chart Vision بالمعرفة التكيفية وتلميحات RL.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from loguru import logger

ROOT = Path(__file__).parent.parent
VISION_METRICS_PATH = ROOT / "data" / "vision_rl_metrics.json"
_lock = threading.RLock()


def _fusion_vision_weight(config: Optional[dict]) -> float:
    cfg = config or {}
    fusion = cfg.get("signal_fusion", {})
    dec = cfg.get("decision_engine", {})
    weights = (
        fusion.get("engine_weights")
        or dec.get("engine_weights")
        or fusion.get("weights")
        or dec.get("weights")
        or {}
    )
    return float(weights.get("vision", 0.08))


def compute_rl_vision_hint(backtest: dict, config: Optional[dict] = None) -> dict:
    """
    تلميح لضبط وزن vision في الدمج بناءً على Win Rate.
    لا يُطبّق تلقائياً — للعرض أو التكامل اليدوي.
    """
    base = _fusion_vision_weight(config)
    if not backtest or not backtest.get("enabled"):
        return {"enabled": False, "current_weight": base, "suggested_weight": base}

    samples = int(backtest.get("samples", 0))
    win_rate = float(backtest.get("win_rate", 0))
    suggested = base

    if samples >= 20:
        if win_rate >= 0.58:
            suggested = min(0.15, base + 0.02)
        elif win_rate < 0.42:
            suggested = max(0.04, base - 0.03)
        elif win_rate < 0.48:
            suggested = max(0.05, base - 0.015)

    return {
        "enabled": True,
        "samples": samples,
        "win_rate": round(win_rate, 3),
        "current_weight": round(base, 3),
        "suggested_weight": round(suggested, 3),
        "action": (
            "increase" if suggested > base + 0.005
            else "decrease" if suggested < base - 0.005
            else "hold"
        ),
        "note": "عدّل signal_fusion.engine_weights.vision يدوياً أو عبر config",
    }


def sync_vision_backtest_to_knowledge(
    backtest: dict,
    config: Optional[dict] = None,
) -> dict:
    """
    حفظ ملخص backtest في adaptive_knowledge وملف metrics للـ RL.
    """
    if not backtest or not backtest.get("enabled"):
        return {"synced": False, "reason": "no_backtest"}

    rl_hint = compute_rl_vision_hint(backtest, config)
    snapshot = {
        "ran_at": backtest.get("ran_at") or datetime.now().isoformat(),
        "samples": backtest.get("samples", 0),
        "win_rate": backtest.get("win_rate", 0),
        "by_signal": backtest.get("by_signal", {}),
        "by_regime": backtest.get("by_regime", {}),
        "calibration": backtest.get("calibration", {}),
        "rl_hint": rl_hint,
    }

    ak_result: dict[str, Any] = {"synced": False}
    try:
        ie = (config or {}).get("intelligence_engine", {})
        from src.adaptive_knowledge import AdaptiveKnowledgeStore

        ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
        with ak._lock:
            ak._data.setdefault("vision_performance", [])
            history = ak._data["vision_performance"]
            history.append(snapshot)
            ak._data["vision_performance"] = history[-30:]
            ak._data.setdefault("stats", {})["vision_last_sync"] = snapshot["ran_at"]
            ak._save()
        ak_result = {"synced": True, "history_count": len(ak._data.get("vision_performance", []))}
    except Exception as e:
        logger.debug(f"vision → adaptive_knowledge: {e}")
        ak_result = {"synced": False, "error": str(e)}

    metrics_result = _persist_metrics(snapshot)
    return {"adaptive_knowledge": ak_result, "metrics_file": metrics_result, "rl_hint": rl_hint}


def _persist_metrics(snapshot: dict) -> dict:
    with _lock:
        try:
            VISION_METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
            existing: dict = {}
            if VISION_METRICS_PATH.is_file():
                try:
                    with open(VISION_METRICS_PATH, "r", encoding="utf-8") as f:
                        existing = json.load(f)
                except (json.JSONDecodeError, OSError):
                    pass
            history = existing.get("history", [])
            history.append(snapshot)
            payload = {
                "version": 1,
                "last_update": datetime.now().isoformat(),
                "latest": snapshot,
                "history": history[-50:],
            }
            with open(VISION_METRICS_PATH, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            return {"saved": True, "path": str(VISION_METRICS_PATH)}
        except OSError as e:
            logger.debug(f"vision metrics save: {e}")
            return {"saved": False, "error": str(e)}


def get_vision_rl_metrics() -> Optional[dict]:
    if not VISION_METRICS_PATH.is_file():
        return None
    try:
        with open(VISION_METRICS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None
