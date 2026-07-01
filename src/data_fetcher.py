"""
data_fetcher.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
طبقة استخراج البيانات من منصة MetaTrader 5
تتولى: الاتصال، جلب البيانات التاريخية والحية، التحقق من الجودة
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import threading

import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from loguru import logger
from typing import Optional

# قفل مشترك — MT5 لا يتحمّل استدعاءات متزامنة من خيوط متعددة
_mt5_api_lock = threading.Lock()


# ─── خريطة أسماء الإطارات الزمنية ───────────────────────
TIMEFRAME_MAP = {
    "M1":  mt5.TIMEFRAME_M1,
    "M5":  mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1":  mt5.TIMEFRAME_H1,
    "H4":  mt5.TIMEFRAME_H4,
    "D1":  mt5.TIMEFRAME_D1,
    "W1":  mt5.TIMEFRAME_W1,
}

# شموع يوم تداول واحد (24 ساعة) لكل إطار زمني
BARS_PER_DAY = {
    "M1": 1440, "M5": 288, "M15": 96, "M30": 48,
    "H1": 24, "H4": 6, "D1": 1, "W1": 1,
}


def bars_for_days(timeframe: str, days: float = 1.0) -> int:
    """عدد الشموع المطلوبة لتغطية عدد أيام محدد على الإطار الزمني."""
    bpd = BARS_PER_DAY.get(timeframe.upper(), 24)
    return max(1, int(bpd * days))


# قفل مشترك — MT5 لا يتحمّل استدعاءات متزامنة من خيوط متعددة
_mt5_api_lock = threading.Lock()
_mt5_init_lock = threading.Lock()
_mt5_refcount = 0


def _mt5_is_alive() -> bool:
    try:
        return mt5.terminal_info() is not None
    except Exception:
        return False


def _initialize_mt5_core(login: int = 0, password: str = "", server: str = "") -> bool:
    if not mt5.initialize():
        logger.error(f"فشل تهيئة MT5 — كود الخطأ: {mt5.last_error()}")
        return False

    if login:
        authorized = mt5.login(login, password=password, server=server)
        if not authorized:
            logger.error(f"فشل تسجيل الدخول: {mt5.last_error()}")
            mt5.shutdown()
            return False

    info = mt5.terminal_info()
    account = mt5.account_info()
    logger.info(f"✅ MT5 متصل — الإصدار: {mt5.version()}")
    if account:
        logger.info(f"   الحساب: {account.login} | الرصيد: {account.balance:.2f} {account.currency}")
        logger.info(f"   الخادم: {account.server} | الرافعة: 1:{account.leverage}")
    elif info:
        logger.info(f"   الطرفية: {info.name}")
    return True


def ensure_mt5_connected(login: int = 0, password: str = "", server: str = "") -> bool:
    """تأكيد جاهزية MT5 للقراءة — لا يقطع اتصالاً قائماً (آمن للتشغيل المتوازي)."""
    with _mt5_init_lock:
        if _mt5_is_alive():
            return True
        if not _initialize_mt5_core(login, password, server):
            return False
        global _mt5_refcount
        _mt5_refcount = max(_mt5_refcount, 1)
        return True


def initialize_mt5(login: int = 0, password: str = "", server: str = "") -> bool:
    """
    تهيئة الاتصال بمنصة MetaTrader 5.

    Args:
        login:    رقم حساب التداول (0 = الحساب الحالي المفتوح)
        password: كلمة المرور
        server:   اسم الخادم

    Returns:
        True عند نجاح الاتصال، False عند الفشل
    """
    global _mt5_refcount
    with _mt5_init_lock:
        if _mt5_is_alive():
            _mt5_refcount += 1
            return True
        if not _initialize_mt5_core(login, password, server):
            return False
        _mt5_refcount = 1
        return True


def shutdown_mt5(force: bool = False) -> None:
    """إغلاق الاتصال بـ MT5 — يُستخدم force=True لقطع كامل."""
    global _mt5_refcount
    with _mt5_init_lock:
        if force:
            _mt5_refcount = 0
            if _mt5_is_alive():
                mt5.shutdown()
                logger.info("🔌 تم إغلاق الاتصال بـ MT5 (force)")
            return
        if _mt5_refcount > 1:
            _mt5_refcount -= 1
            return
        _mt5_refcount = 0
        if _mt5_is_alive():
            mt5.shutdown()
            logger.info("🔌 تم إغلاق الاتصال بـ MT5")


def fetch_historical_data(
    symbol:    str = "XAUUSD",
    timeframe: str = "H1",
    bars:      int = 10000,
    from_date: Optional[datetime] = None,
) -> pd.DataFrame:
    """
    استخراج البيانات التاريخية (OHLCV) من MT5.

    Args:
        symbol:    رمز الأصل (مثال: XAUUSD, EURUSD)
        timeframe: الإطار الزمني كنص (M1, M5, H1, D1, ...)
        bars:      عدد الشمعات المطلوبة
        from_date: تاريخ البداية (None = من الأحدث للأقدم)

    Returns:
        DataFrame يحتوي على: open, high, low, close, tick_volume, spread
    """
    with _mt5_api_lock:
        tf = TIMEFRAME_MAP.get(timeframe.upper())
        if tf is None:
            raise ValueError(f"إطار زمني غير مدعوم: {timeframe}. الخيارات: {list(TIMEFRAME_MAP.keys())}")

        if not mt5.symbol_select(symbol, True):
            raise ValueError(f"الرمز '{symbol}' غير متاح في MT5 — تحقق من اتصال MT5")

        logger.info(f"📥 جلب {bars} شمعة من {symbol} {timeframe}...")

        if from_date:
            rates = mt5.copy_rates_from(symbol, tf, from_date, bars)
        else:
            rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars)

        if rates is None or len(rates) == 0:
            raise RuntimeError(f"لم يتم استرداد أي بيانات: {mt5.last_error()}")

        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        df.set_index("time", inplace=True)
        df.index.name = "datetime"

        df = df[~df.index.duplicated(keep="last")]
        df.dropna(inplace=True)
        if df.columns.duplicated().any():
            df = df.loc[:, ~df.columns.duplicated(keep="last")]

        logger.info(f"✅ تم جلب {len(df)} شمعة | {df.index[0]} → {df.index[-1]}")
        return df


def fetch_live_tick(symbol: str = "XAUUSD") -> dict:
    """
    جلب أحدث تيك (سعر لحظي) للرمز المحدد.

    Returns:
        dict يحتوي على: bid, ask, last, volume, time
    """
    with _mt5_api_lock:
        tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        raise RuntimeError(f"تعذر جلب التيك لـ {symbol}")

    from src.spread_utils import spread_price_to_points

    price_spread = round(tick.ask - tick.bid, 5)
    return {
        "bid":    tick.bid,
        "ask":    tick.ask,
        "last":   tick.last,
        "volume": tick.volume,
        "time":   datetime.fromtimestamp(tick.time),
        "spread": price_spread,
        "spread_points": spread_price_to_points(price_spread, symbol),
    }


def get_account_info() -> dict:
    """إرجاع معلومات الحساب الحالي."""
    acc = mt5.account_info()
    if acc is None:
        raise RuntimeError("تعذر جلب معلومات الحساب")
    return {
        "login":    acc.login,
        "balance":  acc.balance,
        "equity":   acc.equity,
        "margin":   acc.margin,
        "free_margin": acc.margin_free,
        "profit":   acc.profit,
        "currency": acc.currency,
        "leverage": acc.leverage,
        "server":   acc.server,
    }


def get_open_positions(symbol: Optional[str] = None) -> pd.DataFrame:
    """
    إرجاع الصفقات المفتوحة حالياً.

    Args:
        symbol: فلترة حسب الرمز (None = كل الرموز)
    """
    if symbol:
        positions = mt5.positions_get(symbol=symbol)
    else:
        positions = mt5.positions_get()

    if not positions:
        return pd.DataFrame()

    df = pd.DataFrame([p._asdict() for p in positions])
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df


def validate_data_quality(df: pd.DataFrame, min_bars: int = 200) -> bool:
    """
    التحقق من جودة البيانات قبل التحليل.

    Args:
        df:       DataFrame البيانات
        min_bars: الحد الأدنى من الشمعات المطلوبة

    Returns:
        True إذا كانت البيانات سليمة
    """
    issues = []

    if len(df) < min_bars:
        issues.append(f"عدد الشمعات {len(df)} أقل من الحد الأدنى {min_bars}")

    null_pct = df.isnull().sum().sum() / (len(df) * len(df.columns)) * 100
    if null_pct > 1:
        issues.append(f"نسبة القيم الفارغة {null_pct:.1f}% تتجاوز 1%")

    if (df["high"] < df["low"]).any():
        issues.append("توجد شمعات بـ high أصغر من low (بيانات تالفة)")

    if (df["close"] <= 0).any():
        issues.append("توجد أسعار سالبة أو صفرية")

    if issues:
        for issue in issues:
            logger.warning(f"⚠️ مشكلة في جودة البيانات: {issue}")
        return False

    logger.info(f"✅ جودة البيانات: سليمة ({len(df)} شمعة)")
    return True
