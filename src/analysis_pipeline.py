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


class JobCancelled(Exception):
    """طُلب إيقاف المهمة من الخارج (مثلاً عند تسجيل الخروج)."""


def _reconcile_trade_memory(config: dict) -> int:
    """مزامنة صفقات أُغلقت على MT5 (SL/TP) مع trade_memory والتعلم."""
    try:
        import MetaTrader5 as mt5
        if mt5.terminal_info() is None:
            return 0
        from src.executor import MT5TradeExecutor
        from src.risk_manager import build_risk_manager_from_config
        from src.trade_memory import TradeMemoryEngine

        trading = config.get("trading", {})
        mt5_cfg = config.get("mt5", {})
        executor = MT5TradeExecutor(
            symbol=trading.get("symbol", "XAUUSD"),
            magic_number=mt5_cfg.get("magic_number", 98765),
            risk_manager=build_risk_manager_from_config(config),
            dry_run=False,
            trade_memory=TradeMemoryEngine(),
        )
        actions = executor.reconcile_closed_positions()
        return len(actions)
    except Exception as exc:  # noqa: BLE001
        from loguru import logger
        logger.debug(f"trade memory reconcile: {exc}")
        return 0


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
        self._heartbeat_stop: Optional[threading.Event] = None
        self._heartbeat_thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()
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
        if saved:
            _merge_saved_analyze_status(st, saved, running=bool(st.get("running")))
        _bootstrap_workflow_stages(st)
        _seal_completed_workflow(st)
        return st

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def stop(self) -> tuple[bool, str]:
        if not self.state["running"]:
            return False, "لا يوجد تحليل قيد التشغيل"
        self._cancel.set()
        self._stop_heartbeat()
        return True, "طُلب إيقاف التحليل"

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

        self._cancel.clear()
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
        self._start_heartbeat()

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

    def _start_heartbeat(self) -> None:
        """نبضات خفيفة للواجهة أثناء العمليات الطويلة."""
        self._stop_heartbeat()
        self._heartbeat_stop = threading.Event()
        stop_event = self._heartbeat_stop

        def _tick() -> None:
            while not stop_event.is_set():
                with self._lock:
                    if not self.state.get("running"):
                        break
                    self.state["heartbeat_ts"] = time.time()
                if stop_event.wait(0.18):
                    break

        self._heartbeat_thread = threading.Thread(target=_tick, daemon=True, name="AnalysisHeartbeat")
        self._heartbeat_thread.start()

    def _stop_heartbeat(self) -> None:
        stop = self._heartbeat_stop
        thread = self._heartbeat_thread
        if stop:
            stop.set()
        self._heartbeat_stop = None
        self._heartbeat_thread = None
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.5)

    def _ops(self, message: str, category: str = "analysis", detail: Optional[dict] = None) -> None:
        try:
            from src.ops_log import get_ops_log
            get_ops_log().log(message, category=category, source="analysis_pipeline", detail=detail or {})
        except Exception:
            pass

    def _set_stage(
        self, stage_id: str, status: str = "active", detail: str = "", *, exclusive: bool = True,
    ) -> None:
        if self._cancel.is_set():
            raise JobCancelled("تم إيقاف التحليل")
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
                    break
                elif exclusive and s["status"] == "active":
                    prev_id = s["id"]
                    if prev_id in self._stage_started:
                        ms = int((now - self._stage_started[prev_id]) * 1000)
                        s["duration_ms"] = ms
                        s["duration_label"] = _format_duration(ms)
                        del self._stage_started[prev_id]
                    s["status"] = "done"
            self._refresh_stage_pointer()
            if status == "active" and detail:
                for s in self.state["stages"]:
                    if s["id"] == stage_id:
                        self._ops(f"{s['label']}: {detail}", category="analysis")
                        break

    def _refresh_stage_pointer(self) -> None:
        """مؤشر المرحلة الحالية — يدعم عدة مراحل نشطة بالتوازي."""
        stages = self.state["stages"]
        order = [s[0] for s in STAGES]
        active = [s for s in stages if s["status"] == "active"]
        if active:
            active.sort(key=lambda s: order.index(s["id"]) if s["id"] in order else 99)
            cur = active[0]
            self.state["current_stage"] = cur["id"]
            label = cur["label"]
            if len(active) > 1:
                label = f"{label} (+{len(active) - 1} بالتوازي)"
            self.state["current_stage_label"] = label
        elif self.state.get("running"):
            pending = next((s for s in stages if s["status"] == "pending"), None)
            if pending:
                self.state["current_stage"] = pending["id"]
                self.state["current_stage_label"] = pending["label"]
        done = sum(1 for s in stages if s["status"] == "done")
        self.state["progress"] = int((done + len(active) * 0.5) / max(len(STAGES), 1) * 100)

    def _set_atie_stage(
        self, stage_id: str, status: str = "active", detail: str = "", *, exclusive: bool = True,
    ) -> None:
        """تحديث مراحل مسار ATIE للعرض في لوحة الذكاء."""
        if self._cancel.is_set():
            raise JobCancelled("تم إيقاف التحليل")
        now = time.time()
        with self._lock:
            for s in self.state["atie_stages"]:
                if s["id"] == stage_id:
                    if status == "active":
                        self._atie_stage_started[stage_id] = now
                    if status in ("done", "error"):
                        if stage_id not in self._atie_stage_started:
                            self._atie_stage_started[stage_id] = now
                        ms = max(1, int((now - self._atie_stage_started[stage_id]) * 1000))
                        s["duration_ms"] = ms
                        s["duration_label"] = _format_duration(ms)
                        del self._atie_stage_started[stage_id]
                    s["status"] = status
                    s["ts"] = datetime.now().isoformat()
                    if detail:
                        s["detail"] = detail
                    break
                elif exclusive and s["status"] == "active":
                    prev_id = s["id"]
                    if prev_id in self._atie_stage_started:
                        ms = int((now - self._atie_stage_started[prev_id]) * 1000)
                        s["duration_ms"] = ms
                        s["duration_label"] = _format_duration(ms)
                        del self._atie_stage_started[prev_id]
                    s["status"] = "done"
            self._refresh_atie_pointer()
            # مزامنة stages الرئيسية في وضع ATIE
            if self.state.get("mode") == "atie":
                for s in self.state["stages"]:
                    if s["id"] == stage_id:
                        s["status"] = status
                        if detail:
                            s["detail"] = detail
                        break
                self.state["progress"] = self.state["atie_progress"]
                self.state["current_stage"] = self.state["current_atie_stage"]
                self.state["current_stage_label"] = self.state["current_atie_stage_label"]

    def _refresh_atie_pointer(self) -> None:
        """مؤشر مرحلة ATIE — يتقدّم فور اكتمال كل طبقة دون انتظار الأبطأ."""
        stages = self.state["atie_stages"]
        order = [s[0] for s in ATIE_STAGES]
        active = [s for s in stages if s["status"] == "active"]
        done = sum(1 for s in stages if s["status"] == "done")
        if active:
            active.sort(key=lambda s: order.index(s["id"]) if s["id"] in order else 99)
            cur = active[0]
            self.state["current_atie_stage"] = cur["id"]
            label = cur["label"]
            if len(active) > 1:
                label = f"{label} (+{len(active) - 1} بالتوازي)"
            self.state["current_atie_stage_label"] = label
        elif done < len(stages):
            pending = next((s for s in stages if s["status"] == "pending"), None)
            if pending and self.state.get("running"):
                self.state["current_atie_stage"] = pending["id"]
                self.state["current_atie_stage_label"] = pending["label"]
        self.state["atie_progress"] = int(
            (done + len(active) * 0.5) / max(len(ATIE_STAGES), 1) * 100,
        )

    def _atie_layer_callback(self, stage_id: str, status: str, detail: str = "") -> None:
        """تحديث طبقة ATIE — وضع متوازٍ لا يُنهي الطبقات الأخرى الجارية."""
        self._set_atie_stage(stage_id, status, detail, exclusive=False)

    def _sync_atie_prep_stages_done(self, condition: str = "", *, fetch_detail: str = "") -> None:
        """مزامنة مراحل الاتصال/الجلب/المؤشرات في مسار ATIE عند اكتمالها في التحليل المتوازي."""
        prep = (
            ("connect", "متصل بـ MetaTrader 5"),
            ("fetch", fetch_detail or "تم جلب البيانات"),
            ("indicators", f"حالة السوق: {condition}" if condition else "اكتمل"),
        )
        for stage_id, detail in prep:
            self._set_atie_stage(stage_id, "done", detail, exclusive=False)

    def _set_atie_learning_stage(self, atie_report: Optional[dict]) -> None:
        """مرحلة تحديث التعلم — بعد جدولة حفظ المعرفة."""
        report = atie_report or {}
        self._set_atie_stage("learning", "active", "حفظ المعرفة...")
        learn_msg = (report.get("16_learning_updates") or {}).get("message", "تم جدولة التحديث")
        self._set_atie_stage("learning", "done", learn_msg)

    def _set_atie_complete_stage(self, detail: str) -> None:
        """مرحلة اكتمال تقرير ATIE."""
        self._set_atie_stage("complete", "done", detail or "تقرير ATIE جاهز")
        with self._lock:
            self.state["atie_progress"] = 100

    def _atie_complete_detail_from_report(self, atie_report: Optional[dict]) -> str:
        report = atie_report or {}
        if not report.get("enabled"):
            return report.get("error") or "ATIE غير متاح"
        exec_sum = report.get("1_executive_summary") or {}
        headline = exec_sum.get("headline")
        if headline:
            return str(headline)
        action = report.get("12_trading_decision", {}).get("action", "HOLD")
        conf = report.get("10_confidence_score", {}).get("overall", 0)
        return f"قرار ATIE: {action} — ثقة {conf:.0%}"

    def _finalize_atie_report_stages(self, atie_report: Optional[dict], *, complete_detail: str = "") -> None:
        """إغلاق مراحل التعلم والاكتمال بعد انتهاء محرك ATIE."""
        self._set_atie_learning_stage(atie_report)
        self._set_atie_complete_stage(
            complete_detail or self._atie_complete_detail_from_report(atie_report),
        )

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
            defer_mtf = config.get("decision_engine", {}).get("defer_mtf", True)
            snapshot = load_market_snapshot(
                config,
                on_fetch=lambda sym, tf: self._set_atie_stage("fetch", "active", f"جلب 500 شمعة {sym} {tf}..."),
                on_indicators=lambda cond: self._set_atie_stage("indicators", "active", "حساب المؤشرات الفنية..."),
                use_cache=config.get("decision_engine", {}).get("snapshot_cache", True),
                include_mtf=not defer_mtf,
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

            with self._lock:
                self.state["data_sources"] = snapshot.data_sources
            self._set_atie_stage("fetch", "done", f"تم جلب {len(df)} شمعة")
            self._set_atie_stage("indicators", "done", f"حالة السوق: {condition}")

            from src.atie_runner import ATIERunner
            atie_runner = ATIERunner.get(config)

            atie_report = atie_runner.analyze_sync(
                df=df, row=row, symbol=symbol, timeframe=tf,
                condition=condition, mtf_data=mtf_data, precomputed=prompt_precomputed,
                on_layer=self._atie_layer_callback, tick=tick,
            )

            if not atie_report.get("enabled"):
                action = "HOLD"
                conf = 0
            else:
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
                    self._set_atie_stage(sid, "done", detail or "اكتمل", exclusive=False)

                knowledge_ctx = atie_report.get("9_learned_knowledge", {})
                kn_detail = f"{len(knowledge_ctx.get('matching_patterns', []))} نمط مطابق"
                self._set_atie_stage("layer_knowledge", "done", kn_detail)

                action = atie_report.get("12_trading_decision", {}).get("action", "HOLD")
                conf = atie_report.get("10_confidence_score", {}).get("overall", 0)
                self._set_atie_stage("decision", "done", f"قرار: {action} — ثقة {conf:.0%}")

            atie_runner.schedule_knowledge_update(atie_report)
            self._set_atie_learning_stage(atie_report)

            with self._lock:
                self.state["atie_report"] = atie_report
                self.state["market_condition"] = condition
                self.state["mtf_data"] = mtf_data
                self.state["session"] = snapshot.session

            from src.market_snapshot import run_auxiliary_engines
            from src.decision_engine import finalize_atie_decision, should_allow_auto_trade
            from src.market_intelligence import build_decision_logic
            from src.prompt_builder import build_market_summary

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
            quant_report = None
            try:
                from src.quant_analysis import QuantAnalysisEngine
                quant_report = QuantAnalysisEngine().analyze(
                    df,
                    signal={"signal": "HOLD", "confidence": 5},
                    atie_report=atie_report if atie_report.get("enabled") else None,
                )
            except Exception:
                pass
            signal, decision_meta = finalize_atie_decision(
                atie_report=atie_report,
                snapshot=snapshot,
                config=config,
                quant_report=quant_report,
                news_context=news_dir,
                ml_signal=aux.get("ml_signal"),
                rl_signal=aux.get("rl_signal"),
                vision_signal=aux.get("vision_signal"),
                anomaly_report=aux.get("anomaly_report"),
                anomaly_pause=aux.get("anomaly_pause", False),
                row=row,
                df=df,
                condition=condition,
                session=session,
                mtf_data=mtf_data,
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
                self.state["zcte_decision_brief"] = decision_meta.get("zcte_decision_brief") or signal.get("zcte_decision_brief")
                self.state["market_quality"] = decision_meta.get("market_quality")
                self.state["market_regime"] = decision_meta.get("market_regime")
                self.state["pre_trade_warnings"] = decision_meta.get("pre_trade_warnings")
                self.state["decision_delta"] = decision_meta.get("decision_delta")
                self.state["confidence_breakdown"] = decision_meta.get("confidence_breakdown")
                self.state["explainable_tree"] = decision_meta.get("explainable_tree")
                self.state["zcte_decision_brief"] = decision_meta.get("zcte_decision_brief") or signal.get("zcte_decision_brief")
                self.state["fusion"] = signal.get("fusion")

            auto_trade_cfg = config.get("intelligence_engine", {}).get("auto_trade", False)
            auto_execute = auto_trade_cfg or bool(should_auto_execute and should_auto_execute())
            trade_result = None
            allowed, block_reason = should_allow_auto_trade(signal, decision_meta, config)
            reconciled = _reconcile_trade_memory(config)
            if reconciled:
                with self._lock:
                    self.state["trade_memory_reconciled"] = reconciled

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

            self._set_atie_complete_stage(complete_detail)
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
            _seal_completed_workflow(self.state)

        except JobCancelled:
            with self._lock:
                self.state["message"] = "تم إيقاف التحليل"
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
            self._stop_heartbeat()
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

            if config.get("zcte", {}).get("wait_reanalysis_enabled", True):
                try:
                    from src.decision.zcte_wait import load_wait_state
                    self._zcte_wait_pending = load_wait_state()
                except Exception:
                    self._zcte_wait_pending = None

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
            defer_mtf = config.get("decision_engine", {}).get("defer_mtf", True)
            snapshot = load_market_snapshot(
                config,
                on_fetch=lambda _s, _t: self._set_stage("fetch", "active", f"جلب بيانات {_s} {_t}..."),
                on_indicators=lambda _c: self._set_stage("indicators", "active", "حساب المؤشرات الفنية..."),
                use_cache=config.get("decision_engine", {}).get("snapshot_cache", True),
                include_mtf=not defer_mtf,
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

            if getattr(self, "_zcte_wait_pending", None) and config.get("zcte", {}).get("wait_reanalysis_enabled", True):
                try:
                    from src.decision.zcte_wait import should_trigger_reanalysis
                    if should_trigger_reanalysis(snapshot.bar_time, config):
                        with self._lock:
                            self.state["reasoning_steps"].append({
                                "step": "ZCTE",
                                "detail": f"إعادة تحليل بعد WAIT — انتظار {self._zcte_wait_pending.get('pending_direction')}",
                            })
                except Exception:
                    pass

            memory = TradeMemoryEngine()
            calendar = EconomicCalendar()

            with self._lock:
                self.state["data_sources"] = snapshot.data_sources
            self._set_stage("fetch", "done", f"تم جلب {len(df)} شمعة")
            self._set_stage("indicators", "done", f"حالة السوق: {condition}")
            self._sync_atie_prep_stages_done(
                condition,
                fetch_detail=f"تم جلب {len(df)} شمعة",
            )

            # ─── 4–8. ATIE مبكر + Intel/Prompt + LLM (تداخل زمني حقيقي) ───
            self._set_stage("extract", "active", "استخراج المعلومات...")
            self._set_stage("understand", "active", "تفسير السياق السوقي...", exclusive=False)
            self._set_stage("intelligence", "active", "تشغيل ATIE بالتوازي...")
            self._set_stage("prompt", "active", "بناء نص التحليل...", exclusive=False)

            from src.atie_runner import ATIERunner
            from concurrent.futures import ThreadPoolExecutor, as_completed
            atie_runner = ATIERunner.get(config)
            use_few_shot = model_cfg.get("use_few_shot", False)

            def _run_atie_engine():
                return atie_runner.analyze_sync(
                    df=df, row=row, symbol=symbol, timeframe=tf,
                    condition=condition, mtf_data=mtf_data, precomputed=prompt_precomputed,
                    on_layer=self._atie_layer_callback, tick=tick,
                )

            def _build_intel_and_prompt() -> dict[str, Any]:
                from src.parallel_utils import run_parallel as _run_par_inner
                if is_threading_enabled(config):
                    pre_intel = _run_par_inner({
                        "extracted": lambda: build_extracted_info(row, df, symbol, tf),
                        "understanding": lambda: build_model_understanding(row, df, condition),
                    }, config=config, prefix="AnalysisIntel")
                    extracted_local = pre_intel["extracted"]
                    understanding_local = pre_intel["understanding"]
                else:
                    extracted_local = build_extracted_info(row, df, symbol, tf)
                    understanding_local = build_model_understanding(row, df, condition)

                self._set_stage(
                    "extract", "done",
                    f"{len(extracted_local.get('highlights', []))} نقطة مفتاحية",
                    exclusive=False,
                )
                self._set_stage(
                    "understand", "done",
                    understanding_local.get("summary", ""),
                    exclusive=False,
                )

                memory_ctx = build_unified_prompt_context(row, condition, memory) or memory.format_for_prompt()
                cal_ctx = calendar.format_for_prompt()
                ml_ctx_local = ""
                if config.get("ml_engine", {}).get("inject_llm_prompt", True):
                    try:
                        from src.ml_llm_bridge import get_ml_prompt_context
                        ml_ctx_local = get_ml_prompt_context(config, row, df)
                    except Exception:
                        pass
                prompt_local = convert_to_text_prompt(
                    row, df, symbol=symbol, use_few_shot=use_few_shot,
                    mtf_data=mtf_data, trade_memory_context=memory_ctx,
                    calendar_context=cal_ctx, ml_context=ml_ctx_local, compact=compact_prompt,
                    precomputed=prompt_precomputed,
                )
                self._set_stage("prompt", "done", f"{len(prompt_local)} حرف", exclusive=False)
                return {
                    "extracted": extracted_local,
                    "understanding": understanding_local,
                    "prompt": prompt_local,
                }

            inf_start = time.time()
            atie_report: Optional[dict] = None
            signal: Optional[dict] = None
            with self._lock:
                self.state["parallel_status"] = {"llm": "pending", "atie": "running"}
            with ThreadPoolExecutor(max_workers=3, thread_name_prefix="ParallelAnalyze") as pool:
                atie_future = pool.submit(_run_atie_engine)
                intel_future = pool.submit(_build_intel_and_prompt)
                llm_future = None

                pending = {intel_future: "intel", atie_future: "atie"}
                for fut in as_completed(pending, timeout=180):
                    kind = pending[fut]
                    if kind == "intel":
                        intel = fut.result()
                        extracted = intel["extracted"]
                        understanding = intel["understanding"]
                        prompt = intel["prompt"]
                        with self._lock:
                            self.state["extracted_info"] = extracted
                            self.state["model_understanding"] = understanding
                            self.state["reasoning_steps"] = understanding.get("reasoning_steps", [])
                            self.state["prompt_preview"] = prompt
                            self.state["prompt_length"] = len(prompt)

                        model = model_holder.get("model")
                        model_err = model_holder.get("err")
                        if model is None:
                            model, model_err = get_model()
                        if model is None:
                            raise RuntimeError(model_err or "النموذج غير متاح")

                        def _run_llm_engine():
                            upgrades = config.get("upgrades", {})
                            if upgrades.get("ensemble", False):
                                return EnsembleEngine(model).get_consensus_signal(prompt)
                            from src.indicators import row_scalar
                            return model.analyze_market(prompt, entry_price=row_scalar(row, "close"))

                        self._set_stage("inference", "active", "استدلال النموذج...")
                        with self._lock:
                            ps = dict(self.state.get("parallel_status") or {})
                            ps["llm"] = "running"
                            if ps.get("atie") not in ("done", "error"):
                                ps["atie"] = "running"
                            self.state["parallel_status"] = ps
                        llm_future = pool.submit(_run_llm_engine)
                    else:
                        atie_report = fut.result()
                        intel_summary = (
                            atie_report.get("1_executive_summary", {}).get("headline", "اكتمل التحليل المتقدم")
                            if atie_report.get("enabled") else "ATIE غير متاح"
                        )
                        self._set_stage("intelligence", "done", intel_summary)
                        with self._lock:
                            self.state["parallel_status"]["atie"] = (
                                "done" if atie_report.get("enabled") else "error"
                            )

                if llm_future is not None:
                    try:
                        signal = llm_future.result(timeout=300)
                        inf_ms = int(signal.get("inference_ms") or (time.time() - inf_start) * 1000)
                        self._set_stage(
                            "inference", "done",
                            f"LLM: {signal.get('signal')} | {_format_duration(inf_ms)}",
                        )
                        self._set_stage(
                            "conclude", "active",
                            "تجهيز دمج الإشارات والقرار النهائي...",
                            exclusive=False,
                        )
                        with self._lock:
                            self.state["parallel_status"]["llm"] = "done"
                    except Exception:
                        raise

                if atie_report is None:
                    try:
                        atie_report = atie_future.result(timeout=60)
                        intel_summary = (
                            atie_report.get("1_executive_summary", {}).get("headline", "اكتمل")
                            if atie_report.get("enabled") else "ATIE غير متاح"
                        )
                        self._set_stage("intelligence", "done", intel_summary)
                    except Exception as exc:
                        atie_report = {"enabled": False, "error": str(exc)}
                        self._set_stage("intelligence", "error", str(exc)[:120])

            if atie_report is None:
                atie_report = {"enabled": False, "error": "timeout"}
            if signal is None:
                raise RuntimeError("فشل استدلال LLM")

            inf_ms = int((time.time() - inf_start) * 1000)
            atie_runner.schedule_knowledge_update(atie_report)
            self._finalize_atie_report_stages(atie_report)

            with self._lock:
                self.state["atie_report"] = atie_report
                if atie_report and atie_report.get("enabled"):
                    exec_sum = atie_report.get("1_executive_summary", {})
                    self.state["reasoning_steps"].append({
                        "step": "محرك الذكاء التداولي",
                        "detail": exec_sum.get("headline", "اكتمل التحليل المتقدم"),
                    })

            self._ops("اكتمل التحليل المتوازي LLM + ATIE", category="analysis", detail={"duration_ms": inf_ms})

            llm_signal = dict(signal)
            with self._lock:
                self.state["llm_signal"] = llm_signal
                self.state["reasoning_steps"].append({
                    "step": "استجابة النموذج",
                    "detail": signal.get("reason") or signal.get("raw_response", "")[:300],
                })

            # ─── 9. Conclude + Signal Fusion (Decision Engine) ───
            self._set_stage(
                "conclude", "active", "دمج الإشارات وحساب الثقة...",
                exclusive=False,
            )
            summary = build_market_summary(row, df, symbol, condition)

            self._set_stage(
                "conclude", "active", "تشغيل ML/RL/Vision ودمج المصادر...",
                exclusive=False,
            )
            signal, decision_meta, aux_bundle = build_fused_market_decision(
                config=config,
                df=df,
                row=row,
                symbol=symbol,
                timeframe=timeframe,
                condition=condition,
                session=session,
                mtf_data=mtf_data,
                llm_signal=llm_signal,
                atie_report=atie_report,
                snapshot=snapshot,
                llm_model=model_holder.get("model"),
            )
            quant_report = aux_bundle.get("quant_report")
            news_dir = aux_bundle.get("news_context")
            ml_signal = aux_bundle.get("ml_signal")
            rl_signal = aux_bundle.get("rl_signal")
            anomaly_report = aux_bundle.get("anomaly_report")
            external_ctx = aux_bundle.get("external_data")
            vision_signal = aux_bundle.get("vision_signal")

            with self._lock:
                self.state["ml_signal"] = ml_signal
                self.state["rl_signal"] = rl_signal
                self.state["anomaly_report"] = anomaly_report
                self.state["external_data"] = external_ctx
                self.state["vision_signal"] = vision_signal
                if vision_signal and vision_signal.get("overlays"):
                    pass  # تُدمج مع overlays النهائية بعد بناء إشارة التحليل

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

            with self._lock:
                self.state["signal"] = signal
                self.state["fusion"] = signal.get("fusion")
                self.state["market_condition"] = condition
                self.state["session"] = session
                self.state["mtf_data"] = mtf_data
                self.state["decision_logic"] = logic
                self.state["quant_report"] = quant_report
                self.state["decision_meta"] = decision_meta
                self.state["zcte_decision_brief"] = (
                    decision_meta.get("zcte_decision_brief") or signal.get("zcte_decision_brief")
                )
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

            overlays = _build_chart_overlays(signal, row, df, vision_signal=vision_signal)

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
                self.state["price_projection"] = price_projection
                self.state["chart_overlays"] = overlays

            reconciled = _reconcile_trade_memory(config)
            if reconciled:
                with self._lock:
                    self.state["trade_memory_reconciled"] = reconciled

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

            _present_fused_signal(
                self, signal, condition, session, model_holder.get("model"),
            )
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
            _seal_completed_workflow(self.state)

        except JobCancelled:
            with self._lock:
                self.state["message"] = "تم إيقاف التحليل"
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
            self._stop_heartbeat()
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
        from src.indicators import row_scalar
        atr_avg = float(df["ATR"].rolling(50).mean().iloc[-1])
        snap = {str(c): row_scalar(row, str(c)) for c in dict.fromkeys(row.index)}
        from src.atie_runner import enrich_market_context
        ctx = enrich_market_context(
            {"mtf": mtf_data, "session": session, "condition": condition},
            signal,
        )
        return executor.execute_signal(
            signal,
            risk_percent=risk_pct,
            atr=row_scalar(row, "ATR"),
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


def build_fused_market_decision(
    *,
    config: dict,
    df: Any,
    row: Any,
    symbol: str,
    timeframe: str,
    condition: str,
    session: str,
    mtf_data: dict,
    llm_signal: dict,
    atie_report: Optional[dict],
    snapshot: Any = None,
    llm_model: Any = None,
) -> tuple[dict, dict, dict]:
    """
    مسار دمج موحّد: Quant + News + Aux Engines + finalize_decision.
    يُستخدم من AnalysisJob و TradingBot لضمان نفس منطق القرار.
    """
    from src.market_snapshot import MarketSnapshot, run_auxiliary_engines
    from src.decision_engine import finalize_decision
    from src.trade_memory import TradeMemoryEngine

    if snapshot is None:
        snapshot = MarketSnapshot(
            df=df,
            row=row,
            condition=condition,
            session=session,
            symbol=symbol,
            timeframe=timeframe,
            tick={},
            mtf_data=mtf_data,
            precomputed={},
            quality_ok=True,
            data_sources=[],
            bar_time=str(df.index[-2]) if len(df) > 1 else "",
            fetched_at=datetime.now().isoformat(),
        )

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
                knowledge_stats = {
                    "wins": round(wr * tot),
                    "losses": tot - round(wr * tot),
                }
                historical_accuracy = wr
        except Exception:  # noqa: BLE001
            knowledge_stats = None
        quant_report = QuantAnalysisEngine().analyze(
            df,
            signal=llm_signal,
            atie_report=atie_report if atie_report and atie_report.get("enabled") else None,
            knowledge=knowledge_stats,
        )
    except Exception:  # noqa: BLE001
        quant_report = None

    news_dir = _latest_news_for_decision()
    aux = run_auxiliary_engines(
        config, snapshot, llm_signal=llm_signal, atie_report=atie_report,
    )

    signal, decision_meta = finalize_decision(
        llm_signal=llm_signal,
        atie_report=atie_report,
        snapshot=snapshot,
        config=config,
        quant_report=quant_report,
        news_context=news_dir,
        historical_accuracy=historical_accuracy,
        ml_signal=aux.get("ml_signal"),
        rl_signal=aux.get("rl_signal"),
        vision_signal=aux.get("vision_signal"),
        anomaly_report=aux.get("anomaly_report"),
        external_ctx=aux.get("external_data"),
        anomaly_pause=aux.get("anomaly_pause", False),
        row=row,
        df=df,
        condition=condition,
        session=session,
        mtf_data=mtf_data,
        llm_model=llm_model,
    )

    if atie_report and atie_report.get("enabled"):
        signal = _enrich_signal_from_atie(signal, atie_report)
        signal["_atie_report"] = atie_report

    aux_bundle = {
        **aux,
        "quant_report": quant_report,
        "news_context": news_dir,
    }
    return signal, decision_meta, aux_bundle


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


def _default_stage_list(stage_defs: list[tuple]) -> list[dict]:
    return [
        {
            "id": s[0], "label": s[1], "detail": s[2], "status": "pending", "ts": None,
            "duration_ms": None, "duration_label": "",
        }
        for s in stage_defs
    ]


def _bootstrap_workflow_stages(st: dict) -> None:
    """تهيئة قوائم المراحل عند غيابها — مثلاً بعد إعادة تشغيل الخادم."""
    mode = st.get("mode") or "parallel"
    if mode == "atie":
        if not (st.get("stages") or []):
            st["stages"] = _default_stage_list(ATIE_STAGES)
    elif not (st.get("stages") or []):
        st["stages"] = _default_stage_list(STAGES)
    if not (st.get("atie_stages") or []):
        st["atie_stages"] = _default_stage_list(ATIE_STAGES)


def _mark_stage_done(stage: Optional[dict], detail: str = "") -> bool:
    if not stage or stage.get("status") in ("done", "error"):
        return False
    stage["status"] = "done"
    if detail:
        stage["detail"] = detail
    if not stage.get("duration_label"):
        stage["duration_label"] = "1ms"
        stage["duration_ms"] = 1
    return True


def _repair_analyze_workflow_snapshot(st: dict) -> None:
    """إصلاح لقطات مسار Analyze حيث اكتملت الإشارة دون مراحل الاستخلاص/المعرفة/الاكتمال."""
    if st.get("running"):
        return
    signal = st.get("signal")
    if not signal:
        return
    _bootstrap_workflow_stages(st)
    stages = st.get("stages") or []
    if not stages:
        return
    by_id = {s.get("id"): s for s in stages if s.get("id")}
    stage_order = [s[0] for s in STAGES]
    inference = by_id.get("inference")
    completed = bool(st.get("completed_at"))
    inference_done = bool(inference and inference.get("status") in ("done", "error"))
    if not completed and not inference_done:
        return

    if completed and not inference_done and inference:
        _mark_stage_done(inference, "اكتمل الاستدلال")

    try:
        conclude_idx = stage_order.index("conclude")
    except ValueError:
        conclude_idx = len(stage_order)

    if completed or inference_done:
        for sid in stage_order[:conclude_idx]:
            stage = by_id.get(sid)
            if stage and stage.get("status") == "pending":
                _mark_stage_done(stage)

    sig_name = signal.get("signal", "HOLD")
    conf = signal.get("confidence")
    conf_txt = f" — ثقة {conf}" if conf is not None else ""
    knowledge_n = len((signal.get("fusion") or {}).get("matching_patterns", []))
    if not knowledge_n:
        knowledge_n = len((st.get("decision_meta") or {}).get("matching_patterns", []))
    repairs = (
        ("conclude", f"قرار: {sig_name}{conf_txt}"),
        ("knowledge", f"{knowledge_n} نمط مطابق" if knowledge_n else "تمت مراجعة المعرفة"),
        ("complete", "اكتمل التحليل"),
    )
    changed = False
    for stage_id, detail in repairs:
        if _mark_stage_done(by_id.get(stage_id), detail):
            changed = True
    if not changed:
        return
    if st.get("progress", 0) < 100:
        st["progress"] = 100
    complete = by_id.get("complete")
    if complete:
        st["current_stage"] = "complete"
        st["current_stage_label"] = complete.get("label") or "اكتمال"


def _seal_completed_workflow(st: dict) -> None:
    """إغلاق مراحل المسار عند اكتمال التحليل — للعرض والحفظ."""
    if st.get("running"):
        return
    _repair_atie_workflow_snapshot(st)
    _repair_analyze_workflow_snapshot(st)


def _save_last_analyze(state: dict) -> None:
    """حفظ آخر نتيجة تحليل لعرضها في لوحة التحكم بعد التحديث."""
    if not state.get("signal") and not state.get("atie_report"):
        return
    snapshot = dict(state)
    _bootstrap_workflow_stages(snapshot)
    _seal_completed_workflow(snapshot)
    try:
        LAST_ANALYZE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "signal": snapshot.get("signal"),
            "llm_signal": snapshot.get("llm_signal"),
            "signal_display": snapshot.get("signal_display"),
            "signal_explanation": snapshot.get("signal_explanation"),
            "market_condition": snapshot.get("market_condition"),
            "extracted_info": snapshot.get("extracted_info"),
            "atie_report": snapshot.get("atie_report"),
            "stages": snapshot.get("stages"),
            "atie_stages": snapshot.get("atie_stages"),
            "progress": snapshot.get("progress"),
            "atie_progress": snapshot.get("atie_progress"),
            "current_stage": snapshot.get("current_stage"),
            "current_atie_stage": snapshot.get("current_atie_stage"),
            "current_stage_label": snapshot.get("current_stage_label"),
            "current_atie_stage_label": snapshot.get("current_atie_stage_label"),
            "chart_overlays": snapshot.get("chart_overlays"),
            "mode": snapshot.get("mode"),
            "decision_logic": snapshot.get("decision_logic"),
            "trade_result": snapshot.get("trade_result"),
            "price_projection": snapshot.get("price_projection"),
            "fusion": snapshot.get("fusion"),
            "parallel_status": snapshot.get("parallel_status"),
            "ml_signal": snapshot.get("ml_signal"),
            "rl_signal": snapshot.get("rl_signal"),
            "vision_signal": snapshot.get("vision_signal"),
            "anomaly_report": snapshot.get("anomaly_report"),
            "external_data": snapshot.get("external_data"),
            "decision_meta": snapshot.get("decision_meta"),
            "market_quality": snapshot.get("market_quality"),
            "market_regime": snapshot.get("market_regime"),
            "pre_trade_warnings": snapshot.get("pre_trade_warnings"),
            "decision_delta": snapshot.get("decision_delta"),
            "confidence_breakdown": snapshot.get("confidence_breakdown"),
            "explainable_tree": (snapshot.get("decision_meta") or {}).get("explainable_tree"),
            "zcte_decision_brief": snapshot.get("zcte_decision_brief"),
            "completed_at": snapshot.get("completed_at"),
            "total_duration_ms": snapshot.get("total_duration_ms"),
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


_DISPLAY_STATUS_KEYS = (
    "signal",
    "llm_signal",
    "signal_display",
    "signal_explanation",
    "market_condition",
    "extracted_info",
    "atie_report",
    "ml_signal",
    "rl_signal",
    "vision_signal",
    "anomaly_report",
    "external_data",
    "price_projection",
    "fusion",
    "decision_meta",
    "market_quality",
    "market_regime",
    "pre_trade_warnings",
    "decision_delta",
    "confidence_breakdown",
    "explainable_tree",
    "trade_result",
    "chart_overlays",
    "data_sources",
    "reasoning_steps",
    "decision_logic",
    "prompt_preview",
    "prompt_length",
    "parallel_status",
    "mode",
    "completed_at",
    "total_duration_ms",
)

_WORKFLOW_SNAPSHOT_KEYS = (
    "stages",
    "atie_stages",
    "progress",
    "atie_progress",
    "current_stage",
    "current_atie_stage",
    "current_stage_label",
    "current_atie_stage_label",
)


def _repair_atie_workflow_snapshot(st: dict) -> None:
    """إصلاح لقطات مسار ATIE القديمة حيث اكتمل القرار دون تحديث التعلم/الاكتمال."""
    report = st.get("atie_report") or {}
    if not report.get("enabled"):
        return
    stages = st.get("atie_stages") or []
    if not stages:
        return
    by_id = {s.get("id"): s for s in stages if s.get("id")}
    decision = by_id.get("decision")
    if not decision or decision.get("status") not in ("done", "error"):
        return
    learn_detail = (report.get("16_learning_updates") or {}).get("message", "تم حفظ المعرفة")
    complete_detail = (report.get("1_executive_summary") or {}).get("headline", "تقرير ATIE جاهز")
    for stage_id, detail in (
        ("learning", learn_detail),
        ("complete", complete_detail),
    ):
        stage = by_id.get(stage_id)
        if stage and stage.get("status") == "pending":
            stage["status"] = "done"
            if detail:
                stage["detail"] = detail
            if not stage.get("duration_label"):
                stage["duration_label"] = "1ms"
                stage["duration_ms"] = 1


def _merge_saved_analyze_status(st: dict, saved: dict, *, running: bool) -> None:
    """دمج آخر نتيجة محفوظة — أثناء التشغيل نُبقي مسار المراحل الحي ونعرض النتائج السابقة."""
    if not saved:
        return

    if not st.get("signal") and not st.get("atie_report"):
        if not running:
            st.update(saved)
            return
        for key in _DISPLAY_STATUS_KEYS:
            if st.get(key) is None and saved.get(key) is not None:
                st[key] = saved[key]
        return

    for key in _DISPLAY_STATUS_KEYS:
        if st.get(key) is None and saved.get(key) is not None:
            st[key] = saved[key]

    if running:
        return

    for key in _WORKFLOW_SNAPSHOT_KEYS:
        if key in ("stages", "atie_stages"):
            if not (st.get(key) or []) and saved.get(key):
                st[key] = saved[key]
            continue
        if st.get(key) in (None, "", 0) and saved.get(key) not in (None, "", 0):
            st[key] = saved[key]


def _build_chart_overlays(signal: dict, row, df, vision_signal: dict | None = None) -> list:
    """إشارات وخطوط دعم/مقاومة للمخطط حسب المصدر."""
    from src.chart_sr_styles import build_sr_overlays
    from src.chart_vision_cv import detect_support_resistance_for_source
    from src.indicators import row_scalar

    overlays = []
    price = row_scalar(row, "close")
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

    overlays.extend(build_sr_overlays(detect_support_resistance_for_source(df, "analysis"), "analysis"))

    if vision_signal and vision_signal.get("overlays"):
        for ov in vision_signal["overlays"]:
            if ov.get("type") in ("support", "resistance"):
                overlays.append(ov)

    return overlays


def _format_duration(ms: int) -> str:
    if ms < 1000:
        return f"{ms}ms"
    sec = ms / 1000
    if sec < 60:
        return f"{sec:.1f}s"
    return f"{int(sec // 60)}m {int(sec % 60)}s"
