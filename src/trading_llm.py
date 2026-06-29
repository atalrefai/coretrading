"""
trading_llm.py — محرك GGUF مع تحليل إشارات محسّن
"""

import json
import re
import os
import threading
import time
from typing import Optional
from loguru import logger


class EnhancedSignalParser:
    """تحليل الرد مع التحقق من المنطقية."""

    def parse_with_validation(self, raw_response: str, entry_price: Optional[float] = None) -> dict:
        signal = self._parse_response(raw_response)

        rr = signal.get("risk_reward")
        if rr is not None and rr < 1.5:
            signal["signal"] = "HOLD"
            signal["reason"] = (signal.get("reason", "") + " — RR دون الحد الأدنى").strip()

        if entry_price and not self._validate_sl_logic(signal, entry_price):
            signal["stop_loss"] = None
            signal["reason"] = (
                signal.get("reason", "") + " — SL غير منطقي (سيُحسب تلقائياً من ATR)"
            ).strip()
            signal["sl_auto_fixed"] = True

        signal["adjusted_confidence"] = self._calculate_confluence_score(signal)
        return signal

    def _parse_response(self, text: str) -> dict:
        result = {
            "signal": "HOLD",
            "confidence": 0,
            "stop_loss": None,
            "take_profit": None,
            "take_profit_1": None,
            "take_profit_2": None,
            "take_profit_3": None,
            "risk_reward": None,
            "timeframe_confluence": [],
            "reason": "",
            "invalidation": "",
            "trade_type": "",
            "entry_zone": None,
        }

        json_match = re.search(r"\{[\s\S]*\}", text)
        if json_match:
            try:
                data = json.loads(json_match.group())
                sig = str(data.get("signal", "HOLD")).upper()
                if sig in ("BUY", "SELL", "HOLD"):
                    result["signal"] = sig
                conf = data.get("confidence", 0)
                result["confidence"] = min(100, int(conf)) if conf else 0
                if result["confidence"] > 10:
                    result["confidence"] = min(10, round(result["confidence"] / 10))
                result["stop_loss"] = self._to_float(data.get("stop_loss"))
                result["take_profit"] = self._to_float(data.get("take_profit_1") or data.get("take_profit"))
                result["take_profit_1"] = self._to_float(data.get("take_profit_1"))
                result["take_profit_2"] = self._to_float(data.get("take_profit_2"))
                result["take_profit_3"] = self._to_float(data.get("take_profit_3"))
                result["risk_reward"] = self._to_float(data.get("risk_reward"))
                result["timeframe_confluence"] = data.get("timeframe_confluence", [])
                result["reason"] = str(data.get("reason", ""))[:300]
                result["invalidation"] = str(data.get("invalidation", ""))[:200]
                result["trade_type"] = str(data.get("trade_type", ""))
                result["entry_zone"] = data.get("entry_zone")
                return result
            except (json.JSONDecodeError, ValueError, TypeError):
                pass

        return self._parse_legacy(text, result)

    def _parse_legacy(self, text: str, result: dict) -> dict:
        text_upper = text.upper()
        m = re.search(r"SIGNAL\s*[:：]\s*(BUY|SELL|HOLD)", text_upper)
        if m:
            result["signal"] = m.group(1)
        elif "BUY" in text_upper:
            result["signal"] = "BUY"
        elif "SELL" in text_upper:
            result["signal"] = "SELL"

        cm = re.search(r"CONFIDENCE\s*[:：]\s*(\d+)", text_upper)
        if cm:
            result["confidence"] = min(10, int(cm.group(1)))

        for key, pattern in [
            ("stop_loss", r"STOP[_\s]?LOSS\s*[:：]\s*([\d,]+\.?\d*)"),
            ("take_profit", r"TAKE[_\s]?PROFIT\s*[:：]\s*([\d,]+\.?\d*)"),
        ]:
            mm = re.search(pattern, text_upper)
            if mm:
                result[key] = float(mm.group(1).replace(",", ""))

        rm = re.search(r"REASON\s*[:：]\s*(.+?)(?:\n|$)", text, re.IGNORECASE | re.DOTALL)
        if rm:
            result["reason"] = rm.group(1).strip()[:200]
        return result

    def _to_float(self, val) -> Optional[float]:
        if val is None:
            return None
        try:
            return float(str(val).replace(",", ""))
        except (ValueError, TypeError):
            return None

    def _validate_sl_logic(self, signal: dict, entry: float) -> bool:
        sl = signal.get("stop_loss")
        if sl is None:
            return True
        sig = signal.get("signal")
        if sig == "BUY" and sl >= entry:
            return False
        if sig == "SELL" and sl <= entry:
            return False
        return True

    def _calculate_confluence_score(self, signal: dict) -> float:
        score = float(signal.get("confidence", 0))
        if score <= 10:
            score *= 10
        tfs = signal.get("timeframe_confluence", [])
        if len(tfs) >= 3:
            score = min(100, score * 1.15)
        return round(score, 1)


