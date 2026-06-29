"""
mtf_tiebreaker.py — كسر التعارض عبر إطار زمني أعلى.
"""

from __future__ import annotations

from typing import Any, Optional


def mtf_direction(mtf_data: Optional[dict]) -> tuple[str, float]:
    """اتجاه MTF وثقة 0–1."""
    if not mtf_data:
        return "HOLD", 0.0
    action = mtf_data.get("recommended_action") or mtf_data.get("consensus_action") or "HOLD"
    conf = float(mtf_data.get("confluence_score", 0) or 0) / 100.0
    if action not in ("BUY", "SELL"):
        trends = mtf_data.get("timeframes") or {}
        bull = bear = 0
        for tf_info in trends.values():
            if isinstance(tf_info, dict):
                t = str(tf_info.get("trend", "")).upper()
                if "BULL" in t or t == "BUY":
                    bull += 1
                elif "BEAR" in t or t == "SELL":
                    bear += 1
        if bull > bear:
            action = "BUY"
            conf = max(conf, bull / max(1, bull + bear))
        elif bear > bull:
            action = "SELL"
            conf = max(conf, bear / max(1, bull + bear))
        else:
            action = "HOLD"
    return action, min(1.0, conf)


def apply_mtf_tiebreaker(
    fused_probs: dict[str, float],
    conflict_index: float,
    mtf_data: Optional[dict],
    config: dict,
) -> dict[str, float]:
    """عند تعارض عالٍ، دفع الاحتمال نحو اتجاه MTF."""
    zcte = config.get("zcte", {})
    threshold = float(zcte.get("mtf_tiebreaker_conflict", 0.45))
    if conflict_index < threshold or not mtf_data:
        return fused_probs

    mtf_act, mtf_conf = mtf_direction(mtf_data)
    if mtf_act not in ("BUY", "SELL") or mtf_conf < 0.5:
        return fused_probs

    out = dict(fused_probs)
    boost = 0.08 * mtf_conf * conflict_index
    out[mtf_act] = min(0.95, out.get(mtf_act, 0) + boost)
    other = "SELL" if mtf_act == "BUY" else "BUY"
    out[other] = max(0.02, out.get(other, 0) - boost * 0.5)
    total = sum(out.values()) or 1.0
    return {k: v / total for k, v in out.items()}
