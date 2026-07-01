"""
prompt_builder.py — بناء Prompt احترافي مع سياق MTF والذاكرة والتقويم
"""

import json
from typing import Optional

import pandas as pd

from src.indicators import (
    detect_candle_patterns,
    detect_rsi_divergence,
    find_support_resistance,
    calculate_fibonacci_levels,
    get_market_condition,
    get_market_session,
    row_scalar,
    row_scalar_bool,
    column_series,
)


CONDITION_LABELS = {
    "trending_up":   "اتجاه صاعد",
    "trending_down": "اتجاه هابط",
    "ranging":       "سوق عرضي (تذبذب جانبي)",
    "volatile":      "تذبذب عالٍ",
}

TREND_AR = {"BULLISH": "صاعد", "BEARISH": "هابط", "NEUTRAL": "عرضي"}

FEW_SHOT_EXAMPLES = """
═══ أمثلة توضيحية ═══
مثال: RSI ذروة + MACD هابط → SELL بثقة 8
"""


def _rsi_description(rsi: float) -> str:
    if rsi >= 70:
        return f"ذروة شراء ({rsi:.1f})"
    if rsi <= 30:
        return f"ذروة بيع ({rsi:.1f})"
    if rsi > 50:
        return f"زخم صاعد ({rsi:.1f})"
    return f"زخم هابط ({rsi:.1f})"


def _macd_description(hist: float, prev_hist: float) -> str:
    direction = "صاعد" if hist > prev_hist else "هابط"
    momentum = "إيجابي" if hist > 0 else "سلبي"
    return f"هيستوغرام {momentum} و{direction}"


def _trend_description(trend: int) -> str:
    return {1: "صاعد", -1: "هابط", 0: "محايد"}.get(int(trend), "محايد")


def _candle_description(row: pd.Series) -> str:
    bullish = row_scalar_bool(row, "Is_Bullish")
    parts = ["شمعة صاعدة" if bullish else "شمعة هابطة"]
    if row_scalar(row, "Body_Size") > 1.0:
        parts.append("جسم كبير")
    if row_scalar(row, "Upper_Shadow") > 0.5:
        parts.append("ظل علوي طويل")
    if row_scalar(row, "Lower_Shadow") > 0.5:
        parts.append("ظل سفلي طويل")
    return "، ".join(parts)


def _bb_description(bb_pos: float) -> str:
    if bb_pos >= 0.8:
        return f"قرب الحد العلوي ({bb_pos*100:.0f}%)"
    if bb_pos <= 0.2:
        return f"قرب الحد السفلي ({bb_pos*100:.0f}%)"
    return f"وسط النطاق ({bb_pos*100:.0f}%)"


def _pip_distance(price_a: float, price_b: float, pip_size: float = 0.1) -> float:
    return abs(price_a - price_b) / pip_size


def _volume_trend_symbol(row: pd.Series) -> str:
    vr = row_scalar(row, "Volume_Ratio", 1.0)
    if vr > 1.2:
        return "↑"
    if vr < 0.8:
        return "↓"
    return "="


def _volume_trend_label(row: pd.Series) -> str:
    vr = row_scalar(row, "Volume_Ratio", 1.0)
    if vr > 1.2:
        return "Increasing"
    if vr < 0.8:
        return "Decreasing"
    return "Neutral"


