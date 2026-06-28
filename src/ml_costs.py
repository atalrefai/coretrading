"""
ml_costs.py — تكاليف التداول: spread, slippage, commission.
"""

from __future__ import annotations

from typing import Optional


def get_cost_config(config: Optional[dict] = None) -> dict:
    cfg = (config or {}).get("ml_engine", {}).get("transaction_costs", {})
    return {
        "spread_pips": float(cfg.get("spread_pips", 2.0)),
        "slippage_pct": float(cfg.get("slippage_pct", 0.0001)),
        "commission_pct": float(cfg.get("commission_pct", 0.00005)),
        "pip_value_pct": float(cfg.get("pip_value_pct", 0.0001)),
    }


def round_trip_cost_pct(entry_price: float, config: Optional[dict] = None) -> float:
    """تكلفة الدخول+الخروج كنسبة من السعر."""
    if entry_price <= 0:
        return 0.0
    c = get_cost_config(config)
    spread = c["spread_pips"] * c["pip_value_pct"]
    return spread + 2 * c["slippage_pct"] + 2 * c["commission_pct"]


def adjust_entry_price(entry: float, signal: str, config: Optional[dict] = None) -> float:
    """سعر دخول معدّل بعد spread/slippage."""
    c = get_cost_config(config)
    slip = entry * c["slippage_pct"]
    spread_half = entry * c["spread_pips"] * c["pip_value_pct"] / 2
    if signal == "BUY":
        return entry + spread_half + slip
    if signal == "SELL":
        return entry - spread_half - slip
    return entry


def adjust_pnl(pnl: float, entry_price: float, config: Optional[dict] = None) -> float:
    """خصم تكاليف الدخول والخروج من PnL."""
    cost_pct = round_trip_cost_pct(entry_price, config)
    return pnl - abs(pnl) * 0 if pnl == 0 else pnl - (entry_price * cost_pct * (1 if pnl > 0 else 0.5))


def apply_trade_costs(
    gross_pnl: float,
    entry_price: float,
    capital: float,
    config: Optional[dict] = None,
) -> float:
    """تطبيق تكلفة ثابتة على أساس رأس المال × round-trip cost."""
    c = get_cost_config(config)
    rt = round_trip_cost_pct(entry_price, config)
    cost_amount = capital * rt
    return gross_pnl - cost_amount


def min_profit_pct_to_win(config: Optional[dict] = None) -> float:
    """الحد الأدنى لحركة السعر لتغطية التكاليف."""
    return round_trip_cost_pct(2000.0, config) * 1.1
