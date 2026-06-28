"""
chart_vision_engine.py — محرك الرؤية الحاسوبية للشارت

قرارات بصرية مستقلة قادرة على التعارض مع الإجماع التقليدي.
يعتمد على بيانات MT5 (OHLCV) مع تحليل هندسي/بصري.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from loguru import logger

from src.chart_renderer import build_price_matrix
from src.chart_vision_cv import (
    CV2_AVAILABLE,
    analyze_price_matrix,
    analyze_rendered_image,
    analyze_volume_profile,
    classify_regime,
    cv2_status,
    detect_chart_patterns_visual,
    detect_support_resistance_visual,
    detect_trend_geometry,
    synthesize_visual_signal,
)

ROOT = Path(__file__).parent.parent
DEFAULT_VISION_DIR = ROOT / "data" / "vision_models"
DEFAULT_SNAPSHOT_DIR = ROOT / "data" / "vision_snapshots"
DEFAULT_HISTORY_PATH = ROOT / "data" / "vision_history.json"
MAX_HISTORY = 50
CONFIDENCE_DECAY_TAU_SEC = 120.0


class ChartVisionEngine:
    """محرك رؤية الشارت — singleton مع قرار مستقل ومعاكس."""

    _instance: Optional["ChartVisionEngine"] = None
    _lock = threading.RLock()

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        vc = config.get("chart_vision_engine", {})

        self.enabled = vc.get("enabled", True)
        self.timeframe = str(vc.get("timeframe", "M5")).upper()
        self.mt5_direct_only = vc.get("mt5_direct_only", True)
        self.use_rendered_image = vc.get("use_rendered_image", False)
        self.use_cnn = vc.get("use_cnn", False)
        if self.use_cnn:
            self.use_rendered_image = True

        self.refresh_interval_sec = int(vc.get("refresh_interval_sec", 60))
        self.render_bars = int(vc.get("render_bars", 120))
        self.min_confidence = float(vc.get("min_confidence", 0.52))
        self.override_threshold = float(vc.get("override_threshold", 0.72))
        self.contrarian_min_score = float(vc.get("contrarian_min_score", 0.58))
        self.allow_contrarian_override = vc.get("allow_contrarian_override", True)
        self.confidence_decay_tau = float(vc.get("confidence_decay_tau_sec", CONFIDENCE_DECAY_TAU_SEC))
        self.block_override_on_anomaly = vc.get("block_override_on_anomaly", True)
        self.low_volume_hold_cap = float(vc.get("low_volume_confidence_cap", 0.48))
        self.mtf_enabled = vc.get("mtf_enabled", True)
        self.mtf_timeframes = vc.get("mtf_timeframes", ["M15", "H1", "H4", "D1", "W1"])
        self.apply_backtest_calibration = vc.get("apply_backtest_calibration", True)
        self.calibration_mode = str(vc.get("calibration_mode", "auto")).lower()
        self.isotonic_min_samples = int(vc.get("isotonic_min_samples", 30))
        self.auto_apply_feedback = bool(vc.get("auto_apply_feedback", False))

        self.save_snapshots = vc.get("save_snapshots", False) and not self.mt5_direct_only
        self.model_dir = Path(vc.get("model_dir", str(DEFAULT_VISION_DIR)))
        self.snapshot_dir = Path(vc.get("snapshot_dir", str(DEFAULT_SNAPSHOT_DIR)))
        self.history_path = Path(vc.get("history_path", str(DEFAULT_HISTORY_PATH)))

        self._config = config
        self._cnn = None
        self._last_result: Optional[dict] = None
        self._history: list[dict] = []
        self._load_history()

    @classmethod
    def get(cls, config: Optional[dict] = None) -> "ChartVisionEngine":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(config)
            elif config:
                cls._instance.__init__(config)
            return cls._instance

    def _load_history(self) -> None:
        try:
            if self.history_path.is_file():
                with open(self.history_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    self._history = data[-MAX_HISTORY:]
        except (json.JSONDecodeError, OSError):
            self._history = []

    def _persist_history(self) -> None:
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.history_path, "w", encoding="utf-8") as f:
                json.dump(self._history[-MAX_HISTORY:], f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.debug(f"vision history save: {e}")

    def _append_history(self, result: dict) -> None:
        entry = {
            "analyzed_at": result.get("analyzed_at"),
            "signal": result.get("signal"),
            "confidence": result.get("confidence"),
            "visual_confidence": result.get("visual_confidence"),
            "contrarian": result.get("contrarian"),
            "autonomous_override": result.get("autonomous_override"),
            "decision_mode": result.get("decision_mode"),
            "regime": result.get("regime"),
            "symbol": result.get("symbol"),
            "timeframe": result.get("timeframe"),
            "patterns_count": len(result.get("patterns") or []),
        }
        self._history.append(entry)
        if len(self._history) > MAX_HISTORY:
            self._history = self._history[-MAX_HISTORY:]
        self._persist_history()

    def _load_cnn(self) -> None:
        if self._cnn is not None or not self.use_cnn:
            return
        try:
            from src.vision_cnn import ChartVisionCNNPredictor
            predictor = ChartVisionCNNPredictor(self.model_dir)
            if predictor.load():
                self._cnn = predictor
        except Exception as e:
            logger.debug(f"Chart CNN غير متاح: {e}")

    def fetch_mt5_frame(
        self,
        symbol: str,
        timeframe: Optional[str] = None,
    ) -> tuple[pd.DataFrame, pd.Series]:
        from src.indicators import (
            INDICATOR_WARMUP_BARS,
            LIVE_MARKET_MIN_BARS,
            get_closed_candle_row,
            prepare_live_market_frame,
        )

        tf = (timeframe or self.timeframe).upper()
        need = max(
            self.render_bars + 50,
            LIVE_MARKET_MIN_BARS,
            INDICATOR_WARMUP_BARS + 50,
        )
        df = prepare_live_market_frame(symbol, tf, bars=need)
        row = get_closed_candle_row(df)
        return df, row

    @staticmethod
    def _serialize_candles(df: pd.DataFrame) -> list[dict]:
        rows = []
        for ts, r in df.iterrows():
            rows.append({
                "datetime": str(ts),
                "open": round(float(r["open"]), 5),
                "high": round(float(r["high"]), 5),
                "low": round(float(r["low"]), 5),
                "close": round(float(r["close"]), 5),
            })
        return rows

    def _resolve_frame(
        self,
        df: Optional[pd.DataFrame],
        row: Optional[pd.Series],
        symbol: str,
        timeframe: str,
    ) -> tuple[pd.DataFrame, pd.Series, str]:
        """استخدم الإطار الممرّر إن كافٍ؛ أعد الجلب من MT5 فقط عند النقص."""
        min_bars = max(30, self.render_bars // 2)
        if df is not None and len(df) >= min_bars:
            row = row if row is not None else df.iloc[-1]
            return df, row, timeframe.upper()

        if not symbol:
            raise RuntimeError("بيانات غير كافية للتحليل البصري")

        df, row = self.fetch_mt5_frame(symbol, timeframe or self.timeframe)
        return df, row, (timeframe or self.timeframe).upper()

    def analyze(
        self,
        df: pd.DataFrame,
        row: Optional[pd.Series] = None,
        symbol: str = "XAUUSD",
        timeframe: str = "M5",
        crowd_context: Optional[dict] = None,
    ) -> dict:
        empty = self._empty_result("محرك الرؤية معطّل", method="disabled", enabled=False)
        if not self.enabled:
            return empty

        with self._lock:
            try:
                return self._analyze_locked(df, row, symbol, timeframe, crowd_context)
            except Exception as e:
                logger.warning(f"ChartVision فشل: {e}")
                return {**self._empty_result(str(e), method="error"), "enabled": True}

    def analyze_from_mt5(
        self,
        symbol: str,
        crowd_context: Optional[dict] = None,
    ) -> dict:
        try:
            df, row = self.fetch_mt5_frame(symbol)
        except (ValueError, RuntimeError, OSError) as e:
            logger.warning(f"ChartVision MT5 fetch: {e}")
            return {
                **self._empty_result(str(e), method="error"),
                "enabled": True,
                "symbol": symbol,
                "timeframe": self.timeframe,
            }
        return self.analyze(
            df, row, symbol=symbol, timeframe=self.timeframe, crowd_context=crowd_context,
        )

    @staticmethod
    def _empty_result(reason: str, method: str = "disabled", enabled: bool = False) -> dict:
        return {
            "enabled": enabled,
            "signal": "HOLD",
            "confidence": 0.0,
            "visual_confidence": 0.0,
            "base_confidence": 0.0,
            "contrarian": False,
            "contrarian_score": 0.0,
            "autonomous_override": False,
            "anomaly_blocked": False,
            "crowd_signal": "HOLD",
            "crowd_strength": 0.0,
            "conflict_level": 0.0,
            "signal_stability": 0.0,
            "decision_mode": "idle",
            "regime": "unknown",
            "regime_label": "—",
            "patterns": [],
            "support_zones": [],
            "resistance_zones": [],
            "trend_visual": "neutral",
            "volume_reading": "",
            "reason": reason,
            "reasons": [],
            "breakdown": {},
            "overlays": [],
            "method": method,
            "data_source": "mt5_direct",
            "candles": [],
            "opencv_available": CV2_AVAILABLE,
            "history": [],
            "mtf_alignment": None,
            "calibration": None,
        }

    def _analyze_locked(
        self,
        df: pd.DataFrame,
        row: Optional[pd.Series],
        symbol: str,
        timeframe: str,
        crowd_context: Optional[dict],
    ) -> dict:
        df, row, timeframe = self._resolve_frame(df, row, symbol, timeframe)
        row = row if row is not None else df.iloc[-1]

        anomaly_report = (crowd_context or {}).get("anomaly_report") or {}
        if not anomaly_report.get("enabled") and self._config:
            try:
                from src.anomaly_detector import MarketAnomalyDetector
                spread = float(row.get("spread", 0) or 0) if "spread" in row.index else 0.0
                anomaly_report = MarketAnomalyDetector(self._config).detect(df, spread)
            except Exception:
                anomaly_report = {}
        anomaly_critical = (
            anomaly_report.get("enabled")
            and anomaly_report.get("severity") == "critical"
            and anomaly_report.get("should_pause")
        )

        trend = detect_trend_geometry(df, self.render_bars, row=row)
        volume = analyze_volume_profile(df)
        sr = detect_support_resistance_visual(df)
        patterns = detect_chart_patterns_visual(df, sr=sr)
        regime = classify_regime(df, trend, lookback=min(self.render_bars, 80))
        matrix = build_price_matrix(df, self.render_bars)
        matrix_stats = analyze_price_matrix(matrix) if matrix is not None else {"opencv": CV2_AVAILABLE}

        chart_img = None
        img_stats: dict = {}
        if self.use_rendered_image:
            from src.chart_renderer import render_candlestick_chart
            chart_img = render_candlestick_chart(df, bars=self.render_bars)
            img_stats = analyze_rendered_image(chart_img) if chart_img is not None else {}

        visual_signal, visual_conf, reasons, breakdown = synthesize_visual_signal(
            trend, volume, patterns, matrix_stats, sr,
            regime=regime, img_stats=img_stats,
        )
        base_confidence = visual_conf

        cnn_result = None
        if self.use_cnn:
            self._load_cnn()
            if self._cnn and chart_img is not None:
                cnn_result = self._cnn.predict(chart_img)
                if cnn_result and cnn_result.get("signal") != "HOLD":
                    cnn_sig = cnn_result["signal"]
                    cnn_conf = float(cnn_result.get("confidence", 0))
                    if cnn_sig == visual_signal:
                        visual_conf = min(0.95, visual_conf * 0.55 + cnn_conf * 0.45)
                    elif cnn_conf > visual_conf + 0.08:
                        visual_signal = cnn_sig
                        visual_conf = cnn_conf * 0.88
                    reasons.append(f"CNN: {cnn_sig} ({cnn_conf:.0%})")

        crowd_signal, crowd_strength = self._compute_crowd_consensus(crowd_context, row)
        conflict_level = self._compute_conflict_level(visual_signal, visual_conf, crowd_signal, crowd_strength)

        contrarian, contrarian_score = self._assess_contrarian(
            visual_signal, visual_conf, crowd_signal, crowd_strength,
            patterns, trend, row, regime,
        )

        consensus_adj = 0.0
        if visual_signal != "HOLD" and crowd_signal != "HOLD":
            if visual_signal == crowd_signal:
                consensus_adj = min(0.06, crowd_strength * 0.08)
            elif contrarian:
                consensus_adj = -min(0.04, conflict_level * 0.05)

        contrarian_adj = 0.0
        if contrarian and self.allow_contrarian_override and contrarian_score >= self.contrarian_min_score:
            contrarian_adj = min(0.12, contrarian_score * 0.18)
            reasons.append(f"قرار معاكس للإجماع ({crowd_signal})")

        mtf_alignment: dict = {"enabled": False}
        mtf_adj = 0.0
        if self.mtf_enabled and visual_signal in ("BUY", "SELL"):
            try:
                from src.chart_vision_mtf import analyze_visual_mtf
                mtf_alignment = analyze_visual_mtf(
                    symbol,
                    timeframe,
                    visual_signal,
                    trend.get("trend", "neutral"),
                    timeframes=self.mtf_timeframes,
                    render_bars=min(self.render_bars, 80),
                    mtf_data=(crowd_context or {}).get("mtf_data"),
                )
                if mtf_alignment.get("enabled"):
                    mtf_adj = float(mtf_alignment.get("adjustment", 0))
                    if mtf_adj > 0:
                        reasons.append(f"محاذاة MTF {mtf_alignment.get('alignment_score', 0):.0%}")
                    elif mtf_adj < 0:
                        reasons.append("تعارض MTF — خفض الثقة")
            except Exception as e:
                logger.debug(f"vision MTF: {e}")

        final_signal = visual_signal
        final_conf = min(0.95, max(0.0, visual_conf + consensus_adj + contrarian_adj + mtf_adj))

        if mtf_alignment.get("conflict") and not mtf_alignment.get("aligned"):
            final_conf = min(final_conf, self.override_threshold - 0.06)
            if regime.get("regime") == "ranging" and base_confidence < 0.62:
                final_signal = "HOLD"
                reasons.append("تعارض MTF + سوق عرضي → HOLD")

        if volume.get("vol_z", 0) < -1.0 or volume.get("vol_ratio", 1) < 0.5:
            final_conf = min(final_conf, self.low_volume_hold_cap)
            if regime.get("regime") == "ranging":
                final_signal = "HOLD"
                reasons.append("حجم منخفض + سوق عرضي → HOLD")

        if regime.get("regime") == "ranging" and final_signal != "HOLD" and base_confidence < 0.55:
            final_signal = "HOLD"
            reasons.append("سوق عرضي — إشارة ضعيفة → HOLD")

        autonomous = False
        decision_mode = "consensus"

        if (
            final_conf >= self.override_threshold
            and final_signal in ("BUY", "SELL")
            and not (anomaly_critical and self.block_override_on_anomaly)
        ):
            if not contrarian or (contrarian and contrarian_score >= self.contrarian_min_score):
                autonomous = True
                decision_mode = "override" if not contrarian else "contrarian_override"
                reasons.append("تجاوز مستقل — الرؤية البصرية تتفوق على الإجماع")
        elif contrarian and final_signal in ("BUY", "SELL"):
            decision_mode = "contrarian"
        elif final_signal == "HOLD":
            decision_mode = "hold"
        else:
            decision_mode = "visual"

        if anomaly_critical and self.block_override_on_anomaly:
            autonomous = False
            if final_conf >= self.override_threshold:
                final_conf = min(final_conf, self.override_threshold - 0.05)
                reasons.append("شذوذ حرج — منع التجاوز المستقل")
                decision_mode = "anomaly_blocked"

        if final_conf < self.min_confidence:
            final_signal = "HOLD"
            if decision_mode in ("override", "contrarian_override"):
                decision_mode = "hold"

        backtest_data = None
        cal_meta: dict = {"applied": False}
        feedback: dict = {"enabled": False}
        calibrated_conf = final_conf
        try:
            from src.vision_backtester import VisionBacktester
            from src.vision_calibration import apply_live_calibration
            from src.vision_feedback import compute_vision_feedback
            backtest_data = VisionBacktester.get_last()
            calibrated_conf, cal_meta = apply_live_calibration(
                final_conf, backtest_data, self.apply_backtest_calibration,
                mode=self.calibration_mode,
                isotonic_min_samples=self.isotonic_min_samples,
            )
            if cal_meta.get("applied") and final_signal != "HOLD":
                if calibrated_conf < self.min_confidence:
                    final_signal = "HOLD"
                    decision_mode = "hold"
                    reasons.append("معايرة backtest — HOLD")
                else:
                    final_conf = calibrated_conf
                    scale_label = cal_meta.get("scale", cal_meta.get("method", ""))
                    reasons.append(f"معايرة backtest ({scale_label})")
            feedback = compute_vision_feedback(backtest_data, self._config)
        except Exception as e:
            logger.debug(f"vision calibration: {e}")

        signal_stability = self._compute_signal_stability(final_signal)
        analyzed_at = datetime.now().isoformat()

        snapshot_path = None
        if self.save_snapshots and chart_img is not None:
            snapshot_path = self._save_snapshot(chart_img, symbol, timeframe)

        overlays = self._build_overlays(sr, patterns, float(row["close"]))
        method = "mt5_direct"
        if cnn_result:
            method = "mt5_direct_cnn"
        elif self.use_rendered_image:
            method = "mt5_direct_render"

        result = {
            "enabled": True,
            "signal": final_signal,
            "confidence": round(final_conf, 3),
            "calibrated_confidence": round(calibrated_conf, 3),
            "calibration_meta": cal_meta,
            "feedback": feedback,
            "visual_confidence": round(visual_conf, 3),
            "base_confidence": round(base_confidence, 3),
            "consensus_adjustment": round(consensus_adj, 3),
            "contrarian_adjustment": round(contrarian_adj, 3),
            "mtf_adjustment": round(mtf_adj, 3),
            "mtf_alignment": mtf_alignment,
            "contrarian": contrarian,
            "contrarian_score": round(contrarian_score, 3),
            "autonomous_override": autonomous and final_signal in ("BUY", "SELL"),
            "anomaly_blocked": bool(anomaly_critical and self.block_override_on_anomaly),
            "crowd_signal": crowd_signal,
            "crowd_strength": round(crowd_strength, 3),
            "conflict_level": round(conflict_level, 3),
            "signal_stability": round(signal_stability, 3),
            "decision_mode": decision_mode,
            "regime": regime.get("regime", "unknown"),
            "regime_label": regime.get("label_ar", "—"),
            "regime_detail": regime,
            "patterns": patterns,
            "support_zones": sr.get("support", []),
            "resistance_zones": sr.get("resistance", []),
            "trend_visual": trend.get("trend", "neutral"),
            "trend_strength": trend.get("strength", 0),
            "trend_r_squared": trend.get("r_squared", 0),
            "volume_reading": volume.get("reading", ""),
            "volume_bias": volume.get("bias", "neutral"),
            "volume_z": volume.get("vol_z", 0),
            "volume_ratio": volume.get("vol_ratio", 0),
            "matrix_stats": matrix_stats,
            "image_stats": img_stats,
            "breakdown": breakdown,
            "cnn": cnn_result,
            "anomaly_report": anomaly_report if anomaly_report.get("enabled") else None,
            "reason": " | ".join(reasons[:8]) if reasons else "تحليل بصري مباشر من MT5",
            "reasons": reasons,
            "snapshot_path": snapshot_path,
            "overlays": overlays,
            "method": method,
            "data_source": "mt5_direct",
            "data_bars": len(df),
            "opencv_available": CV2_AVAILABLE,
            "candles": self._serialize_candles(df.tail(min(60, len(df)))),
            "analyzed_at": analyzed_at,
            "symbol": symbol,
            "timeframe": timeframe,
        }

        result["confidence_decay_factor"] = 1.0
        try:
            from src.vision_backtester import compute_calibration_from_history
            result["calibration"] = compute_calibration_from_history(self._history)
        except Exception:
            result["calibration"] = None
        self._last_result = result
        self._append_history(result)
        result["history"] = list(self._history[-10:])
        return result

    def _compute_signal_stability(self, current_signal: str) -> float:
        if not self._history:
            return 0.0
        recent = self._history[-5:]
        if not recent:
            return 0.0
        same = sum(1 for h in recent if h.get("signal") == current_signal)
        return same / len(recent)

    @staticmethod
    def _compute_conflict_level(
        visual_signal: str,
        visual_conf: float,
        crowd_signal: str,
        crowd_strength: float,
    ) -> float:
        if visual_signal == "HOLD" or crowd_signal == "HOLD":
            return 0.0
        if visual_signal == crowd_signal:
            return 0.0
        return min(1.0, (visual_conf * 0.5 + crowd_strength * 0.5))

    def _compute_crowd_consensus(
        self,
        crowd_context: Optional[dict],
        row: pd.Series,
    ) -> tuple[str, float]:
        votes: dict[str, float] = {"BUY": 0.0, "SELL": 0.0, "HOLD": 0.0}

        if crowd_context:
            llm = crowd_context.get("llm_signal") or {}
            llm_sig = llm.get("signal", "HOLD")
            llm_c = float(llm.get("confidence", 5))
            if llm_c > 10:
                llm_c /= 10
            if llm_sig in votes:
                votes[llm_sig] += llm_c / 10

            atie = crowd_context.get("atie_report") or {}
            if atie.get("enabled"):
                act = atie.get("12_trading_decision", {}).get("action", "HOLD")
                conf = float(atie.get("10_confidence_score", {}).get("overall", 0) or 0)
                if act in votes:
                    votes[act] += conf

            mtf = crowd_context.get("mtf_data") or {}
            mtf_act = str(mtf.get("recommended_action", "HOLD"))
            if mtf_act.startswith("BUY"):
                votes["BUY"] += 0.35
            elif mtf_act.startswith("SELL"):
                votes["SELL"] += 0.35
            elif "HOLD" in mtf_act:
                votes["HOLD"] += 0.25

        rsi = float(row.get("RSI", 50) or 50)
        if rsi >= 70:
            votes["SELL"] += 0.25
        elif rsi <= 30:
            votes["BUY"] += 0.25
        elif rsi > 55:
            votes["BUY"] += 0.1
        elif rsi < 45:
            votes["SELL"] += 0.1

        macd_h = float(row.get("MACD_Hist", 0) or 0)
        if macd_h > 0:
            votes["BUY"] += 0.12
        elif macd_h < 0:
            votes["SELL"] += 0.12

        trend = int(row.get("Trend", 0) or 0)
        if trend > 0:
            votes["BUY"] += 0.15
        elif trend < 0:
            votes["SELL"] += 0.15

        best = max(votes, key=votes.get)
        total = sum(votes.values()) or 1.0
        strength = votes[best] / total
        if strength < 0.32 or best == "HOLD" and strength < 0.45:
            return "HOLD", strength
        return best, min(1.0, strength)

    def _assess_contrarian(
        self,
        visual_signal: str,
        visual_conf: float,
        crowd_signal: str,
        crowd_strength: float,
        patterns: list[dict],
        trend: dict,
        row: pd.Series,
        regime: dict,
    ) -> tuple[bool, float]:
        if visual_signal == "HOLD" or crowd_signal == "HOLD":
            return False, 0.0
        if visual_signal == crowd_signal:
            return False, 0.0

        score = visual_conf * 0.35 + crowd_strength * 0.25 + min(0.2, float(regime.get("score", 0)) * 0.15)

        contrarian_patterns = {
            "false_breakout_resistance", "false_breakout_support",
            "double_top", "double_bottom",
        }
        for p in patterns:
            if p.get("name") in contrarian_patterns:
                score += float(p.get("confidence", 0.5)) * 0.12

        rsi = float(row.get("RSI", 50) or 50)
        if visual_signal == "SELL" and crowd_signal == "BUY" and rsi >= 68:
            score += 0.15
        if visual_signal == "BUY" and crowd_signal == "SELL" and rsi <= 32:
            score += 0.15

        if trend.get("trend") == "range" and crowd_strength > 0.45:
            score += 0.08

        return score >= 0.48, min(1.0, score)

    def _save_snapshot(self, img, symbol: str, timeframe: str) -> Optional[str]:
        try:
            import numpy as np
            self.snapshot_dir.mkdir(parents=True, exist_ok=True)
            safe_sym = symbol.replace("@", "").replace("/", "_")
            fname = f"{safe_sym}_{timeframe}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            path = self.snapshot_dir / fname
            try:
                from PIL import Image
                Image.fromarray(img.astype(np.uint8)).save(path)
            except ImportError:
                import cv2
                bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
                cv2.imwrite(str(path), bgr)
            return str(path)
        except Exception:
            return None

    def _build_overlays(self, sr: dict, patterns: list[dict], price: float) -> list[dict]:
        overlays = []
        for z in sr.get("support", [])[:3]:
            overlays.append({
                "type": "support",
                "price": z["price"],
                "color": "#22c55e",
                "label": f"دعم بصري ({z['touches']})",
                "source": "vision",
            })
        for z in sr.get("resistance", [])[:3]:
            overlays.append({
                "type": "resistance",
                "price": z["price"],
                "color": "#ef4444",
                "label": f"مقاومة بصرية ({z['touches']})",
                "source": "vision",
            })
        for p in patterns[:2]:
            overlays.append({
                "type": "pattern",
                "price": price,
                "color": "#eab308",
                "label": p.get("label", p.get("name", "")),
                "source": "vision",
            })
        return overlays

    def get_history(self, limit: int = 20) -> list[dict]:
        return list(self._history[-limit:])

    def get_status(self) -> dict:
        cnn_loaded = self._cnn is not None and getattr(self._cnn, "is_loaded", False)
        return {
            "enabled": self.enabled,
            "cnn_loaded": cnn_loaded,
            "opencv_available": CV2_AVAILABLE,
            "opencv": cv2_status(),
            "model_dir": str(self.model_dir),
            "timeframe": self.timeframe,
            "mt5_direct_only": self.mt5_direct_only,
            "refresh_interval_sec": self.refresh_interval_sec,
            "override_threshold": self.override_threshold,
            "contrarian_enabled": self.allow_contrarian_override,
            "block_override_on_anomaly": self.block_override_on_anomaly,
            "mtf_enabled": self.mtf_enabled,
            "apply_backtest_calibration": self.apply_backtest_calibration,
            "calibration_mode": self.calibration_mode,
            "auto_apply_feedback": self.auto_apply_feedback,
            "last_result": self._last_result,
            "history_count": len(self._history),
        }

    def get_last_result(self) -> Optional[dict]:
        return self._last_result

    def apply_confidence_decay(self, result: dict) -> dict:
        """خفض الثقة مع مرور الوقت (للعرض في اللوحة)."""
        if not result or not result.get("analyzed_at"):
            return result
        tau_sec = self.confidence_decay_tau
        age = 0.0
        try:
            age = (datetime.now() - datetime.fromisoformat(result["analyzed_at"])).total_seconds()
            import numpy as np
            factor = max(0.55, float(np.exp(-age / max(tau_sec, 1))))
        except (ValueError, TypeError):
            factor = 1.0
        out = dict(result)
        conf = float(out.get("confidence", 0)) * factor
        out["confidence"] = round(conf, 3)
        out["confidence_decay_factor"] = round(factor, 3)
        out["signal_age_sec"] = round(age, 1)
        return out
