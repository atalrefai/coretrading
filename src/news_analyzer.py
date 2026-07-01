"""
news_analyzer.py — تحليل الأخبار الاقتصادية/السياسية بتأثير على الذهب
يعمل دورياً كل 10 دقائق ويُحدّث قاعدة المعرفة الديناميكية.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

from src.news_fetcher import NewsFetcher
from src.news_knowledge import NewsKnowledgeBase

ROOT = Path(__file__).parent.parent
LAST_NEWS_PATH = ROOT / "data" / "last_news_analysis.json"

_JSON_BLOCK = re.compile(r"\{[\s\S]*\}", re.MULTILINE)


def _build_news_prompt(
    news_text: str,
    knowledge_context: str,
    gold_price: Optional[float],
    symbol: str = "XAUUSD",
    compact: bool = False,
) -> str:
    price_line = f"سعر الذهب ({symbol}): {gold_price:.2f}" if gold_price else "سعر الذهب: غير متاح"
    kb_section = f"\n{knowledge_context}" if knowledge_context else ""

    if compact:
        return f"""محلل مالي — تأثير الأخبار على الذهب.
{price_line}

{news_text}
{kb_section}

توقع خلال 10 ساعات. JSON فقط:
{{"direction":"UP|DOWN|NEUTRAL","confidence":1-10,"summary":"ملخص عربي قصير","key_factors":[],"news_impacts":[{{"headline":"...","impact":"إيجابي|سلبي|محايد","reason":"..."}}],"knowledge_updates":{{"new_rules":[],"correlations":[]}}}}"""

    return f"""أنت محلل مالي متخصص في تأثير الأخبار الاقتصادية والسياسية على أسعار الذهب.
{price_line}

{news_text}
{kb_section}

المطلوب: حلّل الأخبار أعلاه وحدّد تأثيرها المتوقع على سعر الذهب خلال الـ 10 ساعات القادمة.

أجب بـ JSON فقط بهذا الشكل (بدون نص إضافي):
{{
  "direction": "UP أو DOWN أو NEUTRAL",
  "confidence": رقم من 1 إلى 10,
  "summary": "ملخص عربي قصير (2-3 جمل)",
  "key_factors": ["عامل1", "عامل2"],
  "news_impacts": [
    {{"headline": "عنوان الخبر", "impact": "إيجابي/سلبي/محايد", "reason": "سبب التأثير"}}
  ],
  "knowledge_updates": {{
    "new_rules": [{{"rule": "قاعدة جديدة مكتشفة", "gold_direction": "UP/DOWN", "confidence": 0.7}}],
    "correlations": [{{"trigger": "حدث", "gold_effect": "تأثير على الذهب", "strength": 0.8}}]
  }}
}}

