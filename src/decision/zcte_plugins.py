"""
zcte_plugins.py — تحميل خبراء ZCTE ديناميكياً من الإعدادات (بدون تعديل السجل الأساسي).
"""

from __future__ import annotations

import importlib
from typing import Any, Callable, Optional

from loguru import logger

from src.decision.expert_registry import register_expert

ExpertFn = Callable[..., Any]
_LOADED: set[str] = set()


def load_plugins_from_config(config: dict) -> list[str]:
    """
    تحميل plugins من:
      zcte.plugins: [{id, module, function, enabled, label, version}]
    يُرجع قائمة المعرفات المحمّلة.
    """
    zcte = config.get("zcte", {}) or {}
    plugins = zcte.get("plugins") or []
    loaded: list[str] = []

    for spec in plugins:
        if not isinstance(spec, dict):
            continue
        engine_id = str(spec.get("id") or spec.get("engine_id") or "").strip()
        module_path = str(spec.get("module") or "").strip()
        function_name = str(spec.get("function") or spec.get("fn") or "").strip()
        if not engine_id or not module_path or not function_name:
            logger.warning(f"ZCTE plugin: مواصفات ناقصة — {spec}")
            continue
        if spec.get("enabled") is False:
            continue
        if engine_id in _LOADED:
            continue
        try:
            mod = importlib.import_module(module_path)
            fn = getattr(mod, function_name)
            register_expert(
                engine_id,
                fn,
                label=str(spec.get("label") or engine_id),
                version=str(spec.get("version") or "1.0"),
                enabled=True,
            )
            _LOADED.add(engine_id)
            loaded.append(engine_id)
            logger.info(f"ZCTE plugin loaded: {engine_id} ({module_path}.{function_name})")
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"ZCTE plugin فشل {engine_id}: {exc}")

    return loaded


def list_plugin_specs(config: dict) -> list[dict]:
    return list((config.get("zcte") or {}).get("plugins") or [])


def reset_loaded_plugins() -> None:
    """للاختبارات — إزالة plugins المحمّلة ديناميكياً."""
    from src.decision.expert_registry import unregister_expert

    for eid in list(_LOADED):
        unregister_expert(eid)
    _LOADED.clear()
