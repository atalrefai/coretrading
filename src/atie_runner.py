"""
atie_runner.py — منسّق محرك ATIE المعزول بالـ Threading
يمنع تداخل التحليل مع عمليات أخرى ويرفع الأداء عبر التنفيذ المتوازي.
"""

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Optional

from loguru import logger

_RUNNER_LOCK = threading.Lock()
_RUNNERS: dict[str, "ATIERunner"] = {}
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="ATIE")


class ATIERunner:
    """واجهة thread-safe لتشغيل ATIE دون حجب المسارات الأخرى."""

    def __init__(self, config: Optional[dict] = None) -> None:
        self.config = config or {}
        self._analyze_lock = threading.RLock()
        self._engine = None

    @property
    def engine(self):
        if self._engine is None:
            from src.advanced_trading_intelligence import AdvancedTradingIntelligenceEngine
            self._engine = AdvancedTradingIntelligenceEngine(self.config)
        return self._engine

    @classmethod
    def get(cls, config: Optional[dict] = None) -> "ATIERunner":
        """مثيل مشترك لكل إعدادات — يمنع تكرار تحميل قاعدة المعرفة."""
        key = "default"
        ie = (config or {}).get("intelligence_engine", {})
        if ie.get("enabled") is False:
            key = "disabled"
        with _RUNNER_LOCK:
            if key not in _RUNNERS:
                _RUNNERS[key] = cls(config)
            return _RUNNERS[key]

    def analyze_sync(self, **kwargs) -> dict:
        """تحليل متزامن محمي بقفل — يمنع تشغيل تحليلين معاً."""
        with self._analyze_lock:
            return self.engine.analyze(**kwargs)

    def analyze_async(
        self,
        on_complete: Callable[[dict, Optional[Exception]], None],
        **kwargs,
    ) -> threading.Thread:
        """تحليل في خيط منفصل — لا يحجب واجهة المستخدم أو البوت."""

        def _work() -> None:
            try:
                report = self.analyze_sync(**kwargs)
                on_complete(report, None)
            except Exception as e:
                logger.debug(f"ATIE async error: {e}")
                on_complete({"enabled": False, "error": str(e)}, e)

        t = threading.Thread(target=_work, daemon=True, name="ATIE-Async")
        t.start()
        return t

    def run_parallel_pre_analysis(
        self,
        df,
        row,
        symbol: str,
        tf: str,
        condition: str,
        mtf_data: dict,
        precomputed: dict,
    ) -> dict[str, Any]:
        """
        تشغيل متوازٍ: استخراج المعلومات + فهم السياق + ATIE
        في خيوط منفصلة لرفع الأداء.
        """
        from src.market_intelligence import build_extracted_info, build_model_understanding

        results: dict[str, Any] = {}
        errors: dict[str, Exception] = {}

        def _extract():
            results["extracted"] = build_extracted_info(row, df, symbol, tf)

        def _understand():
            results["understanding"] = build_model_understanding(row, df, condition)

        def _intelligence():
            results["atie_report"] = self.analyze_sync(
                df=df, row=row, symbol=symbol, timeframe=tf,
                condition=condition, mtf_data=mtf_data, precomputed=precomputed,
            )

        tasks = {
            _POOL.submit(_extract): "extract",
            _POOL.submit(_understand): "understand",
            _POOL.submit(_intelligence): "intelligence",
        }
        for future in as_completed(tasks, timeout=180):
            name = tasks[future]
            try:
                future.result()
            except Exception as e:
                errors[name] = e
                logger.warning(f"ATIE parallel {name} failed: {e}")

        if "atie_report" not in results:
            results["atie_report"] = {"enabled": False, "error": str(errors.get("intelligence", "timeout"))}
        if "extracted" not in results:
            results["extracted"] = build_extracted_info(row, df, symbol, tf)
        if "understanding" not in results:
            results["understanding"] = build_model_understanding(row, df, condition)

        results["errors"] = {k: str(v) for k, v in errors.items()}
        return results

    def schedule_knowledge_update(self, report: dict) -> None:
        """حفظ المعرفة في خيط خلفي — لا يعيق التحليل أو التداول."""
        if not report or not report.get("enabled"):
            return

        def _save() -> None:
            try:
                self.engine.knowledge.learn_from_analysis(report)
            except Exception as e:
                logger.debug(f"ATIE knowledge save: {e}")

        threading.Thread(target=_save, daemon=True, name="ATIE-KnowledgeSave").start()

    def fuse_signal(self, atie_report: dict, llm_signal: dict) -> dict:
        fused = self.engine.fuse_with_llm_signal(atie_report, llm_signal)
        ctx = build_atie_trade_context(atie_report)
        if ctx:
            fused["_atie_context"] = ctx
        return fused


