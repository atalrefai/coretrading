"""
price_projection.py — توقعات الأسعار المستقبلية (3 شموع)
"""

from typing import Any, Optional

import numpy as np
import pandas as pd


def build_price_projection(
    df: pd.DataFrame,
    row: pd.Series,
    signal: Optional[dict] = None,
    atie_report: Optional[dict] = None,
    llm_signal: Optional[dict] = None,
    quant_report: Optional[dict] = None,
    news_context: Optional[dict] = None,
    historical_accuracy: Optional[float] = None,
    timeframe: str = "H1",
    model_params: Optional[dict] = None,
) -> dict:
    """بناء توقعات لثلاث شموع مستقبلية مع بيانات مخطط مركّب."""
    if df is None or len(df) < 10:
        return {"enabled": False, "reason": "بيانات غير كافية"}

    close = float(row["close"])
    atr = float(row.get("ATR", close * 0.002) or close * 0.002)
    if atr <= 0:
        atr = close * 0.002

    mp = model_params or {}
    direction_score = _compute_direction_score(
        signal, atie_report, llm_signal, quant_report, news_context,
    )
    direction_score = max(-1.0, min(1.0, direction_score + float(mp.get("direction_bias", 0) or 0)))
    vol_factor = _volatility_factor(df, quant_report) * float(mp.get("volatility_scale", 1.0) or 1.0)

    candles = []
    price = close
    for i in range(1, 4):
        proj = _project_candle(
            i, price, atr, direction_score, vol_factor, historical_accuracy, model_params=mp,
        )
        candles.append(proj)
        price = proj["close"]

    expected, alternative = _build_scenarios(candles, atie_report, direction_score)
    overall_conf = _overall_confidence(candles, signal, atie_report, historical_accuracy)
    explanation = _build_explanation(
        direction_score, signal, atie_report, llm_signal, quant_report, news_context, historical_accuracy,
    )
    chart_data = build_projection_chart_data(df, candles, timeframe)

    return {
        "enabled": True,
        "current_price": round(close, 5),
        "candles": candles,
        "chart_data": chart_data,
        "expected_scenario": expected,
        "alternative_scenario": alternative,
        "confidence_score": overall_conf,
        "prediction_explanation": explanation,
        "factors_used": _list_factors(signal, atie_report, llm_signal, quant_report, news_context),
    }


def _timeframe_delta(tf: str) -> pd.Timedelta:
    mapping = {
        "M1": pd.Timedelta(minutes=1),
        "M5": pd.Timedelta(minutes=5),
        "M15": pd.Timedelta(minutes=15),
        "M30": pd.Timedelta(minutes=30),
        "H1": pd.Timedelta(hours=1),
        "H4": pd.Timedelta(hours=4),
        "D1": pd.Timedelta(days=1),
        "W1": pd.Timedelta(weeks=1),
        "MN1": pd.Timedelta(days=30),
    }
    return mapping.get(str(tf or "H1").upper(), pd.Timedelta(hours=1))


def _infer_bar_delta(df: pd.DataFrame) -> Optional[pd.Timedelta]:
    if len(df) < 3:
        return None
    try:
        idx = pd.to_datetime(df.index[-5:])
        diffs = idx.to_series().diff().dropna()
        if diffs.empty:
            return None
        median = diffs.median()
        if pd.isna(median) or median <= pd.Timedelta(0):
            return None
        return median
    except Exception:
        return None


def _candle_record(ts, o, h, l, c, volume: int = 0, predicted: bool = False, confidence: float = 0) -> dict:
    rec = {
        "datetime": str(ts),
        "open": round(float(o), 5),
        "high": round(float(h), 5),
        "low": round(float(l), 5),
        "close": round(float(c), 5),
        "volume": volume,
        "predicted": predicted,
    }
    if predicted:
        rec["confidence"] = confidence
    return rec


def build_projection_chart_data(df: pd.DataFrame, projected: list, timeframe: str) -> dict:
    """آخر 20 شمعة فعلية + الشموع المتوقعة للمخطط (بدون مؤشرات)."""
    if df is None or len(df) < 2:
        return {
            "timeframe": timeframe,
            "historical_count": 0,
            "projected_count": 0,
            "separator_label": "",
            "historical": [],
            "projected": [],
            "combined": [],
        }

    ohlc = df[["open", "high", "low", "close"]].copy()
    if "tick_volume" in df.columns:
        ohlc["tick_volume"] = df["tick_volume"]
    elif "volume" in df.columns:
        ohlc["tick_volume"] = df["volume"]

    return _build_chart_data(ohlc, projected, timeframe)


