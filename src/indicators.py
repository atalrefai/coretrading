"""
indicators.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
محرك المؤشرات الفنية
يحسب جميع المؤشرات التي تُغذّي نموذج LLM لاتخاذ قرار التداول
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import pandas as pd
import numpy as np
from typing import Optional
from loguru import logger


def add_technical_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    إضافة جميع المؤشرات الفنية إلى DataFrame البيانات.

    المؤشرات المضافة:
        - المتوسطات المتحركة: EMA 9/21/50 | SMA 200
        - الزخم: RSI 14
        - الاتجاه: MACD (12/26/9)
        - التذبذب: Bollinger Bands (20, 2σ) | ATR 14
        - الحجم: Volume Ratio
        - Price Action: حجم الجسم، الظلال
        - الاتجاه العام: Trend flag

    Args:
        df: DataFrame يحتوي على أعمدة open/high/low/close/tick_volume

    Returns:
        DataFrame مع إضافة أعمدة المؤشرات، مع حذف صفوف NaN
    """
    df = dedupe_columns(df.copy())

    # ─── 1. المتوسطات المتحركة ─────────────────────────────
    df["EMA_9"]   = df["close"].ewm(span=9,   adjust=False).mean()
    df["EMA_21"]  = df["close"].ewm(span=21,  adjust=False).mean()
    df["EMA_50"]  = df["close"].ewm(span=50,  adjust=False).mean()
    df["SMA_200"] = df["close"].rolling(200).mean()

    # ─── 2. RSI (Relative Strength Index) ─────────────────
    delta  = df["close"].diff()
    gain   = delta.clip(lower=0).rolling(14).mean()
    loss   = (-delta.clip(upper=0)).rolling(14).mean()
    rs     = gain / loss.replace(0, np.nan)
    df["RSI"] = 100 - (100 / (1 + rs))

    # ─── 3. MACD ──────────────────────────────────────────
    ema12 = df["close"].ewm(span=12, adjust=False).mean()
    ema26 = df["close"].ewm(span=26, adjust=False).mean()
    df["MACD"]        = ema12 - ema26
    df["MACD_Signal"] = df["MACD"].ewm(span=9, adjust=False).mean()
    df["MACD_Hist"]   = df["MACD"] - df["MACD_Signal"]

    # ─── 4. Bollinger Bands ───────────────────────────────
    sma20 = df["close"].rolling(20).mean()
    std20 = df["close"].rolling(20).std()
    df["BB_Middle"] = sma20
    df["BB_Upper"] = sma20 + 2 * std20
    df["BB_Lower"] = sma20 - 2 * std20
    df["BB_Width"] = (df["BB_Upper"] - df["BB_Lower"]) / sma20
    bb_range = (df["BB_Upper"] - df["BB_Lower"]).replace(0, np.nan)
    df["BB_Pos"] = (df["close"] - df["BB_Lower"]) / bb_range

    # ─── 5. ATR (Average True Range) ──────────────────────
    high_low   = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift()).abs()
    low_close  = (df["low"]  - df["close"].shift()).abs()
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    df["ATR"]  = true_range.rolling(14).mean()

    # ─── 6. Stochastic Oscillator ─────────────────────────
    low14  = df["low"].rolling(14).min()
    high14 = df["high"].rolling(14).max()
    denom  = (high14 - low14).replace(0, np.nan)
    df["Stoch_K"] = 100 * (df["close"] - low14) / denom
    df["Stoch_D"] = df["Stoch_K"].rolling(3).mean()

    # ─── 7. حجم التداول النسبي ────────────────────────────
    vol_ma = df["tick_volume"].rolling(20).mean().replace(0, np.nan)
    df["Volume_Ratio"] = df["tick_volume"] / vol_ma

    # ─── 8. Price Action ──────────────────────────────────
    atr_safe = df["ATR"].replace(0, np.nan)
    df["Body_Size"]    = (df["close"] - df["open"]).abs() / atr_safe
    df["Upper_Shadow"] = (df["high"] - df[["open","close"]].max(axis=1)) / atr_safe
    df["Lower_Shadow"] = (df[["open","close"]].min(axis=1) - df["low"]) / atr_safe
    df["Is_Bullish"]   = (df["close"] >= df["open"]).astype(int)

    # ─── 9. مؤشر الاتجاه ──────────────────────────────────
    df["Trend"] = np.where(
        df["EMA_9"] > df["EMA_21"],  1,   # صاعد
        np.where(
            df["EMA_9"] < df["EMA_21"], -1,  # هابط
            0                                # محايد
        )
    )

    # ─── 10. مستويات الدعم والمقاومة (بسيطة) ───────────────
    df["Resistance"] = df["high"].rolling(20).max()
    df["Support"]    = df["low"].rolling(20).min()
    total_range      = (df["Resistance"] - df["Support"]).replace(0, np.nan)
    df["Price_Position"] = (df["close"] - df["Support"]) / total_range

    # ─── 11. ADX (قوة الاتجاه) ─────────────────────────────
    plus_dm  = df["high"].diff().clip(lower=0)
    minus_dm = (-df["low"].diff()).clip(lower=0)
    tr14     = true_range.rolling(14).mean()
    plus_di  = 100 * (plus_dm.rolling(14).mean() / tr14.replace(0, np.nan))
    minus_di = 100 * (minus_dm.rolling(14).mean() / tr14.replace(0, np.nan))
    dx       = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    df["ADX"] = dx.rolling(14).mean()

    # ─── 12. CCI ───────────────────────────────────────────
    tp = (df["high"] + df["low"] + df["close"]) / 3
    sma_tp = tp.rolling(20).mean()
    mad = tp.rolling(20).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True)
    df["CCI"] = (tp - sma_tp) / (0.015 * mad.replace(0, np.nan))

    # ─── 13. MFI (تدفق الأموال) ────────────────────────────
    raw_mf = tp * df["tick_volume"]
    pos_mf = raw_mf.where(tp > tp.shift(1), 0).rolling(14).sum()
    neg_mf = raw_mf.where(tp < tp.shift(1), 0).rolling(14).sum()
    mfi_ratio = pos_mf / neg_mf.replace(0, np.nan)
    df["MFI"] = 100 - (100 / (1 + mfi_ratio))

    # ─── 14. OBV ───────────────────────────────────────────
    direction = np.where(df["close"] > df["close"].shift(1), 1,
                np.where(df["close"] < df["close"].shift(1), -1, 0))
    df["OBV"] = (direction * df["tick_volume"]).cumsum()
    obv_ma = df["OBV"].rolling(20).mean().replace(0, np.nan)
    df["OBV_Norm"] = df["OBV"] / obv_ma

    # ─── 15. زخم وتذبذب ────────────────────────────────────
    df["Momentum"] = df["close"].pct_change(10) * 100
    df["Volatility"] = df["close"].pct_change().rolling(20).std() * 100

    # ─── 16. تدفق السيولة ──────────────────────────────────
    price_chg = df["close"].diff()
    vol_norm  = df["tick_volume"] / df["tick_volume"].rolling(20).mean().replace(0, np.nan)
    df["Liquidity_Flow"] = (np.sign(price_chg) * vol_norm).rolling(5).mean()

    # ─── 17. قوة الاتجاه ───────────────────────────────────
    ema_spread = (df["EMA_9"] - df["EMA_21"]) / atr_safe
    df["Trend_Strength"] = ema_spread.clip(-3, 3) / 3

    # ─── حذف الصفوف ذات القيم الفارغة ─────────────────────
    before = len(df)
    df.dropna(inplace=True)
    logger.debug(f"المؤشرات محسوبة: {len(df)} صف (حُذف {before - len(df)} بسبب NaN)")

    return df


