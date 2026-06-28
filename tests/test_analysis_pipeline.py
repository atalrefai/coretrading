"""اختبارات مسار التحليل (AnalysisJob) بدون MT5."""

import json
from unittest.mock import patch

import pytest

from src.analysis_pipeline import AnalysisJob, LAST_ANALYZE_PATH, _save_last_analyze
from src.signal_presenter import build_signal_display


def test_analysis_job_initial_state():
    job = AnalysisJob()
    st = job.get_status()
    assert st["running"] is False
    assert st["explainable_tree"] is None
    assert st["market_quality"] is None
    assert st["confidence_breakdown"] is None


def test_get_status_merges_explain_tree_from_saved(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    tree = {"enabled": True, "nodes": [{"id": "root"}], "summary_lines": ["اختبار"]}
    path.write_text(
        json.dumps({"signal": {"signal": "BUY"}, "explainable_tree": tree}, ensure_ascii=False),
        encoding="utf-8",
    )
    job = AnalysisJob()
    job.state["signal"] = {"signal": "BUY", "confidence": 7}
    job.state["running"] = False
    st = job.get_status()
    assert st["explainable_tree"] == tree


def test_get_status_while_running_skips_saved_merge(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    path.write_text(
        json.dumps({"signal": {"signal": "SELL"}, "explainable_tree": {"enabled": True}}),
        encoding="utf-8",
    )
    job = AnalysisJob()
    job.state["running"] = True
    job.state["signal"] = None
    st = job.get_status()
    assert st.get("signal") is None
    assert st.get("explainable_tree") is None


def test_save_last_analyze_persists_decision_fields(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    tree = {"enabled": True, "headline": "BUY"}
    state = {
        "signal": {"signal": "BUY", "confidence": 8},
        "decision_meta": {"explainable_tree": tree},
        "market_quality": {"score": 70},
        "explainable_tree": tree,
        "confidence_breakdown": {"probabilities": {"BUY": 0.7}},
    }
    _save_last_analyze(state)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["explainable_tree"] == tree
    assert saved["market_quality"]["score"] == 70


def test_signal_display_shows_dynamic_levels():
    signal = {
        "signal": "BUY",
        "confidence": 8,
        "adjusted_confidence": 7.5,
        "stop_loss": 2340.0,
        "take_profit": 2370.0,
        "dynamic_levels": {
            "enabled": True,
            "risk_reward": 2.0,
            "sl_multiplier": 1.5,
            "tp_multiplier": 3.0,
            "method": "atr_adaptive",
        },
    }
    d = build_signal_display(signal, "trending_up", "London")
    labels = [m["label"] for m in d["meta"]]
    assert "SL/TP ديناميكي" in labels
    assert "نسبة المخاطرة/العائد" in labels
    assert d["confidence_10"] == 7.5
    assert any(l["label"] == "وقف الخسارة (SL)" for l in d["levels"])


@patch("src.decision_engine._save_decision_memory")
def test_finalize_decision_path_mock_snapshot(_mock_mem):
    """تكامل خفيف: finalize_decision يُنتج شجرة تفسير ومستويات."""
    from types import SimpleNamespace

    import pandas as pd

    from src.decision_engine import finalize_decision

    df = pd.DataFrame({"close": [2350.0] * 60, "ATR": [10.0] * 60})
    row = df.iloc[-1]
    snapshot = SimpleNamespace(
        df=df, row=row, condition="trending_up", bar_time="2026-01-01",
        tick=None, quality_ok=True,
    )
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
        llm_signal={"signal": "BUY", "confidence": 8, "reason": "test"},
        atie_report=None,
        snapshot=snapshot,
        config=config,
    )
    assert signal.get("dynamic_levels", {}).get("enabled")
    assert meta.get("explainable_tree", {}).get("enabled")
