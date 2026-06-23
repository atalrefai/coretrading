"""اختبارات محلل الإطارات المتعددة."""

from src.mtf_analyzer import MTFAnalyzer


def test_calculate_confluence_bullish_majority():
    mtf = MTFAnalyzer()
    results = {
        "H4": {"trend": "BULLISH"},
        "H1": {"trend": "BULLISH"},
        "M15": {"trend": "NEUTRAL"},
        "M5": {"trend": "BEARISH"},
    }
    assert mtf._calculate_confluence(results) == 50.0


def test_calculate_confluence_all_neutral():
    mtf = MTFAnalyzer()
    results = {tf: {"trend": "NEUTRAL"} for tf in ("H4", "H1", "M15", "M5")}
    assert mtf._calculate_confluence(results) == 0.0


def test_consensus_buy():
    mtf = MTFAnalyzer()
    results = {
        "H4": {"trend": "BULLISH"},
        "M15": {"macd_signal": "BULLISH"},
    }
    assert mtf._get_consensus(results, 75) == "BUY"


def test_consensus_hold_low_confluence():
    mtf = MTFAnalyzer()
    assert mtf._get_consensus({}, 30) == "HOLD — No Confluence"
