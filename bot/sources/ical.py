"""Generic iCalendar (.ics) source. Expands recurring events.

To add any calendar that publishes an .ics feed, subclass ICalSource and set
`name`, `url` and `fallback_link`. See kitsap_parks.py for an example.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional

import icalendar
import recurring_ical_events
from bs4 import BeautifulSoup

from bot.models import Event
from bot.sources.base import EventSource, FetchContext, clean_location, html_to_text


class ICalSource(EventSource):
    url: str = ""
    #: Several feeds can be combined instead of `url` (e.g. one per calendar category).
    urls: List[str] = []
    #: Link-card URL used when an event has no URL of its own.
    fallback_link: str = ""
    #: Category for every event from this feed (see `categories` in config.yaml).
    category: str = "community"
    #: Put in front of titles that don't already contain it, e.g. "Bremerton" turns
    #: "City Council Meeting" into "Bremerton City Council Meeting".
    title_prefix: str = ""
    #: Events whose title matches this regex are skipped (e.g. "NO MEETING").
    skip_title: Optional[str] = None

    def fetch(self, ctx: FetchContext) -> List[Event]:
        events = []
        for url in (self.urls or [self.url]):
            resp = ctx.session.get(url, timeout=60)
            resp.raise_for_status()
            events.extend(self.parse(resp.content, ctx))
        return events

    def event_link(self, uid: str) -> Optional[str]:
        """Override to build a per-event page URL from the iCal UID."""
        return None

    def parse(self, data: bytes, ctx: FetchContext) -> List[Event]:
        cal = icalendar.Calendar.from_ical(data)
        window_start = ctx.now - timedelta(days=2)  # include multi-day events already under way
        # UIDs of recurring series, whose occurrences each need their own ID.
        self._recurring_uids = {str(c.get("UID")) for c in cal.walk("VEVENT")
                                if "RRULE" in c or "RDATE" in c or "RECURRENCE-ID" in c}
        components = recurring_ical_events.of(cal).between(window_start, ctx.horizon_end)
        events = []
        for comp in components:
            ev = self._to_event(comp, ctx)
            if ev is not None:
                events.append(ev)
        return events

    def _to_event(self, comp, ctx: FetchContext) -> Optional[Event]:
        if str(comp.get("STATUS", "")).upper() == "CANCELLED":
            return None
        title = html_to_text(str(comp.get("SUMMARY", "")))
        if not title:
            return None
        if self.skip_title and re.search(self.skip_title, title, re.I):
            return None
        if self.title_prefix and self.title_prefix.lower() not in title.lower():
            title = f"{self.title_prefix} {title}"

        start_raw = comp.decoded("DTSTART")
        end_raw = comp.decoded("DTEND") if "DTEND" in comp else None
        all_day = isinstance(start_raw, date) and not isinstance(start_raw, datetime)
        start = _as_local(start_raw, ctx.tz)
        end = _as_local(end_raw, ctx.tz) if end_raw is not None else None
        # Some calendars (e.g. CivicPlus) use 11:59 PM as "no end time given".
        if end is not None and not all_day and (end.hour, end.minute) == (23, 59):
            end = None

        raw_uid = str(comp.get("UID", "")).strip()
        uid = re.sub(r"@google\.com$", "", raw_uid) or f"{title}-{start.isoformat()}"
        # Each occurrence of a recurring event needs its own stable ID.
        rid = comp.get("RECURRENCE-ID")
        if raw_uid in getattr(self, "_recurring_uids", ()):
            occ = rid.dt if rid is not None else start_raw
            if isinstance(occ, datetime):
                occ = occ.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") if occ.tzinfo else occ.strftime("%Y%m%dT%H%M%S")
            else:
                occ = occ.strftime("%Y%m%d")
            uid = f"{uid}/{occ}"

        raw_desc = str(comp.get("DESCRIPTION", ""))
        own_url = str(comp.get("URL", "")).strip()
        if not own_url.startswith("http"):  # some feeds put a relative link to the feed itself here
            own_url = ""
        return Event(
            event_id=f"{self.name}:{uid}",
            title=title,
            start_datetime=start,
            end_datetime=end,
            location=clean_location(html_to_text(str(comp.get("LOCATION", "")))),
            description=html_to_text(raw_desc),
            source_url=self.event_link(uid) or own_url or _first_link(raw_desc) or self.fallback_link,
            all_day=all_day,
            category=self.category,
        )


def _as_local(value, tz) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=tz) if value.tzinfo is None else value.astimezone(tz)
    return datetime.combine(value, time(0), tzinfo=tz)


_SKIP_LINK = re.compile(r"^mailto:|kcowa\.us/parks/?$|kitsap\.gov/parks/?$", re.I)


def _first_link(raw_html: str) -> Optional[str]:
    """Return the first useful web link in an event description, if any."""
    if not raw_html:
        return None
    soup = BeautifulSoup(raw_html, "html.parser")
    candidates = [a.get("href", "") for a in soup.find_all("a")]
    candidates += re.findall(r"https?://[^\s<>\"']+", soup.get_text(" "))
    for href in candidates:
        href = href.strip()
        if href.startswith("http") and not _SKIP_LINK.search(href):
            return href
    return None
