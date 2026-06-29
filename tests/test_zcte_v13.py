"""اختبارات ZCTE v1.3 — isotonic + plugins."""

import pytest

from src.decision.calibration_store import append_calibration_sample, calibrate_with_store
from src.decision.zcte_isotonic import calibrate_isotonic, record_sample
from src.decision.zcte_plugins import load_plugins_from_config, reset_loaded_plugins


@pytest.fixture
def cal_store(tmp_path, monkeypatch):
    path = tmp_path / "cal.json"
    monkeypatch.setattr("src.decision.calibration_store.CALIBRATION_PATH", path)
    monkeypatch.setattr("src.decision.zcte_isotonic._models", {})
    return path


def test_isotonic_calibration_applies(cal_store):
    for conf, outcome in [(0.3, 0), (0.4, 0), (0.5, 1), (0.6, 1), (0.7, 1)] * 8:
        record_sample("ml", conf, outcome)
    val, meta = calibrate_isotonic("ml", 0.65, min_samples=30)
    assert meta["applied"] is True
    assert 0.0 <= val <= 1.0


def test_calibrate_with_store_isotonic_mode(cal_store):
    for i in range(35):
        append_calibration_sample("analyze", 0.4 + (i % 5) * 0.05, 1.0 if i % 2 == 0 else 0.0)
    cfg = {"zcte": {"calibration_mode": "auto", "isotonic_min_samples": 30}}
    out = calibrate_with_store("analyze", 0.7, cfg)
    assert 0.0 <= out <= 1.0


def test_load_plugin_from_config():
    reset_loaded_plugins()
    cfg = {
        "zcte": {
            "plugins": [{
                "id": "session_bias",
                "module": "src.decision.plugins.session_bias_expert",
                "function": "session_bias_expert",
                "enabled": True,
                "label": "Session Bias",
            }],
        },
    }
    loaded = load_plugins_from_config(cfg)
    assert "session_bias" in loaded
    from src.decision.expert_registry import list_experts
    ids = [e["id"] for e in list_experts()]
    assert "session_bias" in ids
    reset_loaded_plugins()


def test_session_bias_expert_runs():
    from src.decision.contracts import DecisionContext
    from src.decision.plugins.session_bias_expert import session_bias_expert

    ctx = DecisionContext(
        llm_signal={"signal": "BUY"},
        atie_report={"23_session": {"recommendation": "active", "session_score": 0.7}},
        config={"zcte": {}},
    )
    ev = session_bias_expert(ctx)
    assert ev.engine_id == "session_bias"
    assert ev.action in ("BUY", "SELL", "HOLD")
