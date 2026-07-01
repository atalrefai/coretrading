"""
advanced_trading_intelligence.py — محرك ذكاء تداولي متقدم (ATIE)
تحليل علمي/إحصائي/سلوكي/هيكلي متعدد الطبقات مع اكتشاف الأنماط والتعلم المستمر.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Callable, Optional

import numpy as np
import pandas as pd
from loguru import logger

from src.adaptive_knowledge import AdaptiveKnowledgeStore
from src.atie_decision import (
    build_layer_breakdown,
    compute_composite,
    compute_expected_value,
    dedupe_layer_scores,
    fuse_llm_atie_signals,
    kelly_fraction,
    score_layers,
    score_to_signal,
    spread_cost_in_r_units,
)
from src.atie_plugins import run_registered_layers
from src.atie_calibration import build_reliability_diagram, calibrate_confidence
from src.atie_pattern_fast import discover_patterns_fast, discover_patterns_legacy, pattern_layer_config
from src.indicators import column_series, dedupe_columns, detect_candle_patterns, find_support_resistance, row_scalar


class AdvancedTradingIntelligenceEngine:
    """محرك التحليل الذكي المتقدم — يدمج 6 طبقات تحليلية لاتخاذ قرار شامل."""

    LAYER_WEIGHTS_DEFAULT = {
        "candlestick": 0.15,
        "statistical": 0.15,
        "behavioral": 0.12,
        "structural": 0.18,
        "mtf": 0.15,
        "patterns": 0.15,
        "knowledge": 0.10,
    }

    def __init__(self, config: Optional[dict] = None) -> None:
        self._full_config = config or {}
        cfg = self._full_config.get("intelligence_engine", {})
        self.enabled = cfg.get("enabled", True)
        self.auto_trade = cfg.get("auto_trade", False)
        self.min_confidence = cfg.get("min_confidence", 0.55)
        self.prediction_horizon_hours = float(cfg.get("prediction_horizon_hours", 4))
        self.calibration_min_samples = int(cfg.get("knowledge", {}).get("calibration_min_samples", 8))
        self.knowledge = AdaptiveKnowledgeStore(config=cfg.get("knowledge", {}))
        weights = self.knowledge._data.get("layer_weights", {})
        self.layer_weights = weights if weights else dict(self.LAYER_WEIGHTS_DEFAULT)
        self._pattern_cfg = pattern_layer_config(self._full_config)
        self._stat_lookback = int(cfg.get("statistical_lookback", 350))

    LAYER_STAGE_IDS = {
        "candlestick": "layer_candle",
        "statistical": "layer_statistical",
        "behavioral": "layer_behavioral",
        "structural": "layer_structural",
        "mtf": "layer_mtf",
        "patterns": "layer_patterns",
    }

    def analyze(
        self,
        df: pd.DataFrame,
        row: pd.Series,
        symbol: str,
        timeframe: str,
        condition: str,
        mtf_data: Optional[dict] = None,
        precomputed: Optional[dict] = None,
        llm_signal: Optional[dict] = None,
        on_layer: Optional[Callable[[str, str, str], None]] = None,
        tick: Optional[dict] = None,
    ) -> dict:
        """تشغيل التحليل الكامل وإرجاع التقرير."""
        if not self.enabled:
            return {"enabled": False}

        df = dedupe_columns(df)
        if row.name in df.index:
            row = df.loc[row.name]
        elif len(df) >= 2:
            row = df.iloc[-2]
        else:
            row = df.iloc[-1]

        precomputed = precomputed or {}
        mtf_data = mtf_data or {}

        layer_results = self._run_layers_parallel(
            df, row, condition, mtf_data, precomputed, on_layer=on_layer, symbol=symbol,
        )
        candle = layer_results["candlestick"]
        statistical = layer_results["statistical"]
        behavioral = layer_results["behavioral"]
        structural = layer_results["structural"]
        mtf = layer_results["mtf"]
        patterns = layer_results["patterns"]
        ai_patterns = layer_results["ai_patterns"]

        def _phase(stage_id: str, status: str, detail: str = "") -> None:
            if on_layer:
                on_layer(stage_id, status, detail)

        _phase("layer_knowledge", "active", "مطابقة المعرفة التكيفية...")
        knowledge_ctx = self._build_knowledge_context(
            patterns, ai_patterns, similar=patterns.get("_similar_full"),
        )
        patterns.pop("_similar_full", None)
        _phase(
            "layer_knowledge", "done",
            f"{len(knowledge_ctx.get('matching_patterns', []))} نمط مطابق",
        )

        _phase("decision", "active", "دمج الطبقات وحساب الثقة...")
        layer_scores = score_layers(
            candle, statistical, behavioral, structural, mtf, patterns, knowledge_ctx,
        )
        layer_scores = dedupe_layer_scores(layer_scores)
        layer_breakdown = build_layer_breakdown(layer_scores, self.layer_weights)
        decision = _build_decision(
            layer_scores, self.layer_weights, candle, statistical,
            behavioral, structural, mtf, patterns, knowledge_ctx, llm_signal,
            layer_breakdown=layer_breakdown,
        )
        action = decision.get("decision", {}).get("action", "HOLD")
        conf = decision.get("confidence", {}).get("overall", 0)
        _phase("decision", "done", f"قرار: {action} — ثقة {conf:.0%}")

        cal_result = calibrate_confidence(
            self.knowledge._data,
            decision.get("confidence", {}).get("overall", 0),
            min_samples=self.calibration_min_samples,
        )
        if cal_result.get("calibrated_available"):
            decision["confidence"]["overall"] = cal_result["calibrated"]
            decision["confidence"]["label"] = (
                "عالية" if cal_result["calibrated"] >= 0.7
                else "متوسطة" if cal_result["calibrated"] >= 0.45 else "منخفضة"
            )
        decision["confidence"]["calibration"] = cal_result

        entry_price = row_scalar(row, "close") if "close" in row.index else 0.0
        mgmt_preview = _trade_management_plan(
            decision, row, statistical,
        )
        sl_preview = mgmt_preview.get("stop_loss")
        spread_r = 0.0
        if tick and entry_price > 0:
            bid = float(tick.get("bid") or 0)
            ask = float(tick.get("ask") or 0)
            if bid > 0 and ask > 0:
                spread_r = spread_cost_in_r_units(ask - bid, entry_price, sl_preview or entry_price * 0.995)

        ev_base = compute_expected_value(
            statistical.get("target_hit_probability", 0.5),
            statistical.get("risk_reward_ratio", 2.0),
            spread_cost_pct=spread_r,
        )
        kelly = kelly_fraction(
            statistical.get("target_hit_probability", 0.5),
            statistical.get("risk_reward_ratio", 2.0),
        )
        expected_value_section = {**ev_base, **kelly, "spread_cost_r": round(spread_r, 4)}

        plugin_layers = run_registered_layers(df, row, config=self._full_config)
        session_section = plugin_layers.get("session") or {}
        if session_section.get("recommendation") == "avoid":
            audit = decision.setdefault("audit", {})
            audit["session_gate"] = "avoid"
            decision.setdefault("reasons", []).append({
                "source": "session",
                "reason": session_section.get("note", "جلسة ضعيفة"),
                "weight": -0.15,
            })
        ai_discoveries = _build_ai_discoveries(
            candle, statistical, behavioral, structural, mtf, patterns, ai_patterns, decision,
        )
        new_knowledge = _extract_new_knowledge(candle, statistical, behavioral, structural, ai_patterns)
        learning_updates = _build_learning_updates(self.knowledge, layer_scores, decision)

        report = {
            "enabled": True,
            "generated_at": datetime.now().isoformat(),
            "symbol": symbol,
            "timeframe": timeframe,
            "1_executive_summary": _executive_summary(decision, condition, candle, statistical),
            "2_market_structure": structural,
            "3_candle_intelligence": candle,
            "4_statistical_analysis": statistical,
            "5_behavioral_analysis": behavioral,
            "6_pattern_recognition": patterns,
            "7_ai_discovered_patterns": ai_patterns,
            "8_ai_discoveries": ai_discoveries,
            "9_learned_knowledge": knowledge_ctx,
            "10_confidence_score": decision.get("confidence", {}),
            "11_risk_assessment": _risk_assessment(df, row, decision, statistical),
            "12_trading_decision": decision.get("decision", {}),
            "13_alternative_scenarios": decision.get("alternatives", []),
            "14_trade_management_plan": _trade_management_plan(decision, row, statistical),
            "15_reasons_behind_decision": decision.get("reasons", []),
            "16_learning_updates": learning_updates,
            "17_layer_breakdown": layer_breakdown,
            "18_decision_audit": decision.get("audit", {}),
            "19_mtf_detail": _build_mtf_report_section(mtf_data, mtf),
            "20_expected_value": expected_value_section,
            "21_calibration": {
                **cal_result,
                "reliability_diagram": build_reliability_diagram(self.knowledge._data),
            },
            "23_session": session_section,
            "24_position_sizing": {
                "method": "half_kelly",
                "recommended_risk_pct": expected_value_section.get("recommended_risk_pct"),
                "full_kelly": expected_value_section.get("full_kelly"),
                "spread_cost_r": expected_value_section.get("spread_cost_r"),
            },
            "layer_scores": layer_scores,
            "new_knowledge": new_knowledge,
            "prediction_id": None,
            "report_version": 4,
        }

        try:
            pred_id = self.knowledge.record_prediction({
                "signal": decision.get("decision", {}).get("action", "HOLD"),
                "confidence": decision.get("confidence", {}).get("overall", 0),
                "scenario": decision.get("decision", {}).get("primary_scenario", ""),
                "layers_used": list(layer_scores.keys()),
                "price": row_scalar(row, "close") if "close" in row.index else None,
                "horizon_hours": self.prediction_horizon_hours,
            })
            report["prediction_id"] = pred_id
            # ملاحظة: التعلّم من التحليل يتم عبر schedule_knowledge_update لدى المُستدعي
            # (atie_runner). أُزيل الخيط الداخلي المكرّر لتفادي ازدواج العدّ (إصلاح P11).
        except Exception as e:
            logger.debug(f"ATIE knowledge update: {e}")

        return report

    def _run_layers_parallel(
        self, df, row, condition, mtf_data, precomputed, on_layer=None, symbol: str = "",
    ) -> dict[str, Any]:
        """تشغيل الطبقات التحليلية في خيوط متوازية."""
        results: dict[str, Any] = {}
        mtf_bars = int(self._full_config.get("intelligence_engine", {}).get("mtf_bars", 120))
        layer_meta = {
            "candlestick": (_analyze_candlestick, "تحليل الشموع"),
            "statistical": (_analyze_statistical, "التحليل الإحصائي"),
            "behavioral": (_analyze_behavioral, "التحليل السلوكي"),
            "structural": (_analyze_structural, "التحليل الهيكلي"),
            "mtf": (lambda: _analyze_mtf_lazy(mtf_data, symbol, mtf_bars), "تحليل MTF"),
            "patterns": (None, "اكتشاف الأنماط"),
        }

        def _run_layer(name: str, fn) -> None:
            stage_id = self.LAYER_STAGE_IDS.get(name, name)
            if on_layer:
                on_layer(stage_id, "active", layer_meta[name][1])
            try:
                if name == "patterns":
                    p, ai = _analyze_patterns(
                        df, row, precomputed, self.knowledge, self._pattern_cfg,
                    )
                    results["patterns"] = p
                    results["ai_patterns"] = ai
                    detail = p.get("summary", "اكتمل")
                else:
                    results[name] = fn(df, row) if name != "mtf" else fn()
                    detail = results[name].get("summary", "اكتمل") if isinstance(results[name], dict) else "اكتمل"
                if on_layer:
                    on_layer(stage_id, "done", detail)
            except Exception as e:
                logger.warning(f"ATIE layer {name} failed: {e}")
                if on_layer:
                    on_layer(stage_id, "error", str(e))
                if name == "patterns":
                    results["patterns"] = {}
                    results["ai_patterns"] = []
                else:
                    results[name] = {}

        tasks = []
        with ThreadPoolExecutor(max_workers=6, thread_name_prefix="ATIE-Layer") as pool:
            for name, (fn, _) in layer_meta.items():
                if name == "patterns":
                    tasks.append(pool.submit(_run_layer, name, None))
                elif name == "mtf":
                    tasks.append(pool.submit(_run_layer, name, fn))
                elif name == "statistical":
                    tasks.append(pool.submit(
                        _run_layer, name,
                        lambda d, r: _analyze_statistical(d, r, lookback=self._stat_lookback),
                    ))
                elif name == "behavioral":
                    tasks.append(pool.submit(_run_layer, name, lambda d, r: _analyze_behavioral(d, r, condition)))
                elif name == "structural":
                    tasks.append(pool.submit(_run_layer, name, lambda d, r: _analyze_structural(d, r, precomputed)))
                else:
                    tasks.append(pool.submit(_run_layer, name, fn))
            for f in as_completed(tasks, timeout=120):
                try:
                    f.result()
                except Exception as e:
                    logger.warning(f"ATIE layer task failed: {e}")

        return {
            "candlestick": results.get("candlestick", {}),
            "statistical": results.get("statistical", {}),
            "behavioral": results.get("behavioral", {}),
            "structural": results.get("structural", {}),
            "mtf": results.get("mtf", {}),
            "patterns": results.get("patterns", {}),
            "ai_patterns": results.get("ai_patterns", []),
        }

    def _build_knowledge_context(
        self, patterns: dict, ai_patterns: list, similar: Optional[list] = None,
    ) -> dict:
        store_status = self.knowledge.get_status()
        feat_sig = patterns.get("feature_signature") or {}
        if similar is None and feat_sig:
            similar = self.knowledge.find_similar_patterns(
                feat_sig,
                threshold=0.7,
                limit=self._pattern_cfg.get("similar_limit", 40),
            )
        similar = similar or []
        return {
            "store_status": store_status,
            "matching_patterns": similar[:5],
            "learned_rules": self.knowledge._data.get("learned_rules", [])[:5],
            "statistical_relations": self.knowledge._data.get("statistical_relations", [])[:5],
            "behavioral_relations": self.knowledge._data.get("behavioral_relations", [])[:5],
            "current_patterns": patterns.get("active_patterns", []),
        }

    def fuse_with_llm_signal(self, atie_report: dict, llm_signal: dict) -> dict:
        """دمج قرار ATIE مع إشارة LLM — مسار موحّد عبر atie_decision."""
        return fuse_llm_atie_signals(llm_signal, atie_report, self.min_confidence)


# ─── Candlestick Intelligence ────────────────────────────────────────────────

def _analyze_candlestick(df: pd.DataFrame, row: pd.Series) -> dict:
    c_open, c_close = row_scalar(row, "open"), row_scalar(row, "close")
    c_high, c_low = row_scalar(row, "high"), row_scalar(row, "low")
    body = abs(c_close - c_open)
    full_range = c_high - c_low
    body_ratio = body / full_range if full_range > 0 else 0
    upper_wick = c_high - max(c_open, c_close)
    lower_wick = min(c_open, c_close) - c_low
    is_bullish = c_close > c_open

    buyer_strength = lower_wick / full_range if full_range > 0 else 0
    seller_strength = upper_wick / full_range if full_range > 0 else 0

    single = {
        "type": "صاعدة" if is_bullish else "هابطة",
        "body_ratio": round(body_ratio, 3),
        "upper_wick_ratio": round(upper_wick / full_range, 3) if full_range > 0 else 0,
        "lower_wick_ratio": round(lower_wick / full_range, 3) if full_range > 0 else 0,
        "buyer_strength": round(buyer_strength, 3),
        "seller_strength": round(seller_strength, 3),
        "rejection_zone": "أعلى" if seller_strength > 0.4 else "أسفل" if buyer_strength > 0.4 else "لا يوجد",
    }

    sequence = []
    rejections, acceptances = [], []
    for i in range(-5, 0):
        if abs(i) > len(df):
            continue
        bar = df.iloc[i]
        b_open, b_close = row_scalar(bar, "open"), row_scalar(bar, "close")
        b_high, b_low = row_scalar(bar, "high"), row_scalar(bar, "low")
        br = abs(b_close - b_open)
        rng = b_high - b_low
        if rng > 0:
            uw = b_high - max(b_open, b_close)
            lw = min(b_open, b_close) - b_low
            if uw / rng > 0.45:
                rejections.append(str(df.index[i]))
            if lw / rng > 0.45:
                acceptances.append(str(df.index[i]))
            sequence.append("صاعد" if b_close > b_open else "هابط")

    patterns = detect_candle_patterns(df)
    formations = []
    if len(df) >= 3:
        a, b, c3 = df.iloc[-3], df.iloc[-2], df.iloc[-1]
        if (
            row_scalar(a, "close") > row_scalar(a, "open")
            and row_scalar(b, "close") > row_scalar(b, "open")
            and row_scalar(c3, "close") > row_scalar(c3, "open")
        ):
            formations.append("ثلاث صاعدة متتالية")
        if (
            row_scalar(a, "close") < row_scalar(a, "open")
            and row_scalar(b, "close") < row_scalar(b, "open")
            and row_scalar(c3, "close") < row_scalar(c3, "open")
        ):
            formations.append("ثلاث هابطة متتالية")

    behavior_shift = "زخم صاعد" if sequence.count("صاعد") >= 3 else "زخم هابط" if sequence.count("هابط") >= 3 else "مختلط"

    return {
        "current_candle": single,
        "sequence": sequence,
        "formations": formations,
        "known_patterns": patterns,
        "rejection_zones": rejections[-3:],
        "acceptance_zones": acceptances[-3:],
        "behavior_shift": behavior_shift,
        "bias": "BUY" if buyer_strength > seller_strength + 0.1 else "SELL" if seller_strength > buyer_strength + 0.1 else "NEUTRAL",
        "summary": f"شمعة {single['type']} — قوة المشترين {buyer_strength:.0%} — {behavior_shift}",
    }


# ─── Statistical Analysis ────────────────────────────────────────────────────

def _analyze_statistical(df: pd.DataFrame, row: pd.Series, lookback: int = 350) -> dict:
    work = df.iloc[-lookback:] if len(df) > lookback else df
    closes = work["close"].values
    returns = np.diff(closes) / closes[:-1] if len(closes) > 1 else np.array([0])
    volatility = float(np.std(returns[-20:])) if len(returns) >= 20 else float(np.std(returns))
    hist_vol = float(np.std(returns)) if len(returns) > 0 else volatility
    vol_ratio = volatility / hist_vol if hist_vol > 0 else 1.0

    trend = int(row_scalar(row, "Trend"))
    rsi = row_scalar(row, "RSI", 50.0)
    atr = row_scalar(row, "ATR")
    price = row_scalar(row, "close")

    trend_continuation = _calc_trend_continuation_prob(work, trend)
    reversal_prob = _calc_reversal_prob(work, rsi, trend)
    target_prob = _calc_target_prob(work, price, atr, trend)
    sl_prob = _calc_sl_prob(work, price, atr, trend)

    pattern_success = _historical_pattern_success(work)
    move_strength = _move_strength_vs_history(work)

    risk = atr * 1.5
    reward = atr * 3.0
    rr_ratio = reward / risk if risk > 0 else 0

    return {
        "_trend": trend,
        "trend_direction": "BUY" if trend > 0 else "SELL" if trend < 0 else "NEUTRAL",
        "trend_continuation_probability": round(trend_continuation, 3),
        "reversal_probability": round(reversal_prob, 3),
        "target_hit_probability": round(target_prob, 3),
        "stop_loss_hit_probability": round(sl_prob, 3),
        "pattern_success_rate": pattern_success,
        "pattern_frequency": _pattern_frequency(df),
        "risk_reward_ratio": round(rr_ratio, 2),
        "standard_deviation": round(volatility, 6),
        "volatility": round(volatility, 6),
        "volatility_vs_history": round(vol_ratio, 2),
        "move_strength_vs_history": move_strength,
        "summary": (
            f"استمرار الاتجاه {trend_continuation:.0%} | انعكاس {reversal_prob:.0%} | "
            f"تذبذب {vol_ratio:.1f}x من المعدل"
        ),
    }


def _calc_trend_continuation_prob(df: pd.DataFrame, trend: int) -> float:
    if len(df) < 30:
        return 0.5
    trends = []
    for i in range(-30, -1):
        t = 1 if df.iloc[i]["EMA_9"] > df.iloc[i]["EMA_21"] else -1
        trends.append(t)
    same = sum(1 for t in trends if t == trend)
    adx = float(df.iloc[-1].get("ADX", 20))
    base = same / len(trends) if trends else 0.5
    if adx > 25:
        base = min(0.85, base + 0.1)
    return base


def _rsi_bucket(rsi: float) -> str:
    if rsi >= 65:
        return "overbought"
    if rsi <= 35:
        return "oversold"
    return "neutral"


def _calc_reversal_prob(df: pd.DataFrame, rsi: float, trend: int, lookahead: int = 5) -> float:
    """احتمال انعكاس مُعايَر تجريبياً: التكرار التاريخي لانعكاس الاتجاه خلال
    الشموع القادمة ضمن نفس نطاق RSI ونفس الاتجاه (بدل القيم الثابتة — إصلاح P9)."""
    if len(df) < 40 or trend == 0:
        return 0.25
    closes = df["close"].to_numpy(dtype=float)
    rsis = df["RSI"].to_numpy(dtype=float) if "RSI" in df.columns else None
    emas9 = df["EMA_9"].to_numpy(dtype=float) if "EMA_9" in df.columns else None
    emas21 = df["EMA_21"].to_numpy(dtype=float) if "EMA_21" in df.columns else None
    bucket = _rsi_bucket(rsi)
    n = len(df) - lookahead - 1
    if n < 8:
        return 0.3
    idx = np.arange(n, dtype=int)
    if emas9 is not None and emas21 is not None:
        t_i = np.where(emas9[:n] > emas21[:n], 1, -1)
    else:
        prev_idx = np.maximum(0, np.arange(n) - 1)
        t_i = np.where(closes[:n] > closes[prev_idx], 1, -1)
    mask = t_i == trend
    if rsis is not None:
        buckets = np.array([_rsi_bucket(x) for x in rsis[:n]])
        mask &= buckets == bucket
    matches = int(np.sum(mask))
    if matches < 8:
        return 0.3
    future = closes[idx[mask] + lookahead] - closes[idx[mask]]
    events = int(np.sum((future < 0) if trend == 1 else (future > 0)))
    return round(min(0.9, max(0.05, (events + 1) / (matches + 2))), 3)


def _first_passage_probs(df: pd.DataFrame, trend: int,
                         target_mult: float = 2.0, sl_mult: float = 1.5,
                         horizon: int = 12) -> tuple[float, float]:
    """تقدير first-passage (triple-barrier) — مسح متجهّي سريع."""
    if trend == 0 or "ATR" not in df.columns or len(df) < horizon + 20:
        return 0.5, 0.4
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    atrs = df["ATR"].to_numpy(dtype=float)
    n = len(df) - horizon - 1
    if n < 15:
        return 0.5, 0.4

    idx = np.arange(n, dtype=int)
    atr_i = atrs[:n]
    valid = np.isfinite(atr_i) & (atr_i > 0)
    if int(np.sum(valid)) < 15:
        return 0.5, 0.4
    idx = idx[valid]
    atr_i = atr_i[valid]
    entry = closes[idx]

    if trend == 1:
        target = entry + target_mult * atr_i
        stop = entry - sl_mult * atr_i
    else:
        target = entry - target_mult * atr_i
        stop = entry + sl_mult * atr_i

    tp_first = sl_first = 0
    unresolved = np.ones(idx.size, dtype=bool)
    for j in range(1, horizon + 1):
        hi = highs[idx + j]
        lo = lows[idx + j]
        if trend == 1:
            tp_hit = hi >= target
            sl_hit = lo <= stop
        else:
            tp_hit = lo <= target
            sl_hit = hi >= stop
        both = unresolved & tp_hit & sl_hit
        sl_first += int(np.sum(both))
        tp_only = unresolved & tp_hit & ~sl_hit
        sl_only = unresolved & sl_hit & ~tp_hit
        tp_first += int(np.sum(tp_only))
        sl_first += int(np.sum(sl_only))
        unresolved &= ~(both | tp_only | sl_only)
        if not np.any(unresolved):
            break
    trials = idx.size
    target_prob = round((tp_first + 1) / (trials + 2), 3)
    sl_prob = round((sl_first + 1) / (trials + 2), 3)
    return target_prob, sl_prob


def _calc_target_prob(df: pd.DataFrame, price: float, atr: float, trend: int) -> float:
    return _first_passage_probs(df, trend)[0]


def _calc_sl_prob(df: pd.DataFrame, price: float, atr: float, trend: int) -> float:
    return _first_passage_probs(df, trend)[1]


def _historical_pattern_success(df: pd.DataFrame) -> dict:
    results = {}
    for lookback in [5, 10, 20]:
        if len(df) < lookback + 5:
            continue
        wins = 0
        total = 0
        for i in range(len(df) - lookback - 5, len(df) - 5):
            direction = 1 if df.iloc[i]["close"] > df.iloc[i]["open"] else -1
            future = df.iloc[i + 1]["close"] - df.iloc[i]["close"]
            if direction * future > 0:
                wins += 1
            total += 1
        results[f"{lookback}_bar_momentum"] = round(wins / total, 3) if total > 0 else 0.5
    return results


def _pattern_frequency(df: pd.DataFrame) -> dict:
    patterns = detect_candle_patterns(df)
    freq = {}
    for p in patterns:
        freq[p] = freq.get(p, 0) + 1
    return freq


def _move_strength_vs_history(df: pd.DataFrame) -> dict:
    if len(df) < 50:
        return {"ratio": 1.0, "label": "غير كافٍ"}
    recent = abs(df["close"].iloc[-1] - df["close"].iloc[-5])
    avg_move = abs(df["close"].diff()).tail(50).mean()
    ratio = recent / avg_move if avg_move > 0 else 1.0
    label = "قوي جداً" if ratio > 2 else "قوي" if ratio > 1.3 else "ضعيف" if ratio < 0.7 else "طبيعي"
    return {"ratio": round(ratio, 2), "label": label}


# ─── Behavioral Analysis ───────────────────────────────────────────────────

def _analyze_behavioral(df: pd.DataFrame, row: pd.Series, condition: str) -> dict:
    vol_ratio = row_scalar(row, "Volume_Ratio", 1.0)
    rsi = row_scalar(row, "RSI", 50.0)
    mfi = row_scalar(row, "MFI", 50.0)
    obv_trend = "صاعد" if len(df) > 5 and df["OBV"].iloc[-1] > df["OBV"].iloc[-5] else "هابط"
    momentum = row_scalar(row, "Momentum")

    market_behavior = _classify_market_behavior(df, condition)
    buyer_behavior = _classify_participant("buyer", rsi, mfi, vol_ratio, momentum)
    seller_behavior = _classify_participant("seller", rsi, mfi, vol_ratio, -momentum)
    momentum_phase = _momentum_phase(df)
    accumulation = _detect_accumulation_distribution(df)
    fear_greed = _fear_greed_index(rsi, mfi, vol_ratio)
    transition = _trend_transition_phase(df)

    return {
        "market_behavior": market_behavior,
        "buyer_behavior": buyer_behavior,
        "seller_behavior": seller_behavior,
        "momentum_changes": momentum_phase,
        "accumulation_phase": accumulation.get("phase", "غير محدد"),
        "distribution_phase": accumulation.get("distribution", False),
        "fear_greed_zones": fear_greed,
        "trend_transition": transition,
        "summary": f"{market_behavior} — {accumulation.get('phase', '')} — {fear_greed.get('zone', '')}",
        "bias": accumulation.get("bias", "NEUTRAL"),
    }


def _classify_market_behavior(df: pd.DataFrame, condition: str) -> str:
    mapping = {
        "trending_up": "سوق اتجاهي صاعد — المشترون يسيطرون",
        "trending_down": "سوق اتجاهي هابط — البائعون يسيطرون",
        "ranging": "سوق عرضي — توازن بين المشترين والبائعين",
        "volatile": "سوق متقلب — عدم يقين عالٍ",
    }
    return mapping.get(condition, condition)


def _classify_participant(side: str, rsi: float, mfi: float, vol: float, momentum: float) -> str:
    if side == "buyer":
        if rsi < 40 and momentum > 0:
            return "شراء تراكمي — دخول تدريجي"
        if rsi > 60 and vol > 1.5:
            return "شراء عدواني — FOMO محتمل"
        if momentum < 0:
            return "مشترون منسحبون"
        return "نشاط شرائي معتدل"
    if rsi > 60 and momentum < 0:
        return "بيع تراكمي — توزيع تدريجي"
    if rsi < 40 and vol > 1.5:
        return "بيع ذعر — panic selling"
    if momentum > 0:
        return "بائعون منسحبون"
    return "نشاط بيعي معتدل"


def _momentum_phase(df: pd.DataFrame) -> str:
    if len(df) < 10:
        return "غير محدد"
    mom = df["Momentum"].tail(10)
    if mom.iloc[-1] > mom.iloc[-5] > mom.iloc[-10]:
        return "تسارع الزخم"
    if mom.iloc[-1] < mom.iloc[-5] < mom.iloc[-10]:
        return "تباطؤ الزخم"
    return "زخم مستقر"


def _detect_accumulation_distribution(df: pd.DataFrame) -> dict:
    if len(df) < 20:
        return {"phase": "غير محدد", "bias": "NEUTRAL", "distribution": False}
    price_range = df["high"].tail(20).max() - df["low"].tail(20).min()
    vol_trend = df["tick_volume"].tail(10).mean() / df["tick_volume"].tail(20).head(10).mean()
    price_change = abs(df["close"].iloc[-1] - df["close"].iloc[-20])
    tight_range = price_change < price_range * 0.3

    if tight_range and vol_trend > 1.2:
        return {"phase": "تجميع (Accumulation)", "bias": "BUY", "distribution": False}
    if tight_range and vol_trend < 0.8:
        return {"phase": "تصريف (Distribution)", "bias": "SELL", "distribution": True}
    return {"phase": "حركة اتجاهية", "bias": "NEUTRAL", "distribution": False}


def _fear_greed_index(rsi: float, mfi: float, vol: float) -> dict:
    score = (rsi + mfi) / 2
    if score >= 75:
        zone = "طمع شديد (Extreme Greed)"
    elif score >= 60:
        zone = "طمع (Greed)"
    elif score <= 25:
        zone = "ذعر شديد (Extreme Fear)"
    elif score <= 40:
        zone = "خوف (Fear)"
    else:
        zone = "محايد"
    return {"score": round(score, 1), "zone": zone, "volume_factor": round(vol, 2)}


def _trend_transition_phase(df: pd.DataFrame) -> str:
    if len(df) < 30:
        return "غير محدد"
    ema9 = df["EMA_9"].iloc[-1]
    ema21 = df["EMA_21"].iloc[-1]
    ema9_prev = df["EMA_9"].iloc[-5]
    ema21_prev = df["EMA_21"].iloc[-5]
    if ema9 > ema21 and ema9_prev <= ema21_prev:
        return "انتقال صاعد — تقاطع ذهبي"
    if ema9 < ema21 and ema9_prev >= ema21_prev:
        return "انتقال هابط — تقاطع ميت"
    return "لا انتقال — استمرار الاتجاه الحالي"


# ─── Structural Analysis ───────────────────────────────────────────────────

def _analyze_structural(df: pd.DataFrame, row: pd.Series, precomputed: dict) -> dict:
    levels = precomputed.get("levels") or find_support_resistance(df)
    bos = _detect_bos(df)
    choch = _detect_choch(df)
    order_blocks = _detect_order_blocks(df)
    fvgs = _detect_fvg(df)
    liquidity = _detect_liquidity_zones(df)
    supply_demand = _detect_supply_demand(df, levels)

    structure = _classify_market_structure(df)

    return {
        "market_structure": structure,
        "break_of_structure": bos,
        "change_of_character": choch,
        "liquidity_zones": liquidity,
        "order_blocks": order_blocks,
        "fair_value_gaps": fvgs,
        "supply_demand": supply_demand,
        "support_resistance": levels,
        "bias": bos.get("bias", "NEUTRAL"),
        "summary": f"{structure} — {bos.get('type', 'لا BOS')} — {len(fvgs)} فجوة قيمة عادلة",
    }


def _classify_market_structure(df: pd.DataFrame) -> str:
    if len(df) < 20:
        return "غير محدد"
    highs = [df["high"].iloc[i] for i in range(-20, 0)]
    lows = [df["low"].iloc[i] for i in range(-20, 0)]
    hh = sum(1 for i in range(1, len(highs)) if highs[i] > highs[i - 1])
    hl = sum(1 for i in range(1, len(lows)) if lows[i] > lows[i - 1])
    lh = sum(1 for i in range(1, len(highs)) if highs[i] < highs[i - 1])
    ll = sum(1 for i in range(1, len(lows)) if lows[i] < lows[i - 1])
    if hh >= 3 and hl >= 3:
        return "هيكل صاعد (Higher Highs + Higher Lows)"
    if lh >= 3 and ll >= 3:
        return "هيكل هابط (Lower Highs + Lower Lows)"
    return "هيكل مختلط / عرضي"


def _detect_bos(df: pd.DataFrame) -> dict:
    if len(df) < 15:
        return {"detected": False, "type": "لا يوجد", "bias": "NEUTRAL"}
    swing_high = df["high"].iloc[-15:-2].max()
    swing_low = df["low"].iloc[-15:-2].min()
    close = df["close"].iloc[-1]
    if close > swing_high:
        return {"detected": True, "type": "BOS صاعد", "level": float(swing_high), "bias": "BUY"}
    if close < swing_low:
        return {"detected": True, "type": "BOS هابط", "level": float(swing_low), "bias": "SELL"}
    return {"detected": False, "type": "لا يوجد", "bias": "NEUTRAL"}


def _detect_choch(df: pd.DataFrame) -> dict:
    if len(df) < 25:
        return {"detected": False, "type": "لا يوجد"}
    mid = len(df) // 2
    first_trend = 1 if df["close"].iloc[mid] > df["close"].iloc[0] else -1
    recent_trend = 1 if df["close"].iloc[-1] > df["close"].iloc[-10] else -1
    if first_trend != recent_trend:
        return {
            "detected": True,
            "type": "CHoCH صاعد" if recent_trend == 1 else "CHoCH هابط",
            "bias": "BUY" if recent_trend == 1 else "SELL",
        }
    return {"detected": False, "type": "لا يوجد"}


def _detect_order_blocks(df: pd.DataFrame) -> list:
    blocks = []
    for i in range(-10, -2):
        if abs(i) > len(df) - 1:
            continue
        bar = df.iloc[i]
        next_bar = df.iloc[i + 1]
        move = next_bar["close"] - next_bar["open"]
        body = abs(bar["close"] - bar["open"])
        if body > 0 and abs(move) > body * 2:
            blocks.append({
                "type": "Bullish OB" if move > 0 and bar["close"] < bar["open"] else "Bearish OB",
                "zone": [float(bar["low"]), float(bar["high"])],
                "index": str(df.index[i]),
            })
    return blocks[-3:]


def _detect_fvg(df: pd.DataFrame) -> list:
    gaps = []
    for i in range(3, min(12, len(df))):
        idx = -i
        c1 = df.iloc[idx - 2]
        c3 = df.iloc[idx]
        if c3["low"] > c1["high"]:
            gaps.append({"type": "Bullish FVG", "zone": [float(c1["high"]), float(c3["low"])]})
        if c3["high"] < c1["low"]:
            gaps.append({"type": "Bearish FVG", "zone": [float(c3["high"]), float(c1["low"])]})
    return gaps[-3:]


def _detect_liquidity_zones(df: pd.DataFrame) -> list:
    zones = []
    for i in range(-30, -2):
        if abs(i) > len(df) - 3:
            continue
        h = df["high"].iloc[i]
        if h == df["high"].iloc[i - 2:i + 3].max():
            zones.append({"type": "Buy-side Liquidity", "price": float(h)})
        lo = df["low"].iloc[i]
        if lo == df["low"].iloc[i - 2:i + 3].min():
            zones.append({"type": "Sell-side Liquidity", "price": float(lo)})
    return zones[-4:]


def _detect_supply_demand(df: pd.DataFrame, levels: dict) -> dict:
    price = float(df["close"].iloc[-1])
    supports = levels.get("support", [])
    resistances = levels.get("resistance", [])
    near_support = any(abs(price - s) / price < 0.003 for s in supports) if supports else False
    near_resistance = any(abs(price - r) / price < 0.003 for r in resistances) if resistances else False
    return {
        "near_demand": near_support,
        "near_supply": near_resistance,
        "demand_zones": supports[:2],
        "supply_zones": resistances[:2],
    }


# ─── Multi-Timeframe ───────────────────────────────────────────────────────

def _analyze_mtf_lazy(mtf_data: dict, symbol: str, bars: int = 120) -> dict:
    """MTF — يُحمَّل عند الحاجة داخل خيط الطبقة إن لم يكن جاهزاً."""
    data = mtf_data or {}
    if not data.get("timeframes") and symbol:
        try:
            from src.mtf_analyzer import MTFAnalyzer
            data = MTFAnalyzer(symbol).analyze_all_timeframes(bars=bars)
        except Exception:
            data = {}
    return _analyze_mtf(data)


def _analyze_mtf(mtf_data: dict) -> dict:
    if not mtf_data:
        return {"available": False, "summary": "بيانات MTF غير متوفرة"}

    timeframes = mtf_data.get("timeframes", {})
    trends = {tf: data.get("trend", "NEUTRAL") for tf, data in timeframes.items()}
    confluence = mtf_data.get("confluence_score", 0)
    consensus = mtf_data.get("recommended_action", "HOLD")

    bullish = sum(1 for t in trends.values() if t == "BULLISH")
    bearish = sum(1 for t in trends.values() if t == "BEARISH")
    primary = "BULLISH" if bullish > bearish else "BEARISH" if bearish > bullish else "NEUTRAL"
    secondary = "NEUTRAL"
    if timeframes.get("H4", {}).get("trend") != timeframes.get("M15", {}).get("trend"):
        secondary = timeframes.get("M15", {}).get("trend", "NEUTRAL")

    alignment = round(max(bullish, bearish) / max(len(trends), 1), 2)

    return {
        "available": True,
        "timeframes": trends,
        "primary_trend": primary,
        "secondary_trend": secondary,
        "confluence_score": confluence,
        "signal_alignment": alignment,
        "consensus_action": consensus,
        "summary": f"اتجاه رئيسي {primary} — توافق {alignment:.0%} — درجة التوافق {confluence}",
        "bias": consensus if consensus in ("BUY", "SELL") else primary.replace("BULLISH", "BUY").replace("BEARISH", "SELL"),
    }


# ─── Pattern Recognition & AI Discovery ──────────────────────────────────────

def _analyze_patterns(
    df: pd.DataFrame,
    row: pd.Series,
    precomputed: dict,
    knowledge: AdaptiveKnowledgeStore,
    pattern_cfg: Optional[dict] = None,
) -> tuple[dict, list]:
    cfg = pattern_cfg or pattern_layer_config(None)
    known = precomputed.get("patterns") or detect_candle_patterns(df)
    features = _extract_candle_features(df, row)
    if cfg.get("fast_mode", True):
        discovered = discover_patterns_fast(
            df,
            features,
            lookback=cfg.get("backtest_lookback", 320),
            horizon=cfg.get("horizon_bars", 2),
            min_samples=cfg.get("min_samples", 8),
        )
    else:
        discovered = discover_patterns_legacy(
            df,
            features,
            backtest_fn=_backtest_pattern,
            count_fn=_count_pattern_occurrences,
            is_bull_momentum=_is_bull_momentum,
            is_bear_momentum=_is_bear_momentum,
            is_bb_bounce_low=_is_bb_bounce_low,
            is_bb_bounce_high=_is_bb_bounce_high,
            vol_corr_fn=_volume_price_correlation,
        )
    ai_patterns = []
    feat_hash = knowledge._feature_hash(features)

    for d in discovered:
        is_known = d["name"] in known or any(k in d["name"] for k in known)
        ai_patterns.append({
            "id": feat_hash[:8],
            "hash": feat_hash,
            "name": d["name"],
            "is_known": is_known,
            "discovered_at": datetime.now().isoformat(),
            "occurrences": d.get("historical_count", 1),
            "success_rate": d.get("success_rate", 0.5),
            "confidence": d.get("confidence", 0.5),
            "direction": d.get("direction", "NEUTRAL"),
            "features": features,
            "historical_examples": d.get("examples", []),
        })

    similar = knowledge.find_similar_patterns(
        features, threshold=0.7, limit=cfg.get("similar_limit", 40),
    )

    return {
        "active_patterns": known,
        "discovered_patterns": discovered,
        "similar_historical": similar[:5],
        "_similar_full": similar,
        "feature_signature": features,
        "summary": f"{len(known)} نمط معروف — {len(discovered)} مكتشف — {len(similar)} مشابه تاريخياً",
    }, ai_patterns


def _extract_candle_features(df: pd.DataFrame, row: pd.Series) -> dict:
    body = abs(row_scalar(row, "close") - row_scalar(row, "open"))
    rng = row_scalar(row, "high") - row_scalar(row, "low")
    return {
        "body_ratio": round(body / rng, 3) if rng > 0 else 0,
        "rsi": round(row_scalar(row, "RSI", 50.0), 1),
        "trend": int(row_scalar(row, "Trend")),
        "volume_ratio": round(row_scalar(row, "Volume_Ratio", 1.0), 2),
        "bb_pos": round(row_scalar(row, "BB_Pos", 0.5), 2),
        "momentum": round(row_scalar(row, "Momentum"), 4),
        "volatility": round(row_scalar(row, "Volatility"), 4),
        "macd_hist_sign": 1 if row_scalar(row, "MACD_Hist") > 0 else -1,
        "consecutive_bull": _count_consecutive(df, bullish=True),
        "consecutive_bear": _count_consecutive(df, bullish=False),
    }


def _count_consecutive(df: pd.DataFrame, bullish: bool) -> int:
    count = 0
    for i in range(-1, -min(10, len(df)), -1):
        bar = df.iloc[i]
        if bullish and bar["close"] > bar["open"]:
            count += 1
        elif not bullish and bar["close"] < bar["open"]:
            count += 1
        else:
            break
    return count


def _discover_hidden_patterns(df: pd.DataFrame, features: dict) -> list:
    """اكتشاف أنماط مخفية بالتحليل الإحصائي للتسلسلات."""
    discovered = []
    n = len(df)
    if n < 30:
        return discovered

    sig = features
    if sig["consecutive_bull"] >= 3 and sig["rsi"] > 60:
        discovered.append({
            "name": "زخم صاعد متصاعد مع RSI مرتفع",
            "direction": "BUY",
            "confidence": 0.6,
            "success_rate": _backtest_pattern(df, lambda i: _is_bull_momentum(df, i), "BUY"),
            "historical_count": _count_pattern_occurrences(df, lambda i: _is_bull_momentum(df, i)),
            "examples": [],
        })
    if sig["consecutive_bear"] >= 3 and sig["rsi"] < 40:
        discovered.append({
            "name": "زخم هابط متصاعد مع RSI منخفض",
            "direction": "SELL",
            "confidence": 0.6,
            "success_rate": _backtest_pattern(df, lambda i: _is_bear_momentum(df, i), "SELL"),
            "historical_count": _count_pattern_occurrences(df, lambda i: _is_bear_momentum(df, i)),
            "examples": [],
        })
    if sig["bb_pos"] < 0.1 and sig["volume_ratio"] > 1.3:
        discovered.append({
            "name": "ارتداد من حافة بولنجر السفلى مع حجم مرتفع",
            "direction": "BUY",
            "confidence": 0.65,
            "success_rate": _backtest_pattern(df, lambda i: _is_bb_bounce_low(df, i), "BUY"),
            "historical_count": _count_pattern_occurrences(df, lambda i: _is_bb_bounce_low(df, i)),
            "examples": [],
        })
    if sig["bb_pos"] > 0.9 and sig["volume_ratio"] > 1.3:
        discovered.append({
            "name": "رفض من حافة بولنجر العليا مع حجم مرتفع",
            "direction": "SELL",
            "confidence": 0.65,
            "success_rate": _backtest_pattern(df, lambda i: _is_bb_bounce_high(df, i), "SELL"),
            "historical_count": _count_pattern_occurrences(df, lambda i: _is_bb_bounce_high(df, i)),
            "examples": [],
        })
    if sig["volatility"] > 0 and sig["momentum"] > 0 and sig["macd_hist_sign"] == 1:
        discovered.append({
            "name": "انفجار تذبذب مع زخم وMACD متوافقين",
            "direction": "BUY",
            "confidence": 0.55,
            "success_rate": 0.5,
            "historical_count": 1,
            "examples": [],
        })

    vol_price_corr = _volume_price_correlation(df)
    if abs(vol_price_corr) > 0.5:
        discovered.append({
            "name": f"ارتباط سعر-حجم {'إيجابي' if vol_price_corr > 0 else 'سلبي'} قوي",
            "direction": "BUY" if vol_price_corr > 0 else "SELL",
            "confidence": min(0.75, 0.5 + abs(vol_price_corr) * 0.3),
            "success_rate": 0.5 + vol_price_corr * 0.1,
            "historical_count": n,
            "examples": [],
        })

    return discovered


def _is_bull_momentum(df, i):
    if i < 3:
        return False
    bulls = sum(1 for j in range(i - 2, i + 1) if df.iloc[j]["close"] > df.iloc[j]["open"])
    return bulls >= 3 and df.iloc[i].get("RSI", 50) > 60


def _is_bear_momentum(df, i):
    if i < 3:
        return False
    bears = sum(1 for j in range(i - 2, i + 1) if df.iloc[j]["close"] < df.iloc[j]["open"])
    return bears >= 3 and df.iloc[i].get("RSI", 50) < 40


def _is_bb_bounce_low(df, i):
    if "BB_Pos" not in df.columns or i < 1:
        return False
    return df.iloc[i].get("BB_Pos", 0.5) < 0.15 and df.iloc[i].get("Volume_Ratio", 1) > 1.2


def _is_bb_bounce_high(df, i):
    if "BB_Pos" not in df.columns or i < 1:
        return False
    return df.iloc[i].get("BB_Pos", 0.5) > 0.85 and df.iloc[i].get("Volume_Ratio", 1) > 1.2


def _backtest_pattern(df, predicate, direction: str = "BUY") -> float:
    """معدّل نجاح النمط مع مراعاة اتجاهه (إصلاح P8).

    النمط الصاعد يُعدّ ناجحاً عند ارتفاع السعر بعد شمعتين، والهابط عند انخفاضه.
    """
    wins, total = 0, 0
    want_up = direction != "SELL"
    for i in range(10, len(df) - 3):
        if predicate(i):
            total += 1
            future = df.iloc[i + 2]["close"] - df.iloc[i]["close"]
            if (future > 0) == want_up and future != 0:
                wins += 1
    return round(wins / total, 3) if total > 0 else 0.5


def _count_pattern_occurrences(df, predicate) -> int:
    return sum(1 for i in range(10, len(df) - 1) if predicate(i))


def _volume_price_correlation(df: pd.DataFrame) -> float:
    if len(df) < 20:
        return 0.0
    returns = df["close"].pct_change().tail(20).dropna()
    vol = df["tick_volume"].tail(20).pct_change().dropna()
    if len(returns) < 5 or len(vol) < 5:
        return 0.0
    min_len = min(len(returns), len(vol))
    corr = np.corrcoef(returns.iloc[-min_len:], vol.iloc[-min_len:])[0, 1]
    return float(corr) if not np.isnan(corr) else 0.0


# ─── Decision Engine ─────────────────────────────────────────────────────────


def _build_mtf_report_section(mtf_data: dict, mtf_layer: dict) -> dict:
    """قسم MTF للتقرير والDashboard."""
    if not mtf_data and not mtf_layer.get("available"):
        return {"available": False, "summary": "بيانات MTF غير متوفرة"}
    raw_tfs = (mtf_data or {}).get("timeframes", {})
    rows = []
    for tf, data in raw_tfs.items():
        if not isinstance(data, dict):
            continue
        rows.append({
            "timeframe": tf,
            "trend": data.get("trend", "NEUTRAL"),
            "rsi": data.get("rsi"),
            "macd": data.get("macd_signal"),
            "adx": data.get("adx"),
            "close": data.get("close"),
            "pattern": data.get("candle_pattern"),
        })
    return {
        "available": bool(mtf_layer.get("available") or rows),
        "confluence_score": (mtf_data or {}).get("confluence_score", mtf_layer.get("confluence_score")),
        "recommended_action": (mtf_data or {}).get("recommended_action", mtf_layer.get("consensus_action")),
        "primary_trend": mtf_layer.get("primary_trend"),
        "signal_alignment": mtf_layer.get("signal_alignment"),
        "timeframes": rows,
        "layer_bias": mtf_layer.get("bias"),
        "summary": mtf_layer.get("summary", ""),
    }


def _build_decision(
    layer_scores, weights, candle, statistical, behavioral,
    structural, mtf, patterns, knowledge_ctx, llm_signal,
    layer_breakdown=None,
) -> dict:
    composite = compute_composite(layer_scores, weights, llm_signal, llm_blend=0.35 if llm_signal else 0.0)
    action = score_to_signal(composite)
    confidence = abs(composite - 0.5) * 2
    primary_scenario = _primary_scenario(action, statistical, behavioral, structural)
    alternatives = _alternative_scenarios(statistical, behavioral, structural, mtf)

    layer_conflicts = [
        row for row in (layer_breakdown or [])
        if row.get("direction") not in ("NEUTRAL",) and row.get("signal") != action and action != "HOLD"
    ]

    reasons = []
    if candle.get("bias") != "NEUTRAL":
        reasons.append({"source": "تحليل الشموع", "reason": candle.get("summary", ""), "weight": weights.get("candlestick", 0.15)})
    if structural.get("break_of_structure", {}).get("detected"):
        reasons.append({"source": "الهيكل", "reason": structural["break_of_structure"]["type"], "weight": weights.get("structural", 0.18)})
    if behavioral.get("accumulation_phase"):
        reasons.append({"source": "السلوك", "reason": behavioral["accumulation_phase"], "weight": weights.get("behavioral", 0.12)})
    if mtf.get("available"):
        reasons.append({"source": "MTF", "reason": mtf.get("summary", ""), "weight": weights.get("mtf", 0.15)})
    for p in patterns.get("discovered_patterns", [])[:2]:
        reasons.append({"source": "نمط مكتشف", "reason": f"{p['name']} (نجاح {p.get('success_rate', 0):.0%})", "weight": weights.get("patterns", 0.15)})

    audit = {
        "composite_score": composite,
        "layer_conflicts_count": len(layer_conflicts),
        "layer_conflicts": layer_conflicts[:5],
        "llm_influenced": bool(llm_signal),
        "dominant_layers": sorted(
            layer_breakdown or [],
            key=lambda r: abs(r.get("contribution", 0.5) - 0.5),
            reverse=True,
        )[:3],
    }

    return {
        "confidence": {
            "overall": round(confidence, 3),
            "layer_scores": {k: round(v, 3) for k, v in layer_scores.items()},
            "composite_score": round(composite, 3),
            "label": "عالية" if confidence >= 0.7 else "متوسطة" if confidence >= 0.45 else "منخفضة",
        },
        "decision": {
            "action": action,
            "primary_scenario": primary_scenario,
            "entry_type": "market" if confidence >= 0.6 else "limit",
        },
        "alternatives": alternatives,
        "reasons": reasons,
        "audit": audit,
    }


def _primary_scenario(action, statistical, behavioral, structural) -> str:
    if action == "BUY":
        return (
            f"سيناريو صاعد: {structural.get('market_structure', '')} — "
            f"احتمال الاستمرار {statistical.get('trend_continuation_probability', 0):.0%}"
        )
    if action == "SELL":
        return (
            f"سيناريو هابط: {behavioral.get('market_behavior', '')} — "
            f"احتمال الانعكاس {statistical.get('reversal_probability', 0):.0%}"
        )
    return "سيناريو انتظار — إشارات غير حاسمة"


def _alternative_scenarios(statistical, behavioral, structural, mtf) -> list:
    alts = []
    if statistical.get("reversal_probability", 0) > 0.4:
        alts.append({
            "scenario": "انعكاس مفاجئ",
            "probability": statistical["reversal_probability"],
            "trigger": behavioral.get("fear_greed_zones", {}).get("zone", ""),
        })
    if structural.get("change_of_character", {}).get("detected"):
        alts.append({
            "scenario": structural["change_of_character"]["type"],
            "probability": 0.45,
            "trigger": "CHoCH",
        })
    if mtf.get("available") and mtf.get("signal_alignment", 1) < 0.6:
        alts.append({
            "scenario": "تعارض بين الأطر الزمنية",
            "probability": 0.35,
            "trigger": "MTF divergence",
        })
    return alts


# ─── AI Discoveries Section ──────────────────────────────────────────────────

def _build_ai_discoveries(candle, statistical, behavioral, structural, mtf, patterns, ai_patterns, decision) -> dict:
    what_read = [
        candle.get("summary", ""),
        structural.get("summary", ""),
        behavioral.get("summary", ""),
        mtf.get("summary", "") if mtf.get("available") else "",
    ]
    key_events = []
    if structural.get("break_of_structure", {}).get("detected"):
        key_events.append(structural["break_of_structure"]["type"])
    if structural.get("change_of_character", {}).get("detected"):
        key_events.append(structural["change_of_character"]["type"])
    for fvg in structural.get("fair_value_gaps", [])[:2]:
        key_events.append(fvg["type"])

    key_variables = [
        f"RSI ضمن النمط: {candle.get('current_candle', {}).get('buyer_strength', 0):.0%} قوة مشترين",
        f"احتمال الاستمرار: {statistical.get('trend_continuation_probability', 0):.0%}",
        f"مرحلة السوق: {behavioral.get('accumulation_phase', '')}",
    ]

    return {
        "what_understood": {
            "market_reading": [r for r in what_read if r],
            "key_events": key_events,
            "key_variables": key_variables,
        },
        "what_concluded": {
            "expected_direction": decision.get("decision", {}).get("action", "HOLD"),
            "most_likely_scenario": decision.get("decision", {}).get("primary_scenario", ""),
            "alternative_scenarios": decision.get("alternatives", []),
            "confidence": decision.get("confidence", {}).get("overall", 0),
            "scientific_reasons": [r["reason"] for r in decision.get("reasons", [])],
        },
        "discovered_patterns": ai_patterns,
        "new_knowledge": _extract_new_knowledge(candle, statistical, behavioral, structural, ai_patterns),
    }


def _extract_new_knowledge(candle, statistical, behavioral, structural, ai_patterns) -> dict:
    new_patterns = [p["name"] for p in ai_patterns if not p.get("is_known")]
    relations = []
    if statistical.get("volatility_vs_history", 1) > 1.5:
        relations.append({
            "relation": "تذبذب مرتفع يرتبط بحركات سعرية أقوى",
            "strength": 0.6,
            "evidence": f"نسبة التذبذب {statistical['volatility_vs_history']}x",
        })
    behavioral_relations = []
    if behavioral.get("accumulation_phase") != "حركة اتجاهية":
        behavioral_relations.append({
            "behavior": behavioral["accumulation_phase"],
            "phase": behavioral.get("trend_transition", ""),
            "confidence": 0.6,
        })
    rules = []
    for p in ai_patterns:
        if p.get("success_rate", 0) > 0.55:
            rules.append({
                "rule": f"عند ظهور '{p['name']}' — اتجاه {p.get('direction', 'NEUTRAL')}",
                "source": "pattern_discovery",
                "confidence": p.get("confidence", 0.5),
            })
    return {
        "new_patterns": new_patterns,
        "new_relations": [r["relation"] for r in relations],
        "new_behaviors": [behavioral.get("market_behavior", "")],
        "rules": rules,
        "statistical_relations": relations,
        "behavioral_relations": behavioral_relations,
    }


# ─── Report Sections ─────────────────────────────────────────────────────────

def _executive_summary(decision, condition, candle, statistical) -> dict:
    action = decision.get("decision", {}).get("action", "HOLD")
    conf = decision.get("confidence", {}).get("overall", 0)
    return {
        "action": action,
        "confidence": conf,
        "market_condition": condition,
        "headline": f"قرار ATIE: {action} — ثقة {conf:.0%}",
        "key_points": [
            candle.get("summary", ""),
            statistical.get("summary", ""),
            decision.get("decision", {}).get("primary_scenario", ""),
        ],
    }


def _risk_assessment(df, row, decision, statistical) -> dict:
    atr = row_scalar(row, "ATR")
    price = row_scalar(row, "close")
    vol = statistical.get("volatility_vs_history", 1)
    sl_prob = statistical.get("stop_loss_hit_probability", 0.3)
    rr = statistical.get("risk_reward_ratio", 2)

    risk_level = "عالي" if vol > 1.5 or sl_prob > 0.5 else "متوسط" if vol > 1.0 else "منخفض"
    return {
        "risk_level": risk_level,
        "atr": round(atr, 4),
        "atr_percent": round(atr / price * 100, 3) if price > 0 else 0,
        "stop_loss_probability": sl_prob,
        "risk_reward_ratio": rr,
        "volatility_factor": vol,
        "max_recommended_risk_pct": 1.0 if risk_level == "منخفض" else 0.5 if risk_level == "متوسط" else 0.25,
        "summary": f"مخاطر {risk_level} — RR {rr:.1f} — احتمال SL {sl_prob:.0%}",
    }


def _trade_management_plan(decision, row, statistical) -> dict:
    action = decision.get("decision", {}).get("action", "HOLD")
    atr = row_scalar(row, "ATR")
    price = row_scalar(row, "close")
    if action == "HOLD" or atr <= 0:
        return {"action": "HOLD", "summary": "لا خطة تنفيذ — إشارة انتظار"}

    direction = 1 if action == "BUY" else -1
    sl = price - direction * atr * 1.5
    tp1 = price + direction * atr * 1.5
    tp2 = price + direction * atr * 3.0
    tp3 = price + direction * atr * 4.5

    return {
        "action": action,
        "entry": round(price, 2),
        "stop_loss": round(sl, 2),
        "take_profit_1": round(tp1, 2),
        "take_profit_2": round(tp2, 2),
        "take_profit_3": round(tp3, 2),
        "partial_close_plan": ["50% عند TP1", "30% عند TP2", "20% عند TP3"],
        "trailing_stop": f"تحريك SL بعد {atr * 1.0:.2f} نقطة لصالح الصفقة",
        "breakeven_at": round(price + direction * atr * 0.8, 2),
        "summary": f"{action} @ {price:.2f} | SL {sl:.2f} | TP1 {tp1:.2f}",
    }


def _build_learning_updates(knowledge, layer_scores, decision) -> dict:
    status = knowledge.get_status()
    return {
        "knowledge_store": {
            "total_patterns": status.get("total_patterns", 0),
            "validated_patterns": status.get("validated_patterns", 0),
            "learned_rules": status.get("learned_rules", 0),
        },
        "current_weights": knowledge._data.get("layer_weights", {}),
        "layer_performance": {k: round(v, 3) for k, v in layer_scores.items()},
        "pending_prediction": True,
        "message": "سيُحدَّث التعلم تلقائياً بعد إغلاق الصفقة التالية",
    }
