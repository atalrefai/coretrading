"""
economic_calendar.py — التقويم الاقتصادي للأحداث عالية التأثير
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

import requests
from loguru import logger

from src.feed_cache import get_stale_payload, save_entry

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FF_URL_ALT = "https://cdn-nfs.faireconomy.media/ff_calendar_thisweek.json"
CACHE_NS = "calendar"


class EconomicCalendar:
    """يجلب الأحداث الاقتصادية ويُنسّقها للـ Prompt."""

    def __init__(self, cache_minutes: int = 120):
        self._cache: Optional[list] = None
        self._cache_time: Optional[datetime] = None
        self._cache_minutes = cache_minutes

    def _parse_raw_events(self, raw: list) -> list:
        events = []
        for e in raw:
            impact = str(e.get("impact", "")).lower()
            if impact not in ("high", "3"):
                continue
            dt_str = e.get("date", "")
            try:
                event_dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
            except ValueError:
                continue
            events.append({
                "time": event_dt.strftime("%H:%M UTC"),
                "datetime": event_dt,
                "currency": e.get("country", e.get("currency", "")),
                "event": e.get("title", e.get("name", "")),
                "impact": "HIGH",
                "forecast": e.get("forecast", "—"),
                "previous": e.get("previous", "—"),
            })
        return events

    @staticmethod
    def _serialize_events(events: list) -> list:
        rows = []
        for e in events:
            row = dict(e)
            dt = row.get("datetime")
            if isinstance(dt, datetime):
                row["datetime"] = dt.isoformat()
            rows.append(row)
        return rows

    @staticmethod
    def _deserialize_events(rows: list) -> list:
        out = []
        for e in rows:
            row = dict(e)
            dt = row.get("datetime")
            if isinstance(dt, str):
                row["datetime"] = datetime.fromisoformat(dt.replace("Z", "+00:00"))
            out.append(row)
        return out

    def _fetch_events(self) -> list:
        now = datetime.now(timezone.utc)
        if self._cache and self._cache_time:
            if (now - self._cache_time).total_seconds() < self._cache_minutes * 60:
                return self._cache

        stale, _ = get_stale_payload(CACHE_NS, "events", self._cache_minutes * 60 * 48)
        if stale:
            self._cache = self._deserialize_events(stale)
            self._cache_time = now

        last_err = None
        for url in (FF_URL, FF_URL_ALT):
            try:
                resp = requests.get(url, timeout=10)
                resp.raise_for_status()
                events = self._parse_raw_events(resp.json())
                self._cache = events
                self._cache_time = now
                save_entry(CACHE_NS, "events", self._serialize_events(events), meta={"source": url})
                return events
            except Exception as ex:
                last_err = ex
                logger.debug(f"تقويم اقتصادي — تعذّر {url}: {ex}")

        if self._cache:
            logger.debug("تقويم اقتصادي — استخدام النسخة المخزّنة")
            return self._cache
        if last_err:
            logger.debug(f"تقويم اقتصادي غير متاح (لا شبكة ولا cache): {last_err}")
        return []

    def get_todays_events(self, impact: str = "high") -> list:
        events = self._fetch_events()
        now = datetime.now(timezone.utc)
        today = now.date()
        result = []
        for e in events:
            edt = e["datetime"]
            if edt.date() != today:
                continue
            diff_min = (edt - now).total_seconds() / 60
            result.append({**e, "minutes_until": int(diff_min)})
        return sorted(result, key=lambda x: x["minutes_until"])

    def get_upcoming_high_impact(self, minutes: int = 30) -> list:
        return [
            e for e in self.get_todays_events()
            if 0 <= e.get("minutes_until", 999) <= minutes
        ]

    def format_for_prompt(self) -> str:
        events = self.get_todays_events()
        if not events:
            return "=== ECONOMIC CALENDAR: No high-impact events today ==="

        lines = ["=== HIGH IMPACT EVENTS TODAY ==="]
        for e in events[:8]:
            lines.append(
                f"• {e['time']} — {e['event']} ({e['currency']}) — "
                f"Forecast: {e['forecast']} | Previous: {e['previous']} "
                f"| In {e['minutes_until']} min"
            )
        usd_soon = [
            e for e in events
            if e.get("currency") in ("USD", "US") and 0 <= e.get("minutes_until", 999) <= 60
        ]
        if usd_soon:
            lines.append("\n⚠️ USD HIGH-IMPACT EVENT WITHIN 1 HOUR — CAUTION FOR XAUUSD")
        return "\n".join(lines)

    def next_event_countdown(self) -> Optional[dict]:
        events = self.get_todays_events()
        upcoming = [e for e in events if e.get("minutes_until", -1) >= 0]
        if not upcoming:
            return None
        nxt = min(upcoming, key=lambda x: x["minutes_until"])
        return {
            "event": nxt["event"],
            "currency": nxt["currency"],
            "minutes_until": nxt["minutes_until"],
            "time": nxt["time"],
        }
