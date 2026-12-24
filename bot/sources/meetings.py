"""Recurring public meetings, generated from the hand-maintained meetings.yaml.

Used for community advisory councils, transit board meetings and similar groups
that publish a schedule rule ("first Wednesday of the month") but no calendar
feed. See the comments at the top of meetings.yaml for the file format.

Event IDs are based on the date the *rule* produces (meetings:ckcc:2027-01-06),
so a meeting that moves to another date keeps its ID and is never posted twice.
"""
from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import List, Optional, Tuple

import yaml

from bot.models import Event
from bot.sources.base import EventSource, FetchContext

log = logging.getLogger(__name__)

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": -1}
WEEKDAYS = {name.lower(): i for i, name in enumerate(calendar.day_name)}
CANCELLED = {"cancelled", "canceled", "cancel"}


class MeetingConfigError(ValueError):
    pass


class MeetingsSource(EventSource):
    name = "meetings"
    public_meetings = True
    group = "Other"  # for entries in meetings.yaml with no `group`

    def __init__(self, path: Path):
        self.path = Path(path)

    def fetch(self, ctx: FetchContext) -> List[Event]:
        meetings = load_meetings(self.path)
        today = ctx.now.date()
        events = []
        for m in meetings:
            if not m.get("active", True):
                continue
            try:
                events.extend(occurrences(m, today - timedelta(days=1), ctx.horizon_end.date(), ctx.tz))
            except MeetingConfigError as e:
                # One typo shouldn't stop every other meeting from posting.
                log.error("meetings.yaml: skipping %r: %s", m.get("id"), e)
        return events


def load_meetings(path: Path) -> list:
    data = yaml.safe_load(Path(path).read_text()) or {}
    meetings = data.get("meetings") or []
    ids = [m.get("id") for m in meetings]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise MeetingConfigError(f"duplicate meeting ids: {sorted(dupes)}")
    return meetings


def validate(m: dict) -> None:
    """Raise MeetingConfigError if a meeting entry can't be used."""
    for key in ("id", "name", "schedule", "start", "url"):
        if not m.get(key):
            raise MeetingConfigError(f"missing required field {key!r}")
    for rule in _as_list(m["schedule"]):
        parse_rule(rule)
    parse_time(m["start"])
    if m.get("end"):
        parse_time(m["end"])
    for k, v in (m.get("changes") or {}).items():
        _to_date(k)
        _parse_change(v)
    for d in m.get("extra_dates") or []:
        _to_date(d)


def occurrences(m: dict, start: date, end: date, tz) -> List[Event]:
    """All meetings for entry `m` falling between `start` and `end` (inclusive)."""
    validate(m)
    rules = [parse_rule(r) for r in _as_list(m["schedule"])]
    skip = set(m.get("skip_months") or [])
    changes = {_to_date(k): _parse_change(v) for k, v in (m.get("changes") or {}).items()}

    # Look a month either side so a meeting moved into the window is still found.
    rule_dates = set()
    for y, mo in _months(start - timedelta(days=31), end + timedelta(days=31)):
        if mo in skip:
            continue
        for ordinal, weekday in rules:
            d = nth_weekday(y, mo, ordinal, weekday)
            if d:
                rule_dates.add(d)
    rule_dates |= {_to_date(d) for d in (m.get("extra_dates") or [])}

    out = []
    for key_date in sorted(rule_dates):
        change = changes.get(key_date, {})
        if change.get("cancelled"):
            continue
        day = change.get("date", key_date)
        if not (start <= day <= end):
            continue
        st = parse_time(change.get("start", m["start"]))
        end_raw = change.get("end", m.get("end"))
        et = parse_time(end_raw) if end_raw else None
        out.append(Event(
            event_id=f"meetings:{m['id']}:{key_date.isoformat()}",
            title=m["name"],
            start_datetime=datetime.combine(day, st, tzinfo=tz),
            end_datetime=datetime.combine(day, et, tzinfo=tz) if et else None,
            location=(change.get("location", m.get("location")) or "").strip(),
            description=" ".join(str(m.get("description") or "").split()),
            source_url=m["url"],
            category="civic",
            group=str(m.get("group") or ""),
        ))
    return out


# -- helpers --------------------------------------------------------------------

def parse_rule(rule: str) -> Tuple[int, int]:
    parts = str(rule).lower().split()
    if len(parts) != 2 or parts[0] not in ORDINALS or parts[1] not in WEEKDAYS:
        raise MeetingConfigError(
            f"bad schedule {rule!r}: use e.g. 'first wednesday' or 'last thursday'")
    return ORDINALS[parts[0]], WEEKDAYS[parts[1]]


def nth_weekday(year: int, month: int, ordinal: int, weekday: int) -> Optional[date]:
    days_in_month = calendar.monthrange(year, month)[1]
    if ordinal == -1:
        last = date(year, month, days_in_month)
        return last - timedelta(days=(last.weekday() - weekday) % 7)
    first = date(year, month, 1)
    day = 1 + (weekday - first.weekday()) % 7 + 7 * (ordinal - 1)
    return date(year, month, day) if day <= days_in_month else None


def parse_time(value) -> time:
    # YAML 1.1 reads an unquoted 17:00 as the number 1020 (minutes), so accept that too.
    if isinstance(value, int):
        return time(value // 60, value % 60)
    try:
        h, mi = str(value).strip().split(":")
        return time(int(h), int(mi))
    except (ValueError, TypeError):
        raise MeetingConfigError(f"bad time {value!r}: use 24-hour \"HH:MM\", e.g. \"18:30\"")


def _parse_change(v) -> dict:
    if isinstance(v, str) and v.strip().lower() in CANCELLED:
        return {"cancelled": True}
    if isinstance(v, (date, str)) and not isinstance(v, dict):
        return {"date": _to_date(v)}
    if isinstance(v, dict):
        out = dict(v)
        if "date" in out:
            out["date"] = _to_date(out["date"])
        if "start" in out:
            parse_time(out["start"])
        if out.get("end"):
            parse_time(out["end"])
        return out
    raise MeetingConfigError(f"bad change {v!r}: use a date, 'cancelled', or {{start: ..., location: ...}}")


def _to_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip())
    except ValueError:
        raise MeetingConfigError(f"bad date {v!r}: use YYYY-MM-DD")


def _as_list(v) -> list:
    return v if isinstance(v, list) else [v]


def _months(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
