"""اختبارات جسر التعلم الموحّد."""

import pandas as pd

from src.learning_bridge import build_unified_prompt_context


class _FakeMemory:
    def format_for_prompt(self):
        return "سياق الذاكرة"


def test_build_unified_prompt_context_includes_memory():
    row = pd.Series({"RSI": 50, "close": 2350})
    ctx = build_unified_prompt_context(row, "ranging", _FakeMemory())
    assert "سياق الذاكرة" in ctx
