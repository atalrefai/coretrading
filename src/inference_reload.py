"""
inference_reload.py — إعادة تحميل نماذج الاستدلال بعد التدريب أو عند تشغيل البوت.
"""

from __future__ import annotations

from typing import Any

from loguru import logger


def reload_all_inference_engines(config: dict) -> dict[str, Any]:
    """تحميل أحدث أوزان ML + Vision CNN في الذاكرة."""
    results: dict[str, Any] = {}

    if config.get("ml_engine", {}).get("enabled", True):
        try:
            from src.ml_predictor import MLPredictorEngine
            eng = MLPredictorEngine.get(config)
            eng.load_models(force=True)
            st = eng.get_status()
            results["ml"] = {
                "loaded": st.get("loaded"),
                "sklearn": st.get("sklearn_models", []),
                "deep": st.get("deep_models", []),
            }
            logger.info("♻️ أُعيد تحميل نماذج ML للاستدلال")
        except Exception as exc:  # noqa: BLE001
            results["ml"] = {"error": str(exc)}
            logger.debug(f"ML reload: {exc}")

    if config.get("chart_vision_engine", {}).get("enabled", True):
        try:
            from src.chart_vision_engine import ChartVisionEngine
            vis = ChartVisionEngine.get(config)
            cnn_ok = vis.reload_cnn_weights()
            results["vision_cnn"] = {"reloaded": cnn_ok, "use_cnn": vis.use_cnn}
            if cnn_ok:
                logger.info("♻️ أُعيد تحميل أوزان Vision CNN")
        except Exception as exc:  # noqa: BLE001
            results["vision_cnn"] = {"error": str(exc)}
            logger.debug(f"Vision CNN reload: {exc}")

    return results