def create_training_labels(
    df:                pd.DataFrame,
    future_bars:       int   = 10,
    profit_threshold:  float = 0.002,
) -> pd.DataFrame:
    """
    إنشاء Labels للتدريب بناءً على الحركة المستقبلية.

    Labels:
         1 = BUY  (سيرتفع أكثر من threshold)
        -1 = SELL (سيهبط أكثر من threshold)
         0 = HOLD (حركة ضعيفة أو غير محددة)

    Args:
        df:                DataFrame مع المؤشرات
        future_bars:       عدد الشمعات للأمام لحساب النتيجة
        profit_threshold:  الحد الأدنى للحركة كنسبة مئوية (0.002 = 0.2%)
    """
    df = df.copy()
    future_return = df["close"].shift(-future_bars) / df["close"] - 1

    df["Label"] = np.where(
        future_return >  profit_threshold,  1,
        np.where(
            future_return < -profit_threshold, -1,
            0
        )
    )

    label_counts = df["Label"].value_counts()
    logger.info(
        f"Labels: BUY={label_counts.get(1,0)} | "
        f"SELL={label_counts.get(-1,0)} | "
        f"HOLD={label_counts.get(0,0)}"
    )
    return df


def dedupe_columns(df: pd.DataFrame) -> pd.DataFrame:
    """إزالة أعمدة مكررة — تسبب Series عند الوصول عبر row[col]."""
    if df is None or not hasattr(df, "columns"):
        return df
    if df.columns.duplicated().any():
        return df.loc[:, ~df.columns.duplicated(keep="last")].copy()
    return df


