"""Visit Kitsap Peninsula events (visitkitsap.com).

The site doesn't run The Events Calendar plugin and has no working .ics feed. It
stores events as a custom WordPress post type, listed at /wp-json/wp/v2/events,
but that API doesn't expose the event date or address. Those appear only on each
event's page, as free text like "December 12, 2026 | 5:00 pm to 7:00pm".

So we:
  1. list events from the REST API, most recently modified first,
  2. fetch the page only for events that are new or changed since the last run
     (parsed results are cached in data/visit_kitsap_cache.json), and
  3. parse the free-text date and time.
"""
from __future__ import annotations

import json
import logging
import re
import time as _time
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional, Tuple

from bs4 import BeautifulSoup

from bot.models import Event
from bot.sources.base import EventSource, FetchContext, clean_location, html_to_text

log = logging.getLogger(__name__)

API = "https://visitkitsap.com/wp-json/wp/v2/events"
FIELDS = "id,link,title,excerpt,modified_gmt,yoast_head_json.og_image"


class VisitKitsapSource(EventSource):
    name = "visit_kitsap"
    #: Stop paging the API once posts were last modified longer ago than this.
    lookback_days = 270
    max_pages = 10
    request_delay = 0.3  # seconds between page fetches, to be polite

    def fetch(self, ctx: FetchContext) -> List[Event]:
        cache_path = ctx.cache_dir / "visit_kitsap_cache.json"
        try:
            cache = json.loads(cache_path.read_text())
        except (FileNotFoundError, ValueError):
            cache = {}

        posts = self._list_posts(ctx)
        new_cache, events = {}, []
        fetched = 0
        for post in posts:
            pid = str(post["id"])
            entry = cache.get(pid)
            if not entry or entry.get("modified_gmt") != post["modified_gmt"]:
                entry = self._scrape_detail(ctx, post)
                fetched += 1
                _time.sleep(self.request_delay)
            new_cache[pid] = entry
            ev = self._to_event(post, entry, ctx)
            if ev:
                events.append(ev)

        log.info("visit_kitsap: %d posts listed, %d pages fetched, %d events parsed", len(posts), fetched, len(events))
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(new_cache, indent=1, sort_keys=True) + "\n")
        return events

    # -- helpers --------------------------------------------------------------

    def _list_posts(self, ctx: FetchContext) -> list:
        cutoff = (ctx.now - timedelta(days=self.lookback_days)).astimezone(timezone.utc).replace(tzinfo=None)
        posts = []
        for page in range(1, self.max_pages + 1):
            r = ctx.session.get(API, params={
                "per_page": 100, "page": page, "orderby": "modified", "order": "desc", "_fields": FIELDS,
            }, timeout=60)
            if r.status_code == 400 and page > 1:  # past the last page
                break
            r.raise_for_status()
            batch = r.json()
            if not batch:
                break
            for p in batch:
                if datetime.fromisoformat(p["modified_gmt"]) < cutoff:
                    return posts
                posts.append(p)
            if len(batch) < 100:
                break
        return posts

    def _scrape_detail(self, ctx: FetchContext, post: dict) -> dict:
        entry = {"modified_gmt": post["modified_gmt"], "date_text": None, "location": ""}
        try:
            r = ctx.session.get(post["link"], timeout=60)
            if r.status_code in (404, 410):  # permanently gone; cache that so we don't retry daily
                return entry
            r.raise_for_status()
        except Exception as e:  # don't cache transient failures
            log.warning("visit_kitsap: could not fetch %s: %s", post["link"], e)
            entry["modified_gmt"] = None
            return entry
        soup = BeautifulSoup(r.text, "html.parser")
        for li in soup.select("ul.item-details > li"):
            icon = li.find("img")
            text = li.select_one(".item-extra")
            if not icon or not text:
                continue
            value = re.sub(r"\s+", " ", text.get_text(" ")).strip()
            src = icon.get("src", "")
            if "calendar" in src:
                entry["date_text"] = value
            elif "location" in src:
                entry["location"] = value
        return entry

    def _to_event(self, post: dict, entry: dict, ctx: FetchContext) -> Optional[Event]:
        date_text = entry.get("date_text")
        if not date_text:
            return None
        parsed = parse_date_text(date_text, ctx.tz)
        if parsed is None:
            log.warning("visit_kitsap: couldn't parse date %r for %s", date_text, post["link"])
            return None
        start, end, all_day, time_text = parsed
        image = None
        og = (post.get("yoast_head_json") or {}).get("og_image") or []
        if og:
            image = og[0].get("url")
        return Event(
            event_id=f"{self.name}:{post['id']}",
            title=html_to_text(post["title"]["rendered"]),
            start_datetime=start,
            end_datetime=end,
            location=clean_location(entry.get("location", "")),
            description=html_to_text(post.get("excerpt", {}).get("rendered", "")),
            source_url=post["link"],
            all_day=all_day,
            image_url=image,
            time_text=time_text,
        )


