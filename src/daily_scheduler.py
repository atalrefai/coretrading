"""
daily_scheduler.py — تقارير يومية مجدولة
"""

import threading
from datetime import datetime

from loguru import logger


def start_daily_reports(config: dict) -> None:
    """جدولة تقرير يومي عبر Telegram/Email."""
    notif_cfg = config.get("notifications", {})
    sched_cfg = config.get("scheduler", {})
    # دعم المفتاحين: scheduler.* (config.yaml الحالي) و notifications.* (توافق خلفي)
    enabled = sched_cfg.get("daily_report_enabled", notif_cfg.get("daily_report_enabled", False))
    if not enabled:
        return

    try:
        import schedule
    except ImportError:
        logger.warning("schedule غير مثبت — التقارير اليومية معطّلة")
        return

    hour = sched_cfg.get("daily_report_hour", notif_cfg.get("daily_report_hour", 22))
    minute = sched_cfg.get("daily_report_minute", notif_cfg.get("daily_report_minute", 0))

    def _send_daily():
        try:
            from src.trade_memory import TradeMemoryEngine
            from src.notifier import TradingNotifier

            mem = TradeMemoryEngine()
            stats = mem.get_performance_stats(100)
            trades = mem.get_recent_trades(50)
            today = datetime.now().date().isoformat()
            today_trades = [t for t in trades if str(t.get("timestamp", "")).startswith(today)]
            wins = [t for t in today_trades if t.get("outcome") == "WIN"]
            losses = [t for t in today_trades if t.get("outcome") == "LOSS"]
            daily_profit = sum(t.get("profit_money", 0) for t in today_trades)

            report = {
                "daily_profit": daily_profit,
                "total_trades": len(today_trades),
                "wins": len(wins),
                "losses": len(losses),
                "win_rate": len(wins) / len(today_trades) * 100 if today_trades else 0,
            }

            notifier = TradingNotifier(notif_cfg)
            msg = notifier.format_daily_report(report)
            notifier.send(msg)
            notifier.send_email("تقرير التداول اليومي", msg.replace("<b>", "").replace("</b>", ""))
            logger.info("📊 أُرسل التقرير اليومي")
        except Exception as e:
            logger.error(f"فشل التقرير اليومي: {e}")

    schedule.every().day.at(f"{hour:02d}:{minute:02d}").do(_send_daily)

    def _loop():
        while True:
            schedule.run_pending()
            import time
            time.sleep(60)

    t = threading.Thread(target=_loop, daemon=True, name="DailyReportScheduler")
    t.start()
    logger.info(f"📅 تقرير يومي مجدول عند {hour:02d}:{minute:02d}")