def column_series(df: pd.DataFrame, key: str) -> pd.Series:
    """عمود واحد كـ Series حتى مع أسماء أعمدة مكررة."""
    if df is None or key not in df.columns:
        return pd.Series(dtype=float)
    col = df[key]
    if isinstance(col, pd.DataFrame):
        return col.iloc[:, -1]
    return col


def row_scalar(row: pd.Series, key: str, default: float = 0.0) -> float:
    """قيمة عددية واحدة من صف DataFrame (آمن مع أعمدة مكررة)."""
    try:
        val = row[key]
    except (KeyError, TypeError):
        return default
    if isinstance(val, pd.Series):
        val = val.iloc[-1]
    try:
        if pd.isna(val):
            return default
    except (TypeError, ValueError):
        return default
    return float(val)


def row_scalar_bool(row: pd.Series, key: str, default: bool = False) -> bool:
    return bool(row_scalar(row, key, default=1.0 if default else 0.0))


def get_market_condition(df: pd.DataFrame, row: pd.Series | None = None) -> str:
    """
    تصنيف الحالة العامة للسوق بناءً على آخر شمعة مغلقة (أو row مُمرَّر).

    Returns:
        "trending_up" | "trending_down" | "ranging" | "volatile"
    """
    df = dedupe_columns(df)
    if row is None:
        row = get_closed_candle_row(df)

    atr_idx = df.index.get_loc(row.name) if row.name in df.index else len(df) - 2
    atr_slice = df["ATR"].iloc[: atr_idx + 1]
    atr_ma = float(atr_slice.rolling(50).mean().iloc[-1])
    if row_scalar(row, "ATR") > atr_ma * 1.5:
        return "volatile"

    ema9, ema21, ema50 = row_scalar(row, "EMA_9"), row_scalar(row, "EMA_21"), row_scalar(row, "EMA_50")
    if ema9 > ema21 > ema50:
        return "trending_up"
    if ema9 < ema21 < ema50:
        return "trending_down"
    return "ranging"


# ─── مؤشرات متقدمة (دليل الترقيات) ───────────────────────

