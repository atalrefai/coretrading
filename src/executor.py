"""
executor.py — تنفيذ أوامر MT5 مع إدارة الصفقة المتقدمة
"""

from datetime import datetime
from typing import Optional

import MetaTrader5 as mt5
from loguru import logger

from src.data_fetcher import fetch_live_tick, get_account_info, get_open_positions
from src.learning_bridge import learn_from_closed_trade
from src.risk_manager import RiskManager

# قناع أوضاع التعبئة للرمز (MQL5) — ثوابت ثابتة لأن حزمة MetaTrader5 لا تُصدِّرها دائماً
_SYMBOL_FILLING_FOK = 1
_SYMBOL_FILLING_IOC = 2
_SYMBOL_FILLING_RETURN = 4


class MT5TradeExecutor:
    """تحويل إشارات LLM إلى أوامر مع Trailing/Breakeven/Partial Close."""

    def __init__(
        self,
        symbol: str = "XAUUSD",
        magic_number: int = 98765,
        risk_manager: Optional[RiskManager] = None,
        dry_run: bool = False,
        trade_memory=None,
        notifier=None,
        performance_stats: Optional[dict] = None,
    ):
        self.symbol = symbol
        self.magic_number = magic_number
        self.risk_manager = risk_manager or RiskManager()
        self.dry_run = dry_run
        self.trade_memory = trade_memory
        self.notifier = notifier
        self.performance_stats = performance_stats or {}

        if not mt5.symbol_select(symbol, True):
            raise ValueError(f"الرمز '{symbol}' غير متاح في MT5")

    def _get_filling_mode_for(self, symbol: str) -> int:
        info = mt5.symbol_info(symbol)
        if info is None:
            return mt5.ORDER_FILLING_RETURN
        try:
            filling = int(getattr(info, "filling_mode", 0) or 0)
        except (TypeError, ValueError):
            filling = 0
        if filling & _SYMBOL_FILLING_IOC:
            return mt5.ORDER_FILLING_IOC
        if filling & _SYMBOL_FILLING_FOK:
            return mt5.ORDER_FILLING_FOK
        if filling & _SYMBOL_FILLING_RETURN:
            return mt5.ORDER_FILLING_RETURN
        return mt5.ORDER_FILLING_RETURN

    def _order_send_resilient(self, request: dict) -> object:
        """إرسال أمر مع تجربة أوضاع تعبئة بديلة عند فشل INVALID_FILL."""
        primary = self._get_filling_mode_for(request.get("symbol", self.symbol))
        fallbacks = []
        for mode in (primary, mt5.ORDER_FILLING_RETURN, mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_FOK):
            if mode not in fallbacks:
                fallbacks.append(mode)

        last_result = None
        for mode in fallbacks:
            req = {**request, "type_filling": mode}
            check = mt5.order_check(req)
            if check is not None and check.retcode not in (0, mt5.TRADE_RETCODE_DONE):
                if check.retcode == mt5.TRADE_RETCODE_INVALID_FILL:
                    continue
            result = mt5.order_send(req)
            last_result = result
            if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
                return result
            if result is not None and result.retcode == mt5.TRADE_RETCODE_INVALID_FILL:
                continue
            return result
        return last_result

    def execute_signal(
        self,
        signal: dict,
        risk_percent: float = 0.5,
        atr: Optional[float] = None,
        atr_avg: Optional[float] = None,
        session: str = "",
        market_context: Optional[dict] = None,
        indicators_snapshot: Optional[dict] = None,
        market_condition: str = "ranging",
        mtf_data: Optional[dict] = None,
    ) -> dict:
        account = get_account_info()
        balance = account["balance"]
        self.risk_manager.set_initial_balance(balance)

        can_trade, reason = self.risk_manager.can_trade(
            signal, balance, self.symbol,
            atr=atr, atr_avg=atr_avg, mtf_data=mtf_data,
            atie_confidence=signal.get("atie_confidence"),
        )
        if not can_trade:
            logger.warning(f"⏸️ تم تجاهل الإشارة: {reason}")
            return {"success": False, "reason": reason, "signal": signal}

        tick = fetch_live_tick(self.symbol)
        sig = signal["signal"]
        price = tick["ask"] if sig == "BUY" else tick["bid"]
        order_type = mt5.ORDER_TYPE_BUY if sig == "BUY" else mt5.ORDER_TYPE_SELL

        atr_val = atr if atr else abs(price * 0.005)
        tp1 = signal.get("take_profit_1") or signal.get("take_profit")
        tp2 = signal.get("take_profit_2")
        tp3 = signal.get("take_profit_3")
        sl, tp = self.risk_manager.calculate_sl_tp(sig, price, atr_val, signal.get("stop_loss"), tp1)
        final_tp = tp3 or tp2 or tp

        ok_levels, level_reason = self.risk_manager.validate_sl_tp_levels(sig, price, sl, final_tp)
        if not ok_levels:
            logger.warning(f"⏸️ رفض الإشارة: {level_reason}")
            return {"success": False, "reason": level_reason, "signal": signal}

        info = mt5.symbol_info(self.symbol)
        if info and info.trade_stops_level > 0:
            min_dist = info.trade_stops_level * info.point
            if abs(price - sl) < min_dist or abs(final_tp - price) < min_dist:
                reason = f"SL/TP أقرب من الحد الأدنى للوسيط ({info.trade_stops_level} نقطة)"
                logger.warning(f"⏸️ رفض الإشارة: {reason}")
                return {"success": False, "reason": reason, "signal": signal}

        lot = self.risk_manager.calculate_position_size(
            self.symbol, price, sl,
            self.risk_manager.resolve_risk_percent(signal, risk_percent),
            balance, self.performance_stats,
        )
        size_mult = float(signal.get("position_size_multiplier", 1.0) or 1.0)
        if 0 < size_mult < 1.0:
            info = mt5.symbol_info(self.symbol)
            if info:
                step = info.volume_step
                lot = max(info.volume_min, round((lot * size_mult) / step) * step)
            else:
                lot = round(lot * size_mult, 2)
        signal["position_size_multiplier"] = size_mult
        signal["resolved_risk_pct"] = self.risk_manager.resolve_risk_percent(signal, risk_percent)
        signal["position_lot"] = lot

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": lot,
            "type": order_type,
            "price": price,
            "sl": sl,
            "tp": final_tp,
            "deviation": 20,
            "magic": self.magic_number,
            "comment": "LLM Trading",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._get_filling_mode_for(self.symbol),
        }

        from src.atie_runner import enrich_market_context
        ctx = enrich_market_context(market_context, signal)

        if self.dry_run:
            ticket = int(datetime.now().timestamp())
            logger.info(f"🔵 [DRY RUN] {sig} {lot} lot @ {price} | SL={sl} TP1={tp}")
            self.risk_manager.register_position(
                ticket, price, sl, tp, lot, sig,
                tp1=float(tp), tp2=float(tp2 or 0), tp3=float(tp3 or 0),
            )
            if self.trade_memory:
                self.trade_memory.register_open_trade(
                    ticket, self.symbol, signal, price, sl, float(tp),
                    session=session, market_context=ctx,
                    indicators_snapshot=indicators_snapshot,
                    market_condition=market_condition,
                )
            if self.notifier:
                self.notifier.notify_trade_opened({
                    "symbol": self.symbol, "signal": sig, "entry": price,
                    "sl": sl, "tp": tp, "confidence": signal.get("confidence"),
                    "session": session, "reason": signal.get("reason", ""),
                })
            self._register_staged_if_needed(ticket, signal, price, sl, float(tp), lot)
            return {"success": True, "dry_run": True, "ticket": ticket, "signal": signal, "request": request}

        check = mt5.order_check(request)
        if check is None or check.retcode != 0:
            return {"success": False, "reason": str(check), "signal": signal}

        result = self._order_send_resilient(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            return {"success": False, "reason": str(mt5.last_error()), "signal": signal}

        ticket = result.order
        self.risk_manager.register_position(
            ticket, price, sl, tp, lot, sig,
            tp1=float(tp), tp2=float(tp2 or 0), tp3=float(tp3 or 0),
        )
        if self.trade_memory:
            self.trade_memory.register_open_trade(
                ticket, self.symbol, signal, price, sl, float(tp),
                session=session, market_context=ctx,
                indicators_snapshot=indicators_snapshot,
                market_condition=market_condition,
            )

        logger.info(f"✅ {sig} | {lot} lot @ {price} | Ticket: {ticket} | TP1={tp}")

        if self.notifier:
            self.notifier.notify_trade_opened({
                "symbol": self.symbol, "signal": sig, "entry": price,
                "sl": sl, "tp": tp, "confidence": signal.get("confidence"),
                "session": session, "reason": signal.get("reason", ""),
            })

        self._register_staged_if_needed(ticket, signal, price, sl, float(tp), lot)

        return {
            "success": True, "ticket": ticket, "signal": signal,
            "volume": lot, "price": price, "sl": sl, "tp": tp,
            "market_context": market_context,
            "indicators_snapshot": indicators_snapshot,
            "session": session,
        }

    def _register_staged_if_needed(
        self, ticket: int, signal: dict, price: float, sl: float, tp: float, lot: float,
    ) -> None:
        staged = signal.get("staged_entry") or {}
        if not staged.get("staged") or float(staged.get("pending_mult", 0) or 0) <= 0:
            return
        try:
            from src.decision.staged_entry import register_staged_entry
            register_staged_entry(
                ticket=ticket,
                signal=signal.get("signal", "HOLD"),
                pending_mult=float(staged.get("pending_mult", 0)),
                immediate_mult=float(staged.get("immediate_mult", 0) or signal.get("position_size_multiplier", 1)),
                first_volume=float(lot),
                entry_price=price,
                sl=sl,
                tp=tp,
                symbol=self.symbol,
                decision_score=int(signal.get("decision_score", 0) or 0),
            )
            logger.info(f"ZCTE staged entry مسجّل — المرحلة 2 معلّقة لـ ticket {ticket}")
        except Exception as e:  # noqa: BLE001
            logger.debug(f"staged entry register: {e}")

    def process_staged_second_legs(self, atr: float = 0.0) -> list:
        """تنفيذ المرحلة الثانية من الدخول المرحلي عند تأكيد السعر."""
        actions: list = []
        try:
            from src.decision.staged_entry import complete_staged_entry, get_pending_entries
        except ImportError:
            return actions

        pending_list = get_pending_entries(self.symbol)
        if not pending_list:
            return actions

        positions = get_open_positions(self.symbol)
        open_tickets = {int(p["ticket"]) for _, p in positions.iterrows()} if not positions.empty else set()
        tick = fetch_live_tick(self.symbol)
        info = mt5.symbol_info(self.symbol)

        for pending in pending_list:
            ticket = int(pending.get("ticket", 0))
            if ticket not in open_tickets or int(pending.get("stage", 1)) != 1:
                if ticket not in open_tickets:
                    complete_staged_entry(ticket)
                continue

            sig = pending.get("signal", "HOLD")
            entry_price = float(pending.get("entry_price", 0))
            first_vol = float(pending.get("first_volume", 0))
            imm = float(pending.get("immediate_mult", 0) or 0.5)
            pend = float(pending.get("pending_mult", 0))
            if first_vol <= 0 or pend <= 0:
                continue

            current = tick["bid"] if sig == "SELL" else tick["ask"]
            atr = float(atr or 0)
            min_move = atr * 0.15 if atr > 0 else entry_price * 0.0003
            confirmed = (
                (sig == "BUY" and current >= entry_price + min_move)
                or (sig == "SELL" and current <= entry_price - min_move)
            )
            if not confirmed:
                continue

            add_vol = first_vol * (pend / imm) if imm > 0 else first_vol
            if info:
                step = info.volume_step
                add_vol = max(info.volume_min, round(add_vol / step) * step)

            order_type = mt5.ORDER_TYPE_BUY if sig == "BUY" else mt5.ORDER_TYPE_SELL
            sl = float(pending.get("sl", 0))
            tp = float(pending.get("tp", 0))

            if self.dry_run:
                logger.info(f"🔵 [DRY RUN] ZCTE stage-2 {sig} +{add_vol} @ {current}")
                complete_staged_entry(ticket)
                actions.append({"ticket": ticket, "action": "staged_leg2", "volume": add_vol, "dry_run": True})
                continue

            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": add_vol,
                "type": order_type,
                "price": current,
                "sl": sl,
                "tp": tp,
                "deviation": 20,
                "magic": self.magic_number,
                "comment": "ZCTE Stage2",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": self._get_filling_mode_for(self.symbol),
            }
            result = self._order_send_resilient(request)
            if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
                complete_staged_entry(ticket)
                if self.trade_memory:
                    self.trade_memory.update_staged_stage(ticket, 2, add_vol)
                logger.info(f"✅ ZCTE stage-2 {sig} +{add_vol} @ {current} (ticket {ticket})")
                actions.append({"ticket": ticket, "action": "staged_leg2", "volume": add_vol})
            else:
                logger.warning(f"فشل ZCTE stage-2: {mt5.last_error()}")

        return actions

    def manage_open_positions(self, atr: float) -> list:
        actions = []
        positions = get_open_positions(self.symbol)
        if positions.empty:
            return actions

        for _, pos in positions.iterrows():
            if pos.get("magic", 0) != self.magic_number:
                continue

            ticket = int(pos["ticket"])
            state = self.risk_manager.get_position_state(ticket)
            open_ctx = self.trade_memory.get_open_trade(ticket) if self.trade_memory else None

            if not state:
                sig = "BUY" if pos["type"] == mt5.ORDER_TYPE_BUY else "SELL"
                tp1 = open_ctx.get("tp1", pos["tp"]) if open_ctx else pos["tp"]
                tp2 = open_ctx.get("tp2", 0) if open_ctx else 0
                tp3 = open_ctx.get("tp3", 0) if open_ctx else 0
                stage = open_ctx.get("partial_stage", 0) if open_ctx else 0
                self.risk_manager.register_position(
                    ticket, pos["price_open"], pos["sl"], pos["tp"],
                    pos["volume"], sig, tp1=tp1, tp2=tp2, tp3=tp3,
                )
                state = self.risk_manager.get_position_state(ticket)
                if state:
                    state.partial_stage = stage

            tick = fetch_live_tick(self.symbol)
            current = tick["bid"] if state.signal == "BUY" else tick["ask"]

            if self.risk_manager.should_move_to_breakeven(state, current):
                if not self.dry_run:
                    self._modify_sl(ticket, state.entry_price)
                state.sl = state.entry_price
                actions.append({"ticket": ticket, "action": "breakeven"})

            new_sl = self.risk_manager.trailing_stop(state, current, atr)
            if new_sl != state.sl:
                if not self.dry_run:
                    self._modify_sl(ticket, new_sl)
                state.sl = new_sl
                actions.append({"ticket": ticket, "action": "trailing", "sl": new_sl})

            partial = self.risk_manager.partial_close_action(state, current)
            if partial.get("action") == "partial_close":
                vol = partial["volume"]
                if not self.dry_run:
                    self._close_volume(ticket, vol)
                    if partial.get("move_sl_breakeven"):
                        self._modify_sl(ticket, state.entry_price)
                next_stage = partial.get("next_stage", 1)
                self.risk_manager.set_partial_stage(ticket, next_stage)
                if self.trade_memory:
                    self.trade_memory.update_partial_stage(ticket, next_stage)
                actions.append({"ticket": ticket, **partial})

            # تحديث TP النهائي عند TP3
            if state.tp3 > 0 and not self.dry_run:
                hit_tp3 = (
                    (state.signal == "BUY" and current >= state.tp3)
                    or (state.signal == "SELL" and current <= state.tp3)
                )
                if hit_tp3 and pos["volume"] > 0:
                    self.close_position(ticket)
                    actions.append({"ticket": ticket, "action": "tp3_close"})

        staged_actions = self.process_staged_second_legs(atr=atr)
        actions.extend(staged_actions)

        return actions

    def modify_position(self, ticket: int, sl: Optional[float] = None, tp: Optional[float] = None) -> dict:
        """تعديل وقف الخسارة و/أو جني الأرباح لصفقة قائمة (CRUD: Update)."""
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return {"success": False, "message": f"الصفقة {ticket} غير موجودة"}
        p = positions[0]
        new_sl = round(float(sl), 2) if sl is not None else p.sl
        new_tp = round(float(tp), 2) if tp is not None else p.tp
        # تحقّق منطقي من الاتجاه
        is_buy = p.type == mt5.ORDER_TYPE_BUY
        if sl is not None:
            if is_buy and new_sl >= p.price_open:
                return {"success": False, "message": "SL للشراء يجب أن يكون أسفل سعر الدخول"}
            if (not is_buy) and new_sl <= p.price_open:
                return {"success": False, "message": "SL للبيع يجب أن يكون أعلى سعر الدخول"}
        req = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": p.symbol,
            "position": ticket,
            "sl": new_sl,
            "tp": new_tp,
        }
        r = mt5.order_send(req)
        if r is not None and r.retcode == mt5.TRADE_RETCODE_DONE:
            state = self.risk_manager.get_position_state(ticket)
            if state:
                state.sl = new_sl
            return {"success": True, "ticket": ticket, "sl": new_sl, "tp": new_tp}
        return {"success": False, "message": str(mt5.last_error())}

    def open_manual_trade(
        self, side: str, volume: Optional[float] = None,
        sl: Optional[float] = None, tp: Optional[float] = None,
        risk_percent: float = 0.5, comment: str = "Manual",
    ) -> dict:
        """فتح صفقة يدوية من الواجهة (CRUD: Create).

        إذا لم يُحدَّد الحجم يُحسب من إدارة المخاطر اعتماداً على SL.
        """
        side = side.upper()
        if side not in ("BUY", "SELL"):
            return {"success": False, "message": "الاتجاه يجب أن يكون BUY أو SELL"}
        tick = fetch_live_tick(self.symbol)
        if not tick:
            return {"success": False, "message": "تعذّر جلب السعر"}
        price = tick["ask"] if side == "BUY" else tick["bid"]
        order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL

        info = mt5.symbol_info(self.symbol)
        atr_val = abs(price * 0.005)
        if sl is None:
            sl = price - atr_val * 1.5 if side == "BUY" else price + atr_val * 1.5
        if tp is None:
            tp = price + atr_val * 3 if side == "BUY" else price - atr_val * 3
        sl = round(float(sl), 2); tp = round(float(tp), 2)

        ok_levels, level_reason = self.risk_manager.validate_sl_tp_levels(side, price, sl, tp)
        if not ok_levels:
            return {"success": False, "message": level_reason}

        if volume is None or float(volume) <= 0:
            account = get_account_info()
            sig_dict = {"signal": side}
            resolved_risk = self.risk_manager.resolve_risk_percent(sig_dict, risk_percent)
            volume = self.risk_manager.calculate_position_size(
                self.symbol, price, sl, resolved_risk, account["balance"], self.performance_stats,
            )
        else:
            volume = float(volume)
            if info:
                volume = max(info.volume_min, min(info.volume_max, volume))

        if self.dry_run:
            ticket = int(datetime.now().timestamp())
            self.risk_manager.register_position(ticket, price, sl, tp, volume, side,
                                                tp1=tp, tp2=0.0, tp3=0.0)
            return {"success": True, "dry_run": True, "ticket": ticket,
                    "side": side, "volume": volume, "price": price, "sl": sl, "tp": tp}

        request = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": volume,
            "type": order_type, "price": price, "sl": sl, "tp": tp,
            "deviation": 20, "magic": self.magic_number, "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
        }
        result = self._order_send_resilient(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            return {"success": False, "message": str(mt5.last_error())}

        ticket = result.order
        self.risk_manager.register_position(ticket, price, sl, tp, volume, side,
                                            tp1=tp, tp2=0.0, tp3=0.0)
        if self.trade_memory:
            self.trade_memory.register_open_trade(
                ticket, self.symbol,
                {"signal": side, "confidence": 0, "reason": comment},
                price, sl, tp, session="manual", market_condition="manual",
            )
        if self.notifier:
            self.notifier.notify_trade_opened({
                "symbol": self.symbol, "signal": side, "entry": price,
                "sl": sl, "tp": tp, "confidence": 0, "session": "manual", "reason": comment,
            })
        return {"success": True, "ticket": ticket, "side": side,
                "volume": volume, "price": price, "sl": sl, "tp": tp}

    def _modify_sl(self, ticket: int, new_sl: float) -> bool:
        pos = mt5.positions_get(ticket=ticket)
        if not pos:
            return False
        p = pos[0]
        req = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": p.symbol,
            "position": ticket,
            "sl": round(new_sl, 2),
            "tp": p.tp,
        }
        r = mt5.order_send(req)
        return r is not None and r.retcode == mt5.TRADE_RETCODE_DONE

    def _close_volume(self, ticket: int, volume: float) -> bool:
        pos = mt5.positions_get(ticket=ticket)
        if not pos:
            return False
        p = pos[0]
        volume = min(volume, p.volume)
        tick = fetch_live_tick(p.symbol)
        close_type = mt5.ORDER_TYPE_SELL if p.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        price = tick["bid"] if close_type == mt5.ORDER_TYPE_SELL else tick["ask"]
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": p.symbol,
            "volume": volume,
            "type": close_type,
            "position": ticket,
            "price": price,
            "deviation": 20,
            "magic": self.magic_number,
            "type_filling": self._get_filling_mode_for(p.symbol),
        }
        r = mt5.order_send(req)
        return r is not None and r.retcode == mt5.TRADE_RETCODE_DONE

    def close_all_positions(self) -> int:
        return self.close_positions("all")

    def close_positions(self, filter_type: str = "all", only_magic: bool = True) -> int:
        """إغلاق صفقات حسب الفلتر.

        only_magic=True  → يقتصر على صفقات البوت (magic_number) — يُستخدم داخلياً.
        only_magic=False → يُغلق كل الصفقات المعروضة (المطابقة للفلتر) — يُستخدم من الواجهة
                            حتى يطابق سلوك الزر ما يراه المستخدم في الجدول.
        """
        positions = get_open_positions(self.symbol)
        if positions.empty:
            return 0
        closed = 0
        for _, pos in positions.iterrows():
            if only_magic and pos.get("magic", 0) != self.magic_number:
                continue
            profit = float(pos.get("profit", 0))
            if filter_type == "winners" and profit <= 0:
                continue
            if filter_type == "losers" and profit >= 0:
                continue
            if self.close_position(int(pos["ticket"])).get("success"):
                closed += 1
        return closed

    def reconcile_closed_positions(self) -> list:
        """مزامنة الصفقات التي أغلقها MT5 تلقائياً (SL/TP) ولم تُسجَّل محلياً.

        يقارن الصفقات المفتوحة في الذاكرة مع صفقات MT5 الحيّة؛ أي تذكرة اختفت من MT5
        تُجلَب صفقة إغلاقها من السجل (history_deals) وتُسجَّل عبر مسار الإغلاق العادي
        ليُحدَّث trade_memory.db ويُفعَّل التعلّم. يُعالج المشكلة P4.
        """
        actions: list = []
        if not self.trade_memory:
            return actions
        try:
            open_records = self.trade_memory.get_all_open_trades()
        except Exception as e:  # noqa: BLE001
            logger.debug(f"reconcile: تعذّر قراءة الصفقات المفتوحة: {e}")
            return actions
        if not open_records:
            return actions

        live = get_open_positions(self.symbol)
        live_tickets = set(live["ticket"].astype(int)) if not live.empty else set()

        for rec in open_records:
            ticket = int(rec.get("ticket", 0))
            if not ticket or ticket in live_tickets:
                continue
            # الصفقة لم تعد مفتوحة في MT5 → ابحث عن صفقة الإغلاق في السجل
            try:
                deals = mt5.history_deals_get(position=ticket)
            except Exception as e:  # noqa: BLE001
                logger.debug(f"reconcile: history_deals_get فشل لـ{ticket}: {e}")
                deals = None

            if not deals:
                # لا سجل (ربما صفقة وهمية/dry-run قديمة) → نظّف القيد فقط
                self.trade_memory.remove_open_trade(ticket)
                self.risk_manager.remove_position(ticket)
                actions.append({"ticket": ticket, "action": "reconcile_orphan_removed"})
                continue

            closing = [d for d in deals if d.entry == mt5.DEAL_ENTRY_OUT]
            total_profit = sum(d.profit for d in deals)
            close_price = closing[-1].price if closing else float(rec.get("entry_price", 0))
            self._record_reconciled_trade(rec, close_price, total_profit)
            self.risk_manager.remove_position(ticket)
            actions.append({
                "ticket": ticket, "action": "reconcile_closed",
                "profit": round(total_profit, 2),
            })
            logger.info(f"🔄 مزامنة إغلاق صفقة {ticket} | الربح: {total_profit:.2f}")

        return actions

    def _record_reconciled_trade(self, rec: dict, close_price: float, profit: float) -> None:
        """تسجيل صفقة أُغلقت عبر MT5 اعتماداً على قيد open_trades المحفوظ."""
        from datetime import datetime as _dt

        ticket = int(rec.get("ticket", 0))
        self.trade_memory.remove_open_trade(ticket)
        sig = str(rec.get("signal", "BUY"))
        entry = float(rec.get("entry_price", 0))
        outcome = "WIN" if profit > 0 else ("LOSS" if profit < 0 else "BREAKEVEN")
        pip_size = 0.1
        profit_pips = abs(close_price - entry) / pip_size
        if profit < 0:
            profit_pips = -profit_pips
        opened_at = rec.get("opened_at")
        try:
            duration = int((_dt.now() - _dt.fromisoformat(opened_at)).total_seconds() / 60)
        except Exception:  # noqa: BLE001
            duration = 0

        from src.trade_memory import TradeRecord
        self.trade_memory.record_trade(TradeRecord(
            ticket=ticket, symbol=rec.get("symbol", self.symbol), signal=sig,
            confidence=float(rec.get("confidence", 0)), entry_price=entry,
            sl=float(rec.get("sl", 0)), tp=float(rec.get("tp1", 0)),
            close_price=close_price, profit_pips=profit_pips, profit_money=profit,
            outcome=outcome, duration_minutes=duration,
            market_context=rec.get("market_context", {}) or {},
            llm_reason=rec.get("llm_reason", ""),
            indicators_snapshot=rec.get("indicators_snapshot", {}) or {},
            timestamp=_dt.now().isoformat(), session=rec.get("session", ""),
            tp2=float(rec.get("tp2", 0)), tp3=float(rec.get("tp3", 0)),
        ))

        trade_data = {
            "ticket": ticket, "symbol": rec.get("symbol", self.symbol), "signal": sig,
            "profit": profit, "profit_money": profit,
            "confidence": float(rec.get("confidence", 0)),
            "market_condition": rec.get("market_condition", "ranging"),
            "entry_price": entry,
            "close_price": close_price,
        }
        try:
            learn_from_closed_trade(trade_data, rec.get("indicators_snapshot", {}) or {}, rec)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"reconcile: تعذّر التعلّم من الصفقة {ticket}: {e}")
        if self.notifier:
            self.notifier.notify_trade_closed({
                "symbol": rec.get("symbol", self.symbol), "signal": sig, "profit": profit,
                "profit_pips": profit_pips, "duration": duration,
            })

    def close_position(self, ticket: int) -> dict:
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return {"success": False, "message": f"الصفقة {ticket} غير موجودة"}

        pos = positions[0]
        tick = fetch_live_tick(pos.symbol)
        if pos.type == mt5.ORDER_TYPE_BUY:
            close_type, close_price = mt5.ORDER_TYPE_SELL, tick["bid"]
        else:
            close_type, close_price = mt5.ORDER_TYPE_BUY, tick["ask"]

        if self.dry_run:
            self._record_closed_trade(pos, close_price)
            self.risk_manager.remove_position(ticket)
            return {"success": True, "dry_run": True, "ticket": ticket, "profit": pos.profit}

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": pos.symbol,
            "volume": pos.volume,
            "type": close_type,
            "position": ticket,
            "price": close_price,
            "deviation": 20,
            "magic": self.magic_number,
            "comment": "LLM Close",
            "type_time": mt5.ORDER_TIME_GTC,
        }
        result = self._order_send_resilient(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            record = self._record_closed_trade(pos, close_price)
            self.risk_manager.remove_position(ticket)
            return {
                "success": True, "ticket": ticket, "profit": pos.profit,
                "type": pos.type, **(record or {}),
            }
        return {"success": False, "message": str(mt5.last_error())}

    def _record_closed_trade(self, pos, close_price: float) -> Optional[dict]:
        open_ctx = None
        if self.trade_memory:
            open_ctx = self.trade_memory.remove_open_trade(pos.ticket)

        profit = float(pos.profit)
        outcome = "WIN" if profit > 0 else ("LOSS" if profit < 0 else "BREAKEVEN")
        open_time = datetime.fromtimestamp(pos.time)
        duration = int((datetime.now() - open_time).total_seconds() / 60)
        sig = "BUY" if pos.type == mt5.ORDER_TYPE_BUY else "SELL"
        pip_size = 0.1
        profit_pips = abs(close_price - pos.price_open) / pip_size
        if profit < 0:
            profit_pips = -profit_pips

        ctx = open_ctx or {}
        confidence = float(ctx.get("confidence", 0))
        llm_reason = ctx.get("llm_reason", "")
        market_context = ctx.get("market_context", {})
        indicators = ctx.get("indicators_snapshot", {})
        session = ctx.get("session", "")
        condition = ctx.get("market_condition", "ranging")

        if self.trade_memory:
            from src.trade_memory import TradeRecord
            self.trade_memory.record_trade(TradeRecord(
                ticket=pos.ticket, symbol=pos.symbol, signal=sig,
                confidence=confidence, entry_price=pos.price_open,
                sl=pos.sl, tp=ctx.get("tp1", pos.tp), close_price=close_price,
                profit_pips=profit_pips, profit_money=profit,
                outcome=outcome, duration_minutes=duration,
                market_context=market_context, llm_reason=llm_reason,
                indicators_snapshot=indicators,
                timestamp=datetime.now().isoformat(), session=session,
                tp2=float(ctx.get("tp2", 0)), tp3=float(ctx.get("tp3", 0)),
            ))

        trade_data = {
            "ticket": pos.ticket, "symbol": pos.symbol, "signal": sig,
            "profit": profit, "profit_money": profit, "confidence": confidence,
            "market_condition": condition,
            "entry_price": float(pos.price_open),
            "close_price": float(close_price),
        }
        learn_from_closed_trade(trade_data, indicators, open_ctx)

        if self.notifier:
            self.notifier.notify_trade_closed({
                "symbol": pos.symbol, "signal": sig, "profit": profit,
                "profit_pips": profit_pips, "duration": duration,
            })

        return trade_data