def _build_chart_data(df: pd.DataFrame, projected: list, timeframe: str) -> dict:
    """آخر 20 شمعة فعلية + الشموع المتوقعة للمخطط."""
    if df is None or len(df) < 1:
        return {
            "timeframe": timeframe,
            "historical_count": 0,
            "projected_count": 0,
            "separator_label": "",
            "historical": [],
            "projected": [],
            "combined": [],
        }

    hist_df = df.tail(min(20, len(df))).copy()
    historical = []
    for ts, bar in hist_df.iterrows():
        vol = int(bar.get("tick_volume", bar.get("volume", 0)) or 0)
        historical.append(_candle_record(ts, bar["open"], bar["high"], bar["low"], bar["close"], vol, False))

    last_ts = hist_df.index[-1]
    try:
        last_ts = pd.to_datetime(last_ts)
    except Exception:
        last_ts = pd.Timestamp.now()

    bar_delta = _infer_bar_delta(df) or _timeframe_delta(timeframe)
    projected_rows = []
    for i, pc in enumerate(projected):
        ts = last_ts + bar_delta * (i + 1)
        projected_rows.append(_candle_record(
            ts,
            pc["open"],
            pc["high"],
            pc["low"],
            pc["close"],
            volume=0,
            predicted=True,
            confidence=pc.get("confidence", 0),
        ))

    if historical and projected_rows:
        last_close = historical[-1]["close"]
        projected_rows[0]["open"] = last_close
        projected_rows[0]["high"] = round(max(projected_rows[0]["high"], last_close, projected_rows[0]["close"]), 5)
        projected_rows[0]["low"] = round(min(projected_rows[0]["low"], last_close, projected_rows[0]["close"]), 5)
        for i in range(1, len(projected_rows)):
            projected_rows[i]["open"] = projected_rows[i - 1]["close"]
            projected_rows[i]["high"] = round(max(projected_rows[i]["high"], projected_rows[i]["open"], projected_rows[i]["close"]), 5)
            projected_rows[i]["low"] = round(min(projected_rows[i]["low"], projected_rows[i]["open"], projected_rows[i]["close"]), 5)

    separator_label = str(hist_df.index[-1])
    return {
        "timeframe": timeframe,
        "historical_count": len(historical),
        "projected_count": len(projected_rows),
        "separator_label": separator_label,
        "historical": historical,
        "projected": projected_rows,
        "combined": historical + projected_rows,
    }


def _compute_direction_score(
    signal, atie_report, llm_signal, quant_report, news_context,
) -> float:
  """درجة اتجاهية من -1 (هبوط) إلى +1 (صعود)."""
  score = 0.0
  weight = 0.0

  def _add(action: str, conf: float, w: float) -> None:
    nonlocal score, weight
    if action == "BUY":
      score += conf * w
      weight += w
    elif action == "SELL":
      score -= conf * w
      weight += w

  if signal:
    conf = float(signal.get("confidence", 5))
    if conf > 10:
      conf = conf / 10
    _add(signal.get("signal", "HOLD"), conf / 10, 0.35)

  if llm_signal:
    conf = float(llm_signal.get("confidence", 5))
    if conf > 10:
      conf = conf / 10
    _add(llm_signal.get("signal", "HOLD"), conf / 10, 0.2)

  if atie_report and atie_report.get("enabled"):
    action = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
    conf = float(atie_report.get("10_confidence_score", {}).get("overall", 0) or 0)
    _add(action, conf, 0.25)

  if quant_report and quant_report.get("enabled"):
    q_dir = quant_report.get("quant_direction")
    q_conf = 0.5
    sq = quant_report.get("signal_quality", {})
    if sq.get("grade") == "ممتازة":
      q_conf = 0.8
    elif sq.get("grade") == "جيدة":
      q_conf = 0.65
    _add(q_dir or "HOLD", q_conf, 0.1)

  if news_context:
    nd = news_context.get("direction")
    nconf = float(news_context.get("confidence", 0) or 0) / 10
    if nd == "UP":
      score += nconf * 0.1
      weight += 0.1
    elif nd == "DOWN":
      score -= nconf * 0.1
      weight += 0.1

  if weight > 0:
    return max(-1.0, min(1.0, score / weight))
  return 0.0


def _volatility_factor(df: pd.DataFrame, quant_report: Optional[dict]) -> float:
  if quant_report and quant_report.get("volatility_forecast", {}).get("ratio"):
    return float(quant_report["volatility_forecast"]["ratio"])
  recent = df["close"].pct_change().tail(20).std()
  if recent and not np.isnan(recent):
    return max(0.5, min(2.0, recent * 100))
  return 1.0


