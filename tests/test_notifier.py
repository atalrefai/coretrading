"""اختبارات الإشعارات."""

from src.notifier import TradingNotifier


def test_telegram_test_missing_credentials():
    n = TradingNotifier({"telegram_token": "", "telegram_chat_id": ""})
    result = n.test_telegram()
    assert result["ok"] is False
    assert "telegram_token" in result["error"]
