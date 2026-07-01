"""
conflict_resolver.py — تحويل التعارض إلى Execution Mode بدل إيقاف التداول.
"""

from __future__ import annotations

from src.decision.contracts import ContextSnapshot

EXECUTION_MODES = {
    "FULL": {"min_score": 90, "lot_mult": 1.0},
    "NORMAL": {"min_score": 80, "lot_mult": 0.85},
    "REDUCED": {"min_score": 70, "lot_mult": 0.60},
    "PROBE": {"min_score": 60, "lot_mult": 0.25},
    "WAIT": {"min_score": 60, "lot_mult": 0.0},
    "SKIP": {"min_score": 0, "lot_mult": 0.0},
}


def resolve_execution_mode(
    decision_score: int,
    conflict_index: float,
    action: str,
    ctx: ContextSnapshot,
    config: dict,
) -> tuple[str, float, str]:
    """
    يُرجع (execution_mode, position_size_multiplier, final_action).
  final_action قد يصبح WAIT بدل HOLD عند الحاجة لتأكيد.
    """
    zcte = config.get("zcte", {})
    thresholds = {**EXECUTION_MODES, **zcte.get("execution_modes", {})}

    if ctx.anomaly_pause:
        return "SKIP", 0.0, "HOLD"

    if action not in ("BUY", "SELL"):
        return "SKIP", 0.0, "HOLD"

    mqs_min = int(zcte.get("mqs_skip_threshold", 25))
    if ctx.mqs_score < mqs_min:
        return "SKIP", 0.0, "HOLD"

    full_min = int(thresholds["FULL"].get("min_score", 90))
    normal_min = int(thresholds["NORMAL"].get("min_score", 80))
    reduced_min = int(thresholds["REDUCED"].get("min_score", 70))
    probe_min = int(thresholds["PROBE"].get("min_score", 60))

    if decision_score >= full_min and conflict_index <= 0.45:
        mode, mult = "FULL", float(thresholds["FULL"].get("lot_mult", 1.0))
    elif decision_score >= normal_min:
        mode, mult = "NORMAL", float(thresholds["NORMAL"].get("lot_mult", 0.85))
    elif decision_score >= reduced_min:
        mode, mult = "REDUCED", float(thresholds["REDUCED"].get("lot_mult", 0.60))
    elif decision_score >= probe_min:
        if conflict_index > 0.55:
            mode, mult = "PROBE", float(thresholds["PROBE"].get("lot_mult", 0.25))
        elif zcte.get("execute_wait_band", False):
            # نطاق 60-69 منخفض التعارض: نفّذ probe صغير بدل الانتظار اللانهائي
            mode, mult = "PROBE", float(thresholds["PROBE"].get("lot_mult", 0.25))
        else:
            mode, mult = "WAIT", 0.0
            return mode, mult, "WAIT"
    else:
        return "SKIP", 0.0, "HOLD"

    if conflict_index > 0.65 and mode in ("FULL", "NORMAL"):
        mode = "REDUCED"
        mult = float(thresholds["REDUCED"].get("lot_mult", 0.60))
    elif conflict_index > 0.80 and mode != "SKIP":
        mode = "PROBE"
        mult = min(mult, float(thresholds["PROBE"].get("lot_mult", 0.25)))

    return mode, round(mult, 3), action


def build_conflict_warnings(conflict_index: float, evidence: list) -> list[dict]:
    warnings = []
    if conflict_index > 0.25:
        buy_e = [e.engine_id for e in evidence if e.action == "BUY"]
        sell_e = [e.engine_id for e in evidence if e.action == "SELL"]
        warnings.append({
            "level": "medium" if conflict_index < 0.55 else "info",
            "text": f"تعارض معتدل ({conflict_index:.0%}): صاعد {buy_e} vs هابط {sell_e}",
            "conflict_index": conflict_index,
        })
    return warnings
