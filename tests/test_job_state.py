"""Tests for JobStateStore PID and completion handling."""

import json

from src.job_state import JobStateStore, _default_state


def test_finish_does_not_overwrite_success_with_error(tmp_path, monkeypatch):
    monkeypatch.setattr("src.job_state.JOBS_DIR", tmp_path)
    store = JobStateStore("test_job")
    store.update(running=True, progress=100, result={"ok": True}, finished_at="2026-01-01T00:00:00")
    store.finish(error="false alarm", message="توقف")
    st = store.load()
    assert st["result"] == {"ok": True}
    assert st.get("error") is None


def test_is_running_false_when_result_present(tmp_path, monkeypatch):
    monkeypatch.setattr("src.job_state.JOBS_DIR", tmp_path)
    store = JobStateStore("test_job2")
    store.update(running=True, result={"done": 1}, pid=999999)
    assert store.peek_running() is False
    assert store.is_running() is False
