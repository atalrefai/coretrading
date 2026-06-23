"""
ensemble_engine.py — تصويت عدة عينات LLM بالأغلبية
"""

from typing import Optional

from loguru import logger


class EnsembleEngine:
    """يطلب الإشارة عدة مرات بـ temperature مختلف ويأخذ بالرأي الأغلب."""

    def __init__(self, llm_engine, num_samples: int = 3):
        self.llm = llm_engine
        self.num_samples = min(num_samples, 3)
        self.temperatures = [0.1, 0.3, 0.5]

    def get_consensus_signal(self, prompt: str) -> dict:
        signals = []
        original_temp = self.llm.temperature

        for i in range(self.num_samples):
            temp = self.temperatures[i]
            self.llm.temperature = temp
            try:
                response = self.llm.analyze_market(prompt)
                signals.append(response)
            except Exception as e:
                logger.warning(f"Ensemble sample {i} failed: {e}")

        self.llm.temperature = original_temp
        if not signals:
            return self.llm._default_hold_signal("Ensemble failed")

        return self._majority_vote(signals)

    def _majority_vote(self, signals: list) -> dict:
        signal_counts: dict[str, int] = {}
        for s in signals:
            sig = s.get("signal", "HOLD")
            signal_counts[sig] = signal_counts.get(sig, 0) + 1

        majority_signal = max(signal_counts, key=signal_counts.get)
        majority_count = signal_counts[majority_signal]

        if majority_count < 2:
            return {
                "signal": "HOLD",
                "confidence": 0,
                "reason": "No consensus between model samples",
                "ensemble_votes": signal_counts,
                "adjusted_confidence": 0,
            }

        matching = [s for s in signals if s.get("signal") == majority_signal]
        avg_confidence = sum(s.get("confidence", 0) for s in matching) / len(matching)
        result = matching[0].copy()
        result["confidence"] = round(avg_confidence)
        result["ensemble_votes"] = signal_counts
        result["consensus_strength"] = majority_count / len(signals)
        result["adjusted_confidence"] = result.get(
            "adjusted_confidence", result["confidence"]
        )
        return result