_ANALYSIS_STOPS = ["══", "---", "===", "\n\n\n", "\n}\n", "\n}\r\n"]
_EXPLAIN_STOPS = ["\n\n", "══", "---", "\n1)", "\n2)"]


class TradingLLM:
    """نموذج LLM محلي (GGUF) للتداول."""

    def __init__(
        self,
        model_path: str,
        n_gpu_layers: int = 0,
        n_ctx: int = 4096,
        n_threads: int = 8,
        n_batch: int = 512,
        temperature: float = 0.1,
        max_tokens: int = 400,
        analysis_max_tokens: Optional[int] = None,
        explain_max_tokens: int = 100,
        analysis_temperature: Optional[float] = None,
        use_few_shot: bool = False,
    ):
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"ملف النموذج غير موجود: {model_path}")

        self.model_path = model_path
        self.n_ctx = n_ctx
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.analysis_max_tokens = analysis_max_tokens or min(max_tokens, 260)
        self.explain_max_tokens = explain_max_tokens
        self.analysis_temperature = analysis_temperature
        self.use_few_shot = use_few_shot
        self._inference_times = []
        self._parser = EnhancedSignalParser()
        self._prompt_cache_key: Optional[str] = None
        # قفل لتسلسل الاستدلال عند مشاركة النموذج بين اللوحة والبوت (llama_cpp ليس thread-safe)
        self._infer_lock = threading.RLock()

        logger.info(f"⏳ تحميل النموذج: {os.path.basename(model_path)}")
        try:
            from llama_cpp import Llama
            self.llm = Llama(
                model_path=model_path,
                n_ctx=n_ctx,
                n_gpu_layers=n_gpu_layers,
                n_threads=n_threads,
                n_batch=n_batch,
                verbose=False,
                use_mmap=True,
            )
            logger.info("✅ النموذج محمّل بنجاح")
        except ImportError:
            raise ImportError("pip install llama-cpp-python")
        except Exception as e:
            raise RuntimeError(f"فشل تحميل النموذج: {e}")

    def _run_completion(
        self,
        prompt: str,
        max_tokens: int,
        temperature: Optional[float] = None,
        stop: Optional[list] = None,
        cache_prompt: bool = True,
    ) -> str:
        """استدعاء موحّد مع إعدادات مُحسَّنة للسرعة."""
        temp = self.temperature if temperature is None else temperature
        cache_key = hash(prompt[:512]) if cache_prompt else None
        use_cache = cache_prompt and cache_key == self._prompt_cache_key

        kwargs = dict(
            max_tokens=max_tokens,
            temperature=temp,
            top_p=0.85,
            top_k=30,
            repeat_penalty=1.08,
            stop=stop or _ANALYSIS_STOPS,
        )
        with self._infer_lock:
            try:
                response = self.llm(prompt, cache_prompt=use_cache, **kwargs)
            except TypeError:
                response = self.llm(prompt, **kwargs)
            if cache_prompt and cache_key is not None:
                self._prompt_cache_key = cache_key
            return response["choices"][0]["text"].strip()

    def count_tokens(self, text: str) -> int:
        """عدّ توكنات النص (تقريبي عند فشل التوكنيزر)."""
        if not text:
            return 0
        try:
            encoded = text.encode("utf-8")
            try:
                return len(self.llm.tokenize(encoded, add_bos=False))
            except TypeError:
                return len(self.llm.tokenize(encoded))
        except Exception:
            return max(1, len(text) // 3)

    def cap_output_tokens(self, prompt: str, requested: int, margin: int = 32) -> int:
        """ضبط max_tokens ليبقى ضمن n_ctx مع هامش أمان."""
        prompt_tokens = self.count_tokens(prompt)
        available = self.n_ctx - prompt_tokens - margin
        if available < 64:
            available = 64
        return max(64, min(requested, available))

    def analyze_market(self, prompt: str, entry_price: Optional[float] = None) -> dict:
        start = time.time()
        from src.system_monitor import request_start, request_end, record_request
        request_start()

        max_out = self.cap_output_tokens(prompt, self.analysis_max_tokens)
        temp = self.analysis_temperature if self.analysis_temperature is not None else self.temperature

        try:
            raw_text = self._run_completion(
                prompt,
                max_tokens=max_out,
                temperature=temp,
                stop=_ANALYSIS_STOPS,
                cache_prompt=True,
            )
        except Exception as e:
            logger.error(f"خطأ في استدعاء النموذج: {e}")
            request_end()
            return self._default_hold_signal(str(e))

        elapsed_ms = (time.time() - start) * 1000
        self._inference_times.append(elapsed_ms)
        tokens_est = len(raw_text.split()) + len(prompt.split())
        record_request(tokens=tokens_est, latency_ms=elapsed_ms)
        request_end()

        result = self._parser.parse_with_validation(raw_text, entry_price)
        result["raw_response"] = raw_text
        result["inference_ms"] = round(elapsed_ms)

        logger.info(
            f"📡 إشارة: {result['signal']} | ثقة: {result['confidence']}/10 | "
            f"معدّلة: {result.get('adjusted_confidence', 0)}"
        )
        return result

    def parse_signal(self, raw_response: str, entry_price: Optional[float] = None) -> dict:
        return self._parser.parse_with_validation(raw_response, entry_price)

    def explain_signal(self, prompt: str, max_tokens: Optional[int] = None) -> str:
        """شرح قصير لنتيجة الإشارة — max_tokens منخفض لتقليل زمن الاستدلال."""
        if not getattr(self, "llm", None):
            return ""
        try:
            text = self._run_completion(
                prompt,
                max_tokens=max_tokens or self.explain_max_tokens,
                temperature=0.15,
                stop=_EXPLAIN_STOPS,
                cache_prompt=False,
            )
            return text[:500] if text else ""
        except Exception as e:
            logger.debug(f"explain_signal: {e}")
            return ""

    def _default_hold_signal(self, error_msg: str = "") -> dict:
        return {
            "signal": "HOLD",
            "confidence": 0,
            "stop_loss": None,
            "take_profit": None,
            "reason": f"خطأ في النموذج: {error_msg}",
            "raw_response": "",
            "inference_ms": 0,
            "adjusted_confidence": 0,
        }

    def get_performance_stats(self) -> dict:
        if not self._inference_times:
            return {}
        times = self._inference_times
        return {
            "total_calls": len(times),
            "avg_ms": round(sum(times) / len(times)),
            "min_ms": round(min(times)),
            "max_ms": round(max(times)),
        }

    def test_model(self) -> bool:
        test_prompt = "SIGNAL: BUY أو SELL أو HOLD؟ أجب بكلمة واحدة فقط."
        try:
            resp = self.llm(test_prompt, max_tokens=20, temperature=0.0)
            logger.info(f"✅ اختبار النموذج: '{resp['choices'][0]['text'].strip()}'")
            return True
        except Exception as e:
            logger.error(f"❌ فشل اختبار النموذج: {e}")
            return False
