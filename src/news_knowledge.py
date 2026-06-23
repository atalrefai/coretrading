"""
news_knowledge.py — قاعدة معرفة ديناميكية لتحليل الأخبار وتوقعات الذهب
يبنيها النموذج تلقائياً ويُحسّن دقة التوقعات بمرور الوقت.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from loguru import logger

ROOT = Path(__file__).parent.parent
NK_PATH = ROOT / "data" / "news_knowledge.json"


def make_historical_price_provider(symbol: str, timeframe: str = "M5"):
    """يُنشئ دالة (deadline -> سعر) تجلب أقرب إغلاق تاريخي للحظة المطلوبة.

    تُستخدم لتقييم توقّعات الأخبار بسعر لحظة انتهاء الأفق بدل السعر الحالي (P15).
    """
    def _price_at(when: datetime) -> Optional[float]:
        try:
            from src.data_fetcher import fetch_historical_data
            df = fetch_historical_data(symbol, timeframe, 600)
            if df is None or df.empty:
                return None
            idx = df.index
            # دعم وجود عمود time أو فهرس زمني
            times = None
            if "time" in df.columns:
                times = df["time"]
            elif hasattr(idx, "to_pydatetime"):
                times = idx
            if times is None:
                return float(df["close"].iloc[-1])
            ts = __import__("pandas").to_datetime(times)
            target = __import__("pandas").Timestamp(when)
            pos = ts.searchsorted(target)
            pos = min(max(int(pos), 0), len(df) - 1)
            return float(df["close"].iloc[pos])
        except Exception:  # noqa: BLE001
            return None
    return _price_at


class NewsKnowledgeBase:
    """تخزين التحليلات، القواعد المتعلّمة، والتوقعات مع التحقق اللاحق."""

    def __init__(self, path: Path = NK_PATH, config: Optional[dict] = None) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        cfg = config or {}
        self.max_analyses = cfg.get("max_analyses", 200)
        self.max_rules = cfg.get("max_rules", 80)
        self.max_predictions = cfg.get("max_predictions", 300)
        self.horizon_hours = cfg.get("horizon_hours", 10)
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> dict:
        if self.path.exists():
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        return {
            "version": 1,
            "analyses": [],
            "learned_rules": [],
            "news_correlations": [],
            "predictions": [],
            "stats": {
                "total_analyses": 0,
                "correct_predictions": 0,
                "wrong_predictions": 0,
                "pending_validations": 0,
                "accuracy_rate": 0.0,
                "last_update": None,
            },
        }

    def _save(self) -> None:
        with self._lock:
            self._data["stats"]["last_update"] = datetime.now().isoformat()
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)

    def get_status(self) -> dict:
        with self._lock:
            stats = dict(self._data.get("stats", {}))
            preds = self._data.get("predictions", [])
            validated = [p for p in preds if p.get("validated")]
            pending = [p for p in preds if not p.get("validated") and not p.get("expired")]
            recent = self._data.get("analyses", [])[-1] if self._data.get("analyses") else None
            return {
                "total_analyses": stats.get("total_analyses", 0),
                "learned_rules": len(self._data.get("learned_rules", [])),
                "correlations": len(self._data.get("news_correlations", [])),
                "predictions_tracked": len(preds),
                "validated_predictions": len(validated),
                "pending_validations": len(pending),
                "accuracy_rate": stats.get("accuracy_rate", 0.0),
                "last_analysis": recent,
                "stats": stats,
            }

    def get_context_for_prompt(self, max_rules: int = 8, max_correlations: int = 6) -> str:
        """سياق المعرفة المتراكمة للـ LLM."""
        with self._lock:
            rules = sorted(
                self._data.get("learned_rules", []),
                key=lambda r: (r.get("confidence", 0), r.get("occurrences", 0)),
                reverse=True,
            )[:max_rules]
            correlations = sorted(
                self._data.get("news_correlations", []),
                key=lambda c: c.get("strength", 0),
                reverse=True,
            )[:max_correlations]
            recent_preds = [
                p for p in self._data.get("predictions", [])
                if p.get("validated")
            ][-5:]

        if not rules and not correlations and not recent_preds:
            return ""

        lines = ["═══ قاعدة المعرفة — دروس سابقة عن تأثير الأخبار على الذهب ═══"]
        if rules:
            lines.append("قواعد متعلّمة:")
            for r in rules:
                acc = r.get("accuracy", 0)
                lines.append(
                    f"  • {r.get('rule', '')} "
                    f"(ثقة: {r.get('confidence', 0):.0%}, دقة: {acc:.0%}, تكرار: {r.get('occurrences', 1)})"
                )
        if correlations:
            lines.append("ارتباطات مكتشفة:")
            for c in correlations:
                lines.append(
                    f"  • {c.get('trigger', '')} → {c.get('gold_effect', '')} "
                    f"(قوة: {c.get('strength', 0):.0%})"
                )
        if recent_preds:
            lines.append("نتائج توقعات سابقة (للتعلم):")
            for p in recent_preds:
                outcome = "✓ صحيح" if p.get("was_correct") else "✗ خاطئ"
                lines.append(
                    f"  • {p.get('direction', '')} — {outcome} "
                    f"(ثقة: {p.get('confidence', 0)}/10)"
                )
        return "\n".join(lines)

    def _rule_hash(self, rule: str) -> str:
        return hashlib.md5(rule.strip().lower().encode()).hexdigest()[:12]

    def add_learned_rules(self, rules: list[dict]) -> int:
        """إضافة قواعد جديدة من تحليل LLM."""
        added = 0
        with self._lock:
            for raw in rules:
                text = str(raw.get("rule") or raw.get("text") or "").strip()
                if len(text) < 8:
                    continue
                h = self._rule_hash(text)
                direction = str(raw.get("gold_direction", raw.get("direction", "NEUTRAL"))).upper()
                conf = float(raw.get("confidence", 0.6))
                for existing in self._data["learned_rules"]:
                    if existing.get("hash") == h:
                        existing["occurrences"] = existing.get("occurrences", 1) + 1
                        existing["confidence"] = round(
                            0.7 * existing["confidence"] + 0.3 * conf, 3
                        )
                        existing["last_seen"] = datetime.now().isoformat()
                        added += 1
                        break
                else:
                    self._data["learned_rules"].append({
                        "id": str(uuid.uuid4())[:8],
                        "hash": h,
                        "rule": text,
                        "gold_direction": direction,
                        "confidence": round(conf, 3),
                        "occurrences": 1,
                        "accuracy": 0.5,
                        "correct": 0,
                        "wrong": 0,
                        "created_at": datetime.now().isoformat(),
                        "last_seen": datetime.now().isoformat(),
                        "source": "llm",
                    })
                    added += 1
            if len(self._data["learned_rules"]) > self.max_rules:
                self._data["learned_rules"] = sorted(
                    self._data["learned_rules"],
                    key=lambda r: (r.get("confidence", 0), r.get("occurrences", 0)),
                    reverse=True,
                )[: self.max_rules]
        if added:
            self._save()
        return added

    def add_correlations(self, correlations: list[dict]) -> int:
        added = 0
        with self._lock:
            for c in correlations:
                trigger = str(c.get("trigger") or c.get("event", "")).strip()
                effect = str(c.get("gold_effect") or c.get("effect", "")).strip()
                if not trigger or not effect:
                    continue
                strength = float(c.get("strength", 0.5))
                for existing in self._data["news_correlations"]:
                    if existing.get("trigger") == trigger:
                        existing["strength"] = round(
                            0.6 * existing["strength"] + 0.4 * strength, 3
                        )
                        existing["gold_effect"] = effect
                        existing["evidence_count"] = existing.get("evidence_count", 1) + 1
                        existing["last_seen"] = datetime.now().isoformat()
                        added += 1
                        break
                else:
                    self._data["news_correlations"].append({
                        "id": str(uuid.uuid4())[:8],
                        "trigger": trigger,
                        "gold_effect": effect,
                        "strength": round(strength, 3),
                        "evidence_count": 1,
                        "discovered_at": datetime.now().isoformat(),
                        "last_seen": datetime.now().isoformat(),
                    })
                    added += 1
            if len(self._data["news_correlations"]) > 100:
                self._data["news_correlations"] = sorted(
                    self._data["news_correlations"],
                    key=lambda x: x.get("strength", 0),
                    reverse=True,
                )[:100]
        if added:
            self._save()
        return added

    def record_analysis(self, analysis: dict) -> dict:
        """حفظ نتيجة تحليل كاملة."""
        entry = {
            "id": str(uuid.uuid4())[:10],
            "timestamp": datetime.now().isoformat(),
            **analysis,
        }
        with self._lock:
            self._data["analyses"].append(entry)
            if len(self._data["analyses"]) > self.max_analyses:
                self._data["analyses"] = self._data["analyses"][-self.max_analyses :]
            self._data["stats"]["total_analyses"] = len(self._data["analyses"])

            direction = str(analysis.get("direction", "NEUTRAL")).upper()
            if direction in ("UP", "DOWN"):
                pred = {
                    "id": entry["id"],
                    "direction": direction,
                    "confidence": analysis.get("confidence", 0),
                    "price_at_prediction": analysis.get("gold_price"),
                    "predicted_at": entry["timestamp"],
                    "validate_after": (
                        datetime.now() + timedelta(hours=self.horizon_hours)
                    ).isoformat(),
                    "horizon_hours": self.horizon_hours,
                    "validated": False,
                    "was_correct": None,
                    "price_at_validation": None,
                    "summary": analysis.get("summary", "")[:200],
                }
                self._data["predictions"].append(pred)
                if len(self._data["predictions"]) > self.max_predictions:
                    self._data["predictions"] = self._data["predictions"][-self.max_predictions :]

            kb_updates = analysis.get("knowledge_updates") or {}
            if kb_updates.get("new_rules"):
                self.add_learned_rules(kb_updates["new_rules"])
            if kb_updates.get("correlations"):
                self.add_correlations(kb_updates["correlations"])

        self._save()
        return entry

    def validate_pending_predictions(self, current_price: float, price_at_time=None) -> int:
        """التحقق من التوقعات التي انتهت مدتها وتحديث الدقة.

        price_at_time: دالة اختيارية (deadline -> سعر) تُرجع السعر التاريخي عند لحظة
        انتهاء الأفق بدل السعر الحالي — تصحيح P15 (تقييم أدقّ لتأثير الخبر).
        """
        if not current_price or current_price <= 0:
            return 0
        validated_count = 0
        now = datetime.now()
        with self._lock:
            for pred in self._data.get("predictions", []):
                if pred.get("validated") or pred.get("expired"):
                    continue
                validate_after = pred.get("validate_after")
                if not validate_after:
                    continue
                try:
                    deadline = datetime.fromisoformat(validate_after)
                except ValueError:
                    continue
                if now < deadline:
                    continue

                start_price = pred.get("price_at_prediction")
                if not start_price:
                    pred["expired"] = True
                    continue

                # السعر عند لحظة انتهاء الأفق إن توفّر، وإلا السعر الحالي
                eval_price = current_price
                if price_at_time is not None:
                    try:
                        hp = price_at_time(deadline)
                        if hp and hp > 0:
                            eval_price = hp
                    except Exception:  # noqa: BLE001
                        pass

                change_pct = (eval_price - start_price) / start_price * 100
                direction = pred.get("direction", "NEUTRAL")
                if direction == "UP":
                    correct = change_pct > 0.05
                elif direction == "DOWN":
                    correct = change_pct < -0.05
                else:
                    correct = abs(change_pct) < 0.1

                pred["validated"] = True
                pred["was_correct"] = correct
                pred["price_at_validation"] = eval_price
                pred["price_change_pct"] = round(change_pct, 3)
                pred["validated_at"] = now.isoformat()
                validated_count += 1

                if correct:
                    self._data["stats"]["correct_predictions"] = (
                        self._data["stats"].get("correct_predictions", 0) + 1
                    )
                else:
                    self._data["stats"]["wrong_predictions"] = (
                        self._data["stats"].get("wrong_predictions", 0) + 1
                    )

            total = (
                self._data["stats"].get("correct_predictions", 0)
                + self._data["stats"].get("wrong_predictions", 0)
            )
            if total > 0:
                self._data["stats"]["accuracy_rate"] = round(
                    self._data["stats"].get("correct_predictions", 0) / total, 3
                )
            pending = sum(
                1 for p in self._data.get("predictions", [])
                if not p.get("validated") and not p.get("expired")
            )
            self._data["stats"]["pending_validations"] = pending

        if validated_count:
            self._save()
            logger.info(f"📊 تم التحقق من {validated_count} توقع أخبار — دقة: {self._data['stats'].get('accuracy_rate', 0):.0%}")
        return validated_count

    def get_recent_analyses(self, limit: int = 15) -> list[dict]:
        with self._lock:
            return list(reversed(self._data.get("analyses", [])[-limit:]))

    def get_all_rules(self, limit: int = 20) -> list[dict]:
        with self._lock:
            return sorted(
                self._data.get("learned_rules", []),
                key=lambda r: (r.get("confidence", 0), r.get("occurrences", 0)),
                reverse=True,
            )[:limit]

    def get_predictions(self, limit: int = 20) -> list[dict]:
        with self._lock:
            return list(reversed(self._data.get("predictions", [])[-limit:]))