def build_enhanced_prompt(
    row: pd.Series,
    df: pd.DataFrame,
    symbol: str = "XAUUSD",
    mtf_data: Optional[dict] = None,
    trade_memory_context: str = "",
    calendar_context: str = "",
    ml_context: str = "",
    use_few_shot: bool = False,
    use_json_output: bool = True,
    compact: bool = False,
    precomputed: Optional[dict] = None,
) -> str:
    """بناء Prompt احترافي كامل."""
    from src.indicators import dedupe_columns

    df = dedupe_columns(df)
    idx = df.index.get_loc(row.name)
    row = df.iloc[idx]
    prev_row = df.iloc[idx - 1] if idx > 0 else row
    condition = get_market_condition(df.loc[:row.name])
    session = get_market_session()

    if precomputed:
        levels = precomputed.get("levels") or find_support_resistance(df)
        patterns = precomputed.get("patterns") or detect_candle_patterns(df)
        rsi_div = precomputed.get("rsi_div") or detect_rsi_divergence(column_series(df, "close"), column_series(df, "RSI"))
        daily_high = precomputed.get("daily_high", df["high"].tail(24).max() if len(df) >= 24 else row_scalar(row, "high"))
        daily_low = precomputed.get("daily_low", df["low"].tail(24).min() if len(df) >= 24 else row_scalar(row, "low"))
        fib = precomputed.get("fib") or calculate_fibonacci_levels(float(daily_high), float(daily_low))
    else:
        levels = find_support_resistance(df)
        patterns = detect_candle_patterns(df)
        rsi_div = detect_rsi_divergence(column_series(df, "close"), column_series(df, "RSI"))
        daily_high = df["high"].tail(24).max() if len(df) >= 24 else row_scalar(row, "high")
        daily_low = df["low"].tail(24).min() if len(df) >= 24 else row_scalar(row, "low")
        fib = calculate_fibonacci_levels(float(daily_high), float(daily_low))

    mtf = mtf_data or {}
    tf_results = mtf.get("timeframes", {})
    h4_trend = tf_results.get("H4", {}).get("trend", "NEUTRAL")
    h1_trend = tf_results.get("H1", {}).get("trend", "NEUTRAL")
    m15_trend = tf_results.get("M15", {}).get("trend", "NEUTRAL")

    timestamp = row.name.strftime("%Y-%m-%d %H:%M") if hasattr(row.name, "strftime") else str(row.name)
    few_shot = FEW_SHOT_EXAMPLES if use_few_shot else ""

    sup = ", ".join(f"{x:.2f}" for x in levels.get("support", [])) or "—"
    res = ", ".join(f"{x:.2f}" for x in levels.get("resistance", [])) or "—"
    pat = ", ".join(patterns[-3:]) or "None"

    if compact:
        market_context = f"""[سياق السوق]
H4/H1/M15: {TREND_AR.get(h4_trend, h4_trend)}/{TREND_AR.get(h1_trend, h1_trend)}/{TREND_AR.get(m15_trend, m15_trend)} | MTF {mtf.get('confluence_score', 0)}% → {mtf.get('recommended_action', 'N/A')}
دعم: {sup} | مقاومة: {res} | جلسة: {session}
أنماط: {pat} | RSI div: {rsi_div} | Fib0.618: {fib.get('0.618', 0):.2f}
ADX: {row_scalar(row, 'ADX'):.1f} | حجم: {_volume_trend_symbol(row)}"""
        system_rules = "قواعد: لا تعاكس H4 | RR≥1.5 | SL خلف هيكل | عدم اليقين=HOLD"
        output_format = """أجب JSON فقط:
{"signal":"BUY|SELL|HOLD","confidence":0-100,"stop_loss":0,"take_profit_1":0,"take_profit_2":0,"risk_reward":0,"timeframe_confluence":["M15","H1","H4"],"reason":"عربي","invalidation":"عربي","trade_type":"scalp|swing"}"""
    else:
        market_context = f"""
=== MARKET STRUCTURE ===
Trend (H4): {TREND_AR.get(h4_trend, h4_trend)}
Trend (H1): {TREND_AR.get(h1_trend, h1_trend)}
Trend (M15): {TREND_AR.get(m15_trend, m15_trend)}
MTF Confluence: {mtf.get('confluence_score', 0)}%
MTF Consensus: {mtf.get('recommended_action', 'N/A')}
Key Support: {sup}
Key Resistance: {res}
Current Session: {session}

=== PRICE ACTION ===
Last Candle Patterns: {pat}
Distance to 200 SMA: {_pip_distance(row_scalar(row, 'close'), row_scalar(row, 'SMA_200')):.1f} pips
Distance to Daily High: {_pip_distance(row_scalar(row, 'close'), float(daily_high)):.1f} pips
Distance to Daily Low: {_pip_distance(row_scalar(row, 'close'), float(daily_low)):.1f} pips
Fib 0.618: {fib.get('0.618', 0):.2f}

=== MOMENTUM CONFLUENCE ===
RSI Divergence: {rsi_div}
MACD Cross: {'Bullish' if row_scalar(row, 'MACD_Hist') > 0 else 'Bearish'}
ADX (trend strength): {row_scalar(row, 'ADX'):.1f}
Volume Trend: {_volume_trend_label(row)}
"""
        system_rules = """
RULES YOU MUST FOLLOW:
1. NEVER trade against the H4 trend unless extreme confluence
2. ONLY trade during high-liquidity sessions (London/NY overlap preferred)
3. Risk/Reward must be at minimum 1:1.5
4. If uncertain, output HOLD
5. SL must be beyond nearest structural level
6. Consider economic calendar before entering
"""
        output_format = """
OUTPUT FORMAT (strictly JSON):
{
  "signal": "BUY|SELL|HOLD",
  "confidence": 0-100,
  "entry_zone": {"from": price, "to": price},
  "stop_loss": price,
  "take_profit_1": price,
  "take_profit_2": price,
  "take_profit_3": price,
  "risk_reward": ratio,
  "timeframe_confluence": ["M15", "H1", "H4"],
  "reason": "detailed explanation in Arabic",
  "invalidation": "what would invalidate this trade",
  "trade_type": "scalp|swing|position"
}
"""

    memory_block = _trim_context(trade_memory_context or "=== RECENT PERFORMANCE: No history yet ===", compact)
    calendar_block = _trim_context(calendar_context or "=== ECONOMIC CALENDAR: Not loaded ===", compact)
    ml_block = _trim_context(ml_context, compact) if ml_context else ""

    candle_block = (
        f"إغلاق {row_scalar(row, 'close'):.2f} | {CONDITION_LABELS.get(condition, condition)} | "
        f"RSI {row_scalar(row, 'RSI'):.1f} ({_rsi_description(row_scalar(row, 'RSI'))}) | "
        f"MACD {_macd_description(row_scalar(row, 'MACD_Hist'), row_scalar(prev_row, 'MACD_Hist'))} | "
        f"EMA {row_scalar(row, 'EMA_9'):.2f}/{row_scalar(row, 'EMA_21'):.2f}/{row_scalar(row, 'EMA_50'):.2f} | "
        f"ATR {row_scalar(row, 'ATR'):.2f} | BB {_bb_description(row_scalar(row, 'BB_Pos', 0.5))} | {_candle_description(row)}"
        if compact else
        f"""═══ بيانات الشمعة الحالية ({timestamp}) ═══
الإغلاق: {row_scalar(row, 'close'):.2f} | حالة السوق: {CONDITION_LABELS.get(condition, condition)}
RSI(14): {row_scalar(row, 'RSI'):.1f} — {_rsi_description(row_scalar(row, 'RSI'))}
MACD: {_macd_description(row_scalar(row, 'MACD_Hist'), row_scalar(prev_row, 'MACD_Hist'))}
EMA 9/21/50: {row_scalar(row, 'EMA_9'):.2f} / {row_scalar(row, 'EMA_21'):.2f} / {row_scalar(row, 'EMA_50'):.2f}
SMA 200: {row_scalar(row, 'SMA_200'):.2f} | ATR: {row_scalar(row, 'ATR'):.2f}
Bollinger: {_bb_description(row_scalar(row, 'BB_Pos', 0.5))}
Price Action: {_candle_description(row)}"""
    )

    intro = f"محلل {symbol} خبير." if compact else f"أنت محلل تداول خبير بخبرة 20 عاماً متخصص في {symbol} (الذهب/XAUUSD)."

    prompt = f"""{intro}
{few_shot}
{system_rules}

{market_context}

{memory_block}

{calendar_block}

{ml_block}

{candle_block}

═══ المطلوب ═══
{output_format}
"""
    return prompt.strip()


