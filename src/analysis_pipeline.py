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
            "ml_signal": None,
            "rl_signal": None,
            "vision_signal": None,
            "anomaly_report": None,
            "external_data": None,
            "decision_meta": None,
            "market_quality": None,
            "market_regime": None,
            "pre_trade_warnings": None,
            "decision_delta": None,
            "confidence_breakdown": None,
            "explainable_tree": None,
            "error": None,
            "started_at": None,
            "completed_at": None,
            "total_duration_ms": 0,
        }

    def get_status(self) -> dict:
        with self._lock:
            st = dict(self.state)
        saved = _load_last_analyze()
        if not st.get("running"):
            if not st.get("signal") and not st.get("atie_report"):
                if saved:
                    st.update(saved)
            elif saved:
                # بعد اكتمال التحليل: استكمال حقول العرض إن وُجدت في الملف المحفوظ
                for key in (
                    "signal_display", "signal_explanation", "decision_meta",
                    "market_quality", "market_regime", "pre_trade_warnings",
                    "decision_delta", "confidence_breakdown", "explainable_tree",
                ):
                    if st.get(key) is None and saved.get(key) is not None:
                        st[key] = saved[key]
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

            from src.market_snapshot import load_market_snapshot

            self._set_atie_stage("fetch", "active", f"جلب بيانات {trading.get('symbol', 'XAUUSD')}...")
            snapshot = load_market_snapshot(
                config,
                on_fetch=lambda sym, tf: self._set_atie_stage("fetch", "active", f"جلب 500 شمعة {sym} {tf}..."),
                on_indicators=lambda cond: self._set_atie_stage("indicators", "active", "حساب المؤشرات الفنية..."),
                use_cache=config.get("decision_engine", {}).get("snapshot_cache", True),
            )
            df = snapshot.df
            row = snapshot.row
            tick = snapshot.tick
            mtf_data = snapshot.mtf_data
            condition = snapshot.condition
            prompt_precomputed = snapshot.precomputed
            symbol = snapshot.symbol
            tf = snapshot.timeframe

            with self._lock:
                self.state["data_sources"] = snapshot.data_sources
            self._set_atie_stage("fetch", "done", f"تم جلب {len(df)} شمعة")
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
                on_layer=self._atie_layer_callback, tick=tick,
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
                self.state["session"] = snapshot.session

            from src.market_snapshot import run_auxiliary_engines
            from src.decision_engine import finalize_atie_decision, should_allow_auto_trade
            from src.market_intelligence import build_decision_logic, build_market_summary

            aux = run_auxiliary_engines(
                config, snapshot,
                llm_signal={"signal": "HOLD", "confidence": 5},
                atie_report=atie_report,
            )
            with self._lock:
                self.state["ml_signal"] = aux.get("ml_signal")
                self.state["rl_signal"] = aux.get("rl_signal")
                self.state["anomaly_report"] = aux.get("anomaly_report")
                self.state["external_data"] = aux.get("external_data")
                self.state["vision_signal"] = aux.get("vision_signal")

            news_dir = _latest_news_for_decision()
            signal, decision_meta = finalize_atie_decision(
                atie_report=atie_report,
                snapshot=snapshot,
                config=config,
                news_context=news_dir,
                ml_signal=aux.get("ml_signal"),
                rl_signal=aux.get("rl_signal"),
                vision_signal=aux.get("vision_signal"),
                anomaly_report=aux.get("anomaly_report"),
                anomaly_pause=aux.get("anomaly_pause", False),
            )
            signal = _enrich_signal_from_atie(signal, atie_report)
            signal["_atie_report"] = atie_report

            summary = build_market_summary(row, df, symbol, condition)
            logic = build_decision_logic(signal, row, condition, summary)
            for r in (atie_report.get("15_reasons_behind_decision") or [])[:4]:
                logic.append({
                    "rule": f"ATIE: {r.get('source', '')}",
                    "value": r.get("reason", "")[:100],
                    "weight": r.get("weight", 0),
                })
            from src.decision_engine import append_news_quant_logic
            logic = append_news_quant_logic(signal, logic, news_dir, None)

            with self._lock:
                self.state["signal"] = signal
                self.state["decision_logic"] = logic
                self.state["decision_meta"] = decision_meta
                self.state["market_quality"] = decision_meta.get("market_quality")
                self.state["market_regime"] = decision_meta.get("market_regime")
                self.state["pre_trade_warnings"] = decision_meta.get("pre_trade_warnings")
                self.state["decision_delta"] = decision_meta.get("decision_delta")
                self.state["confidence_breakdown"] = decision_meta.get("confidence_breakdown")
                self.state["explainable_tree"] = decision_meta.get("explainable_tree")
                self.state["fusion"] = signal.get("fusion")

            auto_trade_cfg = config.get("intelligence_engine", {}).get("auto_trade", False)
            auto_execute = auto_trade_cfg or bool(should_auto_execute and should_auto_execute())
            trade_result = None
            allowed, block_reason = should_allow_auto_trade(signal, decision_meta, config)

            if auto_execute and signal.get("signal") not in (None, "HOLD"):
                if not allowed:
                    trade_result = {
                        "success": False,
                        "reason": block_reason,
                        "signal": signal,
                        "dry_run": bool(is_dry_run and is_dry_run()) if is_dry_run else True,
                    }
                    complete_detail = f"لم يُنفَّذ: {block_reason}"
                else:
                    trade_result = self._execute_trade(
                        config=config, signal=signal, row=row, df=df,
                        condition=condition, session=snapshot.session, mtf_data=mtf_data,
                        dry_run=bool(is_dry_run and is_dry_run()) if is_dry_run else True,
                    )
                    complete_detail = trade_result.get("reason", f"قرار: {signal.get('signal')}")
                    if trade_result.get("success"):
                        complete_detail = f"تم فتح صفقة {signal.get('signal')}"
                with self._lock:
                    self.state["trade_result"] = trade_result
            else:
                complete_detail = (
                    f"ATIE: {signal.get('signal', 'HOLD')} "
                    f"({signal.get('confidence', 0)}/10)"
                )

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

            from src.market_snapshot import load_market_snapshot, run_auxiliary_engines
            from src.prompt_builder import convert_to_text_prompt, build_market_summary
            from src.market_intelligence import build_extracted_info, build_model_understanding, build_decision_logic
            from src.knowledge_base import KnowledgeBase
            from src.trade_memory import TradeMemoryEngine
            from src.economic_calendar import EconomicCalendar
            from src.ensemble_engine import EnsembleEngine
            from src.learning_bridge import build_unified_prompt_context
            from src.decision_engine import finalize_decision, append_news_quant_logic
            from src.parallel_utils import run_parallel as _run_par, is_threading_enabled

            model_cfg = config.get("model", {})
            compact_prompt = model_cfg.get("compact_prompt", True)

            model_holder: dict[str, Any] = {"model": None, "err": None}

            def _preload_model() -> None:
                m, e = get_model()
                model_holder["model"] = m
                model_holder["err"] = e

            threading.Thread(target=_preload_model, daemon=True, name="ModelPreload").start()

            # ─── 2–3. Fetch + Indicators (MarketSnapshot) ─────
            self._set_stage("fetch", "active", f"جلب 500 شمعة {symbol} {tf}...")
            snapshot = load_market_snapshot(
                config,
                on_fetch=lambda _s, _t: None,
                on_indicators=lambda _c: self._set_stage("indicators", "active", "حساب المؤشرات الفنية..."),
                use_cache=config.get("decision_engine", {}).get("snapshot_cache", True),
            )
            df = snapshot.df
            row = snapshot.row
            tick = snapshot.tick
            mtf_data = snapshot.mtf_data
            condition = snapshot.condition
            session = snapshot.session
            prompt_precomputed = snapshot.precomputed
            symbol = snapshot.symbol
            tf = snapshot.timeframe

            memory = TradeMemoryEngine()
            calendar = EconomicCalendar()

            with self._lock:
                self.state["data_sources"] = snapshot.data_sources
            self._set_stage("fetch", "done", f"تم جلب {len(df)} شمعة")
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
            ml_ctx = ""
            if config.get("ml_engine", {}).get("inject_llm_prompt", True):
                try:
                    from src.ml_llm_bridge import get_ml_prompt_context
                    ml_ctx = get_ml_prompt_context(config, row, df)
                except Exception:
                    pass
            prompt = convert_to_text_prompt(
                row, df, symbol=symbol, use_few_shot=use_few_shot,
                mtf_data=mtf_data, trade_memory_context=memory_ctx,
                calendar_context=cal_ctx, ml_context=ml_ctx, compact=compact_prompt,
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
                    on_layer=self._atie_layer_callback, tick=tick,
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

            llm_signal = dict(signal)
            with self._lock:
                self.state["llm_signal"] = llm_signal
                self.state["reasoning_steps"].append({
                    "step": "استجابة النموذج",
                    "detail": signal.get("reason") or signal.get("raw_response", "")[:300],
                })

            self._set_stage(
                "inference", "done",
                f"LLM: {llm_signal.get('signal')} | {_format_duration(inf_ms)}",
            )

            # ─── 9. Conclude + Signal Fusion (Decision Engine) ───
            self._set_stage("conclude", "active", "دمج الإشارات وحساب الثقة...")
            summary = build_market_summary(row, df, symbol, condition)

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

            news_dir = _latest_news_for_decision()

            aux = run_auxiliary_engines(config, snapshot, llm_signal=llm_signal, atie_report=atie_report)
            ml_signal = aux.get("ml_signal")
            rl_signal = aux.get("rl_signal")
            anomaly_report = aux.get("anomaly_report")
            external_ctx = aux.get("external_data")
            vision_signal = aux.get("vision_signal")
            anomaly_pause = aux.get("anomaly_pause", False)

            with self._lock:
                self.state["ml_signal"] = ml_signal
                self.state["rl_signal"] = rl_signal
                self.state["anomaly_report"] = anomaly_report
                self.state["external_data"] = external_ctx
                self.state["vision_signal"] = vision_signal
                if vision_signal and vision_signal.get("overlays"):
                    existing = self.state.get("chart_overlays") or []
                    self.state["chart_overlays"] = existing + vision_signal["overlays"]

            signal, decision_meta = finalize_decision(
                llm_signal=llm_signal,
                atie_report=atie_report,
                snapshot=snapshot,
                config=config,
                quant_report=quant_report,
                news_context=news_dir,
                historical_accuracy=historical_accuracy,
                ml_signal=ml_signal,
                rl_signal=rl_signal,
                vision_signal=vision_signal,
                anomaly_report=anomaly_report,
                external_ctx=external_ctx,
                anomaly_pause=anomaly_pause,
            )

            if atie_report.get("enabled"):
                signal = _enrich_signal_from_atie(signal, atie_report)
                signal["_atie_report"] = atie_report

            logic = build_decision_logic(signal, row, condition, summary)
            if atie_report.get("enabled"):
                atie_reasons = atie_report.get("15_reasons_behind_decision", [])
                for r in atie_reasons[:4]:
                    logic.append({
                        "rule": f"ATIE: {r.get('source', '')}",
                        "value": r.get("reason", "")[:100],
                        "weight": r.get("weight", 0),
                    })
            logic = append_news_quant_logic(signal, logic, news_dir, quant_report)

            for w in decision_meta.get("pre_trade_warnings", []):
                logic.append({
                    "rule": f"تحذير ({w.get('level', 'info')})",
                    "value": w.get("text", "")[:100],
                    "weight": -0.3 if w.get("level") == "high" else -0.1,
                })

            overlays = _build_chart_overlays(signal, row, df)
            _present_fused_signal(self, signal, condition, session, model)

            # ─── توقعات الأسعار المستقبلية ───
            price_projection = None
            try:
                from src.price_projection import build_price_projection
                from src.projection_tracker import get_projection_tracker

                tracker = get_projection_tracker(config)
                tracker.evaluate_pending(symbol, tf, df)
                proj_accuracy = tracker.get_historical_accuracy()
                if proj_accuracy is not None:
                    historical_accuracy = (
                        (historical_accuracy + proj_accuracy) / 2
                        if historical_accuracy is not None
                        else proj_accuracy
                    )
                model_params = tracker.get_model_params()
                price_projection = build_price_projection(
                    df, row, signal=signal, atie_report=atie_report,
                    llm_signal=llm_signal, quant_report=quant_report,
                    news_context=news_dir, historical_accuracy=historical_accuracy,
                    timeframe=tf, model_params=model_params,
                )
                if price_projection and price_projection.get("enabled"):
                    rec = tracker.record_prediction(
                        symbol, tf, price_projection, prediction_type="analysis",
                    )
                    price_projection["tracker"] = rec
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
                self.state["fusion"] = signal.get("fusion")
                self.state["price_projection"] = price_projection
                self.state["market_condition"] = condition
                self.state["session"] = session
                self.state["mtf_data"] = mtf_data
                self.state["decision_logic"] = logic
                self.state["chart_overlays"] = overlays
                self.state["quant_report"] = quant_report
                self.state["decision_meta"] = decision_meta
                self.state["market_quality"] = decision_meta.get("market_quality")
                self.state["market_regime"] = decision_meta.get("market_regime")
                self.state["pre_trade_warnings"] = decision_meta.get("pre_trade_warnings")
                self.state["decision_delta"] = decision_meta.get("decision_delta")
                self.state["confidence_breakdown"] = decision_meta.get("confidence_breakdown")
                self.state["explainable_tree"] = decision_meta.get("explainable_tree")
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
            from src.decision_engine import should_allow_auto_trade
            auto_trade_cfg = config.get("intelligence_engine", {}).get("auto_trade", False)
            auto_execute = auto_trade_cfg or bool(should_auto_execute and should_auto_execute())
            trade_result = None
            if auto_execute and signal.get("signal") not in (None, "HOLD"):
                allowed, block_reason = should_allow_auto_trade(signal, decision_meta, config)
                if not allowed:
                    trade_result = {
                        "success": False,
                        "reason": block_reason,
                        "signal": signal,
                        "dry_run": bool(is_dry_run and is_dry_run()) if is_dry_run else True,
                    }
                    detail = f"لم يُنفَّذ: {block_reason}"
                else:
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
                    if trade_result.get("success"):
                        detail = f"تم فتح صفقة {signal.get('signal')}"
                        if trade_result.get("dry_run"):
                            detail += " (تجريبي)"
                    else:
                        detail = trade_result.get("reason", "لم يُنفَّذ")
                with self._lock:
                    self.state["trade_result"] = trade_result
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


def _present_fused_signal(
    job: "AnalysisJob",
    signal: dict,
    condition: str,
    session: str,
    model: Any,
) -> None:
    """بناء العرض والشرح بعد دمج الإشارات — وليس قبلها."""
    from src.signal_presenter import build_signal_display, build_explain_prompt

    display = build_signal_display(signal, condition, session)
    with job._lock:
        job.state["signal_display"] = display
        job.state["signal_explanation"] = display["summary"]
        job.state["explanation_loading"] = bool(model)

    if not model:
        return

    def _explain_async() -> None:
        try:
            explain_prompt = build_explain_prompt(signal, condition, session)
            text = model.explain_signal(explain_prompt)
            if text:
                with job._lock:
                    job.state["signal_explanation"] = text
        finally:
            with job._lock:
                job.state["explanation_loading"] = False

    threading.Thread(target=_explain_async, daemon=True, name="SignalExplain").start()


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
            "ml_signal": state.get("ml_signal"),
            "rl_signal": state.get("rl_signal"),
            "vision_signal": state.get("vision_signal"),
            "anomaly_report": state.get("anomaly_report"),
            "external_data": state.get("external_data"),
            "decision_meta": state.get("decision_meta"),
            "market_quality": state.get("market_quality"),
            "market_regime": state.get("market_regime"),
            "pre_trade_warnings": state.get("pre_trade_warnings"),
            "decision_delta": state.get("decision_delta"),
            "confidence_breakdown": state.get("confidence_breakdown"),
            "explainable_tree": (state.get("decision_meta") or {}).get("explainable_tree"),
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
