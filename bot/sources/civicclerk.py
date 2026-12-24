"""Public meetings from CivicClerk, used by many cities for agendas.

Each city ("tenant") has a public OData API:
  https://{tenant}.api.civicclerk.com/v1/Events?$filter=startDateTime ge ...
and a public portal with a page per meeting:
  https://{tenant}.portal.civicclerk.com/event/{id}

Quirks handled here (checked Dec 2026):
  - startDateTime ends in "Z" but is actually LOCAL time (a 6 PM council
    meeting comes back as 18:00:00Z), so the "Z" is ignored.
  - Cancellations are only marked in the name ("..., CANCELLED", "- Cancelled").
  - Some meetings are listed twice under different names (same body, same time);
    only one is kept.
  - Executive sessions are closed to the public, so they're skipped.
  - Many locations are just a room name ("Council Chambers"), so those get the
    city hall address added.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import List, Optional

from bot.models import Event
from bot.sources.base import EventSource, FetchContext, html_to_text

log = logging.getLogger(__name__)

MAX_PAGES = 100  # 15 events per page; a safety stop, not a real limit
SKIP = re.compile(r"cancel|executive session|no meeting|postponed", re.I)
# Schedule notes some cities tack onto names: "- 2nd Tuesday", "-1st Monday"
SCHEDULE_SUFFIX = re.compile(r"\s*-\s*(?:\d(?:st|nd|rd|th)|first|second|third|fourth|last)\s+\w+day\s*$", re.I)


class CivicClerkSource(EventSource):
    public_meetings = True

    def __init__(self, name: str, tenant: str, city: str, city_hall: str,
                 skip_bodies: Optional[List[str]] = None):
        """
        name        source id (event_id prefix); never change after launch
        tenant      CivicClerk subdomain, e.g. "portorchardwa"
        city        put in front of titles, e.g. "Port Orchard"
        city_hall   address added to room-only locations
        skip_bodies body names (CivicClerk "categoryName") to leave out entirely
        """
        self.name = name
        self.tenant = tenant
        self.city = self.group = city
        self.city_hall = city_hall
        self.skip_bodies = {b.lower() for b in (skip_bodies or [])}

    def _events_between(self, ctx: FetchContext, start: datetime, end: datetime) -> List[dict]:
        """All events in a date range. The API returns 15 per page with an
        @odata.nextLink to the next page, whatever $top says."""
        url = f"https://{self.tenant}.api.civicclerk.com/v1/Events"
        params = {
            "$filter": f"startDateTime ge {start:%Y-%m-%dT00:00:00Z} and startDateTime le {end:%Y-%m-%dT23:59:59Z}",
            "$orderby": "startDateTime",
        }
        out = []
        for _ in range(MAX_PAGES):
            r = ctx.session.get(url, params=params, timeout=60)
            r.raise_for_status()
            data = r.json()
            out.extend(data.get("value", []))
            url, params = data.get("@odata.nextLink"), None
            if not url:
                return out
        log.warning("%s: stopped after %d pages", self.name, MAX_PAGES)
        return out

    def fetch(self, ctx: FetchContext) -> List[Event]:
        raw = self._events_between(ctx, ctx.now - timedelta(days=1), ctx.horizon_end)

        seen, events = {}, []
        for e in raw:
            ev = self._to_event(e, ctx)
            if ev is None:
                continue
            # Same body at the same time = the same meeting listed twice. Keep the
            # first entry's ID, but the more descriptive title and location of the two.
            key = ((e.get("categoryName") or ev.title).lower(), ev.start_datetime)
            if key in seen:
                kept = seen[key]
                kept.title = max(kept.title, ev.title, key=len)
                kept.location = max(kept.location, ev.location, key=len)
                continue
            seen[key] = ev
            events.append(ev)
        log.info("%s: %d listed, %d kept", self.name, len(raw), len(events))
        return events

    def list_bodies(self, ctx: FetchContext) -> List[dict]:
        """Every body (CivicClerk "category") with meeting counts, for choosing skip_bodies.

        Run: python -m bot.main --list-bodies
        """
        api = f"https://{self.tenant}.api.civicclerk.com/v1"
        r = ctx.session.get(f"{api}/EventCategories", timeout=60)
        r.raise_for_status()
        bodies = {c["categoryDesc"]: {"past_year": 0, "upcoming": 0}
                  for c in r.json().get("value", []) if c.get("isPublic", 1)}
        today = ctx.now.strftime("%Y-%m-%d")
        for e in self._events_between(ctx, ctx.now - timedelta(days=365), ctx.horizon_end):
            if SKIP.search(e.get("eventName") or ""):
                continue
            b = bodies.setdefault(e.get("categoryName") or "(none)", {"past_year": 0, "upcoming": 0})
            b["upcoming" if e["startDateTime"][:10] >= today else "past_year"] += 1
        return [{"name": n, **c, "skipped": n.lower() in self.skip_bodies} for n, c in sorted(bodies.items())]

    def _to_event(self, e: dict, ctx: FetchContext) -> Optional[Event]:
        name = " ".join((e.get("eventName") or "").split())
        if not name or SKIP.search(name):
            return None
        if (e.get("categoryName") or "").lower() in self.skip_bodies:
            return None
        if e.get("isPublished") not in (None, "Published"):
            return None
        name = SCHEDULE_SUFFIX.sub("", name).strip(" -,")
        title = name if self.city.lower() in name.lower() else f"{self.city} {name}"

        # Local time despite the trailing "Z" (see module docstring).
        local = datetime.fromisoformat(e["startDateTime"].rstrip("Z")[:19])
        start = local.replace(tzinfo=ctx.tz)
        mins = (e.get("durationHrs") or 0) * 60 + (e.get("durationMin") or 0)
        end = start + timedelta(minutes=mins) if mins else None

        return Event(
            event_id=f"{self.name}:{e['id']}",
            title=title,
            start_datetime=start,
            end_datetime=end,
            location=self._location(e.get("eventLocation") or {}),
            description=html_to_text(e.get("eventDescription") or "") or f"Public meeting, City of {self.city}.",
            source_url=f"https://{self.tenant}.portal.civicclerk.com/event/{e['id']}",
            category="civic",
        )

    def _location(self, loc: dict) -> str:
        addr = " ".join((loc.get("address1") or "").split())
        if re.search(r"zoom|virtual|online", addr, re.I) and not re.search(r"\d{3,}", addr):
            return "Online (Zoom link on the agenda)"
        if not addr:
            return self.city_hall
        city = loc.get("city") or ""
        if city.isupper():
            city = city.title()
        if re.search(r"\d", addr):  # a street address
            return f"{addr}, {city}" if city and city.lower() not in addr.lower() else addr
        if re.search(r"chamber|room|city hall|conference", addr, re.I):  # a room at city hall
            room = re.sub(r"\bcity hall\b[,\s-]*", "", addr, flags=re.I).strip(" ,-")
            return f"{room}, {self.city_hall}" if room else self.city_hall
        return f"{addr}, {self.city}"  # some other named place
