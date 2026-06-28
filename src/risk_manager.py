"""
risk_manager.py — إدارة مخاطر متطورة
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Optional, Tuple

import MetaTrader5 as mt5
from loguru import logger


@dataclass
class RiskConfig:
    max_risk_per_trade: float = 2.0
    max_daily_loss: float = 5.0
    max_total_drawdown: float = 20.0
    max_concurrent_trades: int = 3
    min_model_confidence: int = 7
    atr_sl_multiplier: float = 1.5
    atr_tp_multiplier: float = 3.0
    max_spread_pips: float = 3.0
    min_rr_ratio: float = 1.5
    session_filter_enabled: bool = True
    news_filter_enabled: bool = True
    news_minutes_before: int = 30
    volatility_filter_enabled: bool = True
    trailing_stop_enabled: bool = True
    breakeven_enabled: bool = True
    partial_close_enabled: bool = True
    trail_atr_multiplier: float = 1.5
    mtf_filter_enabled: bool = True
    mtf_min_confluence: float = 50.0
    allowed_sessions: Optional[list] = None
    volatility_adaptive_enabled: bool = True
    kelly_sizing_enabled: bool = False
    kelly_max_risk_pct: float = 1.5


@dataclass
class PositionState:
    """حالة إدارة صفقة مفتوحة."""
    ticket: int
    entry_price: float
    sl: float
    tp: float
    volume: float
    signal: str
    tp1: float = 0.0
    tp2: float = 0.0
    tp3: float = 0.0
    partial_stage: int = 0
    partial_closed: bool = False


class RiskManager:
    """طبقة إدارة المخاطر قبل وأثناء الصفقة."""

    def __init__(self, config: Optional[RiskConfig] = None, news_fetcher=None):
        self.config = config or RiskConfig()
        self.news_fetcher = news_fetcher
        self._daily_date: Optional[date] = None
        self._daily_start_balance: Optional[float] = None
        self._initial_balance: Optional[float] = None
        self._position_states: dict[int, PositionState] = {}

    def set_initial_balance(self, balance: float) -> None:
        if self._initial_balance is None:
            self._initial_balance = balance
        self._reset_daily_if_needed(balance)

    def _reset_daily_if_needed(self, balance: float) -> None:
        today = date.today()
        if self._daily_date != today:
            self._daily_date = today
            self._daily_start_balance = balance

    def validate_signal(self, signal: dict) -> Tuple[bool, str]:
        if signal.get("signal", "HOLD") == "HOLD":
            return False, "إشارة HOLD — لا تنفيذ"

        confidence = signal.get("confidence", 0)
        if confidence < self.config.min_model_confidence:
            return False, f"ثقة منخفضة ({confidence} < {self.config.min_model_confidence})"

        rr = signal.get("risk_reward")
        if rr is not None and rr < self.config.min_rr_ratio:
            return False, f"RR منخفض ({rr} < {self.config.min_rr_ratio})"

        return True, ""

    def check_daily_loss(self, current_balance: float) -> Tuple[bool, str]:
        self._reset_daily_if_needed(current_balance)
        if self._daily_start_balance is None or self._daily_start_balance <= 0:
            return True, ""
        daily_loss_pct = (
            (self._daily_start_balance - current_balance) / self._daily_start_balance * 100
        )
        if daily_loss_pct >= self.config.max_daily_loss:
            return False, f"تجاوز الحد اليومي ({daily_loss_pct:.1f}%)"
        return True, ""

    def check_drawdown(self, current_balance: float) -> Tuple[bool, str]:
        if self._initial_balance is None or self._initial_balance <= 0:
            return True, ""
        dd = (self._initial_balance - current_balance) / self._initial_balance * 100
        if dd >= self.config.max_total_drawdown:
            return False, f"تجاوز Drawdown ({dd:.1f}%)"
        return True, ""

    def check_concurrent_trades(self, symbol: Optional[str] = None) -> Tuple[bool, str]:
        positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
        count = len(positions) if positions else 0
        if count >= self.config.max_concurrent_trades:
            return False, f"الحد الأقصى ({count}/{self.config.max_concurrent_trades})"
        return True, ""

    def check_spread(self, symbol: str) -> Tuple[bool, str]:
        tick = mt5.symbol_info_tick(symbol)
        info = mt5.symbol_info(symbol)
        if tick is None or info is None:
            return True, ""
        spread = (tick.ask - tick.bid) / info.point
        if spread > self.config.max_spread_pips:
            return False, f"سبريد عالٍ ({spread:.1f} pips)"
        return True, ""

    def check_volatility_filter(self, atr: float, atr_avg: float) -> Tuple[bool, str]:
        if not self.config.volatility_filter_enabled or atr_avg <= 0:
            return True, ""
        ratio = atr / atr_avg
        if ratio < 0.5 or ratio > 2.0:
            return False, f"تذبذب غير مناسب (ATR ratio {ratio:.2f})"
        return True, ""

    def check_session_filter(self) -> Tuple[bool, str]:
        if not self.config.session_filter_enabled:
            return True, ""
        from src.indicators import is_tradable_session, get_market_session
        if not is_tradable_session(self.config.allowed_sessions):
            return False, f"جلسة غير مناسبة: {get_market_session()}"
        return True, ""

    def check_news_filter(self) -> Tuple[bool, str]:
        if not self.config.news_filter_enabled or not self.news_fetcher:
            return True, ""
        upcoming = self.news_fetcher.get_upcoming_high_impact(
            minutes=self.config.news_minutes_before
        )
        if upcoming:
            return False, f"خبر اقتصادي قريب: {upcoming[0].get('event', '')}"
        return True, ""

    def check_mtf_filter(self, mtf_data: Optional[dict] = None) -> Tuple[bool, str]:
        if not self.config.mtf_filter_enabled or not mtf_data:
            return True, ""
        score = float(mtf_data.get("confluence_score", 0))
        if score < self.config.mtf_min_confluence:
            return False, (
                f"MTF confluence منخفض ({score:.0f}% < {self.config.mtf_min_confluence:.0f}%)"
            )
        action = str(mtf_data.get("recommended_action", ""))
        if action.startswith("HOLD"):
            return False, f"MTF: {action}"
        return True, ""

    def check_atie_confidence(self, signal: dict, atie_confidence: Optional[float] = None) -> Tuple[bool, str]:
        conf = atie_confidence if atie_confidence is not None else signal.get("atie_confidence")
        if conf is None:
            return True, ""
        min_conf = 0.45
        if float(conf) < min_conf and signal.get("atie_override"):
            return False, f"ثقة ATIE منخفضة ({float(conf):.0%})"
        return True, ""

    def check_atie_performance(self, config: Optional[dict] = None) -> Tuple[bool, str]:
        if config is None:
            try:
                import yaml
                from pathlib import Path
                cfg_path = Path(__file__).parent.parent / "config.yaml"
                if cfg_path.exists():
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        config = yaml.safe_load(f) or {}
            except Exception:
                return True, ""
        from src.atie_runner import check_atie_trading_allowed
        return check_atie_trading_allowed(config)

    def _sanitize_stop_loss(
        self, signal: str, entry_price: float, stop_loss: Optional[float]
    ) -> Optional[float]:
        if stop_loss is None:
            return None
        if signal == "BUY" and stop_loss >= entry_price:
            return None
        if signal == "SELL" and stop_loss <= entry_price:
            return None
        return stop_loss

    def validate_sl_tp_levels(
        self, signal: str, entry_price: float, sl: float, tp: float
    ) -> Tuple[bool, str]:
        """التأكد من وجود SL و TP صالحين قبل فتح الصفقة."""
        if sl <= 0 or tp <= 0:
            return False, "يجب تحديد SL و TP قبل فتح الصفقة"
        if signal == "BUY":
            if not (sl < entry_price < tp):
                return False, f"مستويات BUY غير صالحة (SL={sl}, Entry={entry_price}, TP={tp})"
        elif signal == "SELL":
            if not (tp < entry_price < sl):
                return False, f"مستويات SELL غير صالحة (SL={sl}, Entry={entry_price}, TP={tp})"
        else:
            return False, "إشارة غير معروفة"
        if abs(entry_price - sl) < 1e-6 or abs(entry_price - tp) < 1e-6:
            return False, "SL أو TP قريب جداً من سعر الدخول"
        return True, ""

    def get_adaptive_multipliers(self, atr: float, atr_avg: float) -> tuple[float, float, float]:
        """
        مضاعفات SL/TP/Trail تكيفية حسب نسبة التقلب اللحظي.

        Returns:
            (sl_mult, tp_mult, trail_mult)
        """
        if not self.config.volatility_adaptive_enabled or atr_avg <= 0:
            return (
                self.config.atr_sl_multiplier,
                self.config.atr_tp_multiplier,
                self.config.trail_atr_multiplier,
            )
        ratio = atr / atr_avg
        if ratio > 1.5:
            return 2.0, 4.0, 2.0
        if ratio < 0.7:
            return 1.2, 2.0, 1.0
        return self.config.atr_sl_multiplier, self.config.atr_tp_multiplier, self.config.trail_atr_multiplier

    def get_adaptive_risk_scale(self, atr: float, atr_avg: float) -> float:
        """معامل تخفيض/زيادة المخاطرة حسب التقلب."""
        if not self.config.volatility_adaptive_enabled or atr_avg <= 0:
            return 1.0
        ratio = atr / atr_avg
        if ratio > 1.5:
            return 0.5
        if ratio < 0.7:
            return 1.1
        return 1.0

    def calculate_sl_tp(
        self,
        signal: str,
        entry_price: float,
        atr: float,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
        atr_avg: Optional[float] = None,
    ) -> Tuple[float, float]:
        sl_mult, tp_mult, _ = self.get_adaptive_multipliers(atr, atr_avg or atr)
        sl_dist = atr * sl_mult
        tp_dist = atr * tp_mult
        stop_loss = self._sanitize_stop_loss(signal, entry_price, stop_loss)

        if signal == "BUY":
            sl = stop_loss if stop_loss is not None else entry_price - sl_dist
            tp = take_profit if take_profit else entry_price + tp_dist
        elif signal == "SELL":
            sl = stop_loss if stop_loss is not None else entry_price + sl_dist
            tp = take_profit if take_profit else entry_price - tp_dist
        else:
            return entry_price, entry_price
        return round(sl, 2), round(tp, 2)

    def calculate_position_size(
        self,
        symbol: str,
        entry_price: float,
        stop_loss: float,
        risk_percent: float,
        balance: float,
        performance_stats: Optional[dict] = None,
    ) -> float:
        risk_percent = min(risk_percent, self.config.max_risk_per_trade)
        risk_amount = balance * (risk_percent / 100)

        if performance_stats:
            consec = performance_stats.get("consecutive_losses", 0)
            if consec >= 3:
                risk_amount *= 0.5
            elif consec >= 2:
                risk_amount *= 0.75

        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            return 0.01

        point = symbol_info.point
        if point <= 0:
            return 0.01

        sl_points = abs(entry_price - stop_loss) / point
        if sl_points <= 0:
            return symbol_info.volume_min

        tick_value = symbol_info.trade_tick_value
        tick_size = symbol_info.trade_tick_size or point
        value_per_point = tick_value / tick_size * point
        if value_per_point <= 0:
            value_per_point = 0.01

        lot = risk_amount / (sl_points * value_per_point)
        lot = max(symbol_info.volume_min, min(symbol_info.volume_max, lot))
        step = symbol_info.volume_step
        lot = round(lot / step) * step
        return round(lot, 2)

    def resolve_risk_percent(self, signal: Optional[dict], default_risk: float) -> float:
        """اختيار نسبة المخاطرة: Kelly من ATIE إن مُفعّل، وإلا الافتراضي."""
        base = min(float(default_risk), self.config.max_risk_per_trade)
        if not signal or not self.config.kelly_sizing_enabled:
            return base

        ev = {}
        atie = signal.get("_atie_report") or {}
        ev = atie.get("20_expected_value") or atie.get("24_position_sizing") or {}
        if not ev:
            ev = signal.get("expected_value") or signal.get("position_sizing") or {}

        kelly_risk = ev.get("recommended_risk_pct")
        if kelly_risk is None:
            return base

        kelly_risk = float(kelly_risk)
        cap = min(self.config.max_risk_per_trade, self.config.kelly_max_risk_pct)
        resolved = min(max(kelly_risk, 0.05), cap)
        if resolved < base:
            return base
        return round(resolved, 2)

    def can_trade(
        self,
        signal: dict,
        current_balance: float,
        symbol: Optional[str] = None,
        atr: Optional[float] = None,
        atr_avg: Optional[float] = None,
        mtf_data: Optional[dict] = None,
        atie_confidence: Optional[float] = None,
        config: Optional[dict] = None,
    ) -> Tuple[bool, str]:
        checks = [
            self.validate_signal(signal),
            self.check_daily_loss(current_balance),
            self.check_drawdown(current_balance),
            self.check_concurrent_trades(symbol),
            self.check_session_filter(),
            self.check_news_filter(),
            self.check_mtf_filter(mtf_data),
            self.check_atie_confidence(signal, atie_confidence),
            self.check_atie_performance(config),
        ]
        if symbol:
            checks.append(self.check_spread(symbol))
        if atr is not None and atr_avg is not None:
            checks.append(self.check_volatility_filter(atr, atr_avg))

        for ok, reason in checks:
            if not ok:
                return False, reason
        return True, ""

    def register_position(
        self, ticket: int, entry: float, sl: float, tp: float,
        volume: float, signal: str,
        tp1: float = 0.0, tp2: float = 0.0, tp3: float = 0.0,
    ) -> None:
        self._position_states[ticket] = PositionState(
            ticket=ticket, entry_price=entry, sl=sl, tp=tp,
            volume=volume, signal=signal,
            tp1=tp1 or tp, tp2=tp2, tp3=tp3,
        )

    def trailing_stop(
        self, state: PositionState, current_price: float, atr: float, atr_avg: Optional[float] = None,
    ) -> float:
        if not self.config.trailing_stop_enabled:
            return state.sl
        _, _, trail_mult = self.get_adaptive_multipliers(atr, atr_avg or atr)
        trail_dist = atr * trail_mult
        if state.signal == "BUY":
            profit = current_price - state.entry_price
            if profit > 0:
                new_sl = current_price - trail_dist
                if new_sl > state.sl:
                    return new_sl
        elif state.signal == "SELL":
            profit = state.entry_price - current_price
            if profit > 0:
                new_sl = current_price + trail_dist
                if new_sl < state.sl:
                    return new_sl
        return state.sl

    def should_move_to_breakeven(self, state: PositionState, current_price: float) -> bool:
        if not self.config.breakeven_enabled:
            return False
        risk = abs(state.entry_price - state.sl)
        if risk <= 0:
            return False
        reward = abs(current_price - state.entry_price)
        if reward >= risk and state.sl != state.entry_price:
            return True
        return False

    def partial_close_action(self, state: PositionState, current_price: float) -> dict:
        if not self.config.partial_close_enabled:
            return {"action": "hold"}

        if state.partial_stage == 0 and state.tp1 > 0:
            hit_tp1 = (
                (state.signal == "BUY" and current_price >= state.tp1)
                or (state.signal == "SELL" and current_price <= state.tp1)
            )
            if hit_tp1:
                return {
                    "action": "partial_close",
                    "volume": round(state.volume * 0.5, 2),
                    "reason": "TP1 reached — closing 50%",
                    "next_stage": 1,
                    "move_sl_breakeven": True,
                }

        if state.partial_stage == 1 and state.tp2 > 0:
            hit_tp2 = (
                (state.signal == "BUY" and current_price >= state.tp2)
                or (state.signal == "SELL" and current_price <= state.tp2)
            )
            if hit_tp2:
                return {
                    "action": "partial_close",
                    "volume": round(state.volume * 0.25, 2),
                    "reason": "TP2 reached — closing 25%",
                    "next_stage": 2,
                }

        if state.partial_stage == 0 and not state.partial_closed:
            risk = abs(state.entry_price - state.sl)
            if risk > 0:
                reward = abs(current_price - state.entry_price)
                if reward >= risk * 1.5:
                    return {
                        "action": "partial_close",
                        "volume": round(state.volume * 0.5, 2),
                        "reason": "1.5R reached — closing 50%",
                        "next_stage": 1,
                        "move_sl_breakeven": True,
                    }
        return {"action": "hold"}

    def set_partial_stage(self, ticket: int, stage: int) -> None:
        if ticket in self._position_states:
            self._position_states[ticket].partial_stage = stage
            if stage > 0:
                self._position_states[ticket].partial_closed = True

    def get_position_state(self, ticket: int) -> Optional[PositionState]:
        return self._position_states.get(ticket)

    def mark_partial_closed(self, ticket: int) -> None:
        if ticket in self._position_states:
            self._position_states[ticket].partial_closed = True

    def remove_position(self, ticket: int) -> None:
        self._position_states.pop(ticket, None)


def build_risk_manager_from_config(config: dict) -> "RiskManager":
    """بناء RiskManager من إعدادات config.yaml."""
    from src.economic_calendar import EconomicCalendar

    risk_cfg = config.get("risk", {})
    trading = config.get("trading", {})
    upgrades = config.get("upgrades", {})

    return RiskManager(RiskConfig(
        max_risk_per_trade=risk_cfg.get("max_risk_per_trade", 2.0),
        max_daily_loss=risk_cfg.get("max_daily_loss", trading.get("max_daily_loss", 5.0)),
        max_total_drawdown=risk_cfg.get("max_total_drawdown", 20.0),
        max_concurrent_trades=risk_cfg.get("max_concurrent_trades", trading.get("max_open_positions", 3)),
        min_model_confidence=risk_cfg.get("min_model_confidence", trading.get("min_confidence", 7)),
        atr_sl_multiplier=risk_cfg.get("atr_sl_multiplier", 1.5),
        atr_tp_multiplier=risk_cfg.get("atr_tp_multiplier", 3.0),
        max_spread_pips=risk_cfg.get("max_spread_pips", 3.0),
        session_filter_enabled=upgrades.get("session_filter", True),
        news_filter_enabled=upgrades.get("news_filter", True),
        trailing_stop_enabled=upgrades.get("trailing_stop", True),
        breakeven_enabled=upgrades.get("breakeven", True),
        partial_close_enabled=upgrades.get("partial_close", True),
        mtf_filter_enabled=upgrades.get("mtf_enabled", True),
        mtf_min_confluence=float(upgrades.get("mtf_min_confluence", 50)),
        allowed_sessions=upgrades.get("allowed_sessions"),
        volatility_adaptive_enabled=upgrades.get("volatility_adaptive", True),
        kelly_sizing_enabled=bool(
            config.get("intelligence_engine", {}).get("kelly_sizing_enabled", False)
        ),
        kelly_max_risk_pct=float(
            config.get("intelligence_engine", {}).get("kelly_max_risk_pct", 1.5)
        ),
    ), news_fetcher=EconomicCalendar())
