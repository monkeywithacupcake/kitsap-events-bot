"""Kitsap County Board of Commissioners meetings, from the county's AgendaSuite portal.

agendasuite.org/iip/kitsap/meeting/list is a plain HTML table of meetings about
3 weeks ahead (date, time, meeting type, room), with a public details page per
meeting that has the agenda and Zoom/phone instructions.

The Board holds 3-4 sessions a week. Most are staff briefings and work sessions,
so by default only the meetings with public comment and hearings are posted.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import List

from bs4 import BeautifulSoup

from bot.models import Event
from bot.sources.base import EventSource, FetchContext

BASE = "https://agendasuite.org/iip/kitsap"

# Meeting types to post. Others listed by AgendaSuite: "AM Briefing", "PM Briefing",
# "AM Work Study Session", "PM Work Study Session".
INCLUDE_TYPES = ["Regular Business Meeting", "Special Meeting"]

# Room name -> what to show in the post. Rooms not listed here are shown as-is.
# TODO: add the street address for Commissioners Chambers once confirmed.
ROOMS = {
    "Commissioners Chambers": "Commissioners Chambers, Port Orchard (or on Zoom)",
}


class KitsapCommissionersSource(EventSource):
    name = "kitsap_commissioners"
    public_meetings = True
    group = "Kitsap County"

    def fetch(self, ctx: FetchContext) -> List[Event]:
        r = ctx.session.get(f"{BASE}/meeting/list", timeout=60)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        events = []
        for row in soup.select("tbody tr"):
            link = row.find("a", href=re.compile(r"/meeting/details/\d+"))
            cells = [c.get_text(" ", strip=True) for c in row.find_all("td")]
            if not link or len(cells) < 6:
                continue
            _, _, day, clock, kind, room = cells[:6]
            if kind not in INCLUDE_TYPES:
                continue
            if re.search("\u274c|cancel", row.get_text(" "), re.I):  # the page marks cancelled meetings with ❌
                continue
            start = datetime.strptime(f"{day} {clock}", "%m/%d/%Y %I:%M %p").replace(tzinfo=ctx.tz)
            meeting_id = re.search(r"/details/(\d+)", link["href"]).group(1)
            events.append(Event(
                event_id=f"{self.name}:{meeting_id}",
                title=f"Kitsap County Commissioners {kind}",
                start_datetime=start,
                end_datetime=None,
                location=ROOMS.get(room, room),
                description="Board of County Commissioners meeting, open to the public in person or on Zoom. "
                            "Agenda and public comment details at the link.",
                source_url=f"{BASE}/meeting/details/{meeting_id}",
                category="civic",
            ))
        return events
