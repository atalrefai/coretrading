"""
atie_plugins.py — سجل طبقات ATIE القابلة للتوسيع.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

LayerFn = Callable[..., dict[str, Any]]

_REGISTRY: dict[str, dict[str, Any]] = {}


def register_layer(
    name: str,
    fn: LayerFn,
    *,
    label: str = "",
    weight_key: Optional[str] = None,
    enabled: bool = True,
) -> None:
    """تسجيل طبقة تحليلية إضافية."""
    _REGISTRY[name] = {
        "fn": fn,
        "label": label or name,
        "weight_key": weight_key,
        "enabled": enabled,
    }


def list_layers() -> list[dict[str, Any]]:
    return [
        {"name": k, "label": v["label"], "enabled": v["enabled"], "weight_key": v.get("weight_key")}
        for k, v in _REGISTRY.items()
    ]


def run_registered_layers(
    df,
    row,
    config: Optional[dict] = None,
    **kwargs,
) -> dict[str, dict[str, Any]]:
    """تشغيل الطبقات المسجّلة وإرجاع نتائجها."""
    out: dict[str, dict[str, Any]] = {}
    ie_cfg = (config or {}).get("intelligence_engine", {})
    plugins_cfg = ie_cfg.get("plugins", {})

    for name, meta in _REGISTRY.items():
        if not meta.get("enabled", True):
            continue
        if plugins_cfg.get(name, {}).get("enabled") is False:
            continue
        try:
            out[name] = meta["fn"](df=df, row=row, config=config, **kwargs) or {}
        except Exception as exc:  # noqa: BLE001
            out[name] = {"available": False, "error": str(exc)}
    return out


def _register_builtin_layers() -> None:
    from src.atie_session import analyze_session

    register_layer(
        "session",
        analyze_session,
        label="تحليل الجلسة",
        weight_key=None,
        enabled=True,
    )


_register_builtin_layers()