# -- free-text date parsing ---------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_DATE = re.compile(r"(?P<mon>[A-Za-z]{3,9})\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:\s*[-–]\s*(?P<day2>\d{1,2}))?,?\s+(?P<year>\d{4})")
_TIME = re.compile(r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>[ap])?\.?m?\.?", re.I)


def _mk_date(mon: str, day: str, year: str) -> Optional[date]:
    m = _MONTHS.get(mon[:3].lower())
    if not m:
        return None
    try:
        return date(int(year), m, int(day))
    except ValueError:
        return None


def _parse_clock(token: str) -> Optional[Tuple[int, int, Optional[str]]]:
    token = token.strip().lower().replace("noon", "12pm").replace("midnight", "12am")
    # search, not fullmatch, so trailing words like "7:00 PM start" still parse
    m = _TIME.search(token.replace(" ", ""))
    if not m:
        return None
    h, mi = int(m.group("h")), int(m.group("m") or 0)
    if h > 23 or mi > 59:
        return None
    return h, mi, (m.group("ap") or None)


def _to_24h(h: int, ap: Optional[str]) -> int:
    if ap == "p" and h < 12:
        return h + 12
    if ap == "a" and h == 12:
        return 0
    return h


def parse_date_text(text: str, tz):
    """Parse e.g. "December 12, 2026 | 5:00 pm to 7:00pm".

    Returns (start, end, all_day, time_text) or None if no date is found.
    time_text is set when the time can't be expressed as a simple start-end range
    (e.g. several showtimes), so posts show the original wording.
    """
    date_part, _, time_part = text.partition("|")
    dates = [d for d in (_mk_date(m["mon"], m["day"], m["year"]) for m in _DATE.finditer(date_part)) if d]
    if not dates:
        return None
    first = dates[0]
    last = dates[-1]
    m = _DATE.search(date_part)
    if m and m.group("day2"):  # "December 5-7, 2026"
        last = _mk_date(m["mon"], m["day2"], m["year"]) or last

    if last > first:  # multi-day: treat as all-day span (end is exclusive)
        start = datetime.combine(first, time(0), tzinfo=tz)
        end = datetime.combine(last + timedelta(days=1), time(0), tzinfo=tz)
        t = _parse_time_part(time_part)
        time_text = _pretty_time_text(time_part) if t else None
        return start, end, True, time_text

    t = _parse_time_part(time_part)
    if t is None:
        return datetime.combine(first, time(0), tzinfo=tz), None, True, None
    (sh, sm), end_hm, multiple = t
    start = datetime.combine(first, time(sh, sm), tzinfo=tz)
    end = datetime.combine(first, time(*end_hm), tzinfo=tz) if end_hm else None
    if end is not None and end <= start:
        # Data-entry slip like "10:00 PM to 5:00 PM": the start was surely AM.
        if sh >= 12 and start - timedelta(hours=12) < end:
            start -= timedelta(hours=12)
        else:
            end = None
    return start, end, False, (_pretty_time_text(time_part) if multiple else None)


def _parse_time_part(time_part: str):
    """Returns ((start_h, start_m), (end_h, end_m) | None, multiple_showtimes) or None."""
    s = time_part.strip().lower()
    if not s:
        return None
    s = s.replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+(to|until|till)\s+", "-", s)
    multiple = bool(re.search(r"&|,|\band\b|/", s))
    pieces = [p for p in re.split(r"\s*(?:&|,|\band\b|/|-)\s*", s) if p.strip()]
    clocks = [c for c in (_parse_clock(p) for p in pieces) if c]
    if not clocks:
        return None
    if multiple:
        h, mi, ap = clocks[0]
        ap = ap or next((c[2] for c in clocks if c[2]), None) or _guess_ap(h)
        return (_to_24h(h, ap), mi), None, True
    sh, sm, sap = clocks[0]
    if len(clocks) == 1:
        return (_to_24h(sh, sap or _guess_ap(sh)), sm), None, False
    eh, em, eap = clocks[1]
    eap = eap or sap or _guess_ap(eh)
    if not sap:
        # "4:30 to 6:30 pm" -> both pm; "11-1 pm" -> start is am.
        sap = eap
        if eap == "p" and sh != 12 and (eh == 12 or sh > eh):
            sap = "a"
    return (_to_24h(sh, sap), sm), (_to_24h(eh, eap), em), False


def _guess_ap(h: int) -> str:
    return "p" if 1 <= h <= 7 else "a"


def _pretty_time_text(time_part: str) -> str:
    s = re.sub(r"\s+", " ", time_part).strip()
    s = re.sub(r":00\b", "", s)
    s = re.sub(r"\s*([ap])\.?m\.?\b", lambda m: " " + m.group(1).upper() + "M", s, flags=re.I)
    return s
