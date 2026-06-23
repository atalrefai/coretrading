"""اختبارات وحدة تحليل الأخبار."""

import json
import tempfile
from pathlib import Path

from src.news_analyzer import _normalize_direction, _parse_llm_json
from src.news_knowledge import NewsKnowledgeBase


def test_parse_llm_json_valid():
    raw = json.dumps({
        "direction": "UP",
        "confidence": 8,
        "summary": "تضخم مرتفع يدعم الذهب",
        "key_factors": ["CPI"],
        "news_impacts": [],
        "knowledge_updates": {},
    })
    result = _parse_llm_json(raw)
    assert result["direction"] == "UP"
    assert result["confidence"] == 8


def test_parse_llm_json_embedded():
    raw = 'تحليل:\n{"direction": "DOWN", "confidence": 7, "summary": "دولار قوي"}'
    result = _parse_llm_json(raw)
    assert result["direction"] == "DOWN"


def test_normalize_direction():
    assert _normalize_direction("bullish") == "UP"
    assert _normalize_direction("bearish") == "DOWN"
    assert _normalize_direction("NEUTRAL") == "NEUTRAL"


def test_news_knowledge_record_and_validate():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "nk.json"
        kb = NewsKnowledgeBase(path=path, config={"horizon_hours": 10})
        kb.record_analysis({
            "direction": "UP",
            "confidence": 7,
            "summary": "اختبار",
            "gold_price": 2000.0,
            "knowledge_updates": {
                "new_rules": [{"rule": "ارتفاع التضخم يدعم الذهب", "gold_direction": "UP", "confidence": 0.8}],
            },
        })
        assert kb.get_status()["total_analyses"] == 1
        assert len(kb.get_all_rules()) == 1

        # محاكاة انتهاء مدة التوقع
        for pred in kb._data["predictions"]:
            pred["validate_after"] = "2020-01-01T00:00:00"
        validated = kb.validate_pending_predictions(2050.0)
        assert validated == 1
        assert kb.get_status()["accuracy_rate"] > 0
