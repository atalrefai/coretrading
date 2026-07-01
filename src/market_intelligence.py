"""
market_intelligence.py — ذكاء السوق الموسّع وتفسيرات المؤشرات
"""

from typing import Any

import pandas as pd

from src.indicators import get_market_condition, row_scalar, row_scalar_bool

CONDITION_AR = {
    "trending_up": "اتجاه صاعد",
    "trending_down": "اتجاه هابط",
    "ranging": "سوق عرضي",
    "volatile": "تذبذب عالٍ",
}

INDICATOR_EXPLANATIONS = {
    "RSI": {
        "name": "مؤشر القوة النسبية",
        "desc": "يقيس زخم السعر. فوق 70 ذروة شراء، تحت 30 ذروة بيع.",
    },
    "MACD": {
        "name": "تقارب/تباعد المتوسطات",
        "desc": "يقيس اتجاه الزخم. تقاطع إيجابي إشارة صاعدة.",
    },
    "MACD_Hist": {
        "name": "هيستوغرام MACD",
        "desc": "قوة الزخم الحالي. موجب = ضغط شرائي.",
    },
    "ATR": {
        "name": "متوسط المدى الحقيقي",
        "desc": "يقيس التذبذب. قيمة عالية = سوق متقلب.",
    },
    "EMA_9": {"name": "متوسط 9", "desc": "متوسط متحرك سريع يتبع السعر قصير المدى."},
    "EMA_21": {"name": "متوسط 21", "desc": "متوسط متوسط المدى — يحدد الاتجاه."},
    "EMA_50": {"name": "متوسط 50", "desc": "اتجاه متوسط المدى."},
    "SMA_200": {"name": "متوسط 200", "desc": "الاتجاه طويل المدى."},
    "BB_Pos": {"name": "موقع بولنجر", "desc": "موقع السعر داخل النطاق (0=أسفل، 1=أعلى)."},
    "BB_Width": {"name": "عرض بولنجر", "desc": "ضيق النطاق يشير لانفجار سعري قادم."},
    "Stoch_K": {"name": "ستوكاستيك", "desc": "زخم سريع. فوق 80 شراء مفرط، تحت 20 بيع مفرط."},
    "Volume_Ratio": {"name": "نسبة الحجم", "desc": "حجم التداول مقارنة بالمعدل. فوق 1.5 نشاط عالٍ."},
    "ADX": {"name": "مؤشر الاتجاه", "desc": "فوق 25 اتجاه قوي، تحت 20 سوق عرضي."},
    "CCI": {"name": "مؤشر القناة السلعية", "desc": "فوق 100 قوة شرائية، تحت -100 قوة بيعية."},
    "MFI": {"name": "مؤشر تدفق الأموال", "desc": "RSI موزون بالحجم — يقيس تدفق السيولة."},
    "OBV": {"name": "حجم التداول التراكمي", "desc": "تراكم الحجم يؤكد الاتجاه."},
    "Momentum": {"name": "الزخم", "desc": "معدل تغير السعر — إيجابي = صعود."},
    "Volatility": {"name": "التذبذب", "desc": "انحراف العائد — يقيس مخاطر السوق."},
    "Liquidity_Flow": {"name": "تدفق السيولة", "desc": "ضغط الشراء/البيع من الحجم والسعر."},
    "Trend_Strength": {"name": "قوة الاتجاه", "desc": "مدى قوة الاتجاه الحالي."},
}


