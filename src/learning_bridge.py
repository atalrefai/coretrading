"""
learning_bridge.py — توحيد التعلم بين trade_memory و knowledge_base و adaptive_knowledge
"""

from typing import Optional

from loguru import logger


def _learning_enabled(config: Optional[dict] = None) -> bool:
    if config is None:
        try:
            import yaml
            from pathlib import Path
            cfg_path = Path(__file__).parent.parent / "config.yaml"
            if cfg_path.exists():
                with open(cfg_path, "r", encoding="utf-8") as f:
                    config = yaml.safe_load(f) or {}
        except Exception:
            return True
    return config.get("learning", {}).get("enabled", True)


def learn_from_closed_trade(
    trade: dict,
    market_snapshot: Optional[dict] = None,
    open_context: Optional[dict] = None,
    config: Optional[dict] = None,
) -> dict:
    """
    تسجيل صفقة مغلقة في أنظمة التعلم الثلاثة.
    """
    if not _learning_enabled(config):
        return {"skipped": True, "reason": "learning.disabled"}

    results = {}
    try:
        from src.decision.online_learner import on_trade_closed
        results["zcte"] = on_trade_closed(trade, open_context, config)
    except Exception as e:
        logger.debug(f"zcte online learn: {e}")
        results["zcte"] = {"error": str(e)}

    ctx = open_context or {}
    snap = market_snapshot or ctx.get("indicators_snapshot") or {}
    condition = ctx.get("market_condition", trade.get("market_condition", "ranging"))

    from src.atie_runner import extract_atie_from_open_context
    atie_ctx = extract_atie_from_open_context(ctx)

    try:
        from src.knowledge_base import KnowledgeBase
        kb = KnowledgeBase()
        results["knowledge_base"] = kb.learn_from_trade({
            "signal": trade.get("signal", "HOLD"),
            "profit": trade.get("profit", trade.get("profit_money", 0)),
            "confidence": trade.get("confidence", ctx.get("confidence", 5)),
            "market_condition": condition,
            "symbol": trade.get("symbol", ""),
        }, snap)
    except Exception as e:
        logger.debug(f"knowledge_base learn: {e}")
        results["knowledge_base"] = {"error": str(e)}

    try:
        from src.adaptive_knowledge import AdaptiveKnowledgeStore
        ie_cfg = (config or {}).get("intelligence_engine", {})
        ak = AdaptiveKnowledgeStore(config=ie_cfg.get("knowledge", {}))
        results["adaptive_knowledge"] = ak.learn_from_trade({
            "signal": trade.get("signal", "HOLD"),
            "profit": trade.get("profit", trade.get("profit_money", 0)),
            "confidence": trade.get("confidence", ctx.get("confidence", 5)),
            "market_condition": condition,
            "entry_price": trade.get("entry_price", ctx.get("entry_price")),
            "close_price": trade.get("close_price"),
            "patterns_used": atie_ctx.get("patterns_used", []),
            "layer_scores": atie_ctx.get("layer_scores", {}),
        }, prediction_id=atie_ctx.get("atie_prediction_id"))
    except Exception as e:
        logger.debug(f"adaptive_knowledge learn: {e}")
        results["adaptive_knowledge"] = {"error": str(e)}

    return results


def build_unified_prompt_context(row, condition: str, memory_engine=None, config: Optional[dict] = None) -> str:
    """دمج ذاكرة الصفقات + قواعد المعرفة للـ Prompt."""
    parts = []

    if memory_engine:
        mem_ctx = memory_engine.format_for_prompt()
        if mem_ctx:
            parts.append(mem_ctx)

    if not _learning_enabled(config):
        return "\n\n".join(parts)

    try:
        from src.knowledge_base import KnowledgeBase
        kb = KnowledgeBase()
        kb_ctx = kb.get_relevant_context(row, condition)
        if kb_ctx:
            parts.append(kb_ctx)
    except Exception:
        pass

    try:
        from src.adaptive_knowledge import AdaptiveKnowledgeStore
        ie_cfg = (config or {}).get("intelligence_engine", {})
        ak = AdaptiveKnowledgeStore(config=ie_cfg.get("knowledge", {}))
        ak_ctx = ak.get_context_for_prompt()
        if ak_ctx:
            parts.append(ak_ctx)
    except Exception:
        pass

    return "\n\n".join(parts)
