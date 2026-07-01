"""
anomaly_detector.py — كشف الشذوذ في بيانات السوق (أسعار، حجم، سبريد).
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

from src.indicators import dedupe_columns, row_scalar
from src.spread_utils import max_spread_threshold


class MarketAnomalyDetector:
    """كشف شذوذ إحصائي + قواعد سعرية."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        ad_cfg = config.get("anomaly_detection", {})
        self.enabled = ad_cfg.get("enabled", True)
        self.z_threshold = float(ad_cfg.get("z_threshold", 3.0))
        self.volume_spike = float(ad_cfg.get("volume_spike_ratio", 3.0))
        self.return_window = int(ad_cfg.get("return_window", 50))
        self.pause_on_critical = ad_cfg.get("pause_trading_on_critical", True)
        self.max_spread_pips = max_spread_threshold(config)

    def detect(
        self,
        df: pd.DataFrame,
        spread_pips: float = 0,
        symbol: Optional[str] = None,
    ) -> dict:
        """
        فحص الشذوذ على آخر شمعة.

        Returns:
            {enabled, severity, anomalies[], should_pause, score}
        """
        if not self.enabled or df is None or len(df) < self.return_window + 5:
            return {"enabled": False, "severity": "none", "anomalies": [], "should_pause": False, "score": 0}

        df = dedupe_columns(df)
        row = df.iloc[-1]
        anomalies = []

        # ─── Z-score على العوائد ─────────────────────────────
        returns = df["close"].pct_change().dropna()
        recent = returns.tail(self.return_window)
        if len(recent) >= 10:
            z = abs((recent.iloc[-1] - recent.mean()) / (recent.std() + 1e-10))
            if z > self.z_threshold:
                anomalies.append({
                    "type": "price_return",
                    "severity": "critical" if z > self.z_threshold * 1.5 else "warning",
                    "z_score": round(float(z), 2),
                    "message": f"قفزة سعرية غير عادية (Z={z:.1f})",
                })

        # ─── قفزة ATR ────────────────────────────────────────
        if "ATR" in df.columns:
            atr = df["ATR"].dropna()
            if len(atr) >= 20:
                atr_ratio = row_scalar(row, "ATR") / (float(atr.tail(50).mean()) + 1e-10)
                if atr_ratio > 2.5:
                    anomalies.append({
                        "type": "volatility_spike",
                        "severity": "warning",
                        "ratio": round(atr_ratio, 2),
                        "message": f"تقلب مرتفع جداً (ATR ratio={atr_ratio:.1f})",
                    })

        # ─── حجم شاذ ─────────────────────────────────────────
        if "tick_volume" in df.columns:
            vol_ma = df["tick_volume"].rolling(20).mean().iloc[-1]
            tick_vol = row_scalar(row, "tick_volume")
            if vol_ma > 0 and tick_vol > vol_ma * self.volume_spike:
                anomalies.append({
                    "type": "volume_spike",
                    "severity": "info",
                    "ratio": round(float(tick_vol / vol_ma), 2),
                    "message": "حجم تداول مرتفع بشكل غير عادي",
                })

        # ─── سبريد (نقاط MT5 — متوافق مع risk.max_spread_pips) ─
        if spread_pips > 0 and spread_pips > self.max_spread_pips:
            anomalies.append({
                "type": "spread_anomaly",
                "severity": "critical",
                "spread_pips": round(spread_pips, 1),
                "spread_threshold": self.max_spread_pips,
                "symbol": symbol or "",
                "message": (
                    f"سبريد شاذ ({spread_pips:.0f} نقطة > حد {self.max_spread_pips:.0f})"
                ),
            })

        # ─── شمعة ظل طويل ────────────────────────────────────
        if "Body_Size" in df.columns and "Upper_Shadow" in df.columns:
            body = abs(float(row.get("Body_Size", 0)))
            upper = float(row.get("Upper_Shadow", 0))
            lower = float(row.get("Lower_Shadow", 0))
            if body > 0 and (upper > body * 4 or lower > body * 4):
                anomalies.append({
                    "type": "wick_anomaly",
                    "severity": "info",
                    "message": "شمعة بظل طويل — احتمال رفض سعري",
                })

        severity_order = {"critical": 3, "warning": 2, "info": 1, "none": 0}
        max_sev = "none"
        for a in anomalies:
            if severity_order.get(a["severity"], 0) > severity_order.get(max_sev, 0):
                max_sev = a["severity"]

        should_pause = (
            self.pause_on_critical
            and any(a["severity"] == "critical" for a in anomalies)
        )
        score = min(100, len(anomalies) * 20 + severity_order.get(max_sev, 0) * 15)

        if anomalies:
            logger.info(f"Anomaly: {len(anomalies)} شذوذ — أقصى خطورة: {max_sev}")

        return {
            "enabled": True,
            "severity": max_sev,
            "anomalies": anomalies,
            "should_pause": should_pause,
            "score": score,
            "count": len(anomalies),
        }