def detect_candle_patterns(df: pd.DataFrame) -> list:
    """كشف أنماط الشموع الأساسية."""
    if len(df) < 3:
        return []
    patterns = []
    c, p = df.iloc[-1], df.iloc[-2]

    c_close, c_open = row_scalar(c, "close"), row_scalar(c, "open")
    p_open, p_close = row_scalar(p, "open"), row_scalar(p, "close")
    if c_close > p_open and c_open < p_close:
        patterns.append("Bullish Engulfing")
    if c_close < p_open and c_open > p_close:
        patterns.append("Bearish Engulfing")

    c_high, c_low = row_scalar(c, "high"), row_scalar(c, "low")
    body = abs(c_close - c_open)
    lower_wick = min(c_open, c_close) - c_low
    if body > 0 and lower_wick > body * 2:
        patterns.append("Hammer/Pin Bar Bullish")

    upper_wick = c_high - max(c_open, c_close)
    if body > 0 and upper_wick > body * 2:
        patterns.append("Shooting Star Bearish")

    rng = c_high - c_low
    if rng > 0 and body < rng * 0.1:
        patterns.append("Doji — Indecision")

    return patterns


def find_support_resistance(df: pd.DataFrame, lookback: int = 50) -> dict:
    """إيجاد مناطق الدعم والمقاومة من Swing High/Low."""
    highs, lows = [], []
    n = min(lookback, len(df) - 3)
    for i in range(2, n):
        idx = -i
        h = df["high"].iloc[idx]
        if (h > df["high"].iloc[idx + 1] and h > df["high"].iloc[idx - 1] and
                h > df["high"].iloc[idx + 2] and h > df["high"].iloc[idx - 2]):
            highs.append(float(h))
        lo = df["low"].iloc[idx]
        if lo < df["low"].iloc[idx + 1] and lo < df["low"].iloc[idx - 1]:
            lows.append(float(lo))

    return {
        "resistance": sorted(highs, reverse=True)[:3],
        "support": sorted(lows)[:3],
    }


def calculate_vwap(df: pd.DataFrame) -> pd.Series:
    """VWAP — السعر المرجّح بالحجم."""
    typical = (df["high"] + df["low"] + df["close"]) / 3
    vol = df["tick_volume"].replace(0, np.nan)
    return (typical * df["tick_volume"]).cumsum() / vol.cumsum()


def calculate_ichimoku(df: pd.DataFrame) -> dict:
    """مؤشر إيشيموكو."""
    tenkan = (df["high"].rolling(9).max() + df["low"].rolling(9).min()) / 2
    kijun = (df["high"].rolling(26).max() + df["low"].rolling(26).min()) / 2
    senkou_a = ((tenkan + kijun) / 2).shift(26)
    senkou_b = ((df["high"].rolling(52).max() + df["low"].rolling(52).min()) / 2).shift(26)
    cloud = "BULLISH"
    if len(senkou_a.dropna()) and len(senkou_b.dropna()):
        cloud = "BULLISH" if senkou_a.iloc[-1] > senkou_b.iloc[-1] else "BEARISH"
    return {
        "tenkan": tenkan.iloc[-1] if len(tenkan.dropna()) else None,
        "kijun": kijun.iloc[-1] if len(kijun.dropna()) else None,
        "cloud_signal": cloud,
    }


def calculate_fibonacci_levels(high: float, low: float) -> dict:
    """مستويات فيبوناتشي للارتداد."""
    diff = high - low
    return {
        "0.0": high,
        "0.236": high - diff * 0.236,
        "0.382": high - diff * 0.382,
        "0.500": high - diff * 0.500,
        "0.618": high - diff * 0.618,
        "0.786": high - diff * 0.786,
        "1.0": low,
    }


