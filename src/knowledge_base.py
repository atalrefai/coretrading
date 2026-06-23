"""
knowledge_base.py — نظام التعلم المستمر من نتائج الصفقات
"""

import hashlib
import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from loguru import logger

ROOT = Path(__file__).parent.parent
KB_PATH = ROOT / "data" / "knowledge_base.json"

MAX_PATTERNS = 100
MIN_OCCURRENCES = 3
MIN_CONFIDENCE = 0.55
SIMILARITY_THRESHOLD = 0.85


class KnowledgeBase:
    """قاعدة معرفة منظمة مع التحقق والترتيب ومنع التلوث."""

    def __init__(self, path: Path = KB_PATH) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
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
            "patterns": [],
            "stats": {"total_learned": 0, "validated": 0, "rejected": 0, "last_update": None},
            "learning_status": "idle",
        }

    def _save(self) -> None:
        self._data["stats"]["last_update"] = datetime.now().isoformat()
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)

    def get_status(self) -> dict:
        patterns = self._data.get("patterns", [])
        validated = [p for p in patterns if p.get("validated")]
        return {
            "total_patterns": len(patterns),
            "validated_patterns": len(validated),
            "memory_size_kb": round(self.path.stat().st_size / 1024, 1) if self.path.exists() else 0,
            "learning_status": self._data.get("learning_status", "idle"),
            "stats": self._data.get("stats", {}),
            "top_patterns": sorted(validated, key=lambda p: p.get("rank", 0), reverse=True)[:5],
        }

    def get_all_patterns(self, limit: int = 50) -> list:
        return sorted(
            self._data.get("patterns", []),
            key=lambda p: p.get("rank", 0),
            reverse=True,
        )[:limit]

    def _pattern_hash(self, conditions: dict) -> str:
        key = json.dumps(conditions, sort_keys=True)
        return hashlib.md5(key.encode()).hexdigest()[:12]

    def _compute_rank(self, confidence: float, consistency: float, performance: float) -> float:
        return round(0.4 * confidence + 0.35 * consistency + 0.25 * performance, 4)

    def _is_duplicate(self, conditions: dict) -> Optional[dict]:
        h = self._pattern_hash(conditions)
        for p in self._data["patterns"]:
            if p.get("hash") == h:
                return p
        return None

    def learn_from_trade(
        self,
        trade: dict,
        market_snapshot: Optional[dict] = None,
    ) -> dict:
        """
        تعلم من صفقة منفذة (ربح أو خسارة).

        Args:
            trade: {signal, profit, confidence, symbol, market_condition, indicators...}
            market_snapshot: لقطة المؤشرات وقت الدخول
        """
        self._data["learning_status"] = "learning"
        profit = float(trade.get("profit", 0))
        is_win = profit > 0
        pattern_type = "success" if is_win else "failure"

        conditions = {
            "signal": trade.get("signal", "HOLD"),
            "market_condition": trade.get("market_condition", "ranging"),
            "rsi_zone": _rsi_zone(market_snapshot.get("RSI") if market_snapshot else None),
            "trend": market_snapshot.get("Trend") if market_snapshot else None,
            "macd_sign": "positive" if (market_snapshot or {}).get("MACD_Hist", 0) > 0 else "negative",
        }

        existing = self._is_duplicate(conditions)
        if existing:
            existing["occurrences"] = existing.get("occurrences", 1) + 1
            existing["last_seen"] = datetime.now().isoformat()
            if is_win:
                existing["wins"] = existing.get("wins", 0) + 1
            else:
                existing["losses"] = existing.get("losses", 0) + 1
            total = existing.get("wins", 0) + existing.get("losses", 0)
            existing["consistency"] = round(max(existing.get("wins", 0), existing.get("losses", 0)) / total, 3)
            existing["performance"] = round(existing.get("wins", 0) / total, 3)
            # الثقة تتبع النتيجة: ترتفع مع الربح وتنخفض مع الخسارة (إصلاح P10)
            delta = 0.05 if is_win else -0.05
            existing["confidence"] = round(min(0.95, max(0.1, existing.get("confidence", 0.5) + delta)), 3)
            existing["rank"] = self._compute_rank(existing["confidence"], existing["consistency"], existing["performance"])
            if existing["occurrences"] >= MIN_OCCURRENCES and existing["confidence"] >= MIN_CONFIDENCE:
                existing["validated"] = True
            self._save()
            self._data["learning_status"] = "idle"
            return {"action": "updated", "pattern_id": existing["id"]}

        factors = _extract_factors(trade, market_snapshot, is_win)
        pattern = {
            "id": str(uuid.uuid4())[:8],
            "hash": self._pattern_hash(conditions),
            "type": pattern_type,
            "description": factors["description"],
            "conditions": conditions,
            "success_factors": factors.get("success_factors", []),
            "failure_factors": factors.get("failure_factors", []),
            "confidence": 0.5,
            "consistency": 0.5,
            "performance": 1.0 if is_win else 0.0,
            "rank": 0.5,
            "validated": False,
            "occurrences": 1,
            "wins": 1 if is_win else 0,
            "losses": 0 if is_win else 1,
            "created_at": datetime.now().isoformat(),
            "last_seen": datetime.now().isoformat(),
        }

        if not self._validate_pattern(pattern):
            self._data["stats"]["rejected"] = self._data["stats"].get("rejected", 0) + 1
            self._data["learning_status"] = "idle"
            self._save()
            return {"action": "rejected", "reason": "فشل التحقق الأولي"}

        self._data["patterns"].append(pattern)
        self._data["stats"]["total_learned"] = self._data["stats"].get("total_learned", 0) + 1
        self._prune_patterns()
        self._save()
        self._data["learning_status"] = "idle"
        logger.info(f"📚 تعلم نمط جديد: {pattern['description'][:60]}")
        return {"action": "created", "pattern_id": pattern["id"]}

    def learn_from_analysis(self, signal: dict, row, condition: str) -> None:
        """تسجيل تحليل للمراجعة المستقبلية (بدون تعليم مباشر)."""
        entry = {
            "ts": datetime.now().isoformat(),
            "signal": signal.get("signal"),
            "confidence": signal.get("confidence"),
            "condition": condition,
        }
        analyses = self._data.setdefault("recent_analyses", [])
        analyses.append(entry)
        self._data["recent_analyses"] = analyses[-50:]
        self._save()

    def _validate_pattern(self, pattern: dict) -> bool:
        if not pattern.get("description"):
            return False
        if pattern.get("confidence", 0) < 0.3:
            return False
        return True

    def _prune_patterns(self) -> None:
        patterns = self._data["patterns"]
        if len(patterns) <= MAX_PATTERNS:
            return
        cutoff = datetime.now() - timedelta(days=90)
        for p in patterns:
            if not p.get("rank"):
                p["rank"] = self._compute_rank(
                    p.get("confidence", 0.5),
                    p.get("consistency", 0.5),
                    p.get("performance", 0.5),
                )
        patterns.sort(key=lambda p: p.get("rank", 0), reverse=True)
        self._data["patterns"] = patterns[:MAX_PATTERNS]
        logger.info(f"📚 تقليم قاعدة المعرفة إلى {MAX_PATTERNS} نمط")

    def get_relevant_context(self, row, condition: str) -> str:
        """إضافة سياق من الأنماط المتعلّمة للـ prompt."""
        matches = self.get_matching_patterns(row, condition)
        if not matches:
            return ""
        lines = ["═══ معرفة متعلّمة (أنماط سابقة) ═══"]
        for p in matches[:3]:
            lines.append(f"- [{p['type']}] {p['description']} (ثقة: {p.get('confidence', 0):.0%})")
        return "\n".join(lines)

    def get_matching_patterns(self, row, condition: str) -> list:
        rsi = float(row.get("RSI", 50))
        trend = int(row.get("Trend", 0))
        macd_pos = float(row.get("MACD_Hist", 0)) > 0
        matches = []
        for p in self._data.get("patterns", []):
            if not p.get("validated"):
                continue
            c = p.get("conditions", {})
            if c.get("market_condition") != condition:
                continue
            if c.get("rsi_zone") != _rsi_zone(rsi):
                continue
            if c.get("trend") is not None and c.get("trend") != trend:
                continue
            if c.get("macd_sign") == ("positive" if macd_pos else "negative"):
                matches.append(p)
        return sorted(matches, key=lambda p: p.get("rank", 0), reverse=True)


def _rsi_zone(rsi: Optional[float]) -> str:
    if rsi is None:
        return "neutral"
    if rsi >= 70:
        return "overbought"
    if rsi <= 30:
        return "oversold"
    return "neutral"


def _extract_factors(trade: dict, snapshot: Optional[dict], is_win: bool) -> dict:
    sig = trade.get("signal", "HOLD")
    cond = trade.get("market_condition", "ranging")
    conf = trade.get("confidence", 0)
    desc_parts = [f"إشارة {sig} في سوق {cond} بثقة {conf}/10"]

    success_factors, failure_factors = [], []
    if snapshot:
        rsi = snapshot.get("RSI")
        if rsi is not None:
            desc_parts.append(f"RSI={rsi:.1f}")
        if is_win:
            success_factors.append(f"إشارة {sig} ناجحة مع RSI={rsi:.0f}" if rsi else f"إشارة {sig} ناجحة")
        else:
            failure_factors.append(f"إشارة {sig} فاشلة مع RSI={rsi:.0f}" if rsi else f"إشارة {sig} فاشلة")

    return {
        "description": " | ".join(desc_parts),
        "success_factors": success_factors,
        "failure_factors": failure_factors,
    }
