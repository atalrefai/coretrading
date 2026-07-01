"""
chart_vision_cv.py — تحليل بصري للشارت عبر الهندسة وOpenCV (S/R، اتجاه، حجم، أنماط).
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd

CV2_AVAILABLE = False
try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    cv2 = None  # type: ignore


def cv2_status() -> dict:
    return {"available": CV2_AVAILABLE, "module": "opencv-python" if CV2_AVAILABLE else None}


def _atr_pct(df: pd.DataFrame, row_idx: int = -1) -> float:
    if "ATR" in df.columns:
        atr = float(df["ATR"].iloc[row_idx])
        close = float(df["close"].iloc[row_idx]) or 1.0
        return atr / close * 100.0
    chunk = df.tail(20)
    if len(chunk) < 5:
        return 0.15
    ranges = (chunk["high"] - chunk["low"]).astype(float)
    return float(ranges.mean() / (float(chunk["close"].iloc[-1]) or 1.0) * 100.0)


def _cluster_levels(
    prices: list[float],
    tolerance_pct: float = 0.15,
    min_touches: int = 2,
) -> list[dict]:
    if not prices:
        return []
    prices = sorted(prices)
    clusters: list[list[float]] = [[prices[0]]]
    for p in prices[1:]:
        ref = clusters[-1][-1]
        if ref > 0 and abs(p - ref) / ref * 100 <= tolerance_pct:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    return [
        {"price": round(float(np.mean(c)), 2), "touches": len(c), "strength": min(1.0, len(c) / 5)}
        for c in clusters if len(c) >= min_touches
    ]


def _levels_from_swing_prices(
    prices: list[float],
    *,
    close: float,
    side: str,
    limit: int = 4,
) -> list[dict]:
    """مستويات من قيعان/قمم منفردة عند ضعف التجميع."""
    out: list[dict] = []
    seen: set[float] = set()
    ordered = sorted(prices, reverse=(side == "resistance"))
    for raw in ordered:
        price = round(float(raw), 2)
        if side == "support" and price >= close:
            continue
        if side == "resistance" and price <= close:
            continue
        if price in seen:
            continue
        seen.add(price)
        out.append({"price": price, "touches": 1, "strength": 0.35})
        if len(out) >= limit:
            break
    return out


def _merge_sr_levels(primary: list[dict], extra: list[dict], *, limit: int = 4, tol_pct: float = 0.12) -> list[dict]:
    merged = list(primary)
    for z in extra:
        price = float(z["price"])
        if any(abs(price - float(m["price"])) / max(float(m["price"]), 1e-9) * 100 <= tol_pct for m in merged):
            continue
        merged.append(z)
        if len(merged) >= limit:
            break
    merged.sort(key=lambda x: x["strength"], reverse=True)
    return merged[:limit]


def _find_swing_points(highs: np.ndarray, lows: np.ndarray, w: int = 3) -> tuple[list[float], list[float]]:
    res_peaks, sup_troughs = [], []
    for i in range(w, len(highs) - w):
        if highs[i] == max(highs[i - w:i + w + 1]):
            res_peaks.append(float(highs[i]))
        if lows[i] == min(lows[i - w:i + w + 1]):
            sup_troughs.append(float(lows[i]))
    return res_peaks, sup_troughs


def classify_regime(df: pd.DataFrame, trend: dict, lookback: int = 60) -> dict:
    """تصنيف نظام السوق: trending / ranging / breakout_setup."""
    chunk = df.tail(lookback)
    if len(chunk) < 20:
        return {"regime": "unknown", "score": 0.0, "label_ar": "غير محدد"}

    closes = chunk["close"].astype(float).values
    x = np.arange(len(closes))
    slope = float(np.polyfit(x, closes, 1)[0])
    price_range = float(closes.max() - closes.min()) or 1.0
    norm_slope = abs(slope / price_range * len(closes))

    ss_res = float(np.sum((closes - np.polyval(np.polyfit(x, closes, 1), x)) ** 2))
    ss_tot = float(np.sum((closes - closes.mean()) ** 2)) or 1.0
    r_squared = max(0.0, 1.0 - ss_res / ss_tot)

    recent_range = float(chunk["high"].tail(15).max() - chunk["low"].tail(15).min())
    prior_range = float(chunk["high"].iloc[-40:-15].max() - chunk["low"].iloc[-40:-15].min()) or 1.0
    compression = recent_range / prior_range

    t_strength = float(trend.get("strength", 0))
    if r_squared > 0.55 and norm_slope > 0.06 and t_strength > 0.35:
        regime, score, label_ar = "trending", min(1.0, r_squared * 0.6 + t_strength * 0.4), "ترند"
    elif compression < 0.55 and prior_range > 0:
        regime, score, label_ar = "breakout_setup", min(1.0, (1 - compression) * 0.7), "استعداد اختراق"
    elif abs(norm_slope) < 0.04 or trend.get("trend") == "range":
        regime, score, label_ar = "ranging", min(1.0, 1.0 - norm_slope * 5), "عرضي"
    else:
        regime, score, label_ar = "neutral", 0.4, "محايد"

    return {
        "regime": regime,
        "score": round(score, 3),
        "label_ar": label_ar,
        "r_squared": round(r_squared, 3),
        "compression": round(compression, 3),
    }


def detect_support_resistance_visual(df: pd.DataFrame, lookback: int = 80) -> dict:
    chunk = df.tail(lookback)
    if len(chunk) < 20:
        return {"support": [], "resistance": []}

    atr_pct = _atr_pct(chunk)
    tol = max(0.08, min(0.35, atr_pct * 0.4))

    highs = chunk["high"].astype(float).values
    lows = chunk["low"].astype(float).values
    close = float(chunk["close"].iloc[-1])

    res_peaks, sup_troughs = _find_swing_points(highs, lows, w=3)
    support = [z for z in _cluster_levels(sup_troughs, tolerance_pct=tol, min_touches=2) if z["price"] < close]
    resistance = [z for z in _cluster_levels(res_peaks, tolerance_pct=tol, min_touches=2) if z["price"] > close]

    if len(support) < 4:
        support = _merge_sr_levels(
            support,
            [z for z in _cluster_levels(sup_troughs, tolerance_pct=tol, min_touches=1) if z["price"] < close],
            limit=4,
        )
    if len(resistance) < 4:
        resistance = _merge_sr_levels(
            resistance,
            [z for z in _cluster_levels(res_peaks, tolerance_pct=tol, min_touches=1) if z["price"] > close],
            limit=4,
        )

    if len(support) < 2:
        support = _merge_sr_levels(
            support,
            _levels_from_swing_prices(sup_troughs, close=close, side="support"),
            limit=4,
        )
    if len(resistance) < 2:
        resistance = _merge_sr_levels(
            resistance,
            _levels_from_swing_prices(res_peaks, close=close, side="resistance"),
            limit=4,
        )

    if not support:
        roll_sup = float(chunk["low"].rolling(20, min_periods=5).min().iloc[-1])
        if roll_sup < close:
            support.append({"price": round(roll_sup, 2), "touches": 1, "strength": 0.4})
    if not resistance:
        roll_res = float(chunk["high"].rolling(20, min_periods=5).max().iloc[-1])
        if roll_res > close:
            resistance.append({"price": round(roll_res, 2), "touches": 1, "strength": 0.4})

    support.sort(key=lambda z: z["strength"], reverse=True)
    resistance.sort(key=lambda z: z["strength"], reverse=True)
    return {"support": support[:4], "resistance": resistance[:4]}


def detect_support_resistance_market(df: pd.DataFrame, lookback: int = 50) -> dict:
    """مستويات من قمم/قيعان السعر (swing) — مصدر السوق."""
    from src.indicators import find_support_resistance

    chunk = df.tail(max(lookback + 5, 55))
    if len(chunk) < 10:
        return {"support": [], "resistance": []}
    close = float(chunk["close"].iloc[-1])
    lb = min(lookback, len(chunk) - 3)
    raw = find_support_resistance(chunk, lookback=lb)
    support = [
        {"price": round(float(p), 2), "touches": 1, "strength": 0.5 + 0.1 * (3 - i)}
        for i, p in enumerate(raw.get("support") or [])
        if float(p) < close
    ][:4]
    resistance = [
        {"price": round(float(p), 2), "touches": 1, "strength": 0.5 + 0.1 * (3 - i)}
        for i, p in enumerate(raw.get("resistance") or [])
        if float(p) > close
    ][:4]
    return {"support": support, "resistance": resistance}


def detect_support_resistance_analysis(df: pd.DataFrame, lookback: int = 80) -> dict:
    """مستويات من المؤشرات: BB، rolling S/R، EMA، وقمم/قيعان أطول."""
    from src.indicators import add_technical_indicators, find_support_resistance

    work = df
    if "Support" not in df.columns or "BB_Lower" not in df.columns:
        work = add_technical_indicators(df)
    chunk = work.tail(lookback)
    if len(chunk) < 20:
        return {"support": [], "resistance": []}

    close = float(chunk["close"].iloc[-1])
    row = chunk.iloc[-1]
    tol = max(0.1, _atr_pct(chunk) * 0.35)
    candidates_s: list[dict] = []
    candidates_r: list[dict] = []

    def _add(side: str, price: float, touches: int, strength: float) -> None:
        if not np.isfinite(price):
            return
        p = round(float(price), 2)
        if side == "support" and p >= close:
            return
        if side == "resistance" and p <= close:
            return
        bucket = candidates_s if side == "support" else candidates_r
        bucket.append({"price": p, "touches": touches, "strength": strength})

    for col, side, touches, strength in (
        ("Support", "support", 20, 0.78),
        ("Resistance", "resistance", 20, 0.78),
        ("BB_Lower", "support", 20, 0.68),
        ("BB_Upper", "resistance", 20, 0.68),
    ):
        if col in chunk.columns:
            _add(side, float(row[col]), touches, strength)

    if "EMA_50" in chunk.columns:
        ema = float(row["EMA_50"])
        if np.isfinite(ema):
            _add("support" if ema < close else "resistance", ema, 50, 0.62)

    roll_sup = float(chunk["low"].rolling(50, min_periods=10).min().iloc[-1])
    roll_res = float(chunk["high"].rolling(50, min_periods=10).max().iloc[-1])
    _add("support", roll_sup, 50, 0.7)
    _add("resistance", roll_res, 50, 0.7)

    swings = find_support_resistance(chunk, lookback=min(60, len(chunk) - 3))
    for p in swings.get("support") or []:
        _add("support", float(p), 2, 0.55)
    for p in swings.get("resistance") or []:
        _add("resistance", float(p), 2, 0.55)

    support = _merge_sr_levels([], candidates_s, limit=4, tol_pct=tol)
    resistance = _merge_sr_levels([], candidates_r, limit=4, tol_pct=tol)
    support.sort(key=lambda z: z["strength"], reverse=True)
    resistance.sort(key=lambda z: z["strength"], reverse=True)
    return {"support": support[:4], "resistance": resistance[:4]}


def detect_support_resistance_for_source(df: pd.DataFrame, source: str) -> dict:
    """حساب مستقل لكل مصدر: market / analysis / vision."""
    src = (source or "market").lower()
    if src == "market":
        return detect_support_resistance_market(df)
    if src == "analysis":
        return detect_support_resistance_analysis(df)
    if src == "vision":
        return detect_support_resistance_visual(df)
    return detect_support_resistance_visual(df)


def detect_trend_geometry(df: pd.DataFrame, lookback: int = 60, row: Optional[pd.Series] = None) -> dict:
    chunk = df.tail(lookback)
    if len(chunk) < 15:
        return {"trend": "neutral", "slope": 0.0, "strength": 0.0, "r_squared": 0.0}

    closes = chunk["close"].astype(float).values
    x = np.arange(len(closes))
    coeffs = np.polyfit(x, closes, 1)
    slope = float(coeffs[0])

    atr_pct = _atr_pct(chunk if row is None else df, -1)
    norm_slope = slope / (float(closes[-1]) * (atr_pct / 100.0 + 1e-6) / max(len(closes), 1))

    fitted = np.polyval(coeffs, x)
    ss_res = float(np.sum((closes - fitted) ** 2))
    ss_tot = float(np.sum((closes - closes.mean()) ** 2)) or 1.0
    r_squared = max(0.0, 1.0 - ss_res / ss_tot)

    hh = ll = 0
    for i in range(5, len(closes)):
        if closes[i] > max(closes[i - 5:i]):
            hh += 1
        if closes[i] < min(closes[i - 5:i]):
            ll += 1

    slope_thr = 0.35
    if norm_slope > slope_thr and hh >= ll:
        trend = "bullish"
    elif norm_slope < -slope_thr and ll >= hh:
        trend = "bearish"
    elif r_squared < 0.25 or abs(norm_slope) < 0.12:
        trend = "range"
    else:
        trend = "neutral"

    strength = min(1.0, abs(norm_slope) * 0.45 + r_squared * 0.35 + abs(hh - ll) / max(len(closes), 1) * 0.2)
    return {
        "trend": trend,
        "slope": round(norm_slope, 4),
        "strength": round(strength, 3),
        "r_squared": round(r_squared, 3),
    }


def analyze_volume_profile(df: pd.DataFrame, lookback: int = 40) -> dict:
    chunk = df.tail(lookback)
    if len(chunk) < 10 or "tick_volume" not in chunk.columns:
        return {"reading": "unknown", "bias": "neutral", "score": 0.0, "vol_z": 0.0, "vol_ratio": 0.0}

    vol = chunk["tick_volume"].astype(float).values
    closes = chunk["close"].astype(float).values
    vol_s = pd.Series(vol)
    vol_ma = vol_s.rolling(10, min_periods=3).mean().values
    vol_std = float(vol_s.std()) or 1.0
    vol_mean = float(vol_s.mean()) or 1.0

    recent_vol = float(np.mean(vol[-5:]))
    baseline = float(vol_s.rolling(20, min_periods=5).median().iloc[-1]) or vol_mean
    vol_z = (recent_vol - vol_mean) / vol_std
    vol_ratio = recent_vol / baseline if baseline > 0 else 1.0
    price_chg = float(closes[-1] - closes[-5])

    if vol_z > 1.2 and price_chg > 0:
        reading, bias, score = "حجم مرتفع مع صعود — تأكيد صعودي", "bullish", min(0.85, 0.55 + vol_z * 0.08)
    elif vol_z > 1.2 and price_chg < 0:
        reading, bias, score = "حجم مرتفع مع هبوط — ضغط بيعي", "bearish", min(0.85, 0.55 + vol_z * 0.08)
    elif vol_z < -0.8 or vol_ratio < 0.55:
        reading, bias, score = "انكماش حجم — تجميع/انتظار", "neutral", 0.25
    elif price_chg > 0 and vol[-1] < vol_ma[-1] * 0.75:
        reading, bias, score = "صعود بضعف حجم — احتمال تصريف", "bearish", 0.5
    elif price_chg < 0 and vol[-1] < vol_ma[-1] * 0.75:
        reading, bias, score = "هبوط بضعف حجم — احتمال انعكاس صعودي", "bullish", 0.5
    else:
        reading, bias, score = "حجم متوازن", "neutral", 0.35

    return {
        "reading": reading,
        "bias": bias,
        "score": round(score, 3),
        "vol_ratio": round(vol_ratio, 2),
        "vol_z": round(float(vol_z), 2),
    }


def _score_double_pattern(h1: float, h2: float, tol: float, ref: float, direction: str) -> float:
    diff_pct = abs(h1 - h2) / ref * 100 if ref else 999
    if diff_pct > tol:
        return 0.0
    symmetry = 1.0 - min(1.0, diff_pct / max(tol, 0.01))
    return round(min(0.85, 0.45 + symmetry * 0.4), 3)


def detect_chart_patterns_visual(df: pd.DataFrame, sr: Optional[dict] = None) -> list[dict]:
    patterns: list[dict] = []
    chunk = df.tail(80)
    if len(chunk) < 30:
        return patterns

    highs = chunk["high"].astype(float).values
    lows = chunk["low"].astype(float).values
    closes = chunk["close"].astype(float).values
    n = len(closes)
    price = float(closes[-1])
    atr_pct = _atr_pct(chunk)
    tol_pct = max(0.15, min(0.5, atr_pct * 0.35))

    res_peaks, sup_troughs = _find_swing_points(highs, lows, w=4)
    if len(res_peaks) >= 2:
        top2 = sorted(res_peaks, reverse=True)[:2]
        conf = _score_double_pattern(top2[0], top2[1], tol_pct, price, "bearish")
        if conf >= 0.5 and top2[0] > float(np.mean(highs)):
            patterns.append({
                "name": "double_top",
                "label": "قمة مزدوجة",
                "bias": "bearish",
                "confidence": conf,
            })
    if len(sup_troughs) >= 2:
        bot2 = sorted(sup_troughs)[:2]
        conf = _score_double_pattern(bot2[0], bot2[1], tol_pct, price, "bullish")
        if conf >= 0.5 and bot2[0] < float(np.mean(lows)):
            patterns.append({
                "name": "double_bottom",
                "label": "قاع مزدوج",
                "bias": "bullish",
                "confidence": conf,
            })

    recent_range = float(highs[-15:].max() - lows[-15:].min())
    prior_range = float(highs[-40:-15].max() - lows[-40:-15].min()) or 1.0
    if recent_range < prior_range * 0.5:
        if closes[-1] > float(highs[-16:-1].max()):
            patterns.append({
                "name": "breakout_up",
                "label": "اختراق صعودي من نطاق ضيق",
                "bias": "bullish",
                "confidence": 0.58,
            })
        elif closes[-1] < float(lows[-16:-1].min()):
            patterns.append({
                "name": "breakout_down",
                "label": "اختراق هبوطي من نطاق ضيق",
                "bias": "bearish",
                "confidence": 0.58,
            })

    sr = sr or detect_support_resistance_visual(df)
    prox_pct = max(0.05, min(0.2, atr_pct * 0.25))
    for z in sr.get("resistance", [])[:2]:
        if abs(price - z["price"]) / price * 100 < prox_pct and closes[-1] < closes[-2]:
            patterns.append({
                "name": "false_breakout_resistance",
                "label": "اختراق كاذب عند مقاومة",
                "bias": "bearish",
                "confidence": min(0.82, 0.55 + z.get("strength", 0.3) * 0.3),
            })
    for z in sr.get("support", [])[:2]:
        if abs(price - z["price"]) / price * 100 < prox_pct and closes[-1] > closes[-2]:
            patterns.append({
                "name": "false_breakout_support",
                "label": "اختراق كاذب عند دعم",
                "bias": "bullish",
                "confidence": min(0.82, 0.55 + z.get("strength", 0.3) * 0.3),
            })

    return patterns


def analyze_price_matrix(matrix: np.ndarray) -> dict:
    if matrix is None or matrix.size == 0:
        return {"density_trend": 0.0, "symmetry": 0.5, "compression": 0.0, "opencv": False}

    if not CV2_AVAILABLE:
        return {"density_trend": 0.0, "symmetry": 0.5, "compression": 0.0, "opencv": False}

    img = (matrix * 255).astype(np.uint8)
    h, w = img.shape
    if h < 8 or w < 8:
        return {"density_trend": 0.0, "symmetry": 0.5, "compression": 0.0, "opencv": True}

    mid = h // 2
    upper = float(img[:mid, :].mean())
    lower = float(img[mid:, :].mean())
    density_trend = (lower - upper) / 255.0

    row_density = img.mean(axis=0)
    compression = float(np.std(row_density) / (np.mean(row_density) + 1e-6))

    left = img[:, : w // 2].mean()
    right = img[:, w // 2:].mean()
    symmetry = 1.0 - abs(left - right) / 255.0

    return {
        "density_trend": round(density_trend, 3),
        "symmetry": round(symmetry, 3),
        "compression": round(compression, 3),
        "opencv": True,
    }


def analyze_rendered_image(img: np.ndarray) -> dict:
    if img is None or not CV2_AVAILABLE:
        return {"horizontal_lines": 0, "edge_density": 0.0, "opencv": CV2_AVAILABLE}

    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if len(img.shape) == 3 else img
    edges = cv2.Canny(gray, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=40, minLineLength=30, maxLineGap=8)
    horizontal = 0
    if lines is not None:
        for line in lines:
            x1, y1, x2, y2 = line[0]
            if abs(y2 - y1) < 5 and abs(x2 - x1) > 20:
                horizontal += 1

    edge_density = round(float(edges.mean()) / 255.0, 3)
    sr_hint = min(0.15, horizontal * 0.03) if horizontal >= 2 else 0.0
    return {
        "horizontal_lines": horizontal,
        "edge_density": edge_density,
        "sr_hint": sr_hint,
        "opencv": True,
    }


_REGIME_WEIGHTS = {
    "trending": {"trend": 1.15, "volume": 1.0, "pattern": 0.9, "matrix": 0.85, "sr": 0.8},
    "ranging": {"trend": 0.5, "volume": 0.9, "pattern": 1.2, "matrix": 1.0, "sr": 1.25},
    "breakout_setup": {"trend": 0.75, "volume": 1.15, "pattern": 1.25, "matrix": 1.1, "sr": 0.9},
    "neutral": {"trend": 0.85, "volume": 1.0, "pattern": 1.0, "matrix": 1.0, "sr": 1.0},
    "unknown": {"trend": 1.0, "volume": 1.0, "pattern": 1.0, "matrix": 1.0, "sr": 1.0},
}


def synthesize_visual_signal(
    trend: dict,
    volume: dict,
    patterns: list[dict],
    matrix_stats: dict,
    sr: dict,
    regime: Optional[dict] = None,
    img_stats: Optional[dict] = None,
) -> tuple[str, float, list[str], dict]:
    """
    توليد إشارة بصرية — تصويت مجمّع (grouped) لمنع double-counting.
    Returns: signal, confidence, reasons, breakdown
    """
    regime_name = (regime or {}).get("regime", "unknown")
    w = _REGIME_WEIGHTS.get(regime_name, _REGIME_WEIGHTS["unknown"])

    groups: dict[str, dict[str, float]] = {
        "BUY": {"trend": 0.0, "volume": 0.0, "pattern": 0.0, "matrix": 0.0, "sr": 0.0, "image": 0.0},
        "SELL": {"trend": 0.0, "volume": 0.0, "pattern": 0.0, "matrix": 0.0, "sr": 0.0, "image": 0.0},
        "HOLD": {"trend": 0.0, "volume": 0.0, "pattern": 0.0, "matrix": 0.0, "sr": 0.0, "image": 0.0},
    }
    reasons: list[str] = []

    t = trend.get("trend", "neutral")
    ts = float(trend.get("strength", 0))
    if t == "bullish":
        groups["BUY"]["trend"] = (0.35 + ts * 0.45) * w["trend"]
        reasons.append(f"اتجاه بصري صعودي (قوة {ts:.0%})")
    elif t == "bearish":
        groups["SELL"]["trend"] = (0.35 + ts * 0.45) * w["trend"]
        reasons.append(f"اتجاه بصري هبوطي (قوة {ts:.0%})")
    elif t == "range":
        groups["HOLD"]["trend"] = 0.25 * w["trend"]
    else:
        groups["HOLD"]["trend"] = 0.15

    vb = volume.get("bias", "neutral")
    vs = float(volume.get("score", 0))
    if vb == "bullish":
        groups["BUY"]["volume"] = vs * 0.35 * w["volume"]
        reasons.append(volume.get("reading", "حجم صعودي"))
    elif vb == "bearish":
        groups["SELL"]["volume"] = vs * 0.35 * w["volume"]
        reasons.append(volume.get("reading", "حجم هبوطي"))
    elif volume.get("reading") == "unknown":
        groups["HOLD"]["volume"] = 0.1

    pat_buy = pat_sell = 0.0
    for p in patterns:
        conf = float(p.get("confidence", 0.5))
        if p.get("bias") == "bullish":
            pat_buy = max(pat_buy, conf * 0.35 * w["pattern"])
        elif p.get("bias") == "bearish":
            pat_sell = max(pat_sell, conf * 0.35 * w["pattern"])
        reasons.append(p.get("label", p.get("name", "نمط")))
    groups["BUY"]["pattern"] = pat_buy
    groups["SELL"]["pattern"] = pat_sell

    dt = float(matrix_stats.get("density_trend", 0))
    if abs(dt) > 0.06:
        if dt > 0:
            groups["BUY"]["matrix"] = min(0.12, abs(dt) * 0.8) * w["matrix"]
        else:
            groups["SELL"]["matrix"] = min(0.12, abs(dt) * 0.8) * w["matrix"]

    if sr.get("support") and not sr.get("resistance"):
        groups["BUY"]["sr"] = 0.1 * w["sr"]
    elif sr.get("resistance") and not sr.get("support"):
        groups["SELL"]["sr"] = 0.1 * w["sr"]

    if img_stats and img_stats.get("sr_hint", 0) > 0:
        hint = float(img_stats["sr_hint"])
        if groups["BUY"]["sr"] >= groups["SELL"]["sr"]:
            groups["BUY"]["image"] = hint
        else:
            groups["SELL"]["image"] = hint

    totals = {sig: sum(groups[sig].values()) for sig in groups}
    breakdown = {
        sig: {k: round(v, 3) for k, v in groups[sig].items() if v > 0}
        for sig in groups
    }

    best = max(totals, key=totals.get)
    total_all = sum(totals.values()) or 1.0
    raw_conf = totals[best] / total_all

    active_groups = sum(1 for g in breakdown.get(best, {}).values() if g > 0.05)
    if active_groups < 2 and best != "HOLD":
        raw_conf *= 0.82
        reasons.append("أدلة محدودة — خفض الثقة")

    if raw_conf < 0.38:
        return "HOLD", round(raw_conf, 3), reasons, breakdown

    return best, round(min(0.92, raw_conf), 3), reasons, breakdown
