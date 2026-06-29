"""
contracts.py — عقود البيانات الموحدة لجميع محركات ZCTE.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

ACTIONS = ("BUY", "SELL", "HOLD", "WAIT")
EXECUTION_MODES = ("FULL", "NORMAL", "REDUCED", "PROBE", "WAIT", "SKIP")


@dataclass
class ExpertEvidence:
    """مخرجات كل محرك خبير — ليس قراراً نهائياً."""

    engine_id: str
    version: str = "1.0"
    action: str = "HOLD"
    raw_confidence: float = 0.5
    calibrated_confidence: float = 0.5
    probabilities: dict[str, float] = field(default_factory=lambda: {"BUY": 0.0, "SELL": 0.0, "HOLD": 1.0})
    reasons: list[dict] = field(default_factory=list)
    features: dict[str, Any] = field(default_factory=dict)
    quality: float = 1.0
    latency_ms: int = 0
    enabled: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ContextSnapshot:
    """سياق السوق عند اتخاذ القرار."""

    symbol: str = ""
    timeframe: str = ""
    regime: str = "ranging"
    session: str = ""
    mqs_score: float = 70.0
    volatility_ratio: float = 1.0
    adx: float = 0.0
    volume_ratio: float = 1.0
    news_impact: str = "none"
    anomaly_pause: bool = False
    bar_time: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DecisionContext:
    """مدخلات محرك القرار الموحّد."""

    llm_signal: dict = field(default_factory=dict)
    atie_report: Optional[dict] = None
    ml_signal: Optional[dict] = None
    rl_signal: Optional[dict] = None
    vision_signal: Optional[dict] = None
    quant_report: Optional[dict] = None
    news_context: Optional[dict] = None
    row: Any = None
    df: Any = None
    snapshot: Any = None
    config: dict = field(default_factory=dict)
    condition: str = "ranging"
    session: str = ""
    symbol: str = ""
    timeframe: str = ""
    anomaly_pause: bool = False
    mtf_data: Optional[dict] = None


@dataclass
class MetaDecision:
    """القرار النهائي الوحيد المسموح للتنفيذ."""

    action: str = "HOLD"
    decision_score: int = 0
    execution_mode: str = "SKIP"
    position_size_multiplier: float = 0.0
    fused_probabilities: dict[str, float] = field(
        default_factory=lambda: {"BUY": 0.0, "SELL": 0.0, "HOLD": 1.0}
    )
    fused_confidence: float = 0.0
    conflict_index: float = 0.0
    tp: float = 0.0
    sl: float = 0.0
    evidence: list[ExpertEvidence] = field(default_factory=list)
    audit_trail: dict = field(default_factory=dict)
    warnings: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
