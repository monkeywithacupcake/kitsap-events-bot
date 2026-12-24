"""Base class and shared helpers for event source modules."""
from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List

import requests
from bs4 import BeautifulSoup

from bot.models import Event

USER_AGENT = "KitsapCommunityEventsBot/1.0 (community Bluesky bot; polite daily fetch)"


@dataclass
class FetchContext:
    now: datetime            # timezone-aware, local time
    horizon_end: datetime    # don't bother returning events starting after this
    tz: object               # zoneinfo.ZoneInfo for local time
    session: requests.Session
    cache_dir: Path          # sources may keep small JSON caches here (committed to the repo)


class EventSource(ABC):
    """Subclass this to add a new source. See README "Adding a new event source"."""

    #: Short, stable identifier. Used as the event_id prefix, so never change it after launch.
    name: str = ""
    #: True puts this source on the public meetings website (see bot/site.py).
    public_meetings: bool = False
    #: Who holds these meetings: the website's filter name, e.g. "Bremerton".
    group: str = ""

    @abstractmethod
    def fetch(self, ctx: FetchContext) -> List[Event]:
        """Return events in the standardized schema. Raise on total failure."""


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def html_to_text(raw: str) -> str:
    """Turn an HTML snippet into one line of plain text."""
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(" ")
    text = html.unescape(text)
    text = text.replace("[…]", "").replace("[&hellip;]", "")
    return re.sub(r"\s+", " ", text).strip()


def clean_location(loc: str) -> str:
    loc = re.sub(r",?\s*(USA|United States)\s*$", "", (loc or "").strip())
    return re.sub(r"[\s,]+$", "", loc)