def _trim_context(text: str, compact: bool) -> str:
    if not compact or len(text) <= 600:
        return text
    return text[:580].rstrip() + "\n…"


def convert_to_text_prompt(
    row: pd.Series,
    df: pd.DataFrame,
    symbol: str = "XAUUSD",
    use_few_shot: bool = False,
    mtf_data: Optional[dict] = None,
    trade_memory_context: str = "",
    calendar_context: str = "",
    ml_context: str = "",
    enhanced: bool = True,
    compact: bool = True,
    precomputed: Optional[dict] = None,
) -> str:
    """واجهة موحّدة — enhanced=True يستخدم الـ Prompt الاحترافي."""
    if enhanced:
        return build_enhanced_prompt(
            row, df, symbol=symbol,
            mtf_data=mtf_data,
            trade_memory_context=trade_memory_context,
            calendar_context=calendar_context,
            ml_context=ml_context,
            use_few_shot=use_few_shot,
            use_json_output=True,
            compact=compact,
            precomputed=precomputed,
        )

    condition = get_market_condition(df.loc[:row.name])
    idx = df.index.get_loc(row.name)
    prev_row = df.iloc[idx - 1] if idx > 0 else row
    timestamp = row.name.strftime("%Y-%m-%d %H:%M") if hasattr(row.name, "strftime") else str(row.name)
    few_shot = FEW_SHOT_EXAMPLES if use_few_shot else ""

    return f"""أنت محلل تداول خبير متخصص في {symbol}.
{few_shot}
الرمز: {symbol} | الوقت: {timestamp}
حالة السوق: {CONDITION_LABELS.get(condition, condition)}
RSI: {row_scalar(row, 'RSI'):.1f} | MACD: {_macd_description(row_scalar(row, 'MACD_Hist'), row_scalar(prev_row, 'MACD_Hist'))}
الإغلاق: {row_scalar(row, 'close'):.2f} | ATR: {row_scalar(row, 'ATR'):.2f}

SIGNAL: BUY أو SELL أو HOLD
CONFIDENCE: 1-10
STOP_LOSS: price
TAKE_PROFIT: price
REASON: سبب
""".strip()


def build_market_summary(row: pd.Series, df: pd.DataFrame, symbol: str, condition: str) -> str:
    session = get_market_session()
    return (
        f"{symbol}: {row_scalar(row, 'close'):.2f} | {CONDITION_LABELS.get(condition, condition)} | "
        f"RSI {row_scalar(row, 'RSI'):.0f} | ADX {row_scalar(row, 'ADX'):.0f} | {session}"
    )