def detect_rsi_divergence(price: pd.Series, rsi: pd.Series, lookback: int = 14) -> str:
    """كشف تباين RSI باستخدام مقارنة نصفين من النافذة."""
    if isinstance(price, pd.DataFrame):
        price = price.iloc[:, -1]
    if isinstance(rsi, pd.DataFrame):
        rsi = rsi.iloc[:, -1]
    if len(price) < lookback + 1:
        return "None"

    p = price.iloc[-lookback:]
    r = rsi.iloc[-lookback:]
    half = max(3, lookback // 2)
    p_a, p_b = p.iloc[:half], p.iloc[half:]
    r_a, r_b = r.iloc[:half], r.iloc[half:]

    low_a, low_b = float(p_a.min()), float(p_b.min())
    high_a, high_b = float(p_a.max()), float(p_b.max())
    rsi_low_a = float(r_a.iloc[p_a.values.argmin()])
    rsi_low_b = float(r_b.iloc[p_b.values.argmin()])
    rsi_high_a = float(r_a.iloc[p_a.values.argmax()])
    rsi_high_b = float(r_b.iloc[p_b.values.argmax()])

    if low_b < low_a and rsi_low_b > rsi_low_a:
        return "Bullish Divergence"
    if high_b > high_a and rsi_high_b < rsi_high_a:
        return "Bearish Divergence"

    if float(p.iloc[-1]) < float(p.iloc[0]) and float(r.iloc[-1]) > float(r.iloc[0]):
        return "Bullish Divergence"
    if float(p.iloc[-1]) > float(p.iloc[0]) and float(r.iloc[-1]) < float(r.iloc[0]):
        return "Bearish Divergence"
    return "None"


def get_market_session() -> str:
    """تحديد جلسة التداول الحالية (UTC)."""
    from datetime import datetime, timezone
    hour = datetime.now(timezone.utc).hour

    if 7 <= hour < 16:
        if 13 <= hour < 16:
            return "London-NewYork Overlap (BEST)"
        return "London Session"
    if 13 <= hour < 22:
        return "New York Session"
    if 0 <= hour < 9:
        return "Tokyo Session"
    return "Off-Hours (Avoid)"


def is_tradable_session(allowed: Optional[list] = None) -> bool:
    """هل الجلسة الحالية مسموح التداول فيها؟"""
    session = get_market_session()
    if allowed is None:
        allowed = ["London", "New York", "Tokyo", "Overlap", "BEST"]
    if "Off-Hours" in session:
        return False
    return any(k in session for k in allowed)


def enrich_advanced_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """إضافة VWAP وإيشيموكو للـ DataFrame."""
    df = dedupe_columns(df.copy())
    df["VWAP"] = calculate_vwap(df)
    ich = calculate_ichimoku(df)
    df["Ichimoku_Cloud"] = ich["cloud_signal"]
    return dedupe_columns(df)


# الحد الأدنى لجلب الشموع — SMA_200 يحتاج ~200 صفاً صالحاً بعد dropna
LIVE_MARKET_MIN_BARS = 400
INDICATOR_WARMUP_BARS = 200


def get_closed_candle_row(df: pd.DataFrame) -> pd.Series:
    """آخر شمعة مغلقة (قبل الشمعة الجارية) مع fallback آمن."""
    if df is None or len(df) == 0:
        raise ValueError("لا توجد بيانات سوق")
    df = dedupe_columns(df)
    return df.iloc[-2] if len(df) >= 2 else df.iloc[-1]


def prepare_live_market_frame(
    symbol: str,
    timeframe: str,
    bars: int = LIVE_MARKET_MIN_BARS,
) -> pd.DataFrame:
    """جلب بيانات MT5 وحساب المؤشرات للاستدلال الحي."""
    from src.data_fetcher import fetch_historical_data

    need = max(int(bars), LIVE_MARKET_MIN_BARS)
    last_len = 0
    for _ in range(4):
        df = fetch_historical_data(symbol, timeframe, bars=need)
        if df is None or len(df) < 50:
            raise ValueError(f"بيانات MT5 غير كافية ({len(df) if df is not None else 0} شمعة)")
        df = add_technical_indicators(df)
        df = enrich_advanced_indicators(df)
        from src.ml_features import apply_ml_feature_pipeline
        df = dedupe_columns(apply_ml_feature_pipeline(df))
        last_len = len(df)
        if last_len >= 2:
            return df
        need = min(max(need * 2, LIVE_MARKET_MIN_BARS + 200), 3000)
    raise ValueError(
        f"بيانات غير كافية بعد المؤشرات ({last_len} صف من {need} شمعة) — تحقق من اتصال MT5"
    )
