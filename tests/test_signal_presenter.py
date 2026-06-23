"""اختبارات عرض الإشارة."""

from src.signal_presenter import build_signal_display


def test_hold_display_arabic():
    signal = {
        "signal": "HOLD",
        "confidence": 50,
        "reason": "London session is ongoing. Wait for clearer signals.",
        "invalidation": "Price action must change.",
        "trade_type": "position",
        "timeframe_confluence": ["M15", "H1", "H4"],
    }
    d = build_signal_display(signal, "ranging", "London")
    assert d["signal_ar"] == "انتظار (لا تداول)"
    assert d["confidence_10"] == 5.0
    assert any(c["id"] == "reason" for c in d["cards"])
    assert "London" in d["summary"] or "انتظار" in d["summary"]
