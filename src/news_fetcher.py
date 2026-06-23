"""
news_fetcher.py — جلب الأخبار الاقتصادية والسياسية المؤثرة على الذهب
من مصادر RSS متعددة + التقويم الاقتصادي.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Optional
from urllib.parse import urlparse

import requests
from loguru import logger

from src.economic_calendar import EconomicCalendar

# مصادر RSS موثوقة — اقتصادية وسياسية
NEWS_SOURCES = [
    {
        "id": "bbc_business",
        "name": "BBC Business",
        "url": "https://feeds.bbci.co.uk/news/business/rss.xml",
        "category": "economic",
        "weight": 1.0,
    },
    {
        "id": "bbc_world",
        "name": "BBC World",
        "url": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "category": "political",
        "weight": 0.9,
    },
    {
        "id": "investing_commodities",
        "name": "Investing.com Commodities",
        "url": "https://www.investing.com/rss/news_285.rss",
        "category": "economic",
        "weight": 1.2,
    },
    {
        "id": "kitco",
        "name": "Kitco Gold News",
        "url": "https://www.kitco.com/rss/kitconews.xml",
        "category": "economic",
        "weight": 1.5,
    },
    {
        "id": "cnbc_top",
        "name": "CNBC Top News",
        "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
        "category": "economic",
        "weight": 1.0,
    },
    {
        "id": "marketwatch",
        "name": "MarketWatch",
        "url": "https://feeds.marketwatch.com/marketwatch/topstories/",
        "category": "economic",
        "weight": 0.9,
    },
]

GOLD_KEYWORDS = re.compile(
    r"\b("
    r"gold|xau|bullion|precious\s*metal|commodit|"
    r"fed|fomc|federal\s*reserve|interest\s*rate|rate\s*cut|rate\s*hike|"
    r"inflation|cpi|ppi|deflation|stagflation|"
    r"dollar|usd|dxy|treasury|yield|bond|"
    r"geopolit|war|conflict|sanction|tariff|trade\s*war|"
    r"nfp|payroll|unemployment|gdp|recession|"
    r"central\s*bank|ecb|boj|boe|"
    r"safe\s*haven|risk\s*off|risk\s*on|"
    r"ذهب|فائدة|تضخم|دولار"
    r")\b",
    re.IGNORECASE,
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; GoldNewsBot/1.0; +https://localhost)",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}


def _parse_rss_date(raw: str) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text or "").strip()


def _local_name(tag: str) -> str:
    return tag.split("}")[-1] if "}" in tag else tag


def _parse_rss_items(xml_text: str, source: dict, max_items: int = 15) -> list[dict]:
    items: list[dict] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        logger.debug(f"RSS parse error [{source['id']}]: {e}")
        return items

    for elem in root.iter():
        if _local_name(elem.tag) != "item":
            continue
        title = ""
        link = ""
        summary = ""
        pub_date = None
        for child in elem:
            name = _local_name(child.tag)
            text = (child.text or "").strip()
            if name == "title":
                title = text
            elif name == "link":
                link = text
            elif name in ("description", "summary", "content"):
                summary = _strip_html(text)
            elif name == "pubDate":
                pub_date = _parse_rss_date(text)
        if not title:
            continue
        combined = f"{title} {summary}"
        relevance = _score_relevance(combined)
        items.append({
            "id": f"{source['id']}:{hash(link or title) & 0xFFFFFF:06x}",
            "source_id": source["id"],
            "source_name": source["name"],
            "category": source["category"],
            "title": title[:300],
            "summary": summary[:500] if summary else "",
            "link": link,
            "published_at": pub_date.isoformat() if pub_date else None,
            "relevance_score": round(relevance * source.get("weight", 1.0), 2),
            "gold_related": relevance >= 0.35,
        })
        if len(items) >= max_items:
            break
    return items


def _score_relevance(text: str) -> float:
    if not text:
        return 0.0
    matches = GOLD_KEYWORDS.findall(text)
    if not matches:
        return 0.1
    unique = len(set(m.lower() for m in matches))
    return min(1.0, 0.25 + unique * 0.18)


def _fetch_source(source: dict, timeout: int = 12) -> list[dict]:
    try:
        resp = requests.get(source["url"], headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        return _parse_rss_items(resp.text, source)
    except Exception as e:
        logger.warning(f"فشل جلب RSS من {source['name']}: {e}")
        return []


class NewsFetcher:
    """يجمع الأخبار من مصادر متعددة ويُرتّبها حسب الصلة بالذهب."""

    def __init__(
        self,
        sources: Optional[list[dict]] = None,
        calendar: Optional[EconomicCalendar] = None,
        max_workers: int = 4,
    ) -> None:
        self.sources = sources or NEWS_SOURCES
        self.calendar = calendar or EconomicCalendar()
        self.max_workers = max_workers
        self._cache: Optional[list[dict]] = None
        self._cache_time: Optional[datetime] = None
        self._cache_minutes = 5

    def fetch_all(
        self,
        min_relevance: float = 0.0,
        gold_only: bool = False,
        limit: int = 40,
        use_cache: bool = True,
    ) -> list[dict]:
        now = datetime.now(timezone.utc)
        if use_cache and self._cache and self._cache_time:
            age = (now - self._cache_time).total_seconds()
            if age < self._cache_minutes * 60:
                return self._filter_cached(min_relevance, gold_only, limit)

        all_items: list[dict] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(_fetch_source, src): src for src in self.sources}
            for fut in as_completed(futures):
                try:
                    all_items.extend(fut.result())
                except Exception as e:
                    src = futures[fut]
                    logger.warning(f"خطأ في مصدر {src['name']}: {e}")

        calendar_items = self._calendar_as_news()
        all_items.extend(calendar_items)

        seen: set[str] = set()
        unique: list[dict] = []
        for item in sorted(all_items, key=lambda x: x.get("relevance_score", 0), reverse=True):
            key = (item.get("title", "")[:80], item.get("source_id", ""))
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)

        self._cache = unique
        self._cache_time = now
        return self._filter_cached(min_relevance, gold_only, limit)

    def _filter_cached(self, min_relevance: float, gold_only: bool, limit: int) -> list[dict]:
        items = self._cache or []
        if gold_only:
            items = [i for i in items if i.get("gold_related")]
        if min_relevance > 0:
            items = [i for i in items if i.get("relevance_score", 0) >= min_relevance]
        return items[:limit]

    def _calendar_as_news(self) -> list[dict]:
        """تحويل أحداث التقويم الاقتصادي إلى عناصر أخبار."""
        items = []
        try:
            events = self.calendar.get_todays_events()
            for e in events[:12]:
                mins = e.get("minutes_until", 0)
                timing = "قادم" if mins >= 0 else "منتهٍ"
                title = f"[{timing}] {e.get('event', '')} ({e.get('currency', '')})"
                items.append({
                    "id": f"calendar:{hash(title) & 0xFFFFFF:06x}",
                    "source_id": "economic_calendar",
                    "source_name": "ForexFactory Calendar",
                    "category": "economic",
                    "title": title,
                    "summary": (
                        f"تأثير: {e.get('impact', 'HIGH')} | "
                        f"توقعات: {e.get('forecast', '—')} | سابق: {e.get('previous', '—')} | "
                        f"بعد {mins} دقيقة"
                    ),
                    "link": "",
                    "published_at": e.get("datetime", datetime.now(timezone.utc)).isoformat(),
                    "relevance_score": 1.8 if abs(mins) <= 120 else 1.2,
                    "gold_related": True,
                    "is_calendar_event": True,
                    "minutes_until": mins,
                })
        except Exception as ex:
            logger.debug(f"calendar news: {ex}")
        return items

    def get_sources_status(self) -> list[dict]:
        """حالة الاتصال بكل مصدر."""
        status = []
        for src in self.sources:
            ok = False
            err = ""
            try:
                resp = requests.head(src["url"], headers=HEADERS, timeout=8, allow_redirects=True)
                ok = resp.status_code < 400
                if not ok:
                    resp = requests.get(src["url"], headers=HEADERS, timeout=8)
                    ok = resp.status_code < 400
            except Exception as e:
                err = str(e)[:80]
            status.append({
                "id": src["id"],
                "name": src["name"],
                "url": src["url"],
                "category": src["category"],
                "connected": ok,
                "error": err,
                "domain": urlparse(src["url"]).netloc,
            })
        return status

    def format_for_prompt(
        self,
        items: Optional[list[dict]] = None,
        max_items: int = 20,
        summary_chars: int = 200,
        compact: bool = False,
    ) -> str:
        items = items or self.fetch_all(gold_only=False, limit=max_items)
        if not items:
            return "لا توجد أخبار حديثة متاحة."

        if compact:
            lines = ["أخبار مؤثرة على الذهب:"]
            for i, item in enumerate(items[:max_items], 1):
                cat = "اقتصادي" if item.get("category") == "economic" else "سياسي"
                title = (item.get("title") or "")[:100]
                summary = (item.get("summary") or "")[:summary_chars]
                lines.append(f"{i}. [{cat}|{item.get('source_name', '')}] {title} — {summary}")
            return "\n".join(lines)

        lines = ["═══ أخبار اقتصادية وسياسية مؤثرة على الذهب ═══"]
        for i, item in enumerate(items[:max_items], 1):
            cat = "اقتصادي" if item.get("category") == "economic" else "سياسي"
            pub = item.get("published_at", "")[:16] or "—"
            lines.append(
                f"{i}. [{cat}|{item.get('source_name', '')}] ({pub})\n"
                f"   {item.get('title', '')}\n"
                f"   {item.get('summary', '')[:summary_chars]}"
            )
        return "\n".join(lines)