def indicator_signal(name: str, value: float, row: pd.Series = None) -> str:
    """BUY | SELL | NEUTRAL"""
    if name == "RSI":
        if value >= 70:
            return "SELL"
        if value <= 30:
            return "BUY"
        return "NEUTRAL"
    if name == "MACD_Hist":
        return "BUY" if value > 0 else "SELL" if value < 0 else "NEUTRAL"
    if name == "Stoch_K":
        if value >= 80:
            return "SELL"
        if value <= 20:
            return "BUY"
        return "NEUTRAL"
    if name == "BB_Pos":
        if value >= 0.9:
            return "SELL"
        if value <= 0.1:
            return "BUY"
        return "NEUTRAL"
    if name == "Trend" or name == "Trend_Strength":
        if value > 0.3:
            return "BUY"
        if value < -0.3:
            return "SELL"
        return "NEUTRAL"
    if name == "ADX":
        return "NEUTRAL"
    if name == "CCI":
        if value > 100:
            return "BUY"
        if value < -100:
            return "SELL"
        return "NEUTRAL"
    if name == "MFI":
        if value >= 80:
            return "SELL"
        if value <= 20:
            return "BUY"
        return "NEUTRAL"
    if name == "Liquidity_Flow":
        if value > 0.2:
            return "BUY"
        if value < -0.2:
            return "SELL"
        return "NEUTRAL"
    if name == "Momentum":
        return "BUY" if value > 0 else "SELL" if value < 0 else "NEUTRAL"
    if row is not None and name in ("EMA_9", "EMA_21"):
        ema9, ema21 = row_scalar(row, "EMA_9"), row_scalar(row, "EMA_21")
        if ema9 > ema21:
            return "BUY"
        if ema9 < ema21:
            return "SELL"
    return "NEUTRAL"


def build_indicator_panel(row: pd.Series, df: pd.DataFrame) -> list[dict]:
    """لوحة مؤشرات موسّعة مع إشارات وتفسيرات."""
    cols = [
        "RSI", "MACD", "MACD_Hist", "ATR", "EMA_9", "EMA_21", "EMA_50",
        "SMA_200", "BB_Pos", "BB_Width", "Stoch_K", "Stoch_D",
        "Volume_Ratio", "ADX", "CCI", "MFI", "OBV", "Momentum",
        "Volatility", "Liquidity_Flow", "Trend_Strength",
        "Support", "Resistance", "Trend",
    ]
    panel = []
    for col in cols:
        if col not in row.index:
            continue
        val = row_scalar(row, col)
        meta = INDICATOR_EXPLANATIONS.get(col, {"name": col, "desc": ""})
        sig = indicator_signal(col, val, row)
        ai_explanation = _ai_explain(col, val, sig, row, df)
        panel.append({
            "id": col,
            "name": meta["name"],
            "value": round(val, 4) if abs(val) < 1000 else round(val, 2),
            "signal": sig,
            "signal_color": {"BUY": "green", "SELL": "red", "NEUTRAL": "neutral"}[sig],
            "description": meta["desc"],
            "ai_explanation": ai_explanation,
        })
    return panel


def _ai_explain(col: str, val: float, sig: str, row: pd.Series, df: pd.DataFrame) -> str:
    """تفسير قائم على القواعد (بدون استدعاء LLM إضافي)."""
    sig_ar = {"BUY": "شراء", "SELL": "بيع", "NEUTRAL": "محايد"}
    base = f"القيمة {val:.2f} — إشارة {sig_ar.get(sig, sig)}."

    if col == "RSI":
        if val >= 70:
            return base + " السوق في ذروة شراء — احتمال تصحيح هابط."
        if val <= 30:
            return base + " السوق في ذروة بيع — احتمال ارتداد صاعد."
        return base + " الزخم في المنطقة المحايدة."
    if col == "ATR":
        atr_ma = df["ATR"].rolling(50).mean().iloc[-1] if len(df) > 50 else val
        if val > atr_ma * 1.3:
            return base + " تذبذب أعلى من المعدل — حذر من التقلبات."
        return base + " تذبذب ضمن المعدل الطبيعي."
    if col == "Liquidity_Flow":
        if val > 0:
            return base + " تدفق سيولة شرائية — ضغط على الصعود."
        if val < 0:
            return base + " تدفق سيولة بيعية — ضغط على الهبوط."
    if col == "ADX":
        if val > 25:
            return base + " اتجاه قوي — مناسب لاستراتيجيات الاتجاه."
        return base + " اتجاه ضعيف — سوق عرضي محتمل."
    return base + " " + INDICATOR_EXPLANATIONS.get(col, {}).get("desc", "")