قواعد:
- UP = توقع صعود الذهب 📈
- DOWN = توقع هبوط الذهب 📉
- NEUTRAL = لا اتجاه واضح
- استخدم المعرفة السابقة لتحسين الدقة
- أضف قواعد/ارتباطات جديدة فقط إذا اكتشفت نمطاً مفيداً"""


def _estimate_tokens(text: str, model: Any = None) -> int:
    if model and hasattr(model, "count_tokens"):
        return model.count_tokens(text)
    return max(1, len(text) // 3)


def _fit_news_prompt(
    model: Any,
    fetcher: NewsFetcher,
    kb: NewsKnowledgeBase,
    news_items: list[dict],
    gold_price: Optional[float],
    symbol: str,
    news_cfg: dict,
) -> tuple[str, int]:
    """بناء طلب تحليل أخبار يتسع ضمن n_ctx النموذج."""
    n_ctx = int(getattr(model, "n_ctx", 2048)) if model else int(news_cfg.get("fallback_n_ctx", 2048))
    margin = int(news_cfg.get("context_margin", 48))
    requested_out = int(news_cfg.get("max_tokens", 280))
    compact = bool(news_cfg.get("compact_prompt", True))

    news_limits = news_cfg.get("prompt_news_limits") or [12, 10, 8, 6, 4, 3]
    summary_limits = news_cfg.get("prompt_summary_chars") or [120, 90, 70, 50]
    rule_limits = [(6, 4), (4, 3), (3, 2), (2, 1)]

    for n_news in news_limits:
        for summary_chars in summary_limits:
            for max_rules, max_corr in rule_limits:
                news_text = fetcher.format_for_prompt(
                    news_items,
                    max_items=n_news,
                    summary_chars=summary_chars,
                    compact=compact,
                )
                knowledge_ctx = kb.get_context_for_prompt(
                    max_rules=max_rules,
                    max_correlations=max_corr,
                )
                prompt = _build_news_prompt(
                    news_text, knowledge_ctx, gold_price, symbol, compact=compact,
                )
                prompt_tokens = _estimate_tokens(prompt, model)
                max_out = min(requested_out, n_ctx - prompt_tokens - margin)
                if max_out >= 64 and prompt_tokens + max_out + margin <= n_ctx:
                    if model and hasattr(model, "cap_output_tokens"):
                        max_out = model.cap_output_tokens(prompt, requested_out, margin=margin)
                    return prompt, max_out

    news_text = fetcher.format_for_prompt(
        news_items, max_items=3, summary_chars=40, compact=True,
    )
    knowledge_ctx = kb.get_context_for_prompt(max_rules=2, max_correlations=1)
    prompt = _build_news_prompt(news_text, knowledge_ctx, gold_price, symbol, compact=True)
    if model and hasattr(model, "cap_output_tokens"):
        max_out = model.cap_output_tokens(prompt, requested_out, margin=margin)
    else:
        prompt_tokens = _estimate_tokens(prompt, model)
        max_out = max(64, min(requested_out, n_ctx - prompt_tokens - margin))
    return prompt, max_out


def _parse_llm_json(raw: str) -> dict:
    """استخراج JSON من استجابة LLM."""
    text = (raw or "").strip()
    if not text:
        return _default_result("استجابة فارغة من النموذج")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = _JSON_BLOCK.search(text)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    direction = "NEUTRAL"
    upper = text.upper()
    if "UP" in upper or "صاعد" in text or "📈" in text:
        direction = "UP"
    elif "DOWN" in upper or "هابط" in text or "📉" in text:
        direction = "DOWN"

    return {
        "direction": direction,
        "confidence": 5,
        "summary": text[:300],
        "key_factors": [],
        "news_impacts": [],
        "knowledge_updates": {},
        "parse_fallback": True,
    }


def _default_result(reason: str) -> dict:
    return {
        "direction": "NEUTRAL",
        "confidence": 0,
        "summary": reason,
        "key_factors": [],
        "news_impacts": [],
        "knowledge_updates": {},
    }


def _normalize_direction(direction: str) -> str:
    d = str(direction or "NEUTRAL").upper().strip()
    if d in ("UP", "BULLISH", "BUY", "RISE", "صاعد"):
        return "UP"
    if d in ("DOWN", "BEARISH", "SELL", "FALL", "هابط"):
        return "DOWN"
    return "NEUTRAL"


def _save_last_analysis(state: dict) -> None:
    try:
        LAST_NEWS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LAST_NEWS_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.debug(f"save last news: {e}")


def _load_last_analysis() -> Optional[dict]:
    if not LAST_NEWS_PATH.exists():
        return None
    try:
        with open(LAST_NEWS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


class NewsAnalysisJob:
    """مهمة تحليل الأخبار في الخلفية مع جدولة دورية."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._scheduler_thread: Optional[threading.Thread] = None
        self._stop_scheduler = threading.Event()
        self._fetcher = NewsFetcher()
        self.state: dict[str, Any] = self._empty_state()

    def _empty_state(self) -> dict[str, Any]:
        return {
            "running": False,
            "scheduler_active": False,
            "interval_minutes": 10,
            "progress": 0,
            "current_stage": "",
            "stages": [],
            "news_items": [],
            "sources_status": [],
            "analysis": None,
            "knowledge_status": None,
            "error": None,
            "started_at": None,
            "completed_at": None,
            "next_run_at": None,
            "last_run_at": None,
            "inference_ms": 0,
            "gold_price": None,
        }

    def get_status(self) -> dict:
        with self._lock:
            st = dict(self.state)
        if not st.get("analysis") and not st.get("running"):
            saved = _load_last_analysis()
            if saved:
                st.update(saved)
        return st

    def is_running(self) -> bool:
        return bool(self.state.get("running"))

    def is_scheduler_active(self) -> bool:
        return bool(self.state.get("scheduler_active"))

    def start_scheduler(
        self,
        config: dict,
        get_model: Callable[[], tuple[Any, Optional[str]]],
        get_gold_price: Optional[Callable[[], Optional[float]]] = None,
    ) -> tuple[bool, str]:
        if self.state.get("scheduler_active"):
            return True, "المجدول يعمل بالفعل"

        news_cfg = config.get("news_intelligence", {})
        interval = int(news_cfg.get("interval_minutes", 10))
        self.state["interval_minutes"] = interval
        self.state["scheduler_active"] = True
        self._stop_scheduler.clear()

        def _scheduler_loop() -> None:
            logger.info(f"📰 بدء مجدول تحليل الأخبار — كل {interval} دقيقة")
            while not self._stop_scheduler.is_set():
                if not self.state.get("running"):
                    self._run_once(config, get_model, get_gold_price)
                wait_sec = interval * 60
                for _ in range(wait_sec):
                    if self._stop_scheduler.is_set():
                        break
                    time.sleep(1)
            self.state["scheduler_active"] = False
            logger.info("📰 توقف مجدول تحليل الأخبار")

        self._scheduler_thread = threading.Thread(
            target=_scheduler_loop, daemon=True, name="NewsScheduler",
        )
        self._scheduler_thread.start()

        def _delayed_initial() -> None:
            import time
            # تأخير التحليل الأول حتى تستقر اللوحة ويكتمل تحميل LLM
            for _ in range(90):
                if self._stop_scheduler.is_set():
                    return
                time.sleep(1)
            if not self.state.get("running"):
                self._run_once(config, get_model, get_gold_price)

        threading.Thread(
            target=_delayed_initial,
            daemon=True,
            name="NewsAnalysisInitial",
        ).start()
        return True, f"تم تشغيل التحليل الدوري كل {interval} دقيقة"

    def stop_scheduler(self) -> tuple[bool, str]:
        self._stop_scheduler.set()
        self.state["scheduler_active"] = False
        return True, "تم إيقاف المجدول"

    def start_now(
        self,
        config: dict,
        get_model: Callable[[], tuple[Any, Optional[str]]],
        get_gold_price: Optional[Callable[[], Optional[float]]] = None,
    ) -> tuple[bool, str]:
        if self.state.get("running"):
            return False, "تحليل أخبار قيد التشغيل"
        threading.Thread(
            target=self._run_once,
            args=(config, get_model, get_gold_price),
            daemon=True,
            name="NewsAnalysisManual",
        ).start()
        return True, "بدأ تحليل الأخبار"

    def _run_once(
        self,
        config: dict,
        get_model: Callable[[], tuple[Any, Optional[str]]],
        get_gold_price: Optional[Callable[[], Optional[float]]] = None,
    ) -> None:
        with self._lock:
            if self.state.get("running"):
                return
            self.state["running"] = True
            self.state["error"] = None
            self.state["progress"] = 0
            self.state["started_at"] = datetime.now().isoformat()
            self.state["stages"] = []

        news_cfg = config.get("news_intelligence", {})
        kb_cfg = news_cfg.get("knowledge", {})
        symbol = config.get("trading", {}).get("symbol", "XAUUSD")

        def _stage(name: str, label: str, status: str = "running") -> None:
            self.state["current_stage"] = name
            stages = self.state.setdefault("stages", [])
            for s in stages:
                if s["id"] == name:
                    s["status"] = status
                    s["label"] = label
                    return
            stages.append({"id": name, "label": label, "status": status})

        try:
            _stage("fetch", "جلب الأخبار من المصادر", "running")
            self.state["progress"] = 15
            self.state["sources_status"] = self._fetcher.get_sources_status()
            news_items = self._fetcher.fetch_all(
                gold_only=bool(news_cfg.get("gold_only", False)),
                limit=int(news_cfg.get("max_news_items", 12)),
                use_cache=False,
            )
            self.state["news_items"] = news_items
            _stage("fetch", f"جُلب {len(news_items)} خبر", "done")

            _stage("price", "جلب سعر الذهب", "running")
            self.state["progress"] = 30
            gold_price = None
            if get_gold_price:
                try:
                    gold_price = get_gold_price()
                except Exception:
                    pass
            self.state["gold_price"] = gold_price
            _stage("price", f"السعر: {gold_price or '—'}", "done")

            _stage("knowledge", "تحميل قاعدة المعرفة", "running")
            self.state["progress"] = 45
            kb = NewsKnowledgeBase(config=kb_cfg)
            if gold_price:
                from src.news_knowledge import make_historical_price_provider
                kb.validate_pending_predictions(
                    gold_price, price_at_time=make_historical_price_provider(symbol),
                )
            self.state["knowledge_status"] = kb.get_status()
            _stage("knowledge", "المعرفة جاهزة", "done")

            _stage("inference", "تحليل LLM", "running")
            self.state["progress"] = 70
            model, model_err = get_model()
            if not model:
                raise RuntimeError(model_err or "النموذج غير متاح")

            _stage("prompt", "بناء طلب التحليل", "running")
            self.state["progress"] = 55
            prompt, max_out_tokens = _fit_news_prompt(
                model=model,
                fetcher=self._fetcher,
                kb=kb,
                news_items=news_items,
                gold_price=gold_price,
                symbol=symbol,
                news_cfg=news_cfg,
            )
            _stage("prompt", f"جاهز (~{model.count_tokens(prompt)} توكن)", "done")
            logger.debug(
                f"📰 طلب أخبار: ~{model.count_tokens(prompt)} توكن | max_out={max_out_tokens} | n_ctx={model.n_ctx}"
            )

            start_inf = time.time()
            raw = model._run_completion(
                prompt,
                max_tokens=max_out_tokens,
                temperature=float(news_cfg.get("temperature", 0.15)),
                stop=["══", "\n\n\n", "---"],
                cache_prompt=False,
            )
            inference_ms = round((time.time() - start_inf) * 1000)
            self.state["inference_ms"] = inference_ms
            _stage("inference", f"اكتمل ({inference_ms}ms)", "done")

            _stage("parse", "استخلاص النتائج", "running")
            self.state["progress"] = 85
            parsed = _parse_llm_json(raw)
            direction = _normalize_direction(parsed.get("direction", "NEUTRAL"))
            confidence = float(parsed.get("confidence", 0) or 0)
            confidence = max(0, min(10, confidence))

            analysis = {
                "direction": direction,
                "direction_icon": "📈" if direction == "UP" else ("📉" if direction == "DOWN" else "➡️"),
                "direction_label": (
                    "صاعد" if direction == "UP"
                    else ("هابط" if direction == "DOWN" else "محايد")
                ),
                "confidence": confidence,
                "horizon_hours": kb.horizon_hours,
                "summary": parsed.get("summary", ""),
                "key_factors": parsed.get("key_factors", []),
                "news_impacts": parsed.get("news_impacts", []),
                "knowledge_updates": parsed.get("knowledge_updates", {}),
                "gold_price": gold_price,
                "news_count": len(news_items),
                "sources_used": len([s for s in self.state["sources_status"] if s.get("connected")]),
                "raw_response": raw[:1500],
                "inference_ms": inference_ms,
                "analyzed_at": datetime.now().isoformat(),
            }
            _stage("parse", f"الاتجاه: {direction}", "done")

            _stage("save", "حفظ في قاعدة المعرفة", "running")
            self.state["progress"] = 95
            kb.record_analysis(analysis)
            self.state["knowledge_status"] = kb.get_status()
            self.state["analysis"] = analysis
            _stage("save", "تم الحفظ", "done")

            self.state["progress"] = 100
            self.state["last_run_at"] = datetime.now().isoformat()
            interval = self.state.get("interval_minutes", 10)
            from datetime import timedelta
            self.state["next_run_at"] = (
                datetime.now() + timedelta(minutes=interval)
            ).isoformat()

            snapshot = self.get_status()
            _save_last_analysis(snapshot)
            logger.info(
                f"📰 تحليل أخبار: {direction} {analysis['direction_icon']} | "
                f"ثقة: {confidence}/10 | {len(news_items)} خبر"
            )

        except Exception as e:
            logger.error(f"خطأ في تحليل الأخبار: {e}")
            self.state["error"] = str(e)
            _stage("error", str(e)[:80], "error")
        finally:
            self.state["running"] = False
            self.state["completed_at"] = datetime.now().isoformat()
            _stage("complete", "اكتمال", "done")


# مثيل عام
_news_job: Optional[NewsAnalysisJob] = None


def get_news_analysis_job() -> NewsAnalysisJob:
    global _news_job
    if _news_job is None:
        _news_job = NewsAnalysisJob()
    return _news_job
