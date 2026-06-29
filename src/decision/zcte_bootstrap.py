"""
zcte_bootstrap.py — تحميل أوزان ZCTE المتعلّمة عند بدء التشغيل.
"""

from __future__ import annotations

from loguru import logger


def bootstrap_zcte(config: dict) -> dict:
    """دمج base_weights وإعدادات ZCTE المحفوظة من reliability_store."""
    if not config.get("zcte", {}).get("enabled", False):
        return config

    try:
        from src.decision.reliability_engine import merge_learned_weights_into_config
        config = merge_learned_weights_into_config(config)
        logger.debug("ZCTE bootstrap: تم تحميل الأوزان المتعلّمة")
    except Exception as e:  # noqa: BLE001
        logger.debug(f"ZCTE bootstrap: {e}")

    try:
        from src.decision.zcte_plugins import load_plugins_from_config
        loaded = load_plugins_from_config(config)
        if loaded:
            logger.info(f"ZCTE plugins: {', '.join(loaded)}")
    except Exception as e:  # noqa: BLE001
        logger.debug(f"ZCTE plugins: {e}")

    return config