def build_extracted_info(row: pd.Series, df: pd.DataFrame, symbol: str, tf: str) -> dict:
    highlights = [
        f"الرمز: {symbol} | الإطار: {tf}",
        f"السعر: {row_scalar(row, 'close'):.2f} | الشمعة: {'صاعدة' if row_scalar_bool(row, 'Is_Bullish') else 'هابطة'}",
        f"RSI: {row_scalar(row, 'RSI'):.1f} | MACD Hist: {row_scalar(row, 'MACD_Hist'):.4f}",
        f"ATR: {row_scalar(row, 'ATR'):.4f} | حجم نسبي: {row_scalar(row, 'Volume_Ratio', 1.0):.2f}",
        f"دعم: {row_scalar(row, 'Support'):.2f} | مقاومة: {row_scalar(row, 'Resistance'):.2f}",
    ]
    return {
        "symbol": symbol,
        "timeframe": tf,
        "candle_time": str(df.index[-2]),
        "bars_analyzed": len(df),
        "highlights": highlights,
        "ohlc": {
            "open": row_scalar(row, "open"),
            "high": row_scalar(row, "high"),
            "low": row_scalar(row, "low"),
            "close": row_scalar(row, "close"),
        },
    }


def build_model_understanding(row: pd.Series, df: pd.DataFrame, condition: str) -> dict:
    steps = []
    rsi = row_scalar(row, "RSI", 50.0)
    if rsi >= 70:
        steps.append({"step": "RSI", "detail": f"ذروة شراء ({rsi:.1f}) — ضغط بيع محتمل"})
    elif rsi <= 30:
        steps.append({"step": "RSI", "detail": f"ذروة بيع ({rsi:.1f}) — فرصة شراء محتملة"})
    else:
        steps.append({"step": "RSI", "detail": f"زخم محايد ({rsi:.1f})"})

    macd_h = row_scalar(row, "MACD_Hist")
    steps.append({"step": "MACD", "detail": f"هيستوغرام {'إيجابي' if macd_h > 0 else 'سلبي'} ({macd_h:.4f})"})

    trend = int(row_scalar(row, "Trend"))
    trend_ar = {1: "صاعد", -1: "هابط", 0: "محايد"}[trend]
    steps.append({"step": "الاتجاه", "detail": f"EMA9/21: {trend_ar}"})

    steps.append({"step": "حالة السوق", "detail": CONDITION_AR.get(condition, condition)})

    bb = row_scalar(row, "BB_Pos", 0.5)
    steps.append({"step": "بولنجر", "detail": f"السعر عند {bb*100:.0f}% من النطاق"})

    if "Liquidity_Flow" in row.index:
        lf = row_scalar(row, "Liquidity_Flow")
        steps.append({"step": "تدفق السيولة", "detail": f"{'شرائي' if lf > 0 else 'بيعي' if lf < 0 else 'متوازن'} ({lf:.3f})"})

    summary = f"السوق {CONDITION_AR.get(condition, condition)} — RSI {rsi:.0f} — اتجاه {trend_ar}"
    return {"summary": summary, "reasoning_steps": steps, "condition": condition}


def build_decision_logic(signal: dict, row: pd.Series, condition: str, summary: str) -> list[dict]:
    logic = [
        {"rule": "حالة السوق", "value": CONDITION_AR.get(condition, condition), "weight": 0.2},
        {"rule": "RSI", "value": f"{row_scalar(row, 'RSI'):.1f}", "weight": 0.15},
        {"rule": "MACD Hist", "value": f"{row_scalar(row, 'MACD_Hist'):.4f}", "weight": 0.15},
        {"rule": "إشارة النموذج", "value": signal.get("signal", "HOLD"), "weight": 0.35},
        {"rule": "ثقة النموذج", "value": f"{signal.get('confidence', 0)}/10", "weight": 0.15},
    ]
    if signal.get("reason"):
        logic.append({"rule": "تفسير النموذج", "value": signal["reason"][:120], "weight": 0})
    return logic
