"""اختبارات إكمال ZCTE v1.2."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.decision.meta_ai_layer import build_meta_narrative, enrich_brief_with_meta
from src.decision.reliability_engine import (
    get_merged_base_weights,
    merge_learned_weights_into_config,
    record_engine_attribution,
)
from src.decision.staged_entry import complete_staged_entry, get_pending_entries, register_staged_entry
from src.decision.zcte_monte_carlo import simulate_decision_scores
from src.decision.zcte_wait import check_and_trigger_wait_reanalysis, save_wait_state
from src.decision.zcte_walk_forward import analyze_walk_forward_windows


@pytest.fixture
def reliability_store(tmp_path, monkeypatch):
    store = tmp_path / "reliability_store.json"
    monkeypatch.setattr("src.decision.reliability_engine.RELIABILITY_PATH", store)
    return store


@pytest.fixture
def staged_store(tmp_path, monkeypatch):
    path = tmp_path / "staged.json"
    monkeypatch.setattr("src.decision.staged_entry.STAGED_PATH", path)
    return path


@pytest.fixture
def wait_store(tmp_path, monkeypatch):
    path = tmp_path / "wait.json"
    monkeypatch.setattr("src.decision.zcte_wait.WAIT_STATE_PATH", path)
    return path


def test_merge_learned_base_weights(reliability_store):
    learned = {"analyze": 0.35, "atie": 0.30, "ml": 0.10, "rl": 0.05, "vision": 0.08, "indicators": 0.07, "quant": 0.03, "news": 0.02}
    reliability_store.write_text(
        json.dumps({"engines": {}, "base_weights": learned}),
        encoding="utf-8",
    )
    cfg = {"zcte": {"enabled": True, "base_weights": {"analyze": 0.20}}}
    merged = get_merged_base_weights(cfg)
    assert merged["analyze"] == pytest.approx(0.35, abs=0.01)
    assert abs(sum(merged.values()) - 1.0) < 0.02


def test_bootstrap_merges_into_config(reliability_store):
    reliability_store.write_text(
        json.dumps({"engines": {}, "base_weights": {"analyze": 0.40, "atie": 0.25, "ml": 0.10, "rl": 0.05, "vision": 0.08, "indicators": 0.07, "quant": 0.03, "news": 0.02}}),
        encoding="utf-8",
    )
    cfg = merge_learned_weights_into_config({"zcte": {"base_weights": {}}})
    assert cfg["zcte"]["base_weights"]["analyze"] >= 0.35


def test_record_engine_attribution_buy_sell_counters(reliability_store):
    record_engine_attribution(
        [{"engine_id": "ml", "action": "BUY", "confidence": 0.7}],
        "WIN", 10.0, "XAUUSD", "H1", "trending", "BUY",
    )
    from src.decision.reliability_engine import _load_store
    store = _load_store()
    stats = store["engines"]["ml"]
    assert stats["buy_total"] == 1
    assert stats["buy_correct"] == 1


def test_staged_entry_register_and_complete(staged_store):
    register_staged_entry(12345, "BUY", 0.5, 2650.0, 2640.0, 2670.0, "XAUUSD", 72, first_volume=0.1, immediate_mult=0.5)
    pending = get_pending_entries("XAUUSD")
    assert len(pending) == 1
    assert pending[0]["ticket"] == 12345
    complete_staged_entry(12345)
    assert get_pending_entries("XAUUSD") == []


def test_wait_reanalysis_trigger(wait_store):
    save_wait_state("BUY", "XAUUSD", "H1", "2026-01-01T10:00:00", 65)
    triggered = []
    check_and_trigger_wait_reanalysis(
        {"last_candle_time": "2026-01-01T11:00:00"},
        {"zcte": {"enabled": True, "wait_reanalysis_enabled": True}, "trading": {"symbol": "XAUUSD", "timeframe": "H1"}},
        lambda p: triggered.append(p),
    )
    assert len(triggered) == 1
    assert triggered[0]["reason"] == "zcte_wait_confirm"


def test_meta_narrative():
    brief = {
        "display_action": "BUY",
        "decision_score": 72,
        "execution_mode": "NORMAL",
        "conflict_index": 0.2,
        "supporters": [{"engine_label": "ATIE"}],
        "rationale": ["إجماع معتدل"],
    }
    text = build_meta_narrative(brief)
    assert "BUY" in text
    enriched = enrich_brief_with_meta(brief)
    assert enriched.get("meta_narrative")
    assert enriched.get("meta_recommendation")


def test_monte_carlo_and_walk_forward():
    mc = simulate_decision_scores({"decision_score": 70, "conflict_index": 0.25}, n=100)
    assert mc["p50"] >= 0
    wf = analyze_walk_forward_windows(
        [{"pnl": 10}, {"pnl": -5}, {"pnl": 8}] * 10,
        window_size=10,
    )
    assert wf["enabled"] is True
