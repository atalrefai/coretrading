"""اختبارات مسار التحليل (AnalysisJob) بدون MT5."""

import json
from unittest.mock import patch

import pytest

from src.analysis_pipeline import (
    AnalysisJob,
    LAST_ANALYZE_PATH,
    STAGES,
    _repair_analyze_workflow_snapshot,
    _save_last_analyze,
)
from src.signal_presenter import build_signal_display


def test_analysis_job_initial_state(tmp_path, monkeypatch):
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", tmp_path / "missing.json")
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


def test_get_status_while_running_keeps_last_display(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    path.write_text(
        json.dumps({
            "signal": {"signal": "SELL", "confidence": 7},
            "atie_report": {"enabled": True, "1_executive_summary": {"action": "SELL"}},
            "explainable_tree": {"enabled": True},
            "stages": [{"id": "complete", "status": "done"}],
        }),
        encoding="utf-8",
    )
    job = AnalysisJob()
    job.state["running"] = True
    job.state["signal"] = None
    job.state["atie_report"] = None
    job.state["stages"] = [{"id": "fetch", "status": "active", "label": "جلب البيانات"}]
    st = job.get_status()
    assert st["signal"]["signal"] == "SELL"
    assert st["atie_report"]["enabled"] is True
    assert st["explainable_tree"]["enabled"] is True
    assert st["stages"][0]["id"] == "fetch"
    assert st["stages"][0]["status"] == "active"


def test_get_status_idle_restores_workflow_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    saved_stages = [{"id": "complete", "label": "اكتمال", "status": "done"}]
    path.write_text(
        json.dumps({
            "signal": {"signal": "HOLD"},
            "atie_stages": saved_stages,
            "atie_progress": 100,
            "current_atie_stage": "complete",
            "current_atie_stage_label": "اكتمال",
        }),
        encoding="utf-8",
    )
    job = AnalysisJob()
    job.state["signal"] = {"signal": "HOLD"}
    job.state["atie_stages"] = []
    st = job.get_status()
    assert st["atie_stages"] == saved_stages
    assert st["atie_progress"] == 100
    assert st["current_atie_stage"] == "complete"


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


def test_save_last_analyze_persists_workflow_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    state = {
        "signal": {"signal": "BUY"},
        "stages": [{"id": "complete", "status": "done"}],
        "atie_stages": [{"id": "layer_candle", "status": "done"}],
        "progress": 100,
        "atie_progress": 88,
        "current_stage": "complete",
        "current_atie_stage": "decision",
        "current_stage_label": "اكتمال",
        "current_atie_stage_label": "اتخاذ القرار",
        "chart_overlays": [{"type": "signal", "price": 2400.0}],
    }
    _save_last_analyze(state)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["stages"][0]["id"] == "complete"
    assert saved["atie_stages"][0]["id"] == "layer_candle"
    assert saved["atie_progress"] == 88
    assert saved["current_atie_stage_label"] == "اتخاذ القرار"
    assert saved["chart_overlays"][0]["type"] == "signal"


def test_repair_atie_workflow_snapshot_fills_learning_and_complete():
    st = {
        "atie_report": {
            "enabled": True,
            "1_executive_summary": {"headline": "قرار ATIE: HOLD"},
            "16_learning_updates": {"message": "تم تحديث المعرفة"},
        },
        "atie_stages": [
            {"id": "decision", "status": "done", "detail": "قرار: HOLD"},
            {"id": "learning", "status": "pending", "detail": "حفظ المعرفة من التحليل"},
            {"id": "complete", "status": "pending", "detail": "تقرير ATIE جاهز"},
        ],
    }
    from src.analysis_pipeline import _repair_atie_workflow_snapshot

    _repair_atie_workflow_snapshot(st)
    by_id = {s["id"]: s for s in st["atie_stages"]}
    assert by_id["learning"]["status"] == "done"
    assert by_id["learning"]["detail"] == "تم تحديث المعرفة"
    assert by_id["complete"]["status"] == "done"
    assert "HOLD" in by_id["complete"]["detail"]


def test_repair_analyze_workflow_snapshot_fills_post_inference_stages():
  stages = [
      {"id": s[0], "label": s[1], "status": "pending", "detail": ""}
      for s in STAGES
  ]
  for s in stages:
      if s["id"] in {
          "connect", "fetch", "indicators", "extract", "understand",
          "intelligence", "prompt", "inference",
      }:
          s["status"] = "done"
  st = {
      "running": False,
      "signal": {"signal": "BUY", "confidence": 8},
      "stages": stages,
      "completed_at": "2026-06-29T12:00:00",
      "progress": 72,
  }
  _repair_analyze_workflow_snapshot(st)
  by_id = {s["id"]: s for s in st["stages"]}
  assert by_id["conclude"]["status"] == "done"
  assert by_id["knowledge"]["status"] == "done"
  assert by_id["complete"]["status"] == "done"
  assert st["progress"] == 100
  assert st["current_stage"] == "complete"


def test_repair_analyze_workflow_from_saved_without_stages(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    path.write_text(
        json.dumps({
            "signal": {"signal": "HOLD", "confidence": 5},
            "atie_report": {"enabled": True, "1_executive_summary": {"headline": "HOLD"}},
            "atie_stages": [{"id": "decision", "status": "done"}],
            "mode": "parallel",
            "completed_at": "2026-06-29T07:14:18",
        }),
        encoding="utf-8",
    )
    job = AnalysisJob()
    st = job.get_status()
    assert len(st.get("stages") or []) == len(STAGES)
    by_id = {s["id"]: s for s in st["stages"]}
    assert by_id["conclude"]["status"] == "done"
    assert by_id["knowledge"]["status"] == "done"
    assert by_id["complete"]["status"] == "done"


def test_save_last_analyze_seals_missing_post_stages(tmp_path, monkeypatch):
    path = tmp_path / "last_analyze.json"
    monkeypatch.setattr("src.analysis_pipeline.LAST_ANALYZE_PATH", path)
    stages = [
        {
            "id": s[0], "label": s[1],
            "status": "done" if s[0] in {"connect", "inference", "conclude", "knowledge"} else "pending",
            "detail": "",
        }
        for s in STAGES
    ]
    state = {
        "signal": {"signal": "SELL", "confidence": 7},
        "stages": stages,
        "mode": "parallel",
        "completed_at": "2026-06-29T12:00:00",
    }
    _save_last_analyze(state)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert "stages" in saved
    by_id = {s["id"]: s for s in saved["stages"]}
    assert by_id["complete"]["status"] == "done"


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
