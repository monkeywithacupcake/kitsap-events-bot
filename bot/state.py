"""posted_events.json: what we've posted, so each stage happens exactly once.

Shape:
{
  "events": {
    "<event_id>": {
      "title", "start_datetime", "end_datetime", "source_url", "series_key",
      "announced": true, "post_uri", "post_cid", "announced_at",
      "bumped_1w": bool,     "bumped_1w_uri"?,     "bumped_1w_skipped"?,
      "bumped_day_of": bool, "bumped_day_of_uri"?, "bumped_day_of_skipped"?
    }
  },
  "series": { "<normalized title>": {"last_announced": "<ISO datetime>"} },
  "last_scheduled_run_date": "YYYY-MM-DD"
}
Only announced events are stored. Events waiting for their turn (the backlog queue)
are simply "in the feed but not in state" and get picked up by a later run.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path


def load_state(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text())
    except FileNotFoundError:
        data = {}
    data.setdefault("events", {})
    data.setdefault("series", {})
    return data


def save_state(state: dict, path: Path) -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".state-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def prune(state: dict, now: datetime, series_cooldown_days: int) -> list:
    """Drop events that have ended and series memories past their cooldown."""
    removed = []
    for eid, rec in list(state["events"].items()):
        if datetime.fromisoformat(rec["end_datetime"]) < now:
            removed.append(eid)
            del state["events"][eid]
    cutoff = now - timedelta(days=series_cooldown_days)
    for key, rec in list(state["series"].items()):
        if datetime.fromisoformat(rec["last_announced"]) < cutoff:
            del state["series"][key]
    return removed
