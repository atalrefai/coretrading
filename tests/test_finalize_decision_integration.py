"""اختبار تكامل finalize_decision مع المستويات الديناميكية وشجرة التفسير."""

from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from src.decision_engine import finalize_decision


def _snapshot():
    df = pd.DataFrame({"close": [2350.0] * 60, "ATR": [10.0] * 60, "high": [2355.0] * 60, "low": [2345.0] * 60})
    row = df.iloc[-1]
    return SimpleNamespace(
        df=df, row=row, symbol="XAUUSD", condition="trending_up",
        session="london", bar_time="2026-01-01T12:00:00", tick=None,
        quality_ok=True,
    )


@patch("src.decision_engine._save_decision_memory")
def test_finalize_decision_includes_levels_and_tree(_mock_save):
    llm = {"signal": "BUY", "confidence": 8, "reason": "test"}
    config = {
        "decision_engine": {
            "dynamic_levels_enabled": True,
            "calibration_enabled": False,
            "stability_enabled": False,
            "mqs_hold_threshold": 0,
        },
        "risk": {},
    }
    signal, meta = finalize_decision(
        llm_signal=llm,
        atie_report=None,
        snapshot=_snapshot(),
        config=config,
    )
    assert signal["signal"] == "BUY"
    assert signal.get("stop_loss") is not None
    assert meta.get("explainable_tree", {}).get("enabled") is True
    assert "explainable_tree" in meta
