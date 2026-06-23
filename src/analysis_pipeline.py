"""
analysis_pipeline.py — مسار تحليل LLM مع مراحل مرئية في الوقت الفعلي
"""

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).parent.parent
LAST_ANALYZE_PATH = ROOT / "data" / "last_analyze.json"


STAGES = [
    ("connect", "الاتصال بمصدر البيانات", "التحقق من اتصال MT5"),
    ("fetch", "جلب البيانات", "قراءة الشموع التاريخية والتيك الحي"),
    ("indicators", "حساب المؤشرات", "معالجة RSI, MACD, EMA, Bollinger, ATR..."),
    ("extract", "استخراج المعلومات", "تحليل ما يُقرأ من السوق"),
    ("understand", "فهم السياق", "تفسير المؤشرات وحالة السوق"),
    ("intelligence", "محرك الذكاء التداولي", "تحليل علمي/إحصائي/سلوكي/هيكلي متعدد الطبقات"),
    ("prompt", "بناء الـ Prompt", "تجهيز مدخلات النموذج"),
    ("inference", "استدلال النموذج", "تشغيل LLM وتحليل الاستجابة"),
    ("conclude", "استخلاص النتائج", "إشارة، ثقة، SL/TP، المنطق"),
    ("knowledge", "تطبيق المعرفة", "دمج الأنماط المتعلّمة"),
    ("complete", "اكتمال", "التحليل جاهز"),
]

ATIE_STAGES = [
    ("connect", "الاتصال بمصدر البيانات", "التحقق من MT5"),
    ("fetch", "جلب البيانات", "قراءة الشموع والتيك الحي"),
    ("indicators", "حساب المؤشرات", "RSI, MACD, EMA, Bollinger, ATR..."),
    ("layer_candle", "طبقة الشموع", "تحليل الشمعة والتسلسل والأنماط"),
    ("layer_statistical", "طبقة إحصائية", "احتمالات الاستمرار والانعكاس"),
    ("layer_behavioral", "طبقة سلوكية", "سلوك المشاركين ومراحل السوق"),
    ("layer_structural", "طبقة هيكلية", "BOS, CHoCH, FVG, Order Blocks"),
    ("layer_mtf", "طبقة MTF", "توافق الأطر الزمنية"),
    ("layer_patterns", "طبقة الأنماط", "اكتشاف الأنماط المخفية"),
    ("layer_knowledge", "المعرفة التكيفية", "مطابقة الأنماط المتعلّمة"),
    ("decision", "اتخاذ القرار", "دمج الطبقات وحساب الثقة"),
    ("learning", "تحديث التعلم", "حفظ المعرفة من التحليل"),
    ("complete", "اكتمال", "تقرير ATIE جاهز"),
]


