"""
adaptive_knowledge.py — قاعدة معرفة تكيفية ديناميكية لمحرك الذكاء التداولي
تخزّن الأنماط المكتشفة، نتائج الصفقات، العلاقات الإحصائية/السلوكية، والتوقعات.
"""

import hashlib
import json
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import numpy as np
from loguru import logger

ROOT = Path(__file__).parent.parent
AK_PATH = ROOT / "data" / "adaptive_knowledge.json"


class AdaptiveKnowledgeStore:
    """قاعدة معرفة ديناميكية تُحدَّث بعد كل تحليل أو صفقة."""

    def __init__(self, path: Path = AK_PATH, config: Optional[dict] = None) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        cfg = config or {}
        self.max_patterns = cfg.get("max_patterns", 200)
        self.min_occurrences = cfg.get("min_occurrences", 3)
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
            "discovered_patterns": [],
            "statistical_relations": [],
            "behavioral_relations": [],
            "learned_rules": [],
            "predictions": [],
            "trade_outcomes": [],
            "layer_weights": {
                "candlestick": 0.15,
                "statistical": 0.15,
                "behavioral": 0.12,
                "structural": 0.18,
                "mtf": 0.15,
                "patterns": 0.15,
                "knowledge": 0.10,
            },
            "stats": {
                "total_analyses": 0,
                "total_trades_learned": 0,
                "patterns_discovered": 0,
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
            patterns = self._data.get("discovered_patterns", [])
            validated = [p for p in patterns if p.get("occurrences", 0) >= self.min_occurrences]
            return {
                "total_patterns": len(patterns),
                "validated_patterns": len(validated),
                "statistical_relations": len(self._data.get("statistical_relations", [])),
                "behavioral_relations": len(self._data.get("behavioral_relations", [])),
                "learned_rules": len(self._data.get("learned_rules", [])),
                "predictions_tracked": len(self._data.get("predictions", [])),
                "trade_outcomes": len(self._data.get("trade_outcomes", [])),
                "layer_weights": self._data.get("layer_weights", {}),
                "stats": self._data.get("stats", {}),
                "top_patterns": sorted(validated, key=lambda p: p.get("confidence", 0), reverse=True)[:5],
            }

    def _feature_hash(self, features: dict) -> str:
        key = json.dumps(features, sort_keys=True, default=str)
        return hashlib.md5(key.encode()).hexdigest()[:16]

    def register_pattern(
        self,
        name: str,
        features: dict,
        is_known: bool = False,
        direction: str = "NEUTRAL",
        confidence: float = 0.5,
    ) -> dict:
        """تسجيل أو تحديث نمط مكتشف."""
        with self._lock:
            h = self._feature_hash(features)
            for p in self._data["discovered_patterns"]:
                if p.get("hash") == h:
                    p["occurrences"] = p.get("occurrences", 1) + 1
                    p["last_seen"] = datetime.now().isoformat()
                    p["confidence"] = round(
                        0.7 * p["confidence"] + 0.3 * confidence, 3
                    )
                    self._save()
                    return p

            pattern = {
                "id": str(uuid.uuid4())[:8],
                "hash": h,
                "name": name,
                "is_known": is_known,
                "discovered_at": datetime.now().isoformat(),
                "last_seen": datetime.now().isoformat(),
                "occurrences": 1,
                "wins": 0,
                "losses": 0,
                "success_rate": 0.0,
                "confidence": round(confidence, 3),
                "direction": direction,
                "features": features,
                "historical_examples": [],
            }
            self._data["discovered_patterns"].append(pattern)
            self._data["stats"]["patterns_discovered"] = len(self._data["discovered_patterns"])
            self._trim_patterns()
            self._save()
            return pattern

    def _trim_patterns(self) -> None:
        patterns = self._data["discovered_patterns"]
        if len(patterns) > self.max_patterns:
            patterns.sort(key=lambda p: (p.get("confidence", 0), p.get("occurrences", 0)), reverse=True)
            self._data["discovered_patterns"] = patterns[: self.max_patterns]

    def find_similar_patterns(self, features: dict, threshold: float = 0.75) -> list[dict]:
        """البحث عن أنماط مشابهة بالتشابه الإحصائي."""
        with self._lock:
            target = self._features_to_vector(features)
            results = []
            for p in self._data.get("discovered_patterns", []):
                pf = p.get("features", {})
                vec = self._features_to_vector(pf)
                if len(vec) == 0 or len(target) == 0:
                    continue
                sim = self._cosine_similarity(target, vec)
                if sim >= threshold:
                    results.append({**p, "similarity": round(sim, 3)})
            return sorted(results, key=lambda x: x.get("similarity", 0), reverse=True)

    @staticmethod
    def _features_to_vector(features: dict) -> np.ndarray:
        keys = sorted(features.keys())
        vals = []
        for k in keys:
            v = features[k]
            if isinstance(v, (int, float)):
                vals.append(float(v))
            elif isinstance(v, bool):
                vals.append(1.0 if v else 0.0)
            elif isinstance(v, str):
                vals.append(hash(v) % 100 / 100.0)
        return np.array(vals) if vals else np.array([])

    @staticmethod
    def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
        if len(a) != len(b) or len(a) == 0:
            return 0.0
        dot = np.dot(a, b)
        norm = np.linalg.norm(a) * np.linalg.norm(b)
        return float(dot / norm) if norm > 0 else 0.0

    def add_statistical_relation(self, relation: str, strength: float, evidence: str) -> None:
        for r in self._data["statistical_relations"]:
            if r.get("relation") == relation:
                r["strength"] = round(0.6 * r["strength"] + 0.4 * strength, 3)
                r["evidence_count"] = r.get("evidence_count", 1) + 1
                r["last_seen"] = datetime.now().isoformat()
                self._save()
                return
        self._data["statistical_relations"].append({
            "relation": relation,
            "strength": round(strength, 3),
            "evidence": evidence,
            "evidence_count": 1,
            "discovered_at": datetime.now().isoformat(),
            "last_seen": datetime.now().isoformat(),
        })
        if len(self._data["statistical_relations"]) > 100:
            self._data["statistical_relations"] = sorted(
                self._data["statistical_relations"],
                key=lambda x: x.get("strength", 0),
                reverse=True,
            )[:100]
        self._save()

    def add_behavioral_relation(self, behavior: str, phase: str, confidence: float) -> None:
        for r in self._data["behavioral_relations"]:
            if r.get("behavior") == behavior and r.get("phase") == phase:
                r["confidence"] = round(0.65 * r["confidence"] + 0.35 * confidence, 3)
                r["occurrences"] = r.get("occurrences", 1) + 1
                self._save()
                return
        self._data["behavioral_relations"].append({
            "behavior": behavior,
            "phase": phase,
            "confidence": round(confidence, 3),
            "occurrences": 1,
            "discovered_at": datetime.now().isoformat(),
        })
        self._save()

    def add_learned_rule(self, rule: str, source: str, confidence: float) -> None:
        for r in self._data["learned_rules"]:
            if r.get("rule") == rule:
                r["confidence"] = round(0.7 * r["confidence"] + 0.3 * confidence, 3)
                r["reinforcements"] = r.get("reinforcements", 1) + 1
                self._save()
                return
        self._data["learned_rules"].append({
            "rule": rule,
            "source": source,
            "confidence": round(confidence, 3),
            "reinforcements": 1,
            "learned_at": datetime.now().isoformat(),
        })
        self._save()

    def record_prediction(self, prediction: dict) -> str:
        """تسجيل توقع لمراجعته لاحقاً (عند إغلاق صفقة أو عبر التعلّم الذاتي)."""
        from datetime import timedelta
        with self._lock:
            pred_id = str(uuid.uuid4())[:12]
            horizon = float(prediction.get("horizon_hours", 4) or 4)
            now = datetime.now()
            entry = {
                "id": pred_id,
                "timestamp": now.isoformat(),
                "signal": prediction.get("signal", "HOLD"),
                "confidence": prediction.get("confidence", 0),
                "scenario": prediction.get("scenario", ""),
                "layers_used": prediction.get("layers_used", []),
                # حقول التعلّم الذاتي
                "price_at_prediction": prediction.get("price"),
                "horizon_hours": horizon,
                "evaluate_after": (now + timedelta(hours=horizon)).isoformat(),
                "resolved": False,
                "actual_outcome": None,
                "error_rate": None,
            }
            self._data["predictions"].append(entry)
            if len(self._data["predictions"]) > 500:
                self._data["predictions"] = self._data["predictions"][-500:]
            self._data["stats"]["total_analyses"] = self._data["stats"].get("total_analyses", 0) + 1
            self._save()
            return pred_id

    def resolve_predictions_by_price(self, current_price: float, move_threshold_pct: float = 0.05) -> dict:
        """التعلّم الذاتي: حسم التوقّعات المستحقّة بمقارنة الحركة الفعلية وتعديل الأوزان.

        BUY يُعدّ صحيحاً عند صعود يتجاوز العتبة، SELL عند هبوط، HOLD عند ثبات نسبي.
        يُعدّل أوزان الطبقات المستخدمة عبر الآلية القائمة (_adjust_weights_from_prediction).
        """
        if not current_price or current_price <= 0:
            return {"resolved": 0, "reason": "سعر غير صالح"}
        now = datetime.now()
        resolved = correct = 0
        with self._lock:
            for pred in self._data.get("predictions", []):
                if pred.get("resolved") or pred.get("price_at_prediction") in (None, 0):
                    continue
                ea = pred.get("evaluate_after")
                if ea:
                    try:
                        if now < datetime.fromisoformat(ea):
                            continue
                    except (ValueError, TypeError):
                        pass
                p0 = float(pred["price_at_prediction"])
                change_pct = (current_price - p0) / p0 * 100
                sig = pred.get("signal", "HOLD")
                if sig == "BUY":
                    is_correct = change_pct > move_threshold_pct
                elif sig == "SELL":
                    is_correct = change_pct < -move_threshold_pct
                else:  # HOLD
                    is_correct = abs(change_pct) < move_threshold_pct * 2

                pred["resolved"] = True
                pred["actual_outcome"] = "correct" if is_correct else "wrong"
                pred["price_at_evaluation"] = round(current_price, 2)
                pred["price_change_pct"] = round(change_pct, 4)
                pred["error_rate"] = 0.0 if is_correct else 1.0
                pred["resolved_at"] = now.isoformat()
                # تعديل الأوزان فقط للإشارات الاتجاهية (BUY/SELL)
                if sig in ("BUY", "SELL"):
                    self._adjust_weights_from_prediction(pred, is_correct)
                resolved += 1
                correct += 1 if is_correct else 0

            if resolved:
                stats = self._data["stats"]
                stats["predictions_resolved"] = stats.get("predictions_resolved", 0) + resolved
                stats["predictions_correct"] = stats.get("predictions_correct", 0) + correct
                tot_r = stats["predictions_resolved"]
                stats["self_learning_accuracy"] = round(stats["predictions_correct"] / tot_r, 3) if tot_r else 0.0
                stats["last_self_learning"] = now.isoformat()
                self._save()
        return {
            "resolved": resolved,
            "correct": correct,
            "batch_accuracy": round(correct / resolved, 3) if resolved else None,
            "layer_weights": dict(self._data.get("layer_weights", {})),
        }

    def self_learning_status(self) -> dict:
        stats = self._data.get("stats", {})
        unresolved = sum(1 for p in self._data.get("predictions", []) if not p.get("resolved"))
        return {
            "predictions_total": len(self._data.get("predictions", [])),
            "unresolved": unresolved,
            "resolved": stats.get("predictions_resolved", 0),
            "correct": stats.get("predictions_correct", 0),
            "accuracy": stats.get("self_learning_accuracy", 0.0),
            "last_self_learning": stats.get("last_self_learning"),
            "layer_weights": dict(self._data.get("layer_weights", {})),
        }

    def learn_from_trade(self, trade: dict, prediction_id: Optional[str] = None) -> dict:
        """التعلم المستمر بعد إغلاق الصفقة."""
        with self._lock:
            profit = float(trade.get("profit", 0))
            is_win = profit > 0
            signal = trade.get("signal", "HOLD")
            patterns_used = trade.get("patterns_used", [])

            outcome = {
                "timestamp": datetime.now().isoformat(),
                "signal": signal,
                "profit": profit,
                "is_win": is_win,
                "confidence": trade.get("confidence", 0),
                "market_condition": trade.get("market_condition", ""),
            }
            self._data["trade_outcomes"].append(outcome)
            if len(self._data["trade_outcomes"]) > 1000:
                self._data["trade_outcomes"] = self._data["trade_outcomes"][-1000:]
            self._data["stats"]["total_trades_learned"] = self._data["stats"].get("total_trades_learned", 0) + 1

            for pid in patterns_used:
                for p in self._data["discovered_patterns"]:
                    if p.get("id") == pid or p.get("hash") == pid or p.get("name") == pid:
                        if is_win:
                            p["wins"] = p.get("wins", 0) + 1
                            p["confidence"] = min(0.95, p.get("confidence", 0.5) + 0.02)
                        else:
                            p["losses"] = p.get("losses", 0) + 1
                            p["confidence"] = max(0.1, p.get("confidence", 0.5) - 0.03)
                        total = p.get("wins", 0) + p.get("losses", 0)
                        if total > 0:
                            p["success_rate"] = round(p["wins"] / total, 3)
                        break

            if prediction_id:
                for pred in self._data["predictions"]:
                    if pred.get("id") == prediction_id and not pred.get("resolved"):
                        pred["resolved"] = True
                        pred["actual_outcome"] = "win" if is_win else "loss"
                        expected = pred.get("signal", "HOLD")
                        pred["error_rate"] = 0.0 if (is_win and expected in ("BUY", "SELL")) else 1.0
                        self._adjust_weights_from_prediction(pred, is_win)
                        break

            layer_performance = trade.get("layer_scores", {})
            if layer_performance:
                self._adjust_layer_weights(layer_performance, is_win)

            self._save()
            return {
                "learned": True,
                "is_win": is_win,
                "patterns_updated": len(patterns_used),
                "weight_adjustments": dict(self._data.get("layer_weights", {})),
            }

    def _adjust_weights_from_prediction(self, pred: dict, is_win: bool) -> None:
        delta = 0.01 if is_win else -0.01
        weights = self._data.get("layer_weights", {})
        for layer in pred.get("layers_used", []):
            if layer in weights:
                weights[layer] = round(max(0.05, min(0.35, weights[layer] + delta)), 3)
        total = sum(weights.values())
        if total > 0:
            self._data["layer_weights"] = {k: round(v / total, 3) for k, v in weights.items()}

    def _adjust_layer_weights(self, layer_scores: dict, is_win: bool) -> None:
        weights = self._data.get("layer_weights", {})
        for layer, score in layer_scores.items():
            if layer not in weights:
                continue
            alignment = score if is_win else (1 - score)
            weights[layer] = round(max(0.05, min(0.35, weights[layer] + (alignment - 0.5) * 0.02)), 3)
        total = sum(weights.values())
        if total > 0:
            self._data["layer_weights"] = {k: round(v / total, 3) for k, v in weights.items()}

    def learn_from_analysis(self, report: dict) -> None:
        """تحديث المعرفة بعد كل تحليل."""
        # حارس idempotency: يمنع التعلّم المزدوج من نفس التقرير (إصلاح P11)
        if not report or report.get("_knowledge_learned"):
            return
        report["_knowledge_learned"] = True
        patterns = report.get("7_ai_discovered_patterns") or report.get("ai_discovered_patterns", [])
        for pattern in patterns:
            self.register_pattern(
                name=pattern.get("name", "Unknown"),
                features=pattern.get("features", {}),
                is_known=pattern.get("is_known", False),
                direction=pattern.get("direction", "NEUTRAL"),
                confidence=pattern.get("confidence", 0.5),
            )
        for rel in report.get("new_knowledge", {}).get("statistical_relations", []):
            self.add_statistical_relation(rel.get("relation", ""), rel.get("strength", 0.5), rel.get("evidence", ""))
        for rel in report.get("new_knowledge", {}).get("behavioral_relations", []):
            self.add_behavioral_relation(rel.get("behavior", ""), rel.get("phase", ""), rel.get("confidence", 0.5))
        for rule in report.get("new_knowledge", {}).get("rules", []):
            self.add_learned_rule(rule.get("rule", ""), rule.get("source", "analysis"), rule.get("confidence", 0.5))
        self._save()

    def get_context_for_prompt(self, limit: int = 5) -> str:
        """سياق المعرفة المتراكمة للـ Prompt."""
        parts = ["=== معرفة متراكمة (محرك الذكاء التداولي) ==="]
        top = sorted(
            self._data.get("discovered_patterns", []),
            key=lambda p: (p.get("confidence", 0), p.get("success_rate", 0)),
            reverse=True,
        )[:limit]
        if top:
            parts.append("أنماط مكتشفة عالية الثقة:")
            for p in top:
                known = "معروف" if p.get("is_known") else "مكتشف ذاتياً"
                parts.append(
                    f"  - {p['name']} ({known}): ثقة {p.get('confidence', 0):.0%}, "
                    f"نجاح {p.get('success_rate', 0):.0%}, ظهور {p.get('occurrences', 0)}x"
                )
        rules = self._data.get("learned_rules", [])[:3]
        if rules:
            parts.append("قواعد متعلّمة:")
            for r in rules:
                parts.append(f"  - {r['rule']} (ثقة {r.get('confidence', 0):.0%})")
        return "\n".join(parts) if len(parts) > 1 else ""

    def get_all_patterns(self, limit: int = 50) -> list:
        return sorted(
            self._data.get("discovered_patterns", []),
            key=lambda p: p.get("confidence", 0),
            reverse=True,
        )[:limit]
