"""
self_learning.py — محرّك التعلّم الذاتي (Self-Learning Engine)
=============================================================

يُراجع النظام قراراته السابقة تلقائياً، يُقيّم دقتها مقابل الحركة السعرية الفعلية،
يتعلّم من الأخطاء، ويُعدّل أوزان طبقات ATIE والاحتمالات بمرور الوقت.

الآلية:
  1. كل توقّع (prediction) يُسجَّل وقت التحليل مع سعر الدخول وأفق زمني.
  2. عند انقضاء الأفق، يقارن المحرّك السعر الحالي بسعر التوقّع.
  3. يحسم التوقّع (صحيح/خاطئ) ويُعدّل أوزان الطبقات المُستخدمة.
  4. يُراكم دقّة تاريخية تُعرض في لوحة الشفافية.

يعمل عبر:
  - مُجدوِل دوري في الخلفية (start_self_learning_scheduler).
  - أو يدوياً عبر API: POST /api/learning/review.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from loguru import logger

from src.adaptive_knowledge import AdaptiveKnowledgeStore


def _default_price_provider(symbol: str) -> Optional[float]:
    """جلب السعر الحالي من MT5 (live tick → آخر إغلاق كاحتياط)."""
    try:
        from src.data_fetcher import fetch_live_tick
        tick = fetch_live_tick(symbol)
        if tick:
            bid = tick.get("bid")
            ask = tick.get("ask")
            if bid and ask:
                return (bid + ask) / 2
            return bid or ask
    except Exception as e:  # noqa: BLE001
        logger.debug(f"SelfLearning: تعذّر جلب tick: {e}")
    try:
        from src.data_fetcher import fetch_historical_data
        df = fetch_historical_data(symbol, "M5", 2)
        if df is not None and not df.empty:
            return float(df["close"].iloc[-1])
    except Exception as e:  # noqa: BLE001
        logger.debug(f"SelfLearning: تعذّر جلب التاريخ: {e}")
    return None


class SelfLearningEngine:
    """محرّك التعلّم الذاتي المعتمد على نتائج التوقّعات الفعلية."""

    def __init__(self, config: Optional[dict] = None,
                 price_provider: Optional[Callable[[str], Optional[float]]] = None):
        config = config or {}
        ie = config.get("intelligence_engine", {}) if config else {}
        self.symbol = config.get("trading", {}).get("symbol", "XAUUSD") if config else "XAUUSD"
        self.store = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
        self.price_provider = price_provider or _default_price_provider
        self.move_threshold_pct = float(ie.get("self_learning_threshold_pct", 0.05))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_result: dict = {}

    def review(self) -> dict:
        """مراجعة دورة واحدة: حسم التوقّعات المستحقّة وتعديل الأوزان."""
        price = self.price_provider(self.symbol)
        if not price:
            return {"resolved": 0, "reason": "تعذّر جلب السعر الحالي"}
        result = self.store.resolve_predictions_by_price(price, self.move_threshold_pct)
        self.last_result = result
        if result.get("resolved"):
            logger.info(
                f"🧠 تعلّم ذاتي: حُسِم {result['resolved']} توقّع | "
                f"دقّة الدفعة: {result.get('batch_accuracy')}"
            )
        return result

    def get_status(self) -> dict:
        st = self.store.self_learning_status()
        st["last_review"] = self.last_result
        st["running"] = bool(self._thread and self._thread.is_alive())
        try:
            st["calibration"] = self.store.get_calibration_status()
        except Exception:
            st["calibration"] = {}
        return st

    def start_scheduler(self, interval_minutes: int = 30) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def _loop() -> None:
            logger.info(f"🧠 بدء مُجدوِل التعلّم الذاتي — كل {interval_minutes} دقيقة")
            # تأخير أوّلي قصير حتى يكتمل اتصال MT5
            if self._stop.wait(timeout=20):
                return
            while not self._stop.is_set():
                try:
                    self.review()
                except Exception as e:  # noqa: BLE001
                    logger.debug(f"SelfLearning loop: {e}")
                if self._stop.wait(timeout=interval_minutes * 60):
                    break

        self._thread = threading.Thread(target=_loop, daemon=True, name="SelfLearning")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


# مثيل مفرد للوحة التحكم
_engine: Optional[SelfLearningEngine] = None
_lock = threading.Lock()


def get_self_learning_engine(config: Optional[dict] = None) -> SelfLearningEngine:
    global _engine
    with _lock:
        if _engine is None:
            _engine = SelfLearningEngine(config=config)
        return _engine
