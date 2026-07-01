"""
spread_utils.py — تحويل السبريد إلى وحدات موحّدة (نقاط MT5) متوافقة مع risk_manager.
"""

from __future__ import annotations

from typing import Any, Optional

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None  # type: ignore[assignment]


def pip_size_for_symbol(symbol: str) -> float:
    s = (symbol or "").upper().replace("@", "")
    if "XAU" in s or "GOLD" in s:
        return 0.1
    if "JPY" in s:
        return 0.01
    return 0.0001


def symbol_point(symbol: str) -> float:
    if mt5 is not None:
        try:
            info = mt5.symbol_info(symbol)
            if info is not None and info.point > 0:
                return float(info.point)
        except Exception:
            pass
    s = (symbol or "").upper()
    if "XAU" in s or "GOLD" in s:
        return 0.01
    if "JPY" in s:
        return 0.001
    return 0.00001


def spread_price_to_points(price_spread: float, symbol: str) -> float:
    """(ask - bid) / point — نفس منطق risk_manager.check_spread."""
    point = symbol_point(symbol)
    if point <= 0:
        return 0.0
    return float(price_spread) / point


def max_spread_threshold(config: Optional[dict]) -> float:
    cfg = config or {}
    ad = cfg.get("anomaly_detection", {})
    if ad.get("max_spread_pips") is not None:
        return float(ad["max_spread_pips"])
    return float(cfg.get("risk", {}).get("max_spread_pips", 30.0))


def live_spread_points(symbol: str) -> float:
    if mt5 is None:
        return 0.0
    try:
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return 0.0
        return spread_price_to_points(tick.ask - tick.bid, symbol)
    except Exception:
        return 0.0


def resolve_spread_points(
    symbol: str,
    *,
    price_spread: Optional[float] = None,
    mt5_spread_points: Optional[float] = None,
    ask: Optional[float] = None,
    bid: Optional[float] = None,
) -> float:
    """
    إرجاع السبريد بنقاط MT5 للمقارنة مع max_spread_pips في الإعدادات.

    - عمود spread في بيانات MT5 التاريخية = نقاط (points).
    - فرق ask-bid من التيك = فرق سعر يُحوَّل إلى نقاط.
    """
    if ask is not None and bid is not None:
        return spread_price_to_points(ask - bid, symbol)

    if price_spread is not None and price_spread > 0:
        # فرق سعر خام (ذهب ~0.1–0.5) vs نقاط MT5 (عادة ≥ 1)
        if price_spread < 1.0:
            return spread_price_to_points(price_spread, symbol)
        return float(price_spread)

    if mt5_spread_points is not None and mt5_spread_points > 0:
        return float(mt5_spread_points)

    return 0.0


def resolve_spread_from_row(symbol: str, row: Any, tick: Optional[dict] = None) -> float:
    """استنتاج السبريد من صف الشمعة أو تيك حي."""
    tick = tick or {}
    ask = tick.get("ask")
    bid = tick.get("bid")
    if ask is not None and bid is not None:
        return resolve_spread_points(symbol, ask=float(ask), bid=float(bid))

    if row is not None and hasattr(row, "index") and "spread" in row.index:
        return resolve_spread_points(symbol, price_spread=float(row.get("spread", 0) or 0))

    return live_spread_points(symbol)


def resolve_spread_from_tick_dict(symbol: str, tick: dict) -> float:
    """من dict التيك (bid/ask أو spread_price أو spread_points)."""
    if tick.get("spread_points") is not None:
        return float(tick["spread_points"])
    if tick.get("ask") is not None and tick.get("bid") is not None:
        return resolve_spread_points(symbol, ask=float(tick["ask"]), bid=float(tick["bid"]))
    if tick.get("spread") is not None:
        return resolve_spread_points(symbol, price_spread=float(tick["spread"]))
    return 0.0
