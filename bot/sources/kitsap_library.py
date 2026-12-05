"""Kitsap Regional Library events (krl.bibliocommons.com/v2/events).

The BiblioCommons events page is loaded from a public JSON API:
  https://gateway.bibliocommons.com/v2/libraries/krl/events?limit=100&page=N
Each page returns event IDs plus "entities" (event details, branch locations,
other venues, images) keyed by ID.

Volume note: in Dec 2026 the library listed about 805 events in the next 6 months,
and 695 of them were recurring programs (weekly storytimes, book groups, LEGO club,
tax help). Posting all of them would bury every other source, so recurring programs
are skipped by default and only one-time events are posted (about 110 in 6 months).
Pass include_recurring=True in bot/sources/__init__.py to include them anyway.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import List, Optional

from bot.models import Event
from bot.sources.base import EventSource, FetchContext, html_to_text

log = logging.getLogger(__name__)

API = "https://gateway.bibliocommons.com/v2/libraries/krl/events"
EVENT_URL = "https://krl.bibliocommons.com/v2/events/{id}"


class KitsapLibrarySource(EventSource):
    name = "kitsap_library"
    max_pages = 40  # safety stop; there are normally ~13 pages of 100

    def __init__(self, include_recurring: bool = False):
        self.include_recurring = include_recurring

    def fetch(self, ctx: FetchContext) -> List[Event]:
        events, entities = {}, {}
        page, pages = 1, 1
        while page <= min(pages, self.max_pages):
            r = ctx.session.get(API, params={"limit": 100, "page": page}, timeout=60)
            r.raise_for_status()
            data = r.json()
            pages = data["events"]["pagination"]["pages"]
            for kind, items in data.get("entities", {}).items():
                entities.setdefault(kind, {}).update(items)
            for eid in data["events"]["items"]:
                events[eid] = entities["events"][eid]
            page += 1

        out, skipped_recurring = [], 0
        for raw in events.values():
            if raw.get("isRecurring") and not self.include_recurring:
                skipped_recurring += 1
                continue
            ev = self._to_event(raw, entities, ctx)
            if ev is not None:
                out.append(ev)
        log.info("kitsap_library: %d listed, %d recurring skipped, %d kept", len(events), skipped_recurring, len(out))
        return out

    def _to_event(self, raw: dict, entities: dict, ctx: FetchContext) -> Optional[Event]:
        d = raw.get("definition", {})
        if d.get("isCancelled") or not d.get("title") or not d.get("start"):
            return None
        start = _local(d["start"], ctx.tz)
        if start > ctx.horizon_end:
            return None
        end = _local(d["end"], ctx.tz) if d.get("end") else None
        return Event(
            event_id=f"{self.name}:{raw['id']}",
            title=d["title"].strip(),
            start_datetime=start,
            end_datetime=end,
            location=_location(d, entities),
            description=html_to_text(d.get("description", "")),
            source_url=EVENT_URL.format(id=raw["id"]),
            image_url=_image(d.get("featuredImageId"), entities),
            category="library",
        )


def _local(value: str, tz) -> datetime:
    """The API gives naive local times like "2027-06-10T14:00"."""
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)


def _address(addr: Optional[dict]) -> str:
    if not addr:
        return ""
    street = " ".join(p for p in (addr.get("number"), addr.get("street")) if p)
    return ", ".join(p for p in (street, addr.get("city")) if p)


def _location(d: dict, entities: dict) -> str:
    if d.get("isVirtual"):
        return "Online"
    branch = entities.get("locations", {}).get(str(d.get("branchLocationId") or ""))
    if branch:
        name = f"{branch['name']} Library"
        addr = _address(branch.get("address"))
        return f"{name}, {addr}" if addr else name
    place = entities.get("places", {}).get(str(d.get("nonBranchLocationId") or ""))
    if place:
        addr = _address(place.get("address"))
        return f"{place['name']}, {addr}" if addr else place["name"]
    return "Kitsap Regional Library"


def _image(image_id: Optional[str], entities: dict) -> Optional[str]:
    img = entities.get("images", {}).get(image_id or "")
    return img.get("url") if img else None
