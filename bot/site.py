"""Builds the data file for the public meetings website (site/).

    python -m bot.site --out site/data/meetings.json [--previous old.json]

Uses the same sources as the Bluesky bot, limited to the ones marked
`public_meetings`, so a fix to meetings.yaml or a source corrects both. It never
posts anything and never touches posted_events.json.

If a source is down, its meetings are carried over from --previous (the copy that's
currently published) and the page tells visitors that part may be out of date.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

import yaml

from bot.main import ROOT, fetch_all, gh_annotate
from bot.models import Event
from bot.scheduler import Settings
from bot.sources import SOURCES
from bot.sources.base import FetchContext, make_session

log = logging.getLogger("bot.site")


def window(today: date, months_ahead: int) -> Tuple[date, date]:
    """First day of this month, and last day of the month `months_ahead` later."""
    y, m = divmod(today.year * 12 + today.month - 1 + months_ahead + 1, 12)
    return today.replace(day=1), date(y, m + 1, 1) - timedelta(days=1)


def to_row(e: Event, group: str, tz) -> dict:
    """One meeting as the page needs it. Times are local, so browsers never convert them."""
    start = e.start_datetime.astimezone(tz)
    end = e.end_datetime.astimezone(tz) if e.end_datetime else None
    if end and end.date() != start.date():
        end = None
    return {
        "id": e.event_id,
        "source": e.source,
        "group": e.group or group,
        "title": e.title,
        "date": start.date().isoformat(),
        "start": None if e.all_day else f"{start:%H:%M}",
        "end": f"{end:%H:%M}" if end and not e.all_day else None,
        # Some feeds use "-" for "no location".
        "location": e.location if re.search(r"\w", e.location or "") else "",
        "description": e.description,
        "url": e.source_url,
        # Dates from meetings.yaml follow the group's usual pattern; nobody has posted them.
        # Tentative ones are on a yearly calendar but have no agenda yet.
        "expected": e.source == "meetings" or e.tentative,
    }


def build(events: List[Event], failed: Set[str], previous: Optional[dict], sources, now: datetime,
          months_ahead: int, settings: Settings) -> dict:
    tz = now.tzinfo
    first, last = window(now.date(), months_ahead)
    groups = {s.name: s.group for s in sources}
    rows = [to_row(e, groups[e.source], tz) for e in events]
    previous = previous or {}
    carried = [r for r in previous.get("meetings", []) if r["source"] in failed]
    rows += carried

    seen, meetings = set(), []
    for r in sorted(rows, key=lambda r: (r["date"], r["start"] or "", r["group"], r["title"])):
        key = (r["title"].lower(), r["date"], r["start"])
        if not first.isoformat() <= r["date"] <= last.isoformat() or key in seen:
            continue
        word = settings.blocked_match(r["title"], r["description"])
        if word:
            log.info("Blocked (%r): %s [%s]", word, r["title"], r["id"])
            continue
        seen.add(key)
        meetings.append(r)

    # Every group gets a filter, even with nothing scheduled: "none posted yet" is
    # worth knowing. Order: sources first, then groups that exist only in meetings.yaml.
    names = list(dict.fromkeys(s.group for s in sources if s.name != "meetings"))  # sources can share a group
    names += sorted({r["group"] for r in meetings} - set(names))
    # When each failed source was last read successfully (None = never).
    old_stale = previous.get("stale", {})
    stale = {}
    for name in sorted(failed):
        label = ", ".join(sorted({r["group"] for r in carried if r["source"] == name})) or groups[name]
        stale[name] = {"label": label,
                       "as_of": old_stale.get(name, {}).get("as_of") or (previous.get("updated") if carried else None)}
    return {
        "updated": now.isoformat(timespec="minutes"),
        "first": first.isoformat(),
        "last": last.isoformat(),
        "groups": names,
        "stale": stale,
        "meetings": meetings,
    }


def read_previous(path: Optional[str]) -> Optional[dict]:
    """The published copy, or None if there isn't a usable one (e.g. the first deploy)."""
    try:
        data = json.loads(Path(path).read_text()) if path else None
        return data if isinstance(data, dict) and isinstance(data.get("meetings"), list) else None
    except (OSError, ValueError) as e:
        log.warning("No usable previous data: %s", e)
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the public meetings website's data file")
    ap.add_argument("--out", default=str(ROOT / "site/data/meetings.json"))
    ap.add_argument("--previous", help="currently published meetings.json, used for sources that fail")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    cfg = yaml.safe_load(Path(args.config).read_text())
    now = datetime.now(ZoneInfo(cfg.get("timezone", "America/Los_Angeles")))
    months_ahead = cfg.get("site_months_ahead", 4)
    settings = Settings(blocked_words=[str(w) for w in (cfg.get("blocked_words") or [])])
    sources = [s for s in SOURCES if s.public_meetings]

    # Sources return meetings from about ctx.now onward; starting at the 1st fills in
    # the part of this month that has already passed.
    first, last = window(now.date(), months_ahead)
    ctx = FetchContext(now=datetime.combine(first, time(0), tzinfo=now.tzinfo),
                       horizon_end=datetime.combine(last, time(23, 59), tzinfo=now.tzinfo),
                       tz=now.tzinfo, session=make_session(), cache_dir=ROOT / "data")
    events, failed = fetch_all(ctx, sources=sources)
    if not {s.name for s in sources} - failed - {"meetings"}:
        # Exiting with an error stops the deploy, so the published page stays as it is.
        gh_annotate("error", "Every online meeting source failed; website not updated")
        return 1

    data = build(events, failed, read_previous(args.previous), sources, now, months_ahead, settings)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    log.info("Wrote %d meetings (%s to %s) to %s", len(data["meetings"]), data["first"], data["last"], out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
