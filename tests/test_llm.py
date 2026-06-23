"""اختبارات محلل الإشارات (بدون تحميل نموذج)."""

from src.trading_llm import EnhancedSignalParser


class TestParseSignal:
    """اختبار محلل الإشارات بدون تحميل GGUF."""

    def _parse(self, text: str) -> dict:
        return EnhancedSignalParser()._parse_response(text)

    def test_parse_buy_signal(self):
        text = "SIGNAL: BUY\nCONFIDENCE: 8\nSTOP_LOSS: 2330.50\nTAKE_PROFIT: 2380.00\nREASON: زخم صاعد"
        result = self._parse(text)
        assert result["signal"] == "BUY"
        assert result["confidence"] == 8
        assert result["stop_loss"] == 2330.50
        assert result["take_profit"] == 2380.00

    def test_parse_sell_signal(self):
        text = "SIGNAL: SELL\nCONFIDENCE: 7\nREASON: ذروة شراء"
        result = self._parse(text)
        assert result["signal"] == "SELL"
        assert result["confidence"] == 7

    def test_parse_hold_default(self):
        result = self._parse("لا توجد إشارة واضحة")
        assert result["signal"] == "HOLD"
        assert result["confidence"] == 0
