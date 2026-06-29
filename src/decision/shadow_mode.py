"""
shadow_mode.py — تشغيل ZCTE بجانب المسار القديم للمقارنة.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).parent.parent.parent
SHADOW_LOG = ROOT / "data" / "zcte_shadow_log.jsonl"


def run_shadow_comparison(
    *,
    llm_signal: dict,
    atie_report: Optional[dict],
    snapshot: Any,
    config: dict,
    legacy_signal: dict,
    zcte_signal: dict,
    **kwargs,
) -> dict:
    """تسجيل مقارنة بين المسارين."""
    if not config.get("zcte", {}).get("shadow_mode", False):
        return {"enabled": False}

    entry = {
        "at": datetime.now().isoformat(),
        "legacy": {"signal": legacy_signal.get("signal"), "confidence": legacy_signal.get("confidence")},
        "zcte": {
            "signal": zcte_signal.get("signal"),
            "confidence": zcte_signal.get("confidence"),
            "decision_score": zcte_signal.get("decision_score"),
            "execution_mode": zcte_signal.get("execution_mode"),
            "conflict_index": zcte_signal.get("conflict_index"),
        },
        "agreement": legacy_signal.get("signal") == zcte_signal.get("signal"),
    }
    try:
        SHADOW_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(SHADOW_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return entry


def get_shadow_stats(limit: int = 100) -> dict:
    if not SHADOW_LOG.exists():
        return {"total": 0, "agreement_rate": 0}
    lines = SHADOW_LOG.read_text(encoding="utf-8").strip().splitlines()[-limit:]
    total = len(lines)
    agree = 0
    for line in lines:
        try:
            if json.loads(line).get("agreement"):
                agree += 1
        except json.JSONDecodeError:
            pass
    return {
        "total": total,
        "agreement_rate": round(agree / total * 100, 1) if total else 0,
        "disagreements": total - agree,
    }
