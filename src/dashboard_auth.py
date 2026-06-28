"""
dashboard_auth.py — مصادقة لوحة التحكم (جلسة Flask + تجزئة كلمات المرور).
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from flask import Request, session
from loguru import logger
from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).parent.parent
AUTH_STORE = ROOT / "data" / "dashboard_auth.json"
SECRET_FILE = ROOT / "data" / ".flask_secret"


def _security_cfg(config: dict) -> dict:
    return config.get("security", {}).get("dashboard", {})


def is_dashboard_auth_enabled(config: dict) -> bool:
    sec = config.get("security", {})
    dash = sec.get("dashboard", {})
    if "enabled" in dash:
        return bool(dash.get("enabled"))
    return bool(sec.get("dashboard_auth_enabled", True))


def get_flask_secret_key(config: dict) -> str:
    """مفتاح جلسة Flask — يُحفظ محلياً في data/.flask_secret."""
    dash = _security_cfg(config)
    if dash.get("secret_key"):
        return str(dash["secret_key"])
    if SECRET_FILE.exists():
        return SECRET_FILE.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    SECRET_FILE.write_text(key, encoding="utf-8")
    logger.info("تم إنشاء مفتاح جلسة Flask جديد (data/.flask_secret)")
    return key


def _load_auth_store() -> dict:
    if not AUTH_STORE.exists():
        return {}
    try:
        return json.loads(AUTH_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save_auth_store(data: dict) -> None:
    AUTH_STORE.parent.mkdir(parents=True, exist_ok=True)
    AUTH_STORE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def ensure_dashboard_user(config: dict) -> Optional[str]:
    """
    إنشاء مستخدم لوحة التحكم عند أول تشغيل.
    Returns: كلمة المرور الأولية إن وُلّدت تلقائياً (للعرض في السجل مرة واحدة).
    """
    if not is_dashboard_auth_enabled(config):
        return None

    store = _load_auth_store()
    if store.get("password_hash"):
        return None

    dash = _security_cfg(config)
    username = str(dash.get("username", "admin"))
    initial = dash.get("password") or config.get("security", {}).get("dashboard_password")

    generated = None
    if not initial:
        initial = secrets.token_urlsafe(12)
        generated = initial
        logger.warning(
            f"لوحة التحكم: لم تُحدد كلمة مرور — كلمة مرور مؤقتة: {initial}\n"
            "غيّرها فوراً من الإعدادات أو عبر POST /api/auth/change-password"
        )

    store = {
        "username": username,
        "password_hash": generate_password_hash(str(initial)),
        "created_at": datetime.now().isoformat(),
        "must_change_password": bool(generated),
    }
    _save_auth_store(store)
    return generated


def verify_login(username: str, password: str) -> bool:
    store = _load_auth_store()
    if not store.get("password_hash"):
        return False
    if username != store.get("username"):
        return False
    return check_password_hash(store["password_hash"], password)


def change_password(current_password: str, new_password: str) -> tuple[bool, str]:
    store = _load_auth_store()
    if not store.get("password_hash"):
        return False, "لم يُعدّ المستخدم بعد"
    if not check_password_hash(store["password_hash"], current_password):
        return False, "كلمة المرور الحالية غير صحيحة"
    if len(new_password) < 8:
        return False, "كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل"
    store["password_hash"] = generate_password_hash(new_password)
    store["must_change_password"] = False
    store["updated_at"] = datetime.now().isoformat()
    _save_auth_store(store)
    return True, "تم تغيير كلمة المرور"


def login_user(username: str, config: dict) -> None:
    dash = _security_cfg(config)
    hours = int(dash.get("session_hours", 24))
    session.permanent = True
    session["authenticated"] = True
    session["username"] = username
    session["expires_at"] = (datetime.now() + timedelta(hours=hours)).isoformat()


def logout_user() -> None:
    session.clear()
    session.modified = True


def is_authenticated(config: dict) -> bool:
    if not is_dashboard_auth_enabled(config):
        return True
    if not session.get("authenticated"):
        return False
    exp = session.get("expires_at")
    if exp:
        try:
            if datetime.now() > datetime.fromisoformat(exp):
                logout_user()
                return False
        except ValueError:
            pass
    return True


def auth_status(config: dict) -> dict:
    store = _load_auth_store()
    return {
        "enabled": is_dashboard_auth_enabled(config),
        "authenticated": is_authenticated(config),
        "username": session.get("username") if is_authenticated(config) else None,
        "must_change_password": store.get("must_change_password", False),
    }


# مسارات معفاة من المصادقة
AUTH_EXEMPT_PREFIXES = (
    "/static/",
    "/login",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/status",
)


def is_exempt_path(path: str) -> bool:
    return any(path.startswith(p) for p in AUTH_EXEMPT_PREFIXES)


def check_request_auth(request: Request, config: dict) -> bool:
    if not is_dashboard_auth_enabled(config):
        return True
    if is_exempt_path(request.path):
        return True
    if is_authenticated(config):
        return True
    api_key = config.get("security", {}).get("dashboard", {}).get("api_key")
    if api_key and request.headers.get("X-API-Key") == api_key:
        return True
    return False
