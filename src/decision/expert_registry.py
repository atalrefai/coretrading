"""
expert_registry.py — سجل محركات الخبراء القابلة للتوسيع (Plug-in).
"""

from __future__ import annotations

from typing import Callable, Optional

from src.decision.contracts import DecisionContext, ExpertEvidence

ExpertFn = Callable[[DecisionContext], ExpertEvidence]

_REGISTRY: dict[str, dict] = {}


def register_expert(
    engine_id: str,
    fn: ExpertFn,
    *,
    version: str = "1.0",
    label: str = "",
    enabled: bool = True,
) -> None:
    _REGISTRY[engine_id] = {
        "fn": fn,
        "version": version,
        "label": label or engine_id,
        "enabled": enabled,
    }


def list_experts() -> list[dict]:
    return [
        {"id": k, "version": v["version"], "label": v["label"], "enabled": v["enabled"]}
        for k, v in _REGISTRY.items()
    ]


def unregister_expert(engine_id: str) -> None:
    _REGISTRY.pop(engine_id, None)


def collect_expert_evidence(ctx: DecisionContext) -> list[ExpertEvidence]:
    """تشغيل جميع الخبراء المسجّلين."""
    zcte_cfg = (ctx.config or {}).get("zcte", {})
    experts_cfg = zcte_cfg.get("experts", {})
    out: list[ExpertEvidence] = []

    for engine_id, meta in _REGISTRY.items():
        if not meta.get("enabled", True):
            continue
        exp_cfg = experts_cfg.get(engine_id, {})
        if exp_cfg.get("enabled") is False:
            continue
        try:
            ev = meta["fn"](ctx)
            if ev:
                ev.engine_id = engine_id
                ev.version = meta.get("version", ev.version)
                out.append(ev)
        except Exception as exc:  # noqa: BLE001
            out.append(ExpertEvidence(
                engine_id=engine_id,
                enabled=False,
                quality=0.0,
                reasons=[{"source": engine_id, "reason": f"خطأ: {exc}", "weight": 0}],
            ))
    return out


def _register_builtins() -> None:
    from src.decision.adapters.analyze_adapter import analyze_expert
    from src.decision.adapters.atie_adapter import atie_expert
    from src.decision.adapters.cnn_adapter import cnn_expert
    from src.decision.adapters.indicators_adapter import indicators_expert
    from src.decision.adapters.ml_adapter import ml_expert
    from src.decision.adapters.rl_adapter import rl_expert
    from src.decision.adapters.vision_adapter import vision_expert
    from src.decision.adapters.quant_adapter import quant_expert
    from src.decision.adapters.news_adapter import news_expert

    register_expert("analyze", analyze_expert, label="Analyze (LLM)", version="1.0")
    register_expert("atie", atie_expert, label="ATIE", version="1.0")
    register_expert("ml", ml_expert, label="Machine Learning", version="1.0")
    register_expert("cnn", cnn_expert, label="CNN (Deep + Vision)", version="1.0")
    register_expert("rl", rl_expert, label="Reinforcement Learning", version="1.0")
    register_expert("vision", vision_expert, label="Chart Vision", version="1.0")
    register_expert("indicators", indicators_expert, label="Indicators Panel", version="1.0")
    register_expert("quant", quant_expert, label="Quant Analysis", version="1.0")
    register_expert("news", news_expert, label="News Context", version="1.0")


_register_builtins()
