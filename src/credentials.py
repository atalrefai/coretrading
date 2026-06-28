"""
credentials.py — تخزين آمن لكلمات مرور MT5 عبر Windows Credential Manager
"""

from pathlib import Path

from loguru import logger

ROOT = Path(__file__).parent.parent
SERVICE_NAME = "MT5_Trading_Bot"
USERNAME = "mt5_password"


def has_mt5_password(config_password: str = "", use_keyring: bool = True) -> bool:
    """هل توجد كلمة مرور محفوظة (keyring أو config)؟"""
    if use_keyring:
        try:
            import keyring
            if keyring.get_password(SERVICE_NAME, USERNAME):
                return True
        except Exception:
            pass
    if config_password:
        return True
    return False


def get_mt5_password(config_password: str = "", use_keyring: bool = True) -> str:
    """استرجاع كلمة المرور — keyring أولاً عند التفعيل، ثم config."""
    if use_keyring:
        try:
            import keyring
            stored = keyring.get_password(SERVICE_NAME, USERNAME)
            if stored:
                return stored
        except Exception as e:
            logger.debug(f"keyring unavailable: {e}")
    if config_password:
        return config_password
    return ""


def migrate_mt5_password_to_keyring(config: dict, config_path: str) -> bool:
    """
    نقل كلمة مرور MT5 من config.yaml إلى keyring وحذفها من الملف.
    Returns: True إذا تمت الهجرة.
    """
    if not config.get("security", {}).get("use_keyring", True):
        return False

    mt5 = config.get("mt5", {})
    pwd = str(mt5.get("password", "") or "").strip()
    if not pwd:
        return False

    if set_mt5_password(pwd):
        mt5["password"] = ""
        cfg_path = Path(config_path)
        if not cfg_path.is_absolute():
            cfg_path = ROOT / config_path
        try:
            import yaml
            with open(cfg_path, "w", encoding="utf-8") as f:
                yaml.dump(config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
            logger.info("تم نقل كلمة مرور MT5 إلى keyring وحذفها من config.yaml")
            return True
        except OSError as e:
            logger.error(f"فشل تحديث config بعد keyring: {e}")
    return False


def set_mt5_password(password: str) -> bool:
    """تخزين كلمة المرور في keyring."""
    try:
        import keyring
        keyring.set_password(SERVICE_NAME, USERNAME, password)
        return True
    except Exception as e:
        logger.warning(f"فشل تخزين keyring: {e}")
        return False


def sanitize_config_for_save(config: dict) -> dict:
    """نسخة للحفظ — بدون كلمات مرور حساسة عند تفعيل keyring."""
    import copy
    out = copy.deepcopy(config)
    if out.get("security", {}).get("use_keyring", True):
        mt5 = out.get("mt5", {})
        if mt5.get("password"):
            mt5["password"] = ""
        sec = out.setdefault("security", {})
        dash = sec.setdefault("dashboard", {})
        if dash.get("password"):
            dash["password"] = ""
        if sec.get("dashboard_password"):
            sec["dashboard_password"] = ""
    return out


def clear_mt5_password() -> bool:
    try:
        import keyring
        keyring.delete_password(SERVICE_NAME, USERNAME)
        return True
    except Exception:
        return False
