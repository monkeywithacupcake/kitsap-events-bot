from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from bot.sources.meetings import MeetingConfigError, load_meetings, nth_weekday, occurrences, validate

TZ = ZoneInfo("America/Los_Angeles")
ROOT = Path(__file__).resolve().parent.parent


def meeting(**kw):
    m = {"id": "ckcc", "name": "Council", "schedule": "first wednesday", "skip_months": [7],
         "start": "17:00", "end": "18:30", "location": "Hall", "url": "https://x", "description": "Open."}
    m.update(kw)
    return m


def dates(m, start=date(2027, 1, 1), end=date(2027, 12, 31)):
    return [(e.event_id.rsplit(":", 1)[1], e.start_datetime.strftime("%Y-%m-%d %H:%M")) for e in occurrences(m, start, end, TZ)]


def test_nth_weekday():
    assert nth_weekday(2027, 1, 1, 2) == date(2027, 1, 6)     # first Wednesday
    assert nth_weekday(2026, 12, -1, 3) == date(2026, 12, 31)  # last Thursday
    assert nth_weekday(2027, 2, 4, 0) == date(2027, 2, 22)     # fourth Monday
    assert nth_weekday(2027, 2, 5, 2) is None                  # no fifth Wednesday in Feb 2027


def test_rule_skip_months_and_times():
    got = dates(meeting())
    assert len(got) == 11 and not any("-07-" in d for _, d in got)
    assert got[0] == ("2027-01-06", "2027-01-06 17:00")


def test_changes_moved_cancelled_and_overridden():
    m = meeting(changes={date(2027, 1, 6): date(2027, 1, 13), "2027-02-03": "cancelled",
                         "2027-03-03": {"start": "18:00", "location": "Library"}},
                extra_dates=["2027-02-24"])
    got = dict(dates(m, end=date(2027, 3, 31)))
    assert got["2027-01-06"] == "2027-01-13 17:00"   # moved, but keeps its original ID
    assert "2027-02-03" not in got
    assert got["2027-02-24"] == "2027-02-24 17:00"
    assert got["2027-03-03"] == "2027-03-03 18:00"
    [march] = [e for e in occurrences(m, date(2027, 3, 1), date(2027, 3, 31), TZ) if e.start_datetime.month == 3 and e.start_datetime.day == 3]
    assert march.location == "Library" and march.category == "civic"


def test_twice_monthly_and_unquoted_time():
    m = meeting(schedule=["first tuesday", "third tuesday"], start=510, end=None)  # YAML reads 8:30 as 510
    got = dates(m, end=date(2027, 1, 31))
    assert got == [("2027-01-05", "2027-01-05 08:30"), ("2027-01-19", "2027-01-19 08:30")]


@pytest.mark.parametrize("bad", [
    {"schedule": "1st wednesday"}, {"schedule": "first wed"}, {"start": "5pm"},
    {"changes": {"2027-13-01": "cancelled"}}, {"url": ""},
])
def test_validation_errors(bad):
    with pytest.raises(MeetingConfigError):
        validate(meeting(**bad))


def test_real_meetings_file_is_valid():
    """Catches typos in meetings.yaml before they reach GitHub."""
    for m in load_meetings(ROOT / "meetings.yaml"):
        validate(m)
