"""Decides what to post this run. Pure logic with no network access, so it's easy to test."""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional, Set

from bot.models import Event

log = logging.getLogger(__name__)

ANNOUNCE, BUMP_1W, BUMP_DAY_OF = "announce", "bump_1w", "bump_day_of"

#: A day-of reminder for a timed event that has already started is only sent if at
#: least this much of it is left (e.g. a festival running until evening). All-day
#: events always get theirs.
DAY_OF_MIN_REMAINING = timedelta(hours=2)


@dataclass
class CategoryRule:
    #: Lower goes first when the daily cap is hit.
    priority: int = 1
    #: Don't announce until the event is at most this many days away (None = as soon as found).
    announce_days_before: Optional[int] = None
    #: Group same-title events into one announcement with "Also ..." and a cooldown.
    group_recurring: bool = True
    #: Quote-post a reminder one week before (False = announcement + day-of only).
    week_out_reminder: bool = True


@dataclass
class Settings:
    horizon_days: int = 180
    max_actions: int = 8
    max_announcements: int = 5
    series_cooldown_days: int = 30
    categories: Dict[str, CategoryRule] = field(default_factory=dict)
    #: Source names that post no new announcements. Their already-announced
    #: events still get reminders, and their queue resumes when unmuted.
    muted_sources: Set[str] = field(default_factory=set)
    #: Words/phrases that block an event (whole words, any case, plural "s" allowed),
    #: checked against the title and description.
    blocked_words: List[str] = field(default_factory=list)

    def blocked_match(self, *texts: str) -> Optional[str]:
        """Return the first blocked word found in the texts, or None."""
        for w in self.blocked_words:
            if w and re.search(r"\b" + re.escape(w.strip()) + r"s?\b", " ".join(t or "" for t in texts), re.I):
                return w
        return None

    def rule(self, category: Optional[str]) -> CategoryRule:
        return self.categories.get(category or "community", CategoryRule())


@dataclass
class Action:
    kind: str
    event: Event
    days_until: int

    def describe(self) -> str:
        return f"{self.kind:<12} {self.event.start_datetime:%Y-%m-%d %H:%M}  {self.event.title}  [{self.event.event_id}]"


@dataclass
class Plan:
    actions: List[Action]
    deferred: List[Action]


def record_to_event(eid: str, rec: dict) -> Event:
    """Rebuild an Event from state, used when its source failed to load this run."""
    return Event(
        event_id=eid,
        title=rec["title"],
        start_datetime=datetime.fromisoformat(rec["start_datetime"]),
        end_datetime=datetime.fromisoformat(rec["end_datetime"]),
        location=rec.get("location", ""),
        description="",
        source_url=rec.get("source_url", ""),
        all_day=rec.get("all_day", False),
        time_text=rec.get("time_text"),
        category=rec.get("category", "community"),
    )


def dedupe(events: Iterable[Event], state: dict, tz) -> List[Event]:
    """Drop the same event listed by two sources (same title, same day).

    Events we've already announced win; otherwise the earlier source in SOURCES wins.
    """
    events = sorted(events, key=lambda e: e.event_id not in state["events"])  # stable sort
    seen, out = set(), []
    for e in events:
        key = (e.series_key, e.local_start_date(tz))
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


def worth_day_of_reminder(ev: Event, now: datetime) -> bool:
    """Skip "this is today!" once a timed event is under way with little time left.

    Events with no listed end time are skipped once they start, since their end is a guess.
    """
    if ev.all_day or now < ev.start_datetime:
        return True
    return ev.end_datetime is not None and ev.end_datetime - now >= DAY_OF_MIN_REMAINING