class AnalysisJob:
    """مهمة تحليل تعمل في الخلفية مع تتبع المراحل."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stage_started: dict[str, float] = {}
        self._atie_stage_started: dict[str, float] = {}
        self.state: dict[str, Any] = self._empty_state()

    def _empty_state(self) -> dict[str, Any]:
        return {
            "running": False,
            "mode": "full",
            "progress": 0,
            "atie_progress": 0,
            "current_stage": "",
            "current_stage_label": "",
            "current_atie_stage": "",
            "current_atie_stage_label": "",
            "stages": [],
            "atie_stages": [],
            "data_sources": [],
            "extracted_info": {},
            "model_understanding": {},
            "reasoning_steps": [],
            "decision_logic": [],
            "prompt_preview": "",
            "prompt_length": 0,
            "signal": None,
            "llm_signal": None,
            "signal_display": None,
            "signal_explanation": "",
            "explanation_loading": False,
            "market_condition": None,
            "chart_overlays": [],
            "atie_report": None,
            "price_projection": None,
            "fusion": None,
            "parallel_status": {"llm": "idle", "atie": "idle"},
            "trade_result": None,
            "error": None,
            "started_at": None,
            "completed_at": None,
            "total_duration_ms": 0,
        }

    def get_status(self) -> dict:
        with self._lock:
            st = dict(self.state)
        if not st.get("signal") and not st.get("atie_report") and not st.get("running"):
            saved = _load_last_analyze()
            if saved:
                st.update(saved)
        return st

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def start(
        self,
        config: dict,
        ensure_mt5: Callable[[], tuple[bool, str]],
        get_model: Callable[[], tuple[Any, Optional[str]]],
        should_auto_execute: Optional[Callable[[], bool]] = None,
        is_dry_run: Optional[Callable[[], bool]] = None,
        mode: str = "full",
    ) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "تحليل قيد التشغيل"

        self.state = self._empty_state()
        self.state["running"] = True
        self.state["mode"] = mode if mode in ("full", "atie", "parallel") else "full"
        self.state["started_at"] = datetime.now().isoformat()
        stage_defs = ATIE_STAGES if self.state["mode"] == "atie" else STAGES
        self.state["stages"] = [
            {"id": s[0], "label": s[1], "detail": s[2], "status": "pending", "ts": None,
             "duration_ms": None, "duration_label": ""}
            for s in stage_defs
        ]
        self.state["atie_stages"] = [
            {"id": s[0], "label": s[1], "detail": s[2], "status": "pending", "ts": None,
             "duration_ms": None, "duration_label": ""}
            for s in ATIE_STAGES
        ]
        self._stage_started = {}
        self._atie_stage_started: dict[str, float] = {}

        target = self._run_atie if self.state["mode"] == "atie" else self._run
        self._thread = threading.Thread(
            target=target,
            args=(config, ensure_mt5, get_model, should_auto_execute, is_dry_run),
            daemon=True,
            name="AnalysisJob-ATIE" if self.state["mode"] == "atie" else "AnalysisJob",
        )
        self._thread.start()
        mode_label = {"atie": "ATIE", "parallel": "متوازي LLM+ATIE"}.get(self.state["mode"], "التحليل")
        try:
            from src.ops_log import get_ops_log
            get_ops_log().log(f"بدء {mode_label}", category="analysis", source="analysis_pipeline", detail={"mode": self.state["mode"]})
        except Exception:
            pass
        return True, f"بدأ {mode_label}"

    def _ops(self, message: str, category: str = "analysis", detail: Optional[dict] = None) -> None:
        try:
            from src.ops_log import get_ops_log
            get_ops_log().log(message, category=category, source="analysis_pipeline", detail=detail or {})
        except Exception:
            pass

    def _set_stage(self, stage_id: str, status: str = "active", detail: str = "") -> None:
        now = time.time()
        with self._lock:
            for i, s in enumerate(self.state["stages"]):
                if s["id"] == stage_id:
                    if status == "active":
                        self._stage_started[stage_id] = now
                    if status in ("done", "error") and stage_id in self._stage_started:
                        ms = int((now - self._stage_started[stage_id]) * 1000)
                        s["duration_ms"] = ms
                        s["duration_label"] = _format_duration(ms)
                        del self._stage_started[stage_id]
                    s["status"] = status
                    s["ts"] = datetime.now().isoformat()
                    if detail:
                        s["detail"] = detail
                    self.state["current_stage"] = stage_id
                    self.state["current_stage_label"] = s["label"]
                    self.state["progress"] = int((i + (1 if status == "done" else 0.5)) / len(STAGES) * 100)
                    if status == "active" and detail:
                        self._ops(f"{s['label']}: {detail}", category="analysis")
                    break
                elif s["status"] == "active":
                    prev_id = s["id"]
                    if prev_id in self._stage_started:
                        ms = int((now - self._stage_started[prev_id]) * 1000)
                        s["duration_ms"] = ms
                        s["duration_label"] = _format_duration(ms)
                        del self._stage_started[prev_id]
                    s["status"] = "done"

    def _set_atie_stage(self, stage_id: str, status: str = "active", detail: str = "") -> None:
        """تحديث مراحل مسار ATIE للعرض في لوحة الذكاء."""
        now = time.time()
        with self._lock:
            for i, s in enumerate(self.state["atie_stages"]):
                if s["id"] == stage_id:
                    if status == "active":
                        self._atie_stage_started[stage_id] = now
                    if status in ("done", "error") and stage_id in self._atie_stage_started:
                        ms = int((now - self._atie_stage_started[stage_id]) * 1000)
                        s["duration_ms"] = ms
                        s["duration_label"] = _format_duration(ms)
                        del self._atie_stage_started[stage_id]
                    s["status"] = status
                    s["ts"] = datetime.now().isoformat()
                    if detail:
                        s["detail"] = detail
                    self.state["current_atie_stage"] = stage_id
                    self.state["current_atie_stage_label"] = s["label"]
                    self.state["atie_progress"] = int(
                        (i + (1 if status == "done" else 0.5)) / len(ATIE_STAGES) * 100
                    )
                    break
                elif s["status"] == "active":
                    prev_id = s["id"]
                    if prev_id in self._atie_stage_started:
                        ms = int((now - self._atie_stage_started[prev_id]) * 1000)
                        s["duration_ms"] = ms
                        s["duration_label"] = _format_duration(ms)
                        del self._atie_stage_started[prev_id]
                    s["status"] = "done"
            # مزامنة stages الرئيسية في وضع ATIE
            if self.state.get("mode") == "atie":
                for s in self.state["stages"]:
                    if s["id"] == stage_id:
                        s["status"] = status
                        if detail:
                            s["detail"] = detail
                        break
                self.state["progress"] = self.state["atie_progress"]
                self.state["current_stage"] = stage_id
                self.state["current_stage_label"] = self.state["current_atie_stage_label"]

    def _atie_layer_callback(self, stage_id: str, status: str, detail: str = "") -> None:
        self._set_atie_stage(stage_id, status, detail)

    def _run_atie(
        self,
        config: dict,
        ensure_mt5: Callable[[], tuple[bool, str]],
        get_model: Callable[[], tuple[Any, Optional[str]]],
        should_auto_execute: Optional[Callable[[], bool]] = None,
        is_dry_run: Optional[Callable[[], bool]] = None,
    ) -> None:
        """مسار ATIE فقط — بدون LLM، أسرع للعمل المستمر."""
        try:
            from src.io_encoding import ensure_utf8_stdio
            ensure_utf8_stdio()

            trading = config.get("trading", {})
            symbol = trading.get("symbol", "XAUUSD")
            tf = trading.get("timeframe", "H1")

            self._set_atie_stage("connect", "active", "جاري التحقق من MT5...")
            ok, err = ensure_mt5()
            if not ok:
                raise RuntimeError(err or "MT5 غير متصل")
            self._set_atie_stage("connect", "done", "متصل بـ MetaTrader 5")

            from src.data_fetcher import fetch_historical_data, fetch_live_tick, validate_data_quality
            from src.indicators import (
                add_technical_indicators, get_market_condition,
                enrich_advanced_indicators, find_support_resistance, detect_candle_patterns,
                detect_rsi_divergence, calculate_fibonacci_levels,
            )
            from src.mtf_analyzer import MTFAnalyzer
            from src.parallel_utils import run_parallel, is_threading_enabled

            self._set_atie_stage("fetch", "active", f"جلب 500 شمعة {symbol} {tf}...")

            def _load_primary():
                _df = fetch_historical_data(symbol, tf, bars=500)
                _tick = fetch_live_tick(symbol)
                return _df, _tick

            if is_threading_enabled(config):
                loaded = run_parallel({
                    "primary": _load_primary,
                    "mtf": lambda: MTFAnalyzer(symbol).analyze_all_timeframes(),
                }, config=config, prefix="ATIE-Fetch")
                df, tick = loaded["primary"]
                mtf_data = loaded["mtf"]
            else:
                df, tick = _load_primary()
                mtf_data = MTFAnalyzer(symbol).analyze_all_timeframes()

            quality_ok = validate_data_quality(df, min_bars=50)
            with self._lock:
                self.state["data_sources"] = [
                    {"name": "MT5 Historical", "symbol": symbol, "timeframe": tf, "bars": len(df),
                     "from": str(df.index[0]), "to": str(df.index[-1]), "quality_ok": quality_ok},
                    {"name": "MT5 Live Tick", "bid": tick.get("bid"), "ask": tick.get("ask"),
                     "spread": round(tick.get("ask", 0) - tick.get("bid", 0), 5)},
                ]
            self._set_atie_stage("fetch", "done", f"تم جلب {len(df)} شمعة")

            self._set_atie_stage("indicators", "active", "حساب المؤشرات الفنية...")
            df = add_technical_indicators(df)
            df = enrich_advanced_indicators(df)
            row = df.iloc[-2]
            condition = get_market_condition(df)

            daily_high = float(df["high"].tail(24).max()) if len(df) >= 24 else float(row["high"])
            daily_low = float(df["low"].tail(24).min()) if len(df) >= 24 else float(row["low"])
            prompt_precomputed = {
                "levels": find_support_resistance(df),
                "patterns": detect_candle_patterns(df),
                "rsi_div": detect_rsi_divergence(df["close"], df["RSI"]),
                "daily_high": daily_high,
                "daily_low": daily_low,
                "fib": calculate_fibonacci_levels(daily_high, daily_low),
            }
            self._set_atie_stage("indicators", "done", f"حالة السوق: {condition}")

            from src.atie_runner import ATIERunner
            atie_runner = ATIERunner.get(config)

            layer_stages = [
                "layer_candle", "layer_statistical", "layer_behavioral",
                "layer_structural", "layer_mtf", "layer_patterns",
            ]
            for sid in layer_stages:
                self._set_atie_stage(sid, "active")

            self._set_atie_stage("decision", "active", "دمج الطبقات واتخاذ القرار...")
            atie_report = atie_runner.analyze_sync(
                df=df, row=row, symbol=symbol, timeframe=tf,
                condition=condition, mtf_data=mtf_data, precomputed=prompt_precomputed,
                on_layer=self._atie_layer_callback,
            )

            exec_sum = atie_report.get("1_executive_summary", {}) if atie_report.get("enabled") else {}
            if atie_report.get("enabled"):
                mtf_detail = "—"
                if mtf_data:
                    mtf_detail = (
                        f"توافق {mtf_data.get('confluence_score', '—')} — "
                        f"{mtf_data.get('recommended_action', 'HOLD')}"
                    )
                layer_detail_map = {
                    "layer_candle": atie_report.get("3_candle_intelligence", {}).get("summary", "اكتمل"),
                    "layer_statistical": atie_report.get("4_statistical_analysis", {}).get("summary", "اكتمل"),
                    "layer_behavioral": atie_report.get("5_behavioral_analysis", {}).get("summary", "اكتمل"),
                    "layer_structural": atie_report.get("2_market_structure", {}).get("summary", "اكتمل"),
                    "layer_mtf": mtf_detail,
                    "layer_patterns": atie_report.get("6_pattern_recognition", {}).get("summary", "اكتمل"),
                }
                for sid, detail in layer_detail_map.items():
                    self._set_atie_stage(sid, "done", detail or "اكتمل")

            self._set_atie_stage("layer_knowledge", "active", "مطابقة المعرفة التكيفية...")
            knowledge_ctx = atie_report.get("9_learned_knowledge", {})
            kn_detail = f"{len(knowledge_ctx.get('matching_patterns', []))} نمط مطابق"
            self._set_atie_stage("layer_knowledge", "done", kn_detail)

            action = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
            conf = atie_report.get("10_confidence_score", {}).get("overall", 0)
            self._set_atie_stage("decision", "done", f"قرار: {action} — ثقة {conf:.0%}")

            self._set_atie_stage("learning", "active", "حفظ المعرفة...")
            atie_runner.schedule_knowledge_update(atie_report)
            learn_msg = atie_report.get("16_learning_updates", {}).get("message", "تم جدولة التحديث")
            self._set_atie_stage("learning", "done", learn_msg)

            with self._lock:
                self.state["atie_report"] = atie_report
                self.state["market_condition"] = condition
                self.state["mtf_data"] = mtf_data

            auto_trade_cfg = config.get("intelligence_engine", {}).get("auto_trade", False)
            auto_execute = auto_trade_cfg or bool(should_auto_execute and should_auto_execute())
            if auto_execute and atie_report.get("enabled") and action not in (None, "HOLD"):
                signal = {
                    "signal": action,
                    "confidence": round(conf * 10, 1),
                    "atie_decision": action,
                    "atie_confidence": conf,
                    "_atie_report": atie_report,
                    "reason": exec_sum.get("headline", "إشارة ATIE"),
                }
                signal = _enrich_signal_from_atie(signal, atie_report)
                trade_result = self._execute_trade(
                    config=config, signal=signal, row=row, df=df,
                    condition=condition, session="", mtf_data=mtf_data,
                    dry_run=bool(is_dry_run and is_dry_run()) if is_dry_run else True,
                )
                with self._lock:
                    self.state["signal"] = signal
                    self.state["trade_result"] = trade_result
                complete_detail = trade_result.get("reason", f"قرار ATIE: {action}")
                if trade_result.get("success"):
                    complete_detail = f"تم فتح صفقة {action}"
            else:
                complete_detail = f"ATIE: {action} ({conf:.0%})"

            self._set_atie_stage("complete", "done", complete_detail)
            with self._lock:
                self.state["progress"] = 100
                self.state["atie_progress"] = 100
                self.state["completed_at"] = datetime.now().isoformat()
                if self.state.get("started_at"):
                    try:
                        t0 = datetime.fromisoformat(self.state["started_at"])
                        self.state["total_duration_ms"] = int(
                            (datetime.now() - t0).total_seconds() * 1000
                        )
                    except (ValueError, TypeError):
                        pass
                _save_last_analyze(self.state)

        except Exception as e:
            with self._lock:
                self.state["error"] = str(e)
                for s in self.state["atie_stages"]:
                    if s["status"] == "active":
                        s["status"] = "error"
                if self.state.get("mode") == "atie":
                    for s in self.state["stages"]:
                        if s["status"] == "active":
                            s["status"] = "error"
        finally:
            with self._lock:
                self.state["running"] = False

    def _run(
        self,
        config: dict,
        ensure_mt5: Callable[[], tuple[bool, str]],
        get_model: Callable[[], tuple[Any, Optional[str]]],
        should_auto_execute: Optional[Callable[[], bool]] = None,
        is_dry_run: Optional[Callable[[], bool]] = None,
    ) -> None:
        try:
            from src.io_encoding import ensure_utf8_stdio
            ensure_utf8_stdio()

            trading = config.get("trading", {})
            symbol = trading.get("symbol", "XAUUSD")
            tf = trading.get("timeframe", "H1")

            # ─── 1. Connect ─────────────────────────────────────
            self._set_stage("connect", "active", "جاري التحقق من MT5...")
            ok, err = ensure_mt5()
            if not ok:
                raise RuntimeError(err or "MT5 غير متصل")
            self._set_stage("connect", "done", "متصل بـ MetaTrader 5")

            from src.data_fetcher import fetch_historical_data, fetch_live_tick, validate_data_quality
            from src.indicators import (
                add_technical_indicators, get_market_condition, get_market_session,
                enrich_advanced_indicators, find_support_resistance, detect_candle_patterns,
                detect_rsi_divergence, calculate_fibonacci_levels,
            )
            from src.prompt_builder import convert_to_text_prompt, build_market_summary
            from src.market_intelligence import build_extracted_info, build_model_understanding, build_decision_logic
            from src.knowledge_base import KnowledgeBase
            from src.mtf_analyzer import MTFAnalyzer
            from src.trade_memory import TradeMemoryEngine
            from src.economic_calendar import EconomicCalendar
            from src.ensemble_engine import EnsembleEngine
            from src.learning_bridge import build_unified_prompt_context
            from src.parallel_utils import run_parallel, is_threading_enabled

            model_cfg = config.get("model", {})
            compact_prompt = model_cfg.get("compact_prompt", True)

            # تحميل النموذج بالتوازي مع جلب البيانات
            model_holder: dict[str, Any] = {"model": None, "err": None}

            def _preload_model() -> None:
                m, e = get_model()
                model_holder["model"] = m
                model_holder["err"] = e

            threading.Thread(target=_preload_model, daemon=True, name="ModelPreload").start()

            # ─── 2. Fetch (متوازي: بيانات أساسية + MTF) ───────
            self._set_stage("fetch", "active", f"جلب 500 شمعة {symbol} {tf}...")

            def _load_primary():
                _df = fetch_historical_data(symbol, tf, bars=500)
                _tick = fetch_live_tick(symbol)
                return _df, _tick

            memory = TradeMemoryEngine()
            calendar = EconomicCalendar()

            if is_threading_enabled(config):
                loaded = run_parallel({
                    "primary": _load_primary,
                    "mtf": lambda: MTFAnalyzer(symbol).analyze_all_timeframes(),
                }, config=config, prefix="AnalysisFetch")
                df, tick = loaded["primary"]
                mtf_data = loaded["mtf"]
            else:
                df, tick = _load_primary()
                mtf_data = MTFAnalyzer(symbol).analyze_all_timeframes()

            quality_ok = validate_data_quality(df, min_bars=50)

            with self._lock:
                self.state["data_sources"] = [
                    {"name": "MT5 Historical", "symbol": symbol, "timeframe": tf, "bars": len(df),
                     "from": str(df.index[0]), "to": str(df.index[-1]), "quality_ok": quality_ok},
                    {"name": "MT5 Live Tick", "bid": tick.get("bid"), "ask": tick.get("ask"),
                     "spread": round(tick.get("ask", 0) - tick.get("bid", 0), 5)},
                ]
            self._set_stage("fetch", "done", f"تم جلب {len(df)} شمعة")

            # ─── 3. Indicators ──────────────────────────────────
            self._set_stage("indicators", "active", "حساب المؤشرات الفنية...")
            df = add_technical_indicators(df)
            df = enrich_advanced_indicators(df)
            row = df.iloc[-2]
            condition = get_market_condition(df)
            session = get_market_session()

            daily_high = float(df["high"].tail(24).max()) if len(df) >= 24 else float(row["high"])
            daily_low = float(df["low"].tail(24).min()) if len(df) >= 24 else float(row["low"])

            if is_threading_enabled(config):
                pre_parts = run_parallel({
                    "levels": lambda: find_support_resistance(df),
                    "patterns": lambda: detect_candle_patterns(df),
                    "rsi_div": lambda: detect_rsi_divergence(df["close"], df["RSI"]),
                }, config=config, prefix="AnalysisPrecompute")
                prompt_precomputed = {
                    **pre_parts,
                    "daily_high": daily_high,
                    "daily_low": daily_low,
                    "fib": calculate_fibonacci_levels(daily_high, daily_low),
                }
            else:
                prompt_precomputed = {
                    "levels": find_support_resistance(df),
                    "patterns": detect_candle_patterns(df),
                    "rsi_div": detect_rsi_divergence(df["close"], df["RSI"]),
                    "daily_high": daily_high,
                    "daily_low": daily_low,
                    "fib": calculate_fibonacci_levels(daily_high, daily_low),
                }

            self._set_stage("indicators", "done", f"حالة السوق: {condition}")

            # ─── 4–5. Extract + Understand (متوازي) ────────────────
            self._set_stage("extract", "active", "استخراج المعلومات...")
            self._set_stage("understand", "active", "تفسير السياق السوقي...")

            from src.parallel_utils import run_parallel as _run_par
            if is_threading_enabled(config):
                pre_intel = _run_par({
                    "extracted": lambda: build_extracted_info(row, df, symbol, tf),
                    "understanding": lambda: build_model_understanding(row, df, condition),
                }, config=config, prefix="AnalysisIntel")
                extracted = pre_intel["extracted"]
                understanding = pre_intel["understanding"]
            else:
                extracted = build_extracted_info(row, df, symbol, tf)
                understanding = build_model_understanding(row, df, condition)

            with self._lock:
                self.state["extracted_info"] = extracted
                self.state["model_understanding"] = understanding
                self.state["reasoning_steps"] = understanding.get("reasoning_steps", [])
                self.state["parallel_status"] = {"llm": "running", "atie": "running"}

            self._set_stage("extract", "done", f"{len(extracted.get('highlights', []))} نقطة مفتاحية")
            self._set_stage("understand", "done", understanding.get("summary", ""))

            # ─── 6–8. تشغيل متوازٍ: ATIE + LLM ───────────────────
            self._set_stage("intelligence", "active", "تشغيل ATIE و LLM بالتوازي...")
            self._set_stage("prompt", "active", "بناء نص التحليل...")
            self._set_stage("inference", "active", "استدلال النموذج...")

            from src.atie_runner import ATIERunner
            from concurrent.futures import ThreadPoolExecutor, as_completed
            atie_runner = ATIERunner.get(config)

            use_few_shot = model_cfg.get("use_few_shot", False)
            memory_ctx = build_unified_prompt_context(row, condition, memory) or memory.format_for_prompt()
            cal_ctx = calendar.format_for_prompt()
            prompt = convert_to_text_prompt(
                row, df, symbol=symbol, use_few_shot=use_few_shot,
                mtf_data=mtf_data, trade_memory_context=memory_ctx,
                calendar_context=cal_ctx, compact=compact_prompt,
                precomputed=prompt_precomputed,
            )
            with self._lock:
                self.state["prompt_preview"] = prompt
                self.state["prompt_length"] = len(prompt)
            self._set_stage("prompt", "done", f"{len(prompt)} حرف")

            model = model_holder.get("model")
            model_err = model_holder.get("err")
            if model is None:
                model, model_err = get_model()
            if model is None:
                raise RuntimeError(model_err or "النموذج غير متاح")

            engine_results: dict[str, Any] = {}
            engine_errors: dict[str, str] = {}

            def _run_atie_engine():
                return atie_runner.analyze_sync(
                    df=df, row=row, symbol=symbol, timeframe=tf,
                    condition=condition, mtf_data=mtf_data, precomputed=prompt_precomputed,
                    on_layer=self._atie_layer_callback,
                )

            def _run_llm_engine():
                upgrades = config.get("upgrades", {})
                if upgrades.get("ensemble", False):
                    return EnsembleEngine(model).get_consensus_signal(prompt)
                return model.analyze_market(prompt, entry_price=float(row["close"]))

            inf_start = time.time()
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="ParallelEngines") as pool:
                futures = {
                    pool.submit(_run_atie_engine): "atie",
                    pool.submit(_run_llm_engine): "llm",
                }
                for future in as_completed(futures, timeout=300):
                    name = futures[future]
                    try:
                        engine_results[name] = future.result()
                    except Exception as e:
                        engine_errors[name] = str(e)
                        if name == "atie":
                            engine_results["atie"] = {"enabled": False, "error": str(e)}
                        else:
                            raise

            atie_report = engine_results.get("atie") or {"enabled": False, "error": engine_errors.get("atie", "timeout")}
            signal = engine_results.get("llm")
            if signal is None:
                raise RuntimeError(engine_errors.get("llm", "فشل استدلال LLM"))

            inf_ms = int((time.time() - inf_start) * 1000)
            atie_runner.schedule_knowledge_update(atie_report)

            with self._lock:
                self.state["atie_report"] = atie_report
                self.state["parallel_status"] = {"llm": "done", "atie": "done" if atie_report.get("enabled") else "error"}
                if atie_report.get("enabled"):
                    exec_sum = atie_report.get("1_executive_summary", {})
                    self.state["reasoning_steps"].append({
                        "step": "محرك الذكاء التداولي",
                        "detail": exec_sum.get("headline", "اكتمل التحليل المتقدم"),
                    })

            intel_summary = atie_report.get("1_executive_summary", {}).get("headline", "—") if atie_report.get("enabled") else "ATIE غير متاح"
            self._set_stage("intelligence", "done", intel_summary)
            self._ops("اكتمل التحليل المتوازي LLM + ATIE", category="analysis", detail={"duration_ms": inf_ms})

            from src.signal_presenter import build_signal_display, build_explain_prompt
            display = build_signal_display(signal, condition, session)

            with self._lock:
                self.state["reasoning_steps"].append({
                    "step": "استجابة النموذج",
                    "detail": signal.get("reason") or signal.get("raw_response", "")[:300],
                })
                self.state["signal_display"] = display
                self.state["signal_explanation"] = display["summary"]
                self.state["explanation_loading"] = True

            self._set_stage(
                "inference", "done",
                f"الإشارة: {signal.get('signal')} | ثقة: {display['confidence_10']}/10 | {_format_duration(inf_ms)}",
            )

            def _explain_async():
                try:
                    explain_prompt = build_explain_prompt(signal, condition, session)
                    text = model.explain_signal(explain_prompt)
                    if text:
                        with self._lock:
                            self.state["signal_explanation"] = text
                finally:
                    with self._lock:
                        self.state["explanation_loading"] = False

            threading.Thread(target=_explain_async, daemon=True, name="SignalExplain").start()

            # ─── 9. Conclude + Signal Fusion ────────────────────
            self._set_stage("conclude", "active", "دمج الإشارات وحساب الثقة...")
            summary = build_market_summary(row, df, symbol, condition)
            llm_signal = dict(signal)
            with self._lock:
                self.state["llm_signal"] = llm_signal

            quant_report = None
            historical_accuracy = None
            try:
                from src.quant_analysis import QuantAnalysisEngine
                knowledge_stats = None
                try:
                    perf = TradeMemoryEngine().get_performance_stats(50)
                    if perf.get("total_trades", 0) >= 5:
                        wr = perf.get("win_rate", 0) / 100.0
                        tot = perf["total_trades"]
                        knowledge_stats = {"wins": round(wr * tot), "losses": tot - round(wr * tot)}
                        historical_accuracy = wr
                except Exception:  # noqa: BLE001
                    knowledge_stats = None
                quant_report = QuantAnalysisEngine().analyze(
                    df, signal=llm_signal, atie_report=atie_report if atie_report.get("enabled") else None,
                    knowledge=knowledge_stats,
                )
            except Exception as qe:  # noqa: BLE001
                from loguru import logger as _qlog
                _qlog.debug(f"Quant analysis تجاوُز: {qe}")

            news_dir = None
            try:
                news_dir = _latest_news_for_decision()
            except Exception:  # noqa: BLE001
                news_dir = None

            from src.signal_fusion import fuse_signals
            if atie_report.get("enabled"):
                signal = fuse_signals(
                    llm_signal, atie_report,
                    quant_report=quant_report,
                    news_context=news_dir,
                    historical_accuracy=historical_accuracy,
                )
                signal = _enrich_signal_from_atie(signal, atie_report)
                signal["_atie_report"] = atie_report
            else:
                signal = dict(llm_signal)

            if quant_report:
                signal["_quant"] = quant_report
            if news_dir:
                signal["news_context"] = news_dir

            logic = build_decision_logic(signal, row, condition, summary)
            if atie_report.get("enabled"):
                atie_reasons = atie_report.get("15_reasons_behind_decision", [])
                for r in atie_reasons[:4]:
                    logic.append({
                        "rule": f"ATIE: {r.get('source', '')}",
                        "value": r.get("reason", "")[:100],
                        "weight": r.get("weight", 0),
                    })
            overlays = _build_chart_overlays(signal, row, df)

            # ─── ربط الأخبار بالقرار الفني ───
            try:
                if news_dir and signal.get("signal") in ("BUY", "SELL"):
                    nd = news_dir.get("direction")
                    nconf = float(news_dir.get("confidence", 0) or 0)
                    sig_up = signal["signal"] == "BUY"
                    news_up = nd == "UP"
                    news_down = nd == "DOWN"
                    if (sig_up and news_up) or ((not sig_up) and news_down):
                        logic.append({"rule": "تأكيد إخباري", "value": news_dir.get("summary", "")[:110],
                                      "weight": round(0.1 + nconf / 100, 2)})
                        signal["news_confirms"] = True
                    elif (sig_up and news_down) or ((not sig_up) and news_up):
                        if nconf >= 6:
                            logic.append({"rule": "تحذير: تعارض إخباري", "value": news_dir.get("summary", "")[:110],
                                          "weight": -round(0.1 + nconf / 100, 2)})
                            if isinstance(signal.get("adjusted_confidence"), (int, float)):
                                signal["adjusted_confidence"] = round(signal["adjusted_confidence"] * 0.85, 1)
                        signal["news_confirms"] = False
            except Exception as ne:  # noqa: BLE001
                from loguru import logger as _nlog
                _nlog.debug(f"News linkage تجاوُز: {ne}")

            # ─── تأكيد/تعارض كمّي ───
            try:
                if quant_report and quant_report.get("enabled") and signal.get("signal") in ("BUY", "SELL"):
                    q_dir = quant_report.get("quant_direction")
                    q_grade = quant_report["signal_quality"]["grade"]
                    ev = quant_report["monte_carlo"].get("expected_value_R", 0) if quant_report["monte_carlo"].get("enabled") else 0
                    signal["quant_confirms"] = (q_dir == signal["signal"])
                    if q_dir == signal["signal"] and ev > 0.1:
                        logic.append({"rule": "تأكيد كمّي (Quant)", "value": quant_report["summary"][:110], "weight": 0.2})
                    elif q_dir != signal["signal"] and q_grade in ("جيدة", "ممتازة"):
                        logic.append({"rule": "تحذير: تعارض كمّي", "value": quant_report["summary"][:110], "weight": -0.2})
                        if isinstance(signal.get("adjusted_confidence"), (int, float)):
                            signal["adjusted_confidence"] = round(signal["adjusted_confidence"] * 0.8, 1)
            except Exception as qe:  # noqa: BLE001
                from loguru import logger as _qlog
                _qlog.debug(f"Quant linkage تجاوُز: {qe}")

            # ─── توقعات الأسعار المستقبلية ───
            price_projection = None
            try:
                from src.price_projection import build_price_projection
                price_projection = build_price_projection(
                    df, row, signal=signal, atie_report=atie_report,
                    llm_signal=llm_signal, quant_report=quant_report,
                    news_context=news_dir, historical_accuracy=historical_accuracy,
                    timeframe=tf,
                )
            except Exception as pe:  # noqa: BLE001
                from loguru import logger as _plog
                _plog.debug(f"Price projection تجاوُز: {pe}")

            fusion_meta = signal.get("fusion")
            try:
                from src.ops_log import get_ops_log
                ops = get_ops_log()
                ops.log_signal(signal, fused=bool(fusion_meta))
                ops.log(
                    f"إشارة موحّدة: {signal.get('signal')} — ثقة {signal.get('confidence')}",
                    category="signal", source="signal_fusion",
                    detail=fusion_meta or {},
                )
            except Exception:
                pass

            with self._lock:
                self.state["signal"] = signal
                self.state["fusion"] = fusion_meta
                self.state["price_projection"] = price_projection
                self.state["market_condition"] = condition
                self.state["session"] = session
                self.state["mtf_data"] = mtf_data
                self.state["decision_logic"] = logic
                self.state["chart_overlays"] = overlays
                self.state["quant_report"] = quant_report
            self._set_stage("conclude", "done", f"قرار: {signal.get('signal')}")

            # ─── 10. Knowledge ──────────────────────────────────
            self._set_stage("knowledge", "active", "مراجعة قاعدة المعرفة...")
            kb = KnowledgeBase()
            kb_patterns = kb.get_matching_patterns(row, condition)
            with self._lock:
                if kb_patterns:
                    self.state["reasoning_steps"].append({
                        "step": "أنماط متعلّمة مطابقة",
                        "detail": "; ".join(p["description"][:80] for p in kb_patterns[:3]),
                    })
            self._set_stage("knowledge", "done", f"{len(kb_patterns)} نمط مطابق")

            # ─── تنفيذ الصفقة (عند تفعيل التداول الآلي) ───────
            auto_trade_cfg = config.get("intelligence_engine", {}).get("auto_trade", False)
            auto_execute = auto_trade_cfg or bool(should_auto_execute and should_auto_execute())
            trade_result = None
            if auto_execute and signal.get("signal") not in (None, "HOLD"):
                trade_result = self._execute_trade(
                    config=config,
                    signal=signal,
                    row=row,
                    df=df,
                    condition=condition,
                    session=session,
                    mtf_data=mtf_data,
                    dry_run=bool(is_dry_run and is_dry_run()) if is_dry_run else True,
                )
                with self._lock:
                    self.state["trade_result"] = trade_result
                if trade_result.get("success"):
                    detail = f"تم فتح صفقة {signal.get('signal')}"
                    if trade_result.get("dry_run"):
                        detail += " (تجريبي)"
                else:
                    detail = trade_result.get("reason", "لم يُنفَّذ")
                self._set_stage("complete", "done", detail)
            else:
                # ─── 11. Complete ───────────────────────────────────
                self._set_stage("complete", "done", "اكتمل التحليل")
            with self._lock:
                self.state["progress"] = 100
                self.state["completed_at"] = datetime.now().isoformat()
                if self.state.get("started_at"):
                    try:
                        t0 = datetime.fromisoformat(self.state["started_at"])
                        self.state["total_duration_ms"] = int(
                            (datetime.now() - t0).total_seconds() * 1000
                        )
                    except (ValueError, TypeError):
                        pass
                _save_last_analyze(self.state)
                try:
                    from src.ops_log import get_ops_log
                    get_ops_log().log_analysis(
                        self.state.get("started_at", datetime.now().isoformat()),
                        self.state.get("mode", "parallel"),
                        {
                            "signal": (self.state.get("signal") or {}).get("signal"),
                            "confidence": (self.state.get("signal") or {}).get("confidence"),
                            "duration_ms": self.state.get("total_duration_ms"),
                        },
                    )
                    if self.state.get("trade_result"):
                        get_ops_log().log_trade(self.state["trade_result"])
                except Exception:
                    pass

        except UnicodeEncodeError:
            with self._lock:
                self.state["error"] = (
                    "خطأ ترميز النص على Windows — أعد تشغيل التطبيق عبر: "
                    "python main.py --mode dashboard"
                )
                for s in self.state["stages"]:
                    if s["status"] == "active":
                        s["status"] = "error"
        except Exception as e:
            with self._lock:
                self.state["error"] = str(e)
                for s in self.state["stages"]:
                    if s["status"] == "active":
                        s["status"] = "error"
        finally:
            with self._lock:
                self.state["running"] = False

    def _execute_trade(
        self,
        config: dict,
        signal: dict,
        row,
        df,
        condition: str,
        session: str,
        mtf_data: dict,
        dry_run: bool,
    ) -> dict:
        """تنفيذ إشارة التحليل عبر MT5 عند تفعيل التداول الآلي."""
        from src.executor import MT5TradeExecutor
        from src.trade_memory import TradeMemoryEngine
        from src.notifier import TradingNotifier
        from src.risk_manager import build_risk_manager_from_config

        trading = config.get("trading", {})
        mt5_cfg = config.get("mt5", {})
        symbol = trading.get("symbol", "XAUUSD")
        risk_pct = trading.get("risk_percent", 0.5)
        memory = TradeMemoryEngine()
        notifier = TradingNotifier(config.get("notifications", {}))

        executor = MT5TradeExecutor(
            symbol=symbol,
            magic_number=mt5_cfg.get("magic_number", 98765),
            risk_manager=build_risk_manager_from_config(config),
            dry_run=dry_run,
            trade_memory=memory,
            notifier=notifier,
            performance_stats=memory.get_performance_stats(),
        )
        atr_avg = float(df["ATR"].rolling(50).mean().iloc[-1])
        snap = {c: float(row[c]) for c in row.index if isinstance(row[c], (int, float))}
        from src.atie_runner import enrich_market_context
        ctx = enrich_market_context(
            {"mtf": mtf_data, "session": session, "condition": condition},
            signal,
        )
        return executor.execute_signal(
            signal,
            risk_percent=risk_pct,
            atr=float(row["ATR"]),
            atr_avg=atr_avg,
            session=session,
            market_context=ctx,
            indicators_snapshot=snap,
            market_condition=condition,
            mtf_data=mtf_data,
        )


def _latest_news_for_decision() -> Optional[dict]:
    """آخر توقّع إخباري لربطه بقرار التداول (إصلاح P12)."""
    try:
        path = Path("data") / "last_news_analysis.json"
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        ts = data.get("analyzed_at") or data.get("timestamp")
        # تجاهل الأخبار الأقدم من 12 ساعة لتفادي تأثير قديم
        if ts:
            try:
                age_h = (datetime.now() - datetime.fromisoformat(str(ts))).total_seconds() / 3600
                if age_h > 12:
                    return None
            except (ValueError, TypeError):
                pass
        return {
            "direction": data.get("direction"),
            "label": data.get("direction_label"),
            "confidence": data.get("confidence"),
            "horizon_hours": data.get("horizon_hours"),
            "summary": str(data.get("summary", ""))[:160],
        }
    except Exception:  # noqa: BLE001
        return None


def _enrich_signal_from_atie(signal: dict, atie_report: dict) -> dict:
    """استكمال مستويات SL/TP من خطة ATIE عند غيابها أو عدم منطقيتها."""
    if not atie_report or not atie_report.get("enabled"):
        return signal
    if signal.get("signal") not in ("BUY", "SELL"):
        return signal

    mgmt = atie_report.get("14_trade_management_plan") or {}
    entry = mgmt.get("entry")
    sig = signal["signal"]

    sl = signal.get("stop_loss")
    if sl is not None and entry:
        if sig == "BUY" and sl >= entry:
            sl = None
        elif sig == "SELL" and sl <= entry:
            sl = None
    if sl is None and mgmt.get("stop_loss"):
        signal["stop_loss"] = mgmt["stop_loss"]

    if not signal.get("take_profit") and mgmt.get("take_profit_1"):
        signal["take_profit"] = mgmt["take_profit_1"]
        signal["take_profit_1"] = mgmt.get("take_profit_1")
        signal["take_profit_2"] = mgmt.get("take_profit_2")
        signal["take_profit_3"] = mgmt.get("take_profit_3")

    return signal


def _save_last_analyze(state: dict) -> None:
    """حفظ آخر نتيجة تحليل لعرضها في لوحة التحكم بعد التحديث."""
    if not state.get("signal") and not state.get("atie_report"):
        return
    try:
        LAST_ANALYZE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "signal": state.get("signal"),
            "llm_signal": state.get("llm_signal"),
            "signal_display": state.get("signal_display"),
            "signal_explanation": state.get("signal_explanation"),
            "market_condition": state.get("market_condition"),
            "extracted_info": state.get("extracted_info"),
            "atie_report": state.get("atie_report"),
            "atie_stages": state.get("atie_stages"),
            "mode": state.get("mode"),
            "decision_logic": state.get("decision_logic"),
            "trade_result": state.get("trade_result"),
            "price_projection": state.get("price_projection"),
            "fusion": state.get("fusion"),
            "parallel_status": state.get("parallel_status"),
            "completed_at": state.get("completed_at"),
            "total_duration_ms": state.get("total_duration_ms"),
        }
        with open(LAST_ANALYZE_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _load_last_analyze() -> dict:
    if not LAST_ANALYZE_PATH.exists():
        return {}
    try:
        with open(LAST_ANALYZE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _build_chart_overlays(signal: dict, row, df) -> list:
    """إشارات بصرية للمخطط."""
    overlays = []
    price = float(row["close"])
    sig = signal.get("signal", "HOLD")
    color = {"BUY": "#22c55e", "SELL": "#ef4444"}.get(sig, "#eab308")
    overlays.append({
        "type": "signal",
        "signal": sig,
        "price": price,
        "datetime": str(df.index[-2]),
        "color": color,
        "label": f"{sig} @ {price:.2f}",
    })
    if signal.get("stop_loss"):
        overlays.append({"type": "sl", "price": signal["stop_loss"], "color": "#ef4444", "label": "SL"})
    if signal.get("take_profit"):
        overlays.append({"type": "tp", "price": signal["take_profit"], "color": "#22c55e", "label": "TP"})
    if "Support" in row and "Resistance" in row:
        overlays.append({"type": "support", "price": float(row["Support"]), "color": "#3b82f6", "label": "دعم"})
        overlays.append({"type": "resistance", "price": float(row["Resistance"]), "color": "#a78bfa", "label": "مقاومة"})
    return overlays


def _format_duration(ms: int) -> str:
    if ms < 1000:
        return f"{ms}ms"
    sec = ms / 1000
    if sec < 60:
        return f"{sec:.1f}s"
    return f"{int(sec // 60)}m {int(sec % 60)}s"