def build_atie_trade_context(atie_report: Optional[dict]) -> dict:
    """سياق ATIE للربط مع الصفقات والتعلم المستمر."""
    if not atie_report or not atie_report.get("enabled"):
        return {}

    patterns_used = []
    for p in atie_report.get("7_ai_discovered_patterns", []):
        pid = p.get("id") or p.get("hash") or p.get("name")
        if pid:
            patterns_used.append(str(pid))

    return {
        "atie_prediction_id": atie_report.get("prediction_id"),
        "patterns_used": patterns_used,
        "layer_scores": atie_report.get("layer_scores", {}),
        "layer_breakdown": atie_report.get("17_layer_breakdown", []),
        "atie_action": atie_report.get("12_trading_decision", {}).get("action"),
        "atie_confidence": atie_report.get("10_confidence_score", {}).get("overall"),
    }


def enrich_market_context(market_context: Optional[dict], signal: dict) -> dict:
    """دمج سياق ATIE والرؤية البصرية في market_context قبل حفظ الصفقة."""
    ctx = dict(market_context or {})
    atie_ctx = signal.get("_atie_context") or build_atie_trade_context(signal.get("_atie_report"))
    if atie_ctx:
        ctx["atie"] = atie_ctx
    if signal.get("vision_override") or signal.get("vision_decision"):
        ctx["chart_vision"] = {
            "signal": signal.get("vision_decision", signal.get("signal")),
            "confidence": signal.get("vision_confidence"),
            "contrarian": signal.get("vision_contrarian", signal.get("contrarian_trade")),
            "crowd": signal.get("vision_crowd"),
        }
    return ctx


def extract_atie_from_open_context(open_ctx: Optional[dict]) -> dict:
    """استخراج سياق ATIE من سجل الصفقة المفتوحة."""
    if not open_ctx:
        return {}
    atie = (open_ctx.get("market_context") or {}).get("atie", {})
    if atie:
        return atie
    return {
        "atie_prediction_id": open_ctx.get("atie_prediction_id"),
        "patterns_used": open_ctx.get("patterns_used", []),
        "layer_scores": open_ctx.get("layer_scores", {}),
    }


def check_atie_trading_allowed(config: Optional[dict] = None) -> tuple[bool, str]:
    """فحص إيقاف التداول عند انخفاض أداء ATIE."""
    ie = (config or {}).get("intelligence_engine", {})
    if not ie.get("enabled", True):
        return True, ""
    if not ie.get("pause_on_poor_performance", True):
        return True, ""

    min_win_rate = float(ie.get("min_win_rate", 0.35))
    min_trades = int(ie.get("min_trades_for_pause", 5))
    window = int(ie.get("performance_window", 20))

    try:
        from src.adaptive_knowledge import AdaptiveKnowledgeStore
        ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
        outcomes = ak._data.get("trade_outcomes", [])[-window:]
        if len(outcomes) < min_trades:
            return True, ""
        wins = sum(1 for o in outcomes if o.get("is_win"))
        win_rate = wins / len(outcomes)
        if win_rate < min_win_rate:
            return False, f"أداء ATIE ضعيف ({win_rate:.0%} < {min_win_rate:.0%}) — إيقاف مؤقت"
        return True, ""
    except Exception:
        return True, ""