def _project_candle(
    index: int,
    prev_close: float,
    atr: float,
    direction_score: float,
    vol_factor: float,
    historical_accuracy: Optional[float],
    model_params: Optional[dict] = None,
) -> dict:
  mp = model_params or {}
  decay = 0.85 ** (index - 1)
  move_scale = float(mp.get("atr_move_scale", 1.0) or 1.0)
  noise_scale = float(mp.get("noise_scale", 1.0) or 1.0)
  move = direction_score * atr * vol_factor * decay * move_scale
  noise = atr * 0.15 * vol_factor * noise_scale

  open_p = prev_close
  close_p = open_p + move
  if direction_score >= 0.1:
    direction = "صعود" if move >= 0 else "صعود ضعيف"
    direction_en = "Bullish"
  elif direction_score <= -0.1:
    direction = "هبوط" if move <= 0 else "هبوط ضعيف"
    direction_en = "Bearish"
  else:
    direction = "محايد"
    direction_en = "Neutral"

  high_p = max(open_p, close_p) + noise
  low_p = min(open_p, close_p) - noise

  base_conf = 0.55 - (index - 1) * 0.12
  base_conf += abs(direction_score) * 0.25
  if historical_accuracy:
    base_conf += (historical_accuracy - 0.5) * 0.2
  confidence = round(max(0.15, min(0.92, base_conf)) * 100, 1)

  return {
    "index": index,
    "label": f"الشمعة {index}",
    "label_en": f"Candle {index}",
    "direction": direction,
    "direction_en": direction_en,
    "open": round(open_p, 5),
    "close": round(close_p, 5),
    "high": round(high_p, 5),
    "low": round(low_p, 5),
    "confidence": confidence,
  }


def _build_scenarios(candles: list, atie_report: Optional[dict], direction_score: float) -> tuple:
  if not candles:
    return {}, {}

  primary = candles[0]
  alt_dir = "هبوط" if direction_score > 0 else "صعود" if direction_score < 0 else "تذبذب"
  alt_dir_en = "Bearish" if direction_score > 0 else "Bullish" if direction_score < 0 else "Range"

  expected = {
    "headline": f"{primary['direction']} — إغلاق متوقع {primary['close']}",
    "headline_en": f"{primary['direction_en']} — expected close {primary['close']}",
    "path": [c["close"] for c in candles],
    "confidence": primary["confidence"],
  }

  alternative = {"headline": f"سيناريو بديل: {alt_dir}", "headline_en": f"Alternative: {alt_dir_en}", "confidence": round(primary["confidence"] * 0.6, 1)}

  if atie_report and atie_report.get("enabled"):
    alts = atie_report.get("13_alternative_scenarios", [])
    if alts:
      first = alts[0]
      alternative["headline"] = first.get("scenario", alternative["headline"])
      alternative["probability"] = first.get("probability")
      if first.get("target"):
        alternative["target"] = first["target"]

  return expected, alternative


def _overall_confidence(candles, signal, atie_report, historical_accuracy) -> float:
  if not candles:
    return 0.0
  avg = sum(c["confidence"] for c in candles) / len(candles)
  if signal and signal.get("fusion", {}).get("final_confidence"):
    avg = (avg + float(signal["fusion"]["final_confidence"]) * 10) / 2
  if atie_report and atie_report.get("enabled"):
    ac = atie_report.get("10_confidence_score", {}).get("overall", 0) or 0
    avg = (avg + ac * 100) / 2
  if historical_accuracy:
    avg *= 0.9 + historical_accuracy * 0.2
  return round(min(95, max(10, avg)), 1)


def _build_explanation(direction_score, signal, atie_report, llm_signal, quant_report, news_context, historical_accuracy) -> str:
  parts = []
  if llm_signal:
    parts.append(f"LLM: {llm_signal.get('signal')} (ثقة {llm_signal.get('confidence')})")
  if atie_report and atie_report.get("enabled"):
    act = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
    conf = atie_report.get("10_confidence_score", {}).get("overall", 0)
    parts.append(f"ATIE: {act} ({conf:.0%})")
  if signal and signal.get("fusion"):
    parts.append(f"دمج: {signal['fusion'].get('comparison', {}).get('status', '')}")
  if quant_report and quant_report.get("enabled"):
    parts.append(f"كمّي: {quant_report.get('summary', '')[:60]}")
  if news_context:
    parts.append(f"أخبار: {news_context.get('direction_label', news_context.get('direction', ''))}")
  if historical_accuracy is not None:
    parts.append(f"دقة تاريخية: {historical_accuracy:.0%}")
  parts.append(f"اتجاه مركّب: {'صعود' if direction_score > 0.1 else 'هبوط' if direction_score < -0.1 else 'محايد'}")
  return " | ".join(parts)


def _list_factors(signal, atie_report, llm_signal, quant_report, news_context) -> list[str]:
  factors = ["تحليل الشموع", "الأنماط السعرية", "المؤشرات الفنية"]
  if atie_report and atie_report.get("enabled"):
    factors.extend(["التحليل الإحصائي", "التحليل الرياضي", "تحليل السيناريوهات"])
  if llm_signal:
    factors.append("نتائج LLM")
  if quant_report and quant_report.get("enabled"):
    factors.append("التحليل الكمّي")
  if news_context:
    factors.append("الأخبار")
  if signal and signal.get("fusion"):
    factors.append("دمج الإشارات")
  return factors
