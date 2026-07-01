"""اختبارات تتبع توقعات السعر المستقبلي."""

import tempfile
from pathlib import Path

import pandas as pd
import pytest

from src.projection_tracker import ProjectionTracker, compare_candles


def test_compare_candles_bullish_match():
    pred = {"open": 100.0, "high": 101.5, "low": 99.8, "close": 101.2}
    actual = {"open": 100.1, "high": 101.6, "low": 99.9, "close": 101.0}
    result = compare_candles(pred, actual, atr=1.0, tolerance_pct=0.01)
    assert result["direction_match"] is True
    assert result["match_score"] >= 0.5


def test_compare_candles_direction_mismatch():
    pred = {"open": 100.0, "high": 101.0, "low": 99.5, "close": 100.8}
    actual = {"open": 100.0, "high": 100.2, "low": 98.5, "close": 99.0}
    result = compare_candles(pred, actual, atr=1.0, tolerance_pct=0.001)
    assert result["direction_match"] is False
    assert result["won"] is False


def test_record_and_evaluate_prediction():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "proj.json"
        tracker = ProjectionTracker(path=path)

        projection = {
            "enabled": True,
            "current_price": 2000.0,
            "confidence_score": 70,
            "candles": [
                {"open": 2000, "high": 2005, "low": 1998, "close": 2003, "confidence": 70},
                {"open": 2003, "high": 2008, "low": 2001, "close": 2006, "confidence": 65},
                {"open": 2006, "high": 2010, "low": 2004, "close": 2008, "confidence": 60},
            ],
            "chart_data": {
                "timeframe": "H1",
                "separator_label": "2026-01-01 10:00:00",
                "historical": [
                    {"datetime": "2026-01-01 09:00:00", "open": 1995, "high": 1998, "low": 1994, "close": 1997},
                    {"datetime": "2026-01-01 10:00:00", "open": 1997, "high": 2002, "low": 1996, "close": 2000},
                ],
                "projected": [
                    {"datetime": "2026-01-01 11:00:00", "open": 2000, "high": 2005, "low": 1998, "close": 2003, "confidence": 70},
                    {"datetime": "2026-01-01 12:00:00", "open": 2003, "high": 2008, "low": 2001, "close": 2006, "confidence": 65},
                    {"datetime": "2026-01-01 13:00:00", "open": 2006, "high": 2010, "low": 2004, "close": 2008, "confidence": 60},
                ],
            },
            "factors_used": ["test"],
            "prediction_explanation": "test",
        }

        rec = tracker.record_prediction("XAUUSD", "H1", projection)
        assert rec["id"]
        assert rec["version"] == 1

        df = pd.DataFrame(
            [
                {"open": 2000.1, "high": 2005.2, "low": 1998.1, "close": 2003.0, "ATR": 2.0},
            ],
            index=pd.to_datetime(["2026-01-01 11:00:00"]),
        )
        evaluated = tracker.evaluate_pending("XAUUSD", "H1", df)
        assert len(evaluated) == 1
        assert evaluated[0]["evaluated"] is True

        history = tracker.get_history(symbol="XAUUSD")
        assert history["summary"]["total_shown"] >= 1


def test_version_increment_on_refresh():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "proj.json"
        tracker = ProjectionTracker(path=path)
        base = {
            "enabled": True,
            "current_price": 100,
            "confidence_score": 50,
            "candles": [],
            "chart_data": {
                "timeframe": "H1",
                "historical": [{"datetime": "t1", "open": 1, "high": 2, "low": 0.5, "close": 1.5}],
                "projected": [{"datetime": "t2", "open": 1.5, "high": 2, "low": 1.4, "close": 1.8}],
            },
        }
        r1 = tracker.record_prediction("EURUSD", "H1", base)
        r2 = tracker.record_prediction("EURUSD", "H1", base, prediction_type="refresh", force=True)
        assert r1["version"] == 1
        assert r2["version"] == 2


def test_delete_predictions():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "proj.json"
        tracker = ProjectionTracker(path=path)
        base = {
            "enabled": True,
            "current_price": 100,
            "confidence_score": 50,
            "candles": [],
            "chart_data": {
                "timeframe": "H1",
                "historical": [{"datetime": "t1", "open": 1, "high": 2, "low": 0.5, "close": 1.5}],
                "projected": [{"datetime": "t2", "open": 1.5, "high": 2, "low": 1.4, "close": 1.8}],
            },
        }
        r1 = tracker.record_prediction("EURUSD", "H1", base)
        r2 = tracker.record_prediction("GBPUSD", "H1", base)
        result = tracker.delete_predictions([r1["id"]])
        assert result["deleted"] == 1
        history = tracker.get_history()
        assert len(history["predictions"]) == 1
        assert history["predictions"][0]["id"] == r2["id"]


