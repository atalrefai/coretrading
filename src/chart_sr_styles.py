"""
ألوان وعناوين ثابتة لمستويات الدعم/المقاومة على المخطط — حسب المصدر.
"""

from __future__ import annotations

from typing import Any

SR_SOURCE_DISPLAY_NAMES: dict[str, str] = {
    "market": "سوق",
    "vision": "رؤية",
    "analysis": "تحليل",
}

SR_SOURCE_COLORS: dict[str, dict[str, str]] = {
    "market": {"support": "#14b8a6", "resistance": "#e879f9"},
    "vision": {"support": "#22c55e", "resistance": "#ef4444"},
    "analysis": {"support": "#3b82f6", "resistance": "#f97316"},
}


def sr_label(side: str, source: str, *, touches: int | None = None) -> str:
    """مثال: دعم سوق، مقاومة رؤية (3)، دعم تحليل."""
    src = SR_SOURCE_DISPLAY_NAMES.get(source, source)
    word = "دعم" if side == "support" else "مقاومة"
    label = f"{word} {src}"
    if touches is not None:
        label = f"{label} ({touches})"
    return label


def _side_color(source: str, side: str) -> str:
    src = SR_SOURCE_COLORS.get(source) or SR_SOURCE_COLORS["market"]
    return src.get(side) or src["support"]


def build_sr_overlay(
    side: str,
    price: float,
    source: str,
    *,
    touches: int | None = None,
) -> dict[str, Any]:
    src_name = SR_SOURCE_DISPLAY_NAMES.get(source, source)
    return {
        "type": side,
        "price": float(price),
        "color": _side_color(source, side),
        "label": sr_label(side, source, touches=touches),
        "source": source,
        "source_label": src_name,
    }


def build_sr_overlays(
    sr: dict,
    source: str,
    *,
    max_support: int = 4,
    max_resistance: int = 4,
) -> list[dict[str, Any]]:
    """تحويل نتيجة detect_support_resistance_visual إلى overlays للمخطط."""
    out: list[dict[str, Any]] = []
    for z in (sr.get("support") or [])[:max_support]:
        price = z["price"] if isinstance(z, dict) else float(z)
        touches = z.get("touches") if isinstance(z, dict) else None
        out.append(build_sr_overlay("support", price, source, touches=touches))
    for z in (sr.get("resistance") or [])[:max_resistance]:
        price = z["price"] if isinstance(z, dict) else float(z)
        touches = z.get("touches") if isinstance(z, dict) else None
        out.append(build_sr_overlay("resistance", price, source, touches=touches))
    return out
