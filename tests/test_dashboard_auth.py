"""اختبارات مصادقة لوحة التحكم."""

import json
from pathlib import Path

import pytest

from src.dashboard_auth import (
    AUTH_STORE,
    change_password,
    ensure_dashboard_user,
    is_dashboard_auth_enabled,
    verify_login,
)


@pytest.fixture
def auth_config(tmp_path, monkeypatch):
    monkeypatch.setattr("src.dashboard_auth.AUTH_STORE", tmp_path / "dashboard_auth.json")
    monkeypatch.setattr("src.dashboard_auth.SECRET_FILE", tmp_path / ".flask_secret")
    return {
        "security": {
            "use_keyring": False,
            "dashboard": {
                "enabled": True,
                "username": "admin",
                "password": "TestPass123!",
            },
        },
    }


def test_dashboard_auth_enabled(auth_config):
    assert is_dashboard_auth_enabled(auth_config) is True


def test_ensure_and_verify_login(auth_config):
    ensure_dashboard_user(auth_config)
    assert verify_login("admin", "TestPass123!")
    assert not verify_login("admin", "wrong")


def test_change_password(auth_config):
    ensure_dashboard_user(auth_config)
    ok, msg = change_password("TestPass123!", "NewSecure99!")
    assert ok is True
    assert verify_login("admin", "NewSecure99!")


def test_logout_clears_session(auth_config):
    from flask import Flask, session

    from src.dashboard_auth import login_user, logout_user

    app = Flask(__name__)
    app.secret_key = "test-secret"
    with app.test_request_context():
        login_user("admin", auth_config)
        assert session.get("authenticated") is True
        logout_user()
        assert not session.get("authenticated")
        assert len(session) == 0


def test_sanitize_config_removes_passwords():
    from src.credentials import sanitize_config_for_save

    cfg = {
        "security": {"use_keyring": True},
        "mt5": {"password": "secret"},
    }
    out = sanitize_config_for_save(cfg)
    assert out["mt5"]["password"] == ""
