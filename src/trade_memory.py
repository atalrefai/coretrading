"""
trade_memory.py — محرك الذاكرة والتعلم الذاتي من الصفقات
"""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).parent.parent
DEFAULT_DB = ROOT / "data" / "trade_memory.db"


@dataclass
class TradeRecord:
    ticket: int
    symbol: str
    signal: str
    confidence: float
    entry_price: float
    sl: float
    tp: float
    close_price: float
    profit_pips: float
    profit_money: float
    outcome: str
    duration_minutes: int
    market_context: dict
    llm_reason: str
    indicators_snapshot: dict
    timestamp: str
    session: str = ""
    tp2: float = 0.0
    tp3: float = 0.0


class TradeMemoryEngine:
    """يخزّن الصفقات ويستخلص دروساً للـ Prompt."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _conn(self):
        return closing(sqlite3.connect(str(self.db_path)))

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trades (
                    ticket INTEGER PRIMARY KEY,
                    symbol TEXT, signal TEXT, confidence REAL,
                    entry_price REAL, sl REAL, tp REAL,
                    close_price REAL, profit_pips REAL, profit_money REAL,
                    outcome TEXT, duration_minutes INTEGER,
                    market_context TEXT, llm_reason TEXT,
                    indicators_snapshot TEXT, session TEXT, timestamp TEXT,
                    tp2 REAL DEFAULT 0, tp3 REAL DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS open_trades (
                    ticket INTEGER PRIMARY KEY,
                    symbol TEXT, signal TEXT, confidence REAL,
                    entry_price REAL, sl REAL,
                    tp1 REAL, tp2 REAL, tp3 REAL,
                    market_context TEXT, indicators_snapshot TEXT,
                    llm_reason TEXT, session TEXT,
                    market_condition TEXT,
                    opened_at TEXT, partial_stage INTEGER DEFAULT 0
                )
            """)
            conn.commit()

    def register_open_trade(
        self,
        ticket: int,
        symbol: str,
        signal: dict,
        entry_price: float,
        sl: float,
        tp1: float,
        session: str = "",
        market_context: Optional[dict] = None,
        indicators_snapshot: Optional[dict] = None,
        market_condition: str = "ranging",
    ) -> None:
        ctx = market_context or {}
        ctx["signal_meta"] = {
            "risk_reward": signal.get("risk_reward"),
            "trade_type": signal.get("trade_type"),
            "timeframe_confluence": signal.get("timeframe_confluence"),
            "engine_votes": signal.get("engine_votes") or (signal.get("zcte") or {}).get("audit_trail", {}).get("votes"),
            "decision_score": signal.get("decision_score"),
            "execution_mode": signal.get("execution_mode"),
            "zcte": signal.get("zcte"),
            "staged_entry": signal.get("staged_entry"),
        }
        with self._conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO open_trades
                (ticket, symbol, signal, confidence, entry_price, sl,
                 tp1, tp2, tp3, market_context, indicators_snapshot,
                 llm_reason, session, market_condition, opened_at, partial_stage)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)
            """, (
                ticket, symbol, signal.get("signal", "HOLD"),
                float(signal.get("confidence", 0)),
                entry_price, sl,
                tp1,
                float(signal.get("take_profit_2") or 0),
                float(signal.get("take_profit_3") or 0),
                json.dumps(ctx, ensure_ascii=False),
                json.dumps(indicators_snapshot or {}, ensure_ascii=False),
                str(signal.get("reason", ""))[:500],
                session, market_condition,
                datetime.now().isoformat(),
            ))
            conn.commit()

    def get_all_open_trades(self) -> list[dict]:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM open_trades ORDER BY opened_at")
            rows = cur.fetchall()
            if not rows:
                return []
            cols = [d[0] for d in cur.description]
            items = []
            for row in rows:
                item = dict(zip(cols, row))
                for key in ("market_context", "indicators_snapshot"):
                    if item.get(key):
                        try:
                            item[key] = json.loads(item[key])
                        except json.JSONDecodeError:
                            pass
                items.append(item)
            return items

    def get_open_trade(self, ticket: int) -> Optional[dict]:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM open_trades WHERE ticket = ?", (ticket,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            item = dict(zip(cols, row))
            for key in ("market_context", "indicators_snapshot"):
                if item.get(key):
                    try:
                        item[key] = json.loads(item[key])
                    except json.JSONDecodeError:
                        pass
            return item

    def update_partial_stage(self, ticket: int, stage: int) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE open_trades SET partial_stage = ? WHERE ticket = ?",
                (stage, ticket),
            )
            conn.commit()

    def update_staged_stage(self, ticket: int, stage: int, added_volume: float = 0.0) -> None:
        """تحديث مرحلة الدخول المرحلي ZCTE في market_context."""
        ctx = self.get_open_trade(ticket)
        if not ctx:
            return
        mc = ctx.get("market_context") or {}
        if isinstance(mc, str):
            try:
                mc = json.loads(mc)
            except json.JSONDecodeError:
                mc = {}
        staged = mc.get("staged_entry") or {}
        staged["stage"] = stage
        staged["leg2_volume"] = added_volume
        mc["staged_entry"] = staged
        with self._conn() as conn:
            conn.execute(
                "UPDATE open_trades SET market_context = ? WHERE ticket = ?",
                (json.dumps(mc, ensure_ascii=False), ticket),
            )
            conn.commit()

    def remove_open_trade(self, ticket: int) -> Optional[dict]:
        ctx = self.get_open_trade(ticket)
        with self._conn() as conn:
            conn.execute("DELETE FROM open_trades WHERE ticket = ?", (ticket,))
            conn.commit()
        return ctx

    def record_trade(self, trade: TradeRecord) -> None:
        d = asdict(trade)
        d["market_context"] = json.dumps(d["market_context"], ensure_ascii=False)
        d["indicators_snapshot"] = json.dumps(d["indicators_snapshot"], ensure_ascii=False)
        with self._conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO trades
                (ticket, symbol, signal, confidence, entry_price, sl, tp,
                 close_price, profit_pips, profit_money, outcome, duration_minutes,
                 market_context, llm_reason, indicators_snapshot, session, timestamp, tp2, tp3)
                VALUES (:ticket, :symbol, :signal, :confidence, :entry_price, :sl, :tp,
                 :close_price, :profit_pips, :profit_money, :outcome, :duration_minutes,
                 :market_context, :llm_reason, :indicators_snapshot, :session, :timestamp,
                 :tp2, :tp3)
            """, d)
            conn.commit()

    def get_recent_trades(self, last_n: int = 10) -> list[dict]:
        with self._conn() as conn:
            cur = conn.execute(
                "SELECT * FROM trades ORDER BY timestamp DESC LIMIT ?", (last_n,)
            )
            cols = [d[0] for d in cur.description]
            rows = []
            for r in cur.fetchall():
                item = dict(zip(cols, r))
                for key in ("market_context", "indicators_snapshot"):
                    if item.get(key):
                        try:
                            item[key] = json.loads(item[key])
                        except json.JSONDecodeError:
                            pass
                rows.append(item)
            return rows

    def get_performance_stats(self, last_n: int = 50) -> dict:
        with self._conn() as conn:
            cur = conn.execute(f"""
                SELECT outcome, confidence, profit_pips, duration_minutes, signal, session, timestamp
                FROM trades ORDER BY timestamp DESC LIMIT {last_n}
            """)
            rows = cur.fetchall()

        if not rows:
            return {}

        wins = [r for r in rows if r[0] == "WIN"]
        losses = [r for r in rows if r[0] == "LOSS"]

        stats = {
            "total_trades": len(rows),
            "win_rate": len(wins) / len(rows) * 100,
            "avg_win_pips": sum(r[2] for r in wins) / max(len(wins), 1),
            "avg_loss_pips": abs(sum(r[2] for r in losses) / max(len(losses), 1)),
            "profit_factor": self._calc_profit_factor(wins, losses),
            "best_confidence_threshold": self._find_best_confidence(rows),
            "best_session": self._find_best_session(rows),
            "consecutive_losses": self._count_consecutive_losses(rows),
            "last_trade_result": rows[0][0] if rows else "N/A",
        }
        stats.update(self.get_time_analytics([
            (r[0], r[2], r[5], r[6]) for r in rows
        ]))
        return stats

    def get_time_analytics(self, rows: Optional[list] = None) -> dict:
        """تحليل الأداء حسب الجلسة والساعة واليوم."""
        if rows is None:
            with self._conn() as conn:
                cur = conn.execute("""
                    SELECT outcome, profit_money, session, timestamp
                    FROM trades ORDER BY timestamp DESC LIMIT 200
                """)
                rows = cur.fetchall()

        session_stats: dict[str, dict] = {}
        hour_stats: dict[int, dict] = {}
        day_stats: dict[str, dict] = {}
        monthly: dict[str, dict] = {}

        for outcome, profit, session, ts in rows:
            win = outcome == "WIN"
            profit = profit or 0

            sess = session or "Unknown"
            session_stats.setdefault(sess, {"wins": 0, "total": 0, "profit": 0})
            session_stats[sess]["total"] += 1
            session_stats[sess]["profit"] += profit
            if win:
                session_stats[sess]["wins"] += 1

            try:
                dt = datetime.fromisoformat(str(ts))
                hour = dt.hour
                dow = dt.strftime("%A")
                month = dt.strftime("%Y-%m")
            except (ValueError, TypeError):
                continue

            hour_stats.setdefault(hour, {"wins": 0, "total": 0, "profit": 0})
            hour_stats[hour]["total"] += 1
            hour_stats[hour]["profit"] += profit
            if win:
                hour_stats[hour]["wins"] += 1

            day_stats.setdefault(dow, {"wins": 0, "total": 0, "profit": 0})
            day_stats[dow]["total"] += 1
            day_stats[dow]["profit"] += profit
            if win:
                day_stats[dow]["wins"] += 1

            monthly.setdefault(month, {"wins": 0, "total": 0, "profit": 0})
            monthly[month]["total"] += 1
            monthly[month]["profit"] += profit
            if win:
                monthly[month]["wins"] += 1

        def _best_worst_hour(stats: dict) -> tuple:
            if not stats:
                return None, None
            ranked = sorted(
                stats.items(),
                key=lambda x: x[1]["wins"] / x[1]["total"] if x[1]["total"] else 0,
                reverse=True,
            )
            return ranked[0][0], ranked[-1][0]

        best_h, worst_h = _best_worst_hour(hour_stats)
        best_day = max(day_stats, key=lambda d: day_stats[d]["wins"] / day_stats[d]["total"]) if day_stats else None

        session_wr = {
            s: round(v["wins"] / v["total"] * 100, 1) if v["total"] else 0
            for s, v in session_stats.items()
        }
        hour_wr = {
            h: round(v["wins"] / v["total"] * 100, 1) if v["total"] else 0
            for h, v in hour_stats.items()
        }

        return {
            "session_win_rates": session_wr,
            "hour_win_rates": hour_wr,
            "best_hour": best_h,
            "worst_hour": worst_h,
            "best_day_of_week": best_day,
            "monthly_breakdown": {
                m: {"trades": v["total"], "win_rate": round(v["wins"] / v["total"] * 100, 1) if v["total"] else 0,
                    "profit": round(v["profit"], 2)}
                for m, v in sorted(monthly.items())
            },
        }

    def generate_dynamic_lessons(self, last_n: int = 20) -> str:
        stats = self.get_performance_stats(last_n)
        if not stats:
            return "لا توجد صفقات سابقة مسجّلة بعد."

        lessons = []
        best_conf = stats.get("best_confidence_threshold", 75)
        lessons.append(f"- التداولات الناجحة كانت ثقتها فوق {best_conf:.0f}%")

        best_session = stats.get("best_session", "London-NY Overlap")
        lessons.append(f"- أفضل نتائجك في جلسة {best_session}")

        if stats.get("best_hour") is not None:
            lessons.append(f"- أفضل ساعة للتداول: {stats['best_hour']}:00 UTC")
        if stats.get("worst_hour") is not None:
            lessons.append(f"- تجنّب الساعة {stats['worst_hour']}:00 UTC")

        consec = stats.get("consecutive_losses", 0)
        if consec >= 2:
            lessons.append(f"- سلسلة {consec} خسارة متتالية — خفّض الحجم")

        avg_win = stats.get("avg_win_pips", 0)
        avg_loss = stats.get("avg_loss_pips", 0)
        if avg_loss > 0 and avg_win / avg_loss < 1.5:
            lessons.append("- نسبة ربح/خسارة أقل من 1.5 — اضبط TP أو SL")

        return "\n".join(lessons)

    def format_for_prompt(self, last_n: int = 10) -> str:
        stats = self.get_performance_stats(last_n)
        if not stats:
            return ""
        recent = self.get_recent_trades(3)
        last_reason = recent[0].get("llm_reason", "—") if recent else "—"
        return f"""=== RECENT PERFORMANCE (Last {stats.get('total_trades', 0)} Trades) ===
Win Rate: {stats.get('win_rate', 0):.1f}%
Avg Win: +{stats.get('avg_win_pips', 0):.1f} pips  |  Avg Loss: -{stats.get('avg_loss_pips', 0):.1f} pips
Last Trade: {stats.get('last_trade_result', 'N/A')}
Consecutive Losses: {stats.get('consecutive_losses', 0)}
Best Session WR: {stats.get('session_win_rates', {})}

=== LESSONS LEARNED ===
{self.generate_dynamic_lessons(last_n)}
Last reason: {last_reason[:120]}"""

    def _calc_profit_factor(self, wins, losses) -> float:
        total_wins = sum(r[2] for r in wins) if wins else 0
        total_losses = abs(sum(r[2] for r in losses)) if losses else 1
        return round(total_wins / total_losses, 2)

    def _find_best_confidence(self, rows) -> float:
        thresholds = [60, 65, 70, 75, 80, 85]
        best_wr, best_th = 0, 70
        for th in thresholds:
            filtered = [r for r in rows if r[1] >= th]
            if len(filtered) >= 3:
                wr = len([r for r in filtered if r[0] == "WIN"]) / len(filtered)
                if wr > best_wr:
                    best_wr, best_th = wr, th
        return best_th

    def _find_best_session(self, rows) -> str:
        sessions: dict[str, list] = {}
        for r in rows:
            sess = r[5] or "Unknown"
            sessions.setdefault(sess, []).append(r[0] == "WIN")
        if not sessions:
            return "London-NY Overlap"
        return max(sessions, key=lambda s: sum(sessions[s]) / len(sessions[s]))

    def _count_consecutive_losses(self, rows) -> int:
        count = 0
        for row in rows:
            if row[0] == "LOSS":
                count += 1
            else:
                break
        return count