def plan_run(events: List[Event], state: dict, now: datetime, settings: Settings,
             failed_sources: Optional[Set[str]] = None) -> Plan:
    failed_sources = failed_sources or set()
    tz = now.tzinfo
    today = now.date()
    horizon_end = today + timedelta(days=settings.horizon_days)

    def days_until(e: Event) -> int:
        return (e.local_start_date(tz) - today).days

    # Unconfirmed dates are for the website only.
    events = [e for e in events if not e.tentative]
    # Muted sources' new events are dropped before de-duplication, so a muted copy
    # can never hide an unmuted source's listing of the same event.
    events = [e for e in events
              if e.event_id.split(":", 1)[0] not in settings.muted_sources or e.event_id in state["events"]]
    # Blocked words drop the event entirely, including reminders for ones already posted.
    kept = []
    for e in events:
        word = settings.blocked_match(e.title, e.description)
        if word:
            log.info("Blocked (%r): %s [%s]", word, e.title, e.event_id)
        else:
            kept.append(e)
    events = kept
    live = dedupe([e for e in events if e.effective_end > now], state, tz)
    by_id = {e.event_id: e for e in live}
    candidates: List[Action] = []

    # Reminders for events already announced.
    for eid, rec in state["events"].items():
        ev = by_id.get(eid)
        if ev is None:
            if eid.split(":", 1)[0] not in failed_sources:
                continue  # no longer listed (probably cancelled), so don't remind people about it
            ev = record_to_event(eid, rec)
            if ev.effective_end <= now or settings.blocked_match(ev.title):
                continue
        d = days_until(ev)
        if not rec.get("bumped_day_of") and d == 0:
            if worth_day_of_reminder(ev, now):
                candidates.append(Action(BUMP_DAY_OF, ev, d))
        elif not rec.get("bumped_1w") and 6 <= d <= 7 and settings.rule(ev.category).week_out_reminder:
            candidates.append(Action(BUMP_1W, ev, d))

    # New announcements. Grouped categories: one per series (same title), skipping
    # series announced recently. Ungrouped categories (meetings): every occurrence.
    blocked = {rec.get("series_key") for rec in state["events"].values()
               if settings.rule(rec.get("category")).group_recurring}
    cooldown_cutoff = now - timedelta(days=settings.series_cooldown_days)
    blocked |= {k for k, v in state["series"].items()
                if datetime.fromisoformat(v["last_announced"]) > cooldown_cutoff}

    def announceable(e: Event) -> bool:
        if e.local_start_date(tz) > horizon_end:
            return False
        lead = settings.rule(e.category).announce_days_before
        if lead is not None and days_until(e) > lead:
            return False
        # Timed events must not have started yet; all-day events can be announced while under way.
        return e.all_day or e.start_datetime > now

    groups = defaultdict(list)
    for e in live:
        if e.event_id in state["events"]:
            continue
        if not settings.rule(e.category).group_recurring:
            if announceable(e):
                candidates.append(Action(ANNOUNCE, e, days_until(e)))
        elif e.series_key not in blocked:
            groups[e.series_key].append(e)

    for key, members in groups.items():
        members.sort(key=lambda e: e.start_datetime)
        in_window = [m for m in members if m.local_start_date(tz) <= horizon_end]
        rep = next((m for m in in_window if announceable(m)), None)
        if rep is None:
            continue
        rep_day = rep.local_start_date(tz)
        rep.other_dates = sorted({m.local_start_date(tz) for m in in_window if m.local_start_date(tz) > rep_day})
        candidates.append(Action(ANNOUNCE, rep, days_until(rep)))

    # Category priority first (public meetings ahead of everything else), then the
    # most time-sensitive: day-of reminders, then events happening within a week that
    # nobody has heard about yet, then week-out reminders, then everything else
    # soonest first (that's the backlog queue).
    def priority(a: Action):
        if a.kind == BUMP_DAY_OF:
            tier = 0
        elif a.kind == ANNOUNCE and a.days_until <= 7:
            tier = 1
        elif a.kind == BUMP_1W:
            tier = 2
        else:
            tier = 3
        return (settings.rule(a.event.category).priority, tier, a.event.start_datetime, a.event.event_id)

    candidates.sort(key=priority)
    chosen, deferred, n_announce = [], [], 0
    for a in candidates:
        if len(chosen) >= settings.max_actions or (a.kind == ANNOUNCE and n_announce >= settings.max_announcements):
            deferred.append(a)
            continue
        chosen.append(a)
        n_announce += a.kind == ANNOUNCE
    return Plan(chosen, deferred)


def new_record(event: Event, days_until: int, post_uri: str, post_cid: str, now: datetime) -> dict:
    rec = {
        "title": event.title,
        "start_datetime": event.start_datetime.isoformat(),
        "end_datetime": event.effective_end.isoformat(),
        "all_day": event.all_day,
        "time_text": event.time_text,
        "location": event.location,
        "source_url": event.source_url,
        "series_key": event.series_key,
        "category": event.category,
        "announced": True,
        "announced_at": now.isoformat(),
        "post_uri": post_uri,
        "post_cid": post_cid,
        "bumped_1w": False,
        "bumped_day_of": False,
    }
    # Found late: the announcement itself serves as the reminder, so don't double-post.
    if days_until <= 7:
        rec["bumped_1w"] = True
        rec["bumped_1w_skipped"] = True
    if days_until <= 0:
        rec["bumped_day_of"] = True
        rec["bumped_day_of_skipped"] = True
    return rec


def record_announcement(state: dict, action: Action, post_uri: str, post_cid: str, now: datetime,
                        settings: Settings) -> None:
    ev = action.event
    state["events"][ev.event_id] = new_record(ev, action.days_until, post_uri, post_cid, now)
    if settings.rule(ev.category).group_recurring:
        state["series"][ev.series_key] = {"last_announced": now.isoformat()}


def refresh_records(state: dict, events: List[Event]) -> None:
    """Keep stored times/titles current if a source edits an event after we announced it."""
    by_id = {e.event_id: e for e in events}
    for eid, rec in state["events"].items():
        e = by_id.get(eid)
        if e:
            rec.update({
                "title": e.title,
                "start_datetime": e.start_datetime.isoformat(),
                "end_datetime": e.effective_end.isoformat(),
                "all_day": e.all_day,
                "time_text": e.time_text,
                "location": e.location,
                "category": e.category,
            })
