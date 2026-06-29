"""Tests for BacktestJobHub terminal vs thread routing."""

from src.backtest_job_hub import BacktestJobHub


def test_hub_routes_to_terminal_when_enabled():
    hub = BacktestJobHub()
    config = {"workers": {"separate_terminals": True}}
    assert hub._terminal_mode(config) is True


def test_hub_routes_to_thread_when_disabled():
    hub = BacktestJobHub()
    config = {"workers": {"separate_terminals": False}}
    assert hub._terminal_mode(config) is False


def test_combined_status_includes_all_engines():
    hub = BacktestJobHub()
    st = hub.combined_status({"workers": {"separate_terminals": False}})
    assert "llm_job" in st
    assert "ml_job" in st
    assert "atie_job" in st
    assert st["execution_mode"] == "thread"
