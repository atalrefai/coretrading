"""
zcte_walk_forward.py — تحليل Walk-Forward مبسط لأداء ZCTE.
"""

from __future__ import annotations

from typing import Any


def analyze_walk_forward_windows(
    trades: list[dict],
    window_size: int = 20,
) -> dict[str, Any]:
    """
    يقسّم الصفقات لنوافذ ويحسب استقرار الأداء.
    """
    if not trades or len(trades) < window_size:
        return {"enabled": False, "reason": "عيّنة غير كافية"}

    windows = []
    for i in range(0, len(trades) - window_size + 1, max(1, window_size // 2)):
        chunk = trades[i: i + window_size]
        wins = sum(1 for t in chunk if float(t.get("pnl", t.get("profit", 0)) or 0) > 0)
        wr = wins / len(chunk)
        pnl = sum(float(t.get("pnl", t.get("profit", 0)) or 0) for t in chunk)
        windows.append({"start": i, "win_rate": round(wr * 100, 1), "pnl": round(pnl, 2)})

    wrs = [w["win_rate"] for w in windows]
    stable = max(wrs) - min(wrs) < 25 if wrs else False

    return {
        "enabled": True,
        "windows": len(windows),
        "window_size": window_size,
        "avg_win_rate": round(sum(wrs) / len(wrs), 1) if wrs else 0,
        "stable": stable,
        "details": windows[-6:],
    }
