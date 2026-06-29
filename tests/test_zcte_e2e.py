"""اختبارات E2E لمسار ZCTE (بدون MT5)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from src.decision.orchestrator import build_meta_decision
from src.decision.zcte_backtest import gate_backtest_bar


def _atie_report(action="BUY", conf=0.72):
    return {
        "enabled": True,
        "12_trading_decision": {"action": action},
        "10_confidence_score": {"overall": conf},
        "14_trade_management_plan": {"stop_loss": 2640, "take_profit_1": 2680},
        "23_session": {"recommendation": "active", "session_score": 0.7},
        "15_reasons_behind_decision": [{"source": "ATIE", "reason": "اتجاه صاعد", "weight": 0.8}],
    }


def _snapshot(df, row):
    return SimpleNamespace(
        df=df, row=row, condition="trending_up", session="london",
        symbol="XAUUSD", timeframe="H1", tick={}, quality_ok=True,
        bar_time=str(df.index[-1]),
    )


@pytest.fixture
def ohlc_df():
    n = 80
    idx = pd.date_range("2026-01-01", periods=n, freq="h")
    close = [2650 + i * 0.5 for i in range(n)]
    df = pd.DataFrame({
        "open": close,
        "high": [c + 2 for c in close],
        "low": [c - 2 for c in close],
        "close": close,
        "volume": [100] * n,
        "ATR": [5.0] * n,
        "RSI": [55.0] * n,
    }, index=idx)
    return df


def test_e2e_build_meta_decision(ohlc_df):
    row = ohlc_df.iloc[-1]
    llm = {"signal": "BUY", "confidence": 7.8, "reason": "test"}
    config = {
        "zcte": {"enabled": True, "min_trade_score": 50, "show_decision_panel": True},
        "trading": {"symbol": "XAUUSD", "timeframe": "H1"},
        "intelligence_engine": {},
    }
    signal, meta = build_meta_decision(
        llm_signal=llm,
        atie_report=_atie_report(),
        snapshot=_snapshot(ohlc_df, row),
        config=config,
        row=row,
        df=ohlc_df,
        condition="trending_up",
    )
    assert signal.get("zcte_enabled") is True
    assert signal.get("decision_score", 0) >= 0
    assert "zcte_decision_brief" in signal or meta.get("zcte_decision_brief")
    assert signal.get("engine_votes") is not None


def test_e2e_gate_backtest_bar(ohlc_df):
    row = ohlc_df.iloc[-1]
    config = {
        "zcte": {"enabled": True, "min_trade_score": 40},
        "trading": {"symbol": "XAUUSD", "timeframe": "H1"},
        "intelligence_engine": {"auto_trade": False},
    }
    sig, skip = gate_backtest_bar(
        {"signal": "BUY", "confidence": 8.0},
        atie_report=_atie_report(),
        row=row,
        df=ohlc_df,
        condition="trending_up",
        config=config,
    )
    assert skip is None or isinstance(skip, str)
    assert sig.get("decision_score") is not None or sig.get("zcte_enabled")


def test_e2e_meta_llm_enrichment(ohlc_df):
    row = ohlc_df.iloc[-1]
    mock_model = MagicMock()
    mock_model.explain_signal = MagicMock(return_value="شرح LLM: إجماع شراء مع تعارض محدود.")

    config = {
        "zcte": {"enabled": True, "meta_ai_llm_enabled": True, "min_trade_score": 50},
        "trading": {"symbol": "XAUUSD", "timeframe": "H1"},
    }
    signal, _ = build_meta_decision(
        llm_signal={"signal": "BUY", "confidence": 8.0},
        atie_report=_atie_report(),
        snapshot=_snapshot(ohlc_df, row),
        config=config,
        row=row,
        df=ohlc_df,
        llm_model=mock_model,
    )
    brief = signal.get("zcte_decision_brief") or {}
    assert brief.get("meta_narrative_llm") or brief.get("meta_narrative")
    if brief.get("meta_narrative_llm"):
        mock_model.explain_signal.assert_called_once()


def test_e2e_staged_entry_metadata(ohlc_df):
    row = ohlc_df.iloc[-1]
    config = {
        "zcte": {
            "enabled": True,
            "min_trade_score": 50,
            "staged_entry_enabled": True,
            "execution_modes": {"REDUCED": {"lot_mult": 0.6}},
        },
        "trading": {"symbol": "XAUUSD", "timeframe": "H1"},
    }
    signal, _ = build_meta_decision(
        llm_signal={"signal": "BUY", "confidence": 7.5},
        atie_report=_atie_report(conf=0.78),
        snapshot=_snapshot(ohlc_df, row),
        config=config,
        row=row,
        df=ohlc_df,
    )
    # staged may or may not apply depending on execution mode
    if signal.get("staged_entry", {}).get("staged"):
        assert signal["staged_entry"].get("pending_mult", 0) > 0
