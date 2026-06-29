"""Tests for backtest metadata."""

from datetime import datetime

import pandas as pd

from src.backtest_meta import build_run_meta, enrich_report_with_meta


def test_build_run_meta_fields():
    idx = pd.date_range("2024-06-01", periods=100, freq="h")
    df = pd.DataFrame({"close": range(100)}, index=idx)
    indices = list(range(50, 90, 5))
    started = datetime(2024, 6, 1, 10, 30)
    finished = datetime(2024, 6, 1, 10, 45)
    meta = build_run_meta(
        run_started=started,
        run_finished=finished,
        df=df,
        indices=indices,
        diagnostics={"bars_total": 100, "sample_points": len(indices)},
        symbol="XAUUSD",
        timeframe="H1",
        step=5,
        engine="llm",
    )
    assert meta["sample_size"] == len(indices)
    assert meta["period_start"] is not None
    assert meta["run_finished_display"] == "10:45"
    assert meta["duration_sec"] == 900


def test_enrich_report_with_meta():
    meta = {"run_started_at": "2024-01-01T10:00:00", "sample_size": 12}
    out = enrich_report_with_meta({"backtest_type": "llm"}, meta)
    assert out["run_meta"]["sample_size"] == 12
    assert out["sample_size"] == 12
