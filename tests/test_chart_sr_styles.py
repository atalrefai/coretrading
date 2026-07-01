"""اختبارات عناوين دعم/مقاومة حسب المصدر."""

import numpy as np
import pandas as pd

from src.chart_sr_styles import build_sr_overlay, build_sr_overlays, sr_label
from src.chart_vision_cv import (
    detect_support_resistance_analysis,
    detect_support_resistance_for_source,
    detect_support_resistance_market,
    detect_support_resistance_visual,
)


def _make_df(n: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    base = 2400.0 + np.cumsum(rng.normal(0.3, 1.5, n))
    idx = pd.date_range("2026-01-01", periods=n, freq="5min")
    return pd.DataFrame({
        "open": base + rng.uniform(-1, 1, n),
        "high": base + rng.uniform(1, 4, n),
        "low": base - rng.uniform(1, 4, n),
        "close": base + rng.uniform(-1, 1, n),
        "tick_volume": rng.integers(100, 400, n),
    }, index=idx)


def test_sr_label_per_source():
    assert sr_label("support", "market") == "دعم سوق"
    assert sr_label("resistance", "vision") == "مقاومة رؤية"
    assert sr_label("support", "analysis", touches=2) == "دعم تحليل (2)"


def test_build_sr_overlay_labels_and_colors():
    sup = build_sr_overlay("support", 2400.0, "market")
    assert sup["label"] == "دعم سوق"
    assert sup["color"] == "#14b8a6"
    assert sup["source_label"] == "سوق"

    res = build_sr_overlay("resistance", 2450.0, "vision", touches=3)
    assert res["label"] == "مقاومة رؤية (3)"
    assert res["color"] == "#ef4444"
    assert res["source_label"] == "رؤية"


def test_build_sr_overlays_from_visual_dict():
    sr = {
        "support": [{"price": 2390.0, "touches": 2, "strength": 0.8}],
        "resistance": [{"price": 2410.0, "touches": 4, "strength": 0.9}],
    }
    overlays = build_sr_overlays(sr, "analysis", max_support=1, max_resistance=1)
    assert len(overlays) == 2
    assert overlays[0]["label"] == "دعم تحليل (2)"
    assert overlays[1]["label"] == "مقاومة تحليل (4)"


def test_sr_sources_use_independent_detectors():
    df = _make_df()
    market = detect_support_resistance_market(df)
    analysis = detect_support_resistance_analysis(df)
    vision = detect_support_resistance_visual(df)
    for sr in (market, analysis, vision):
        assert "support" in sr and "resistance" in sr
        close = float(df["close"].iloc[-1])
        for z in sr["support"]:
            assert z["price"] < close
        for z in sr["resistance"]:
            assert z["price"] > close

    via = detect_support_resistance_for_source(df, "analysis")
    assert via == analysis
    assert detect_support_resistance_for_source(df, "market") == market
    assert detect_support_resistance_for_source(df, "vision") == vision
