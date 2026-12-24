"""The standardized event schema every source module must produce."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional


@dataclass
class Event:
    # Globally unique and stable across runs, e.g. "visit_kitsap:5299".
    event_id: str
    title: str
    # Timezone-aware datetimes. For all-day events use local midnight and set all_day=True.
    start_datetime: datetime
    end_datetime: Optional[datetime]
    location: str
    description: str
    source_url: str

    # Optional extras.
    source: str = ""                    # filled in by the source registry
    # Decides the post label, reminder phrases and priority (see `categories` in
    # config.yaml). Built in: "civic", "library", "community".
    category: str = "community"
    group: str = ""                     # filter name on the meetings website, e.g. "Bremerton"
    all_day: bool = False
    # A planned date nobody has confirmed: on the website with a note, never posted to Bluesky.
    tentative: bool = False
    image_url: Optional[str] = None     # used as the link-card thumbnail
    time_text: Optional[str] = None     # overrides the generated time, e.g. "3 PM & 7:30 PM"
    other_dates: list = field(default_factory=list)  # other dates in a collapsed series

    def __post_init__(self):
        self.title = " ".join(self.title.split())
        if self.start_datetime.tzinfo is None:
            raise ValueError(f"{self.event_id}: start_datetime must be timezone-aware")
        if self.end_datetime is not None and self.end_datetime <= self.start_datetime:
            self.end_datetime = None

    @property
    def effective_end(self) -> datetime:
        """When the event is over, for pruning and ‘already happening’ checks."""
        if self.end_datetime:
            return self.end_datetime
        if self.all_day:
            return self.start_datetime + timedelta(days=1)
        return self.start_datetime + timedelta(hours=3)

    def local_start_date(self, tz) -> date:
        return self.start_datetime.astimezone(tz).date()

    @property
    def series_key(self) -> str:
        return normalize_title(self.title)


def normalize_title(title: str) -> str:
    t = title.lower()
    t = re.sub(r"&", " and ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())
