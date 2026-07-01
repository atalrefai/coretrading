"""Tests for performance_analytics module."""

from src.performance_analytics import (
    build_performance_report,
    compute_drawdown_stats,
    compute_equity_series,
    compute_summary,
    filter_trades_by_days,
)


def _trade(outcome, profit, ts="2026-06-20T10:00:00", signal="BUY", confidence=75):
    return {
        "outcome": outcome,
        "profit_money": profit,
        "profit_pips": profit / 10,
        "timestamp": ts,
        "signal": signal,
        "confidence": confidence,
        "duration_minutes": 30,
        "session": "London",
        "symbol": "XAUUSD",
    }


def test_compute_summary_basic():
    trades = [
        _trade("WIN", 50, "2026-06-18T10:00:00"),
        _trade("LOSS", -20, "2026-06-19T10:00:00"),
        _trade("WIN", 30, "2026-06-20T10:00:00"),
    ]
    s = compute_summary(trades)
    assert s["total_trades"] == 3
    assert s["wins"] == 2
    assert s["losses"] == 1
    assert s["total_profit"] == 60.0
    assert s["win_rate"] == round(2 / 3 * 100, 1)


def test_equity_and_drawdown():
    trades = [
        _trade("WIN", 100, "2026-06-18T10:00:00"),
        _trade("LOSS", -60, "2026-06-19T10:00:00"),
        _trade("LOSS", -30, "2026-06-20T10:00:00"),
    ]
    series = compute_equity_series(trades)
    assert series[-1]["cumulative"] == 10.0
    dd = compute_drawdown_stats(series)
    assert dd["max_drawdown"] == 90.0
    assert dd["peak_equity"] == 100.0


def test_build_report_includes_projection_and_signal():
    trades = [
        _trade("WIN", 40, "2026-06-28T10:00:00", signal="BUY", confidence=80),
        _trade("LOSS", -15, "2026-06-29T11:00:00", signal="SELL", confidence=70),
    ]
    report = build_performance_report(
        trades,
        days=30,
        lessons="- درس تجريبي",
        projection={"accuracy": 0.65, "total_predictions": 10, "evaluated": 8, "pending": 2, "chart_series": []},
    )
    assert report["summary"]["total_trades"] == 2
    assert "BUY" in report["signal_breakdown"]
    assert report["lessons"] == "- درس تجريبي"
    assert report["projection"]["accuracy"] == 0.65
    assert len(report["confidence_buckets"]) >= 1


def test_filter_by_days():
    trades = [
        _trade("WIN", 10, "2026-01-01T10:00:00"),
        _trade("WIN", 20, "2026-06-28T10:00:00"),
    ]
    filtered = filter_trades_by_days(trades, 7)
    assert len(filtered) == 1
    assert filtered[0]["profit_money"] == 20
