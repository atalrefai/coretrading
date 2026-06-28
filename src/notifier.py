"""
notifier.py — إشعارات Telegram و Email والصوت
"""

import asyncio
import smtplib
from email.mime.text import MIMEText
from typing import Optional

from loguru import logger


class TradingNotifier:
    """نظام إشعارات متعدد القنوات."""

    def __init__(self, config: Optional[dict] = None):
        cfg = config or {}
        self.telegram_token = cfg.get("telegram_token", "")
        self.telegram_chat_id = cfg.get("telegram_chat_id", "")
        self.telegram_enabled = cfg.get("enabled", False) and bool(self.telegram_token)

        self.email_enabled = cfg.get("email_enabled", False)
        self.smtp_host = cfg.get("smtp_host", "")
        self.smtp_port = int(cfg.get("smtp_port", 587))
        self.email_from = cfg.get("email_from", "")
        self.email_to = cfg.get("email_to", "")
        self.email_password = cfg.get("email_password", "")

        self.enabled = self.telegram_enabled or self.email_enabled

    def send(self, message: str, parse_mode: str = "HTML") -> bool:
        ok = False
        if self.telegram_enabled:
            try:
                ok = asyncio.run(self._send_telegram(message, parse_mode)) or ok
            except Exception as e:
                logger.warning(f"Telegram notify failed: {e}")
        plain = message.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
        if self.email_enabled:
            ok = self.send_email("إشعار التداول", plain) or ok
        return ok

    def test_telegram(self) -> dict:
        """إرسال رسالة اختبار — يتطلب Token و Chat ID."""
        token = str(self.telegram_token or "").strip()
        chat_id = str(self.telegram_chat_id or "").strip()
        if not token or not chat_id:
            return {"ok": False, "error": "أدخل telegram_token و telegram_chat_id في الإعدادات"}
        msg = "✅ <b>اختبار إشعارات TR</b>\nلوحة التحكم متصلة بنجاح."
        try:
            ok = asyncio.run(self._send_telegram(msg, "HTML"))
            if ok:
                return {"ok": True, "message": "تم إرسال رسالة الاختبار"}
            return {"ok": False, "error": "رفض Telegram الطلب — تحقق من Token و Chat ID"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _send_telegram(self, message: str, parse_mode: str) -> bool:
        import aiohttp
        url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json={
                "chat_id": self.telegram_chat_id,
                "text": message,
                "parse_mode": parse_mode,
            }) as resp:
                return resp.status == 200

    def send_email(self, subject: str, body: str) -> bool:
        if not self.email_enabled or not self.smtp_host or not self.email_to:
            return False
        try:
            msg = MIMEText(body, "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = self.email_from or self.email_to
            msg["To"] = self.email_to
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=15) as server:
                server.starttls()
                if self.email_password:
                    server.login(self.email_from, self.email_password)
                server.send_message(msg)
            return True
        except Exception as e:
            logger.warning(f"Email notify failed: {e}")
            return False

    def format_trade_opened(self, trade: dict) -> str:
        return f"""
🟢 <b>صفقة جديدة مفتوحة</b>

📊 الرمز: <b>{trade.get('symbol', '')}</b>
🎯 الإشارة: <b>{trade.get('signal', '')}</b>
💰 سعر الدخول: <b>{trade.get('entry', '')}</b>
🛡️ Stop Loss: <b>{trade.get('sl', '')}</b>
🎁 Take Profit: <b>{trade.get('tp', '')}</b>
📈 الثقة: <b>{trade.get('confidence', '')}%</b>
⏱️ الجلسة: <b>{trade.get('session', '')}</b>

💡 <i>{trade.get('reason', '')[:200]}</i>
"""

    def format_trade_closed(self, trade: dict) -> str:
        profit = trade.get("profit", 0)
        emoji = "✅" if profit > 0 else "❌"
        return f"""
{emoji} <b>صفقة مغلقة</b>

📊 {trade.get('symbol', '')} | {trade.get('signal', '')}
💵 الربح/الخسارة: <b>{profit:+.2f}$</b> ({trade.get('profit_pips', 0):+.1f} pips)
⏱️ المدة: {trade.get('duration', 0)} دقيقة
"""

    def format_daily_report(self, stats: dict) -> str:
        return f"""
📊 <b>التقرير اليومي</b>
💰 الربح اليوم: <b>{stats.get('daily_profit', 0):+.2f}$</b>
📈 الصفقات: {stats.get('total_trades', 0)} | ✅ {stats.get('wins', 0)} | ❌ {stats.get('losses', 0)}
🎯 Win Rate: <b>{stats.get('win_rate', 0):.1f}%</b>
"""

    def play_alert(self, alert_type: str) -> None:
        try:
            import winsound
            if alert_type == "BUY":
                winsound.Beep(1000, 200)
            elif alert_type == "SELL":
                winsound.Beep(500, 200)
            elif alert_type == "LOSS":
                winsound.Beep(300, 500)
        except Exception:
            pass

    def notify_trade_opened(self, trade: dict) -> None:
        self.send(self.format_trade_opened(trade))
        self.play_alert(trade.get("signal", ""))

    def notify_trade_closed(self, trade: dict) -> None:
        self.send(self.format_trade_closed(trade))
        if trade.get("profit", 0) < 0:
            self.play_alert("LOSS")