def test_get_history_pagination():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "proj.json"
        tracker = ProjectionTracker(path=path)
        base = {
            "enabled": True,
            "current_price": 100,
            "confidence_score": 50,
            "candles": [],
            "chart_data": {
                "timeframe": "H1",
                "historical": [{"datetime": "t1", "open": 1, "high": 2, "low": 0.5, "close": 1.5}],
                "projected": [{"datetime": "t2", "open": 1.5, "high": 2, "low": 1.4, "close": 1.8}],
            },
        }
        for i in range(5):
            tracker.record_prediction(f"SYM{i}", "H1", base)

        page1 = tracker.get_history(limit=2, offset=0)
        assert len(page1["predictions"]) == 2
        assert page1["pagination"]["total"] == 5
        assert page1["pagination"]["total_pages"] == 3
        assert page1["pagination"]["page"] == 1

        page2 = tracker.get_history(limit=2, offset=2)
        assert len(page2["predictions"]) == 2
        assert page2["pagination"]["page"] == 2

        page3 = tracker.get_history(result="pending")
        assert all(p.get("overall_result") == "pending" for p in page3["predictions"])

        evaluated = tracker.get_history(status="evaluated")
        assert evaluated["pagination"]["total"] == 0


def test_evaluate_all_pending_not_only_active():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "proj.json"
        tracker = ProjectionTracker(path=path)
        base = {
            "enabled": True,
            "current_price": 2000.0,
            "confidence_score": 70,
            "candles": [],
            "chart_data": {
                "timeframe": "H1",
                "separator_label": "2026-01-01 10:00:00",
                "historical": [
                    {"datetime": "2026-01-01 10:00:00", "open": 1997, "high": 2002, "low": 1996, "close": 2000},
                ],
                "projected": [
                    {"datetime": "2026-01-01 11:00:00", "open": 2000, "high": 2005, "low": 1998, "close": 2003, "confidence": 70},
                ],
            },
        }
        r1 = tracker.record_prediction("XAUUSD", "H1", base)
        tracker.record_prediction("XAUUSD", "H1", base, prediction_type="refresh", force=True)

        df = pd.DataFrame(
            [{"open": 2000.1, "high": 2005.2, "low": 1998.1, "close": 2003.0, "ATR": 2.0}],
            index=pd.to_datetime(["2026-01-01 11:00:00"]),
        )
        evaluated = tracker.evaluate_pending("XAUUSD", "H1", df)
        assert len(evaluated) == 1

        history = tracker.get_history(symbol="XAUUSD")
        statuses = {p["id"]: p["status"] for p in history["predictions"]}
        assert statuses[r1["id"]] in ("superseded", "evaluated", "partial")
        assert statuses[r1["id"]] != "pending"


def test_min_record_interval_blocks_rapid_refresh():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "proj.json"
        tracker = ProjectionTracker(path=path, config={"projection_tracker": {"settings": {"min_record_interval_sec": 3600}}})
        base = {
            "enabled": True,
            "current_price": 100,
            "confidence_score": 50,
            "candles": [],
            "chart_data": {
                "timeframe": "H1",
                "historical": [{"datetime": "t1", "open": 1, "high": 2, "low": 0.5, "close": 1.5}],
                "projected": [{"datetime": "t2", "open": 1.5, "high": 2, "low": 1.4, "close": 1.8}],
            },
        }
        r1 = tracker.record_prediction("EURUSD", "H1", base, prediction_type="refresh")
        r2 = tracker.record_prediction("EURUSD", "H1", base, prediction_type="refresh")
        assert r1.get("id")
        assert r2.get("skipped") is True
        assert r2.get("reason") == "min_interval"


def test_delete_all_predictions():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "proj.json"
        tracker = ProjectionTracker(path=path)
        base = {
            "enabled": True,
            "current_price": 100,
            "confidence_score": 50,
            "candles": [],
            "chart_data": {
                "timeframe": "H1",
                "historical": [{"datetime": "t1", "open": 1, "high": 2, "low": 0.5, "close": 1.5}],
                "projected": [{"datetime": "t2", "open": 1.5, "high": 2, "low": 1.4, "close": 1.8}],
            },
        }
        tracker.record_prediction("EURUSD", "H1", base)
        tracker.record_prediction("GBPUSD", "H1", base)
        result = tracker.delete_all_predictions()
        assert result["deleted"] == 2
        assert tracker.get_history()["predictions"] == []
        assert tracker.get_status()["active_keys"] == []
