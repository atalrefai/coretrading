"""
credentials.py — تخزين آمن لكلمات مرور MT5 عبر Windows Credential Manager
"""

from loguru import logger

SERVICE_NAME = "MT5_Trading_Bot"
USERNAME = "mt5_password"


def has_mt5_password(config_password: str = "", use_keyring: bool = True) -> bool:
    """هل توجد كلمة مرور محفوظة (config أو keyring)؟"""
    if config_password:
        return True
    if use_keyring:
        try:
            import keyring
            return bool(keyring.get_password(SERVICE_NAME, USERNAME))
        except Exception:
            pass
    return False


def get_mt5_password(config_password: str = "", use_keyring: bool = True) -> str:
    """استرجاع كلمة المرور — config أولاً ثم keyring."""
    if config_password:
        return config_password
    if use_keyring:
        try:
            import keyring
            stored = keyring.get_password(SERVICE_NAME, USERNAME)
            if stored:
                return stored
        except Exception as e:
            logger.debug(f"keyring unavailable: {e}")
    return ""


def set_mt5_password(password: str) -> bool:
    """تخزين كلمة المرور في keyring."""
    try:
        import keyring
        keyring.set_password(SERVICE_NAME, USERNAME, password)
        return True
    except Exception as e:
        logger.warning(f"فشل تخزين keyring: {e}")
        return False


def clear_mt5_password() -> bool:
    try:
        import keyring
        keyring.delete_password(SERVICE_NAME, USERNAME)
        return True
    except Exception:
        return False
