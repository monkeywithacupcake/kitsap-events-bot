from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from bot.models import Event
from bot.scheduler import Settings
from bot.site import build, read_previous, window
from bot.sources import SOURCES

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 12, 23, 8, tzinfo=TZ)
ROOT = Path(__file__).resolve().parent.parent
CIVIC = [s for s in SOURCES if s.public_meetings]


def ev(id="bremerton:1", title="Council", start=datetime(2027, 1, 6, 17, 30, tzinfo=TZ), source="bremerton", **kw):
    args = dict(event_id=id, title=title, start_datetime=start, end_datetime=None, location="Hall",
                description="", source_url="https://x", source=source, category="civic")
    args.update(kw)
    return Event(**args)


def run(events, failed=(), previous=None, blocked=()):
    return build(events, set(failed), previous, CIVIC, NOW, 4, Settings(blocked_words=list(blocked)))


def test_window_crosses_year():
    assert window(date(2026, 12, 23), 4) == (date(2026, 12, 1), date(2027, 4, 30))
    assert window(date(2027, 1, 31), 0) == (date(2027, 1, 1), date(2027, 1, 31))
    assert window(date(2027, 8, 5), 4) == (date(2027, 8, 1), date(2027, 12, 31))


def test_only_public_meeting_sources():
    assert {s.name for s in CIVIC} == {"kitsap_commissioners", "kitsap_hearing_examiner", "bainbridge", "port_orchard", "bremerton", "meetings"}
    assert all(s.group for s in CIVIC)


def test_every_hand_entered_meeting_has_a_group():
    assert all(m.get("group") for m in yaml.safe_load((ROOT / "meetings.yaml").read_text())["meetings"])


def test_rows_window_duplicates_and_blocked_words():
    start = datetime(2027, 1, 6, 17, 30, tzinfo=TZ)
    data = run([
        ev(end_datetime=start + timedelta(hours=1), location="-"),
        ev("bremerton:2"),                                          # same title, same time
        ev("bremerton:3", start=start + timedelta(hours=2)),        # same day, later: a separate meeting
        ev("bremerton:4", start=datetime(2027, 5, 1, 9, tzinfo=TZ)),  # past the window
        ev("bremerton:5", title="Gun Show Committee"),
        ev("bremerton:6", title="Planned", tentative=True),
        ev("meetings:x:2027-01-07", title="CKCC", source="meetings", group="Community councils"),
    ], blocked=["gun show"])
    rows = {r["id"]: r for r in data["meetings"]}
    assert set(rows) == {"bremerton:1", "bremerton:3", "bremerton:6", "meetings:x:2027-01-07"}
    one = rows["bremerton:1"]
    assert (one["date"], one["start"], one["end"], one["location"]) == ("2027-01-06", "17:30", "18:30", "")
    assert one["group"] == "Bremerton" and not one["expected"]
    assert rows["meetings:x:2027-01-07"]["expected"] and rows["bremerton:6"]["expected"]
    assert data["groups"] == ["Kitsap County", "Bainbridge Island", "Port Orchard", "Bremerton", "Community councils"]


def test_failed_source_keeps_published_meetings():
    first = run([ev()])
    first["updated"] = "2026-12-20T08:00-08:00"
    second = run([], failed=["bremerton"], previous=first)
    assert [r["id"] for r in second["meetings"]] == ["bremerton:1"]
    assert second["stale"] == {"bremerton": {"label": "Bremerton", "as_of": "2026-12-20T08:00-08:00"}}
    # Still down the next day: the date it was last read must not creep forward.
    third = run([], failed=["bremerton"], previous=second)
    assert third["stale"]["bremerton"]["as_of"] == "2026-12-20T08:00-08:00"
    # Back up: cancelled meetings go away along with the warning.
    fourth = run([], previous=third)
    assert fourth["meetings"] == [] and fourth["stale"] == {}


def test_failed_source_with_nothing_published():
    assert run([], failed=["bremerton"])["stale"]["bremerton"]["as_of"] is None


def test_read_previous_tolerates_bad_files(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("<html>404</html>")
    assert read_previous(None) is None
    assert read_previous(str(bad)) is None
    assert read_previous(str(tmp_path / "missing.json")) is None
