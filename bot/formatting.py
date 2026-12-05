"""Builds post text. Every post is kept within Bluesky's 300-character limit."""
from __future__ import annotations

import random
import re
from datetime import datetime, timedelta
from typing import List, Optional

from bot.models import Event

MAX_POST_CHARS = 300  # Bluesky counts graphemes; code points are never fewer, so len() is safe.
MAX_CARD_DESC = 280


def fmt_clock(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    ap = "AM" if dt.hour < 12 else "PM"
    return f"{h} {ap}" if dt.minute == 0 else f"{h}:{dt.minute:02d} {ap}"


def fmt_day(dt: datetime, today_year: int) -> str:
    s = f"{dt:%a}, {dt:%b} {dt.day}"
    return s if dt.year == today_year else f"{s}, {dt.year}"


def fmt_time(event: Event, tz) -> str:
    """Time portion only, e.g. "5–7 PM". Empty for all-day events."""
    if event.time_text:
        return event.time_text
    if event.all_day:
        return ""
    s = event.start_datetime.astimezone(tz)
    e = event.end_datetime.astimezone(tz) if event.end_datetime else None
    if not e or e.date() != s.date():
        return fmt_clock(s)
    if (s.hour < 12) == (e.hour < 12):  # same AM/PM: "5–7 PM"
        return f"{fmt_clock(s).rsplit(' ', 1)[0]}–{fmt_clock(e)}"
    return f"{fmt_clock(s)}–{fmt_clock(e)}"


def fmt_when(event: Event, tz, now: datetime) -> str:
    s = event.start_datetime.astimezone(tz)
    year = now.astimezone(tz).year
    day = fmt_day(s, year)
    if event.all_day and event.end_datetime:
        last = (event.end_datetime.astimezone(tz) - timedelta(seconds=1)).date()
        if last > s.date():
            end_dt = datetime.combine(last, s.time(), tzinfo=tz)
            day = f"{day} – {fmt_day(end_dt, year)}"
    t = fmt_time(event, tz)
    return f"{day} · {t}" if t else day


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: max(limit - 1, 0)].rstrip()
    sp = cut.rfind(" ")
    if sp > limit * 0.6:
        cut = cut[:sp].rstrip(" ,;:-–")
    return cut + "…"


def fmt_other_dates(event: Event, tz) -> Optional[str]:
    if not event.other_dates:
        return None
    dates = sorted(event.other_dates)
    shown = [f"{d:%b} {d.day}" for d in dates[:3]]
    more = len(dates) - len(shown)
    return "Also " + ", ".join(shown) + (f" +{more} more" if more else "")


def build_announcement(event: Event, tz, now: datetime, label: str = "", extra_line: str = "") -> str:
    """label goes above the title (e.g. "🏛️ PUBLIC MEETING"); extra_line goes last
    (e.g. "🗣️ Open to all · public comment welcome"). Both come from config.yaml categories."""
    when = "📅 " + fmt_when(event, tz, now)
    loc = ("📍 " + event.location) if event.location else ""
    extra = fmt_other_dates(event, tz)
    extra = ("🔁 " + extra) if extra else ""

    def assemble(title, loc_line):
        lines = [label, title] if label else [title]
        lines += ["", when]
        if loc_line:
            lines.append(loc_line)
        if extra:
            lines.append(extra)
        if extra_line:
            lines.append(extra_line)
        return "\n".join(lines)

    title = event.title.strip()
    text = assemble(title, loc)
    if len(text) <= MAX_POST_CHARS:
        return text
    # Too long: shorten the location first (keep at least ~60 chars), then the title.
    overflow = len(text) - MAX_POST_CHARS
    if loc and len(loc) > 60:
        loc = _truncate(loc, max(60, len(loc) - overflow))
        text = assemble(title, loc)
    if len(text) > MAX_POST_CHARS:
        title = _truncate(title, len(title) - (len(text) - MAX_POST_CHARS))
        text = assemble(title, loc)
    return text[:MAX_POST_CHARS]


def card_description(event: Event) -> str:
    return _truncate(event.description or event.location or "", MAX_CARD_DESC)


_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def build_quote_text(phrases: List[str], event: Event, tz, now: datetime, rng: random.Random) -> str:
    values = {
        "title": event.title,
        "date": fmt_day(event.start_datetime.astimezone(tz), now.astimezone(tz).year),
        "time": fmt_time(event, tz),
        "location": event.location,
    }
    # Only use phrases whose placeholders all have values (e.g. no "{time}" for all-day events).
    usable = [p for p in phrases if all(values.get(k) for k in _PLACEHOLDER.findall(p))]
    phrase = rng.choice(usable or ["Reminder:"])
    text = _PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), m.group(0))), phrase)
    return _truncate(text, MAX_POST_CHARS)
