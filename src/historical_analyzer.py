"""
historical_analyzer.py — محرك التحليل التاريخي المتقدم (12/24 شهر)
"""

import threading
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

import numpy as np
import pandas as pd
from loguru import logger


class HistoricalAnalysisJob:
    """تحليل تاريخي في الخلفية."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self.state: dict[str, Any] = self._empty_state()

    def _empty_state(self) -> dict:
        return {
            "running": False,
            "progress": 0,
            "message": "",
            "periods": {},
            "patterns": [],
            "scenarios": [],
            "relationships": [],
            "opportunities": [],
            "learned": [],
            "understood": [],
            "report_text": "",
            "chart_data": {},
            "error": None,
        }

    def get_status(self) -> dict:
        with self._lock:
            return dict(self.state)

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def stop(self) -> tuple[bool, str]:
        if not self.state["running"]:
            return False, "التحليل التاريخي متوقف"
        self._cancel.set()
        with self._lock:
            self.state["running"] = False
            self.state["message"] = "تم إيقاف التحليل التاريخي"
        return True, "تم إيقاف التحليل التاريخي"

    def start(self, config: dict, ensure_mt5: Callable[[], tuple[bool, str]]) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "تحليل تاريخي قيد التشغيل"
        self._cancel.clear()
        self.state = self._empty_state()
        self.state["running"] = True
        self._thread = threading.Thread(
            target=self._run,
            args=(config, ensure_mt5),
            daemon=True,
            name="HistoricalAnalysis",
        )
        self._thread.start()
        return True, "بدأ التحليل التاريخي"

    def _update(self, **kwargs) -> None:
        if self._cancel.is_set():
            raise RuntimeError("تم إيقاف التحليل التاريخي")
        with self._lock:
            self.state.update(kwargs)

    def _run(self, config: dict, ensure_mt5: Callable[[], tuple[bool, str]]) -> None:
        try:
            ok, err = ensure_mt5()
            if not ok:
                raise RuntimeError(err or "MT5 غير متصل")

            from src.data_fetcher import fetch_historical_data, TIMEFRAME_MAP
            from src.indicators import add_technical_indicators

            trading = config.get("trading", {})
            symbol = trading.get("symbol", "XAUUSD")
            tf = trading.get("timeframe", "H1")
            hist_cfg = config.get("historical_analysis", {})

            self._update(progress=5, message="جلب بيانات 24 شهر...")
            bars_12m = hist_cfg.get("bars_12m", _months_to_bars(tf, 12))
            bars_24m = hist_cfg.get("bars_24m", _months_to_bars(tf, 24))

            df_24 = fetch_historical_data(symbol, tf, bars=bars_24m)
            df_12 = df_24.tail(bars_12m).copy()

            self._update(progress=40, message="حساب المؤشرات...")
            df_24 = add_technical_indicators(df_24)
            df_12 = df_24.tail(bars_12m).copy()

            periods = {
                "12m": _period_stats(df_12, "12 شهر"),
                "24m": _period_stats(df_24, "24 شهر"),
            }

            self._update(progress=55, message="اكتشاف الأنماط المتكررة...")
            patterns = _detect_patterns(df_24)

            self._update(progress=65, message="اكتشاف السيناريوهات...")
            scenarios = _discover_scenarios(df_24)

            self._update(progress=75, message="تحليل العلاقات الإحصائية...")
            relationships = _indicator_relationships(df_24)

            self._update(progress=85, message="تحديد الفرص...")
            opportunities = _find_opportunities(df_12, patterns, relationships)

            learned = [f"تم تحليل {len(df_24)} شمعة على مدى 24 شهر"]
            learned.extend([p["description"] for p in patterns[:5]])
            understood = [
                f"الاتجاه السائد 12ش: {periods['12m']['trend']}",
                f"التذبذب المتوسط: ATR {periods['12m']['avg_atr']:.2f}",
                f"نسبة الشموع الصاعدة: {periods['12m']['bullish_pct']:.1f}%",
            ]

            report = _build_report(symbol, tf, periods, patterns, scenarios, relationships, opportunities)
            chart_data = _build_chart_series(df_12.tail(500))

            self._update(
                progress=100,
                message="اكتمل التحليل التاريخي",
                periods=periods,
                patterns=patterns,
                scenarios=scenarios,
                relationships=relationships,
                opportunities=opportunities,
                learned=learned,
                understood=understood,
                report_text=report,
                chart_data=chart_data,
            )

            threading.Thread(
                target=_import_historical_to_knowledge,
                args=(patterns, relationships),
                daemon=True,
                name="HistKnowledgeImport",
            ).start()
        except Exception as e:
            logger.error(f"خطأ التحليل التاريخي: {e}")
            self._update(error=str(e), message=f"خطأ: {e}")
        finally:
            self._update(running=False)


def _import_historical_to_knowledge(patterns: list, relationships: list) -> None:
    """استيراد أنماط التحليل التاريخي إلى قاعدة المعرفة التكيفية (خيط خلفي)."""
    try:
        from src.adaptive_knowledge import AdaptiveKnowledgeStore
        ak = AdaptiveKnowledgeStore()
        for p in patterns:
            ak.register_pattern(
                name=p.get("name", "Historical Pattern"),
                features={
                    "source": "historical",
                    "frequency": p.get("frequency", 1),
                    "confidence": p.get("confidence", 0.5),
                },
                is_known=True,
                direction="NEUTRAL",
                confidence=float(p.get("confidence", 0.5)),
            )
        for r in relationships[:20]:
            ak.add_statistical_relation(
                relation=f"{r.get('indicator', '')} → عائد 5 شموع",
                strength=min(0.9, abs(float(r.get("correlation_with_5bar_return", 0)))),
                evidence=r.get("strength", "historical"),
            )
        logger.info(f"تم استيراد {len(patterns)} نمط و {min(20, len(relationships))} علاقة للمعرفة التكيفية")
    except Exception as e:
        logger.debug(f"historical knowledge import: {e}")


def _months_to_bars(timeframe: str, months: int) -> int:
    bars_per_day = {"M1": 1440, "M5": 288, "M15": 96, "M30": 48, "H1": 24, "H4": 6, "D1": 1, "W1": 0.14}
    bpd = bars_per_day.get(timeframe.upper(), 24)
    return int(bpd * 30 * months)


def _period_stats(df: pd.DataFrame, label: str) -> dict:
    ret = df["close"].pct_change().dropna()
    bullish = (df["close"] >= df["open"]).mean() * 100
    trend = "صاعد" if df["close"].iloc[-1] > df["close"].iloc[len(df)//2] else "هابط"
    return {
        "label": label,
        "bars": len(df),
        "from": str(df.index[0]),
        "to": str(df.index[-1]),
        "return_pct": round((df["close"].iloc[-1] / df["close"].iloc[0] - 1) * 100, 2),
        "volatility": round(float(ret.std() * 100), 3),
        "avg_atr": round(float(df["ATR"].mean()), 4),
        "bullish_pct": round(bullish, 1),
        "trend": trend,
        "high": round(float(df["high"].max()), 2),
        "low": round(float(df["low"].min()), 2),
    }


def _detect_patterns(df: pd.DataFrame) -> list:
    patterns = []
    close = df["close"].values
    rsi = df["RSI"].values if "RSI" in df.columns else None

    # دعم/مقاومة متكررة
    if "Support" in df.columns:
        support_hits = (df["low"] <= df["Support"] * 1.002).sum()
        if support_hits >= 5:
            patterns.append({
                "name": "ارتداد من الدعم",
                "description": f"ارتداد السعر من مستوى الدعم {support_hits} مرة",
                "frequency": int(support_hits),
                "confidence": min(0.9, support_hits / 20),
            })

    if "Resistance" in df.columns:
        res_hits = (df["high"] >= df["Resistance"] * 0.998).sum()
        if res_hits >= 5:
            patterns.append({
                "name": "رفض عند المقاومة",
                "description": f"رفض السعر عند المقاومة {res_hits} مرة",
                "frequency": int(res_hits),
                "confidence": min(0.9, res_hits / 20),
            })

    # RSI extremes
    if rsi is not None:
        oversold = (rsi < 30).sum()
        overbought = (rsi > 70).sum()
        if oversold >= 10:
            patterns.append({
                "name": "ذروة بيع RSI",
                "description": f"RSI تحت 30 في {oversold} شمعة — فرص شراء تاريخية",
                "frequency": int(oversold),
                "confidence": 0.7,
            })
        if overbought >= 10:
            patterns.append({
                "name": "ذروة شراء RSI",
                "description": f"RSI فوق 70 في {overbought} شمعة — فرص بيع تاريخية",
                "frequency": int(overbought),
                "confidence": 0.7,
            })

    # EMA crossovers
    if "EMA_9" in df.columns and "EMA_21" in df.columns:
        cross_up = ((df["EMA_9"] > df["EMA_21"]) & (df["EMA_9"].shift(1) <= df["EMA_21"].shift(1))).sum()
        cross_dn = ((df["EMA_9"] < df["EMA_21"]) & (df["EMA_9"].shift(1) >= df["EMA_21"].shift(1))).sum()
        if cross_up >= 3:
            patterns.append({
                "name": "تقاطع EMA صاعد",
                "description": f"تقاطع ذهبي EMA9/21 — {cross_up} مرة",
                "frequency": int(cross_up),
                "confidence": 0.65,
            })
        if cross_dn >= 3:
            patterns.append({
                "name": "تقاطع EMA هابط",
                "description": f"تقاطع ميت EMA9/21 — {cross_dn} مرة",
                "frequency": int(cross_dn),
                "confidence": 0.65,
            })

    return sorted(patterns, key=lambda p: p.get("confidence", 0), reverse=True)


def _discover_scenarios(df: pd.DataFrame) -> list:
    scenarios = []
    if len(df) < 100:
        return scenarios

    recent = df.tail(500).copy()
    future_ret = recent["close"].pct_change(5)
    atr_q80 = float(df["ATR"].quantile(0.8))
    bb_q20 = float(df["BB_Width"].quantile(0.2))

    scenario_defs = [
        ("اتجاه صاعد + RSI مرتفع", (recent["EMA_9"] > recent["EMA_21"]) & (recent["RSI"] > 60), "زخم صاعد مع RSI مرتفع"),
        ("اتجاه هابط + RSI منخفض", (recent["EMA_9"] < recent["EMA_21"]) & (recent["RSI"] < 40), "ضغط بيع مع RSI منخفض"),
        ("تذبذب عالٍ", recent["ATR"] > atr_q80, "تذبذب فوق المعدل"),
        ("ضغط بولنجر", recent["BB_Width"] < bb_q20, "انضغاط نطاق بولنجر"),
    ]

    for cond_name, mask, desc in scenario_defs:
        count = int(mask.sum())
        if count >= 5:
            fr = future_ret[mask].mean() * 100
            scenarios.append({
                "name": cond_name,
                "description": desc,
                "occurrences": count,
                "avg_forward_return_pct": round(float(fr) if not np.isnan(fr) else 0, 3),
            })
    return scenarios


def _indicator_relationships(df: pd.DataFrame) -> list:
    rels = []
    if len(df) < 50:
        return rels

    future_ret = df["close"].shift(-5) / df["close"] - 1
    indicators = ["RSI", "MACD_Hist", "ATR", "Volume_Ratio", "BB_Pos", "Stoch_K"]
    for col in indicators:
        if col not in df.columns:
            continue
        valid = df[[col]].join(future_ret.rename("ret")).dropna()
        if len(valid) < 30:
            continue
        corr = valid[col].corr(valid["ret"])
        if abs(corr) > 0.05:
            rels.append({
                "indicator": col,
                "correlation_with_5bar_return": round(float(corr), 4),
                "strength": "قوية" if abs(corr) > 0.15 else "متوسطة",
                "direction": "إيجابية" if corr > 0 else "سلبية",
            })
    return sorted(rels, key=lambda r: abs(r["correlation_with_5bar_return"]), reverse=True)


def _find_opportunities(df: pd.DataFrame, patterns: list, relationships: list) -> list:
    opps = []
    row = df.iloc[-1]
    for p in patterns[:3]:
        opps.append({
            "type": "pattern",
            "title": p["name"],
            "description": p["description"],
            "confidence": p.get("confidence", 0.5),
        })
    for r in relationships[:2]:
        if abs(r["correlation_with_5bar_return"]) > 0.1:
            opps.append({
                "type": "statistical",
                "title": f"علاقة {r['indicator']}",
                "description": f"ارتباط {r['direction']} ({r['correlation_with_5bar_return']:.3f}) مع العائد المستقبلي",
                "confidence": min(0.85, abs(r["correlation_with_5bar_return"]) * 3),
            })
    if float(row.get("RSI", 50)) < 35:
        opps.append({"type": "current", "title": "فرصة شراء محتملة", "description": "RSI في منطقة ذروة البيع", "confidence": 0.6})
    elif float(row.get("RSI", 50)) > 65:
        opps.append({"type": "current", "title": "فرصة بيع محتملة", "description": "RSI في منطقة ذروة الشراء", "confidence": 0.6})
    return opps


def _build_report(symbol, tf, periods, patterns, scenarios, relationships, opportunities) -> str:
    lines = [
        f"═══ تقرير التحليل التاريخي — {symbol} {tf} ═══",
        "",
        "── ملخص الفترات ──",
        f"12 شهر: {periods['12m']['bars']} شمعة | عائد {periods['12m']['return_pct']}% | اتجاه {periods['12m']['trend']}",
        f"24 شهر: {periods['24m']['bars']} شمعة | عائد {periods['24m']['return_pct']}% | اتجاه {periods['24m']['trend']}",
        "",
        "── أنماط مكتشفة ──",
    ]
    for p in patterns[:8]:
        lines.append(f"• {p['name']}: {p['description']} (ثقة {p.get('confidence', 0):.0%})")
    lines.append("")
    lines.append("── سيناريوهات تاريخية ──")
    for s in scenarios[:5]:
        lines.append(f"• {s['name']}: {s['occurrences']} مرة | عائد متوسط {s['avg_forward_return_pct']}%")
    lines.append("")
    lines.append("── علاقات إحصائية ──")
    for r in relationships[:5]:
        lines.append(f"• {r['indicator']}: ارتباط {r['correlation_with_5bar_return']:.3f} ({r['strength']})")
    lines.append("")
    lines.append("── فرص محتملة ──")
    for o in opportunities[:5]:
        lines.append(f"• {o['title']}: {o['description']}")
    return "\n".join(lines)


def _build_chart_series(df: pd.DataFrame) -> dict:
    cols = ["open", "high", "low", "close", "EMA_9", "EMA_21", "BB_Upper", "BB_Lower"]
    present = [c for c in cols if c in df.columns]
    subset = df[present].copy()
    subset.index = subset.index.astype(str)
    records = subset.reset_index().rename(columns={"index": "datetime"}).to_dict(orient="records")
    return {"candles": records}
