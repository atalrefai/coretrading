"""اختبارات ذاكرة الصفقات."""

import warnings

import pytest

from src.trade_memory import TradeMemoryEngine, TradeRecord


@pytest.fixture
def memory(tmp_path):
    return TradeMemoryEngine(db_path=str(tmp_path / "test_memory.db"))


def test_register_and_get_open_trade(memory):
    memory.register_open_trade(
        ticket=1001,
        symbol="XAUUSD",
        signal={"signal": "BUY", "confidence": 8, "reason": "test"},
        entry_price=2350.0,
        sl=2340.0,
        tp1=2370.0,
        session="London",
        market_condition="trending_up",
        indicators_snapshot={"RSI": 55},
    )
    ctx = memory.get_open_trade(1001)
    assert ctx is not None
    assert ctx["signal"] == "BUY"
    assert ctx["market_condition"] == "trending_up"


def test_record_trade_and_stats(memory):
    memory.record_trade(TradeRecord(
        ticket=2001,
        symbol="XAUUSD",
        signal="BUY",
        confidence=8,
        entry_price=2350,
        sl=2340,
        tp=2370,
        close_price=2365,
        profit_pips=15,
        profit_money=50,
        outcome="WIN",
        duration_minutes=60,
        market_context={},
        llm_reason="test",
        indicators_snapshot={"RSI": 60},
        timestamp="2025-06-22T10:00:00",
        session="London",
    ))
    stats = memory.get_performance_stats(10)
    assert stats["total_trades"] == 1
    assert stats["win_rate"] == 100.0
    assert "session_win_rates" in stats


def test_remove_open_trade(memory):
    memory.register_open_trade(
        ticket=3001, symbol="XAUUSD",
        signal={"signal": "SELL", "confidence": 7},
        entry_price=2350, sl=2360, tp1=2330,
    )
    memory.remove_open_trade(3001)
    assert memory.get_open_trade(3001) is None


def test_no_unclosed_sqlite_connections(memory):
    with warnings.catch_warnings():
        warnings.simplefilter("error", ResourceWarning)
        memory.record_trade(TradeRecord(
            ticket=4001,
            symbol="XAUUSD",
            signal="BUY",
            confidence=8,
            entry_price=2350,
            sl=2340,
            tp=2370,
            close_price=2365,
            profit_pips=15,
            profit_money=50,
            outcome="WIN",
            duration_minutes=60,
            market_context={},
            llm_reason="test",
            indicators_snapshot={"RSI": 60},
            timestamp="2025-06-22T10:00:00",
            session="London",
        ))
        memory.get_performance_stats(10)
        memory.format_for_prompt(10)
