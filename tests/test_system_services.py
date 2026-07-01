"""اختبارات شريط حالة الخدمات الخلفية."""

from unittest.mock import MagicMock, patch


def test_get_runtime_services_structure():
    from src.web_app import _get_runtime_services

    with patch("src.web_app._state", {
        "mt5_connected": True,
        "config": {
            "mt5": {"auto_connect": True},
            "news_intelligence": {"enabled": True, "auto_start": True},
            "intelligence_engine": {"enabled": True, "auto_continuous_analysis": False},
            "ml_engine": {"enabled": True, "auto_retrain": True, "drift": {}},
            "chart_vision_engine": {"backtest_schedule": {"enabled": False}},
        },
    }), patch("src.web_app._has_mt5_password", return_value=True), patch(
        "src.web_app.get_live_feed",
        return_value=MagicMock(is_running=lambda: True),
    ), patch("src.web_app._news_job") as news_job:
        news_job.get_status.return_value = {"scheduler_active": True}
        data = _get_runtime_services()

    assert "services" in data
    assert isinstance(data["services"], list)
    assert len(data["services"]) >= 5
    assert "healthy" in data
    assert "stopped_count" in data
    ids = {s["id"] for s in data["services"]}
    assert "mt5" in ids
    assert "news" in ids


def test_restart_unknown_service():
    from src.web_app import _restart_runtime_service

    ok, msg = _restart_runtime_service("unknown_service_xyz")
    assert ok is False
    assert "غير معروفة" in msg
