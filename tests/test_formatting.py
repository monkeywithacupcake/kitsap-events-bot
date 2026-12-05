import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bot.formatting import MAX_POST_CHARS, build_announcement, build_quote_text, fmt_when
from bot.models import Event

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 12, 4, 8, 0, tzinfo=TZ)


def ev(**kw):
    base = dict(event_id="t:1", title="Holiday Boat Parade", start_datetime=datetime(2026, 12, 12, 17, tzinfo=TZ),
                end_datetime=datetime(2026, 12, 12, 19, tzinfo=TZ), location="City Dock, Bainbridge Island",
                description="Lit-up boats.", source_url="https://example.com")
    base.update(kw)
    return Event(**base)


def test_when_formats():
    assert fmt_when(ev(), TZ, NOW) == "Sat, Dec 12 · 5–7 PM"
    assert fmt_when(ev(end_datetime=datetime(2026, 12, 12, 13, 30, tzinfo=TZ),
                       start_datetime=datetime(2026, 12, 12, 11, tzinfo=TZ)), TZ, NOW) == "Sat, Dec 12 · 11 AM–1:30 PM"
    assert fmt_when(ev(start_datetime=datetime(2027, 1, 2, 17, tzinfo=TZ), end_datetime=None), TZ, NOW) == "Sat, Jan 2, 2027 · 5 PM"
    multi = ev(all_day=True, start_datetime=datetime(2026, 12, 11, tzinfo=TZ), end_datetime=datetime(2026, 12, 14, tzinfo=TZ))
    assert fmt_when(multi, TZ, NOW) == "Fri, Dec 11 – Sun, Dec 13"


def test_announcement_fits_limit():
    long = ev(title="A " * 200, location="Somewhere very long " * 30)
    text = build_announcement(long, TZ, NOW)
    assert len(text) <= MAX_POST_CHARS
    assert "📅 Sat, Dec 12 · 5–7 PM" in text  # date line always survives


def test_announcement_other_dates():
    e = ev()
    e.other_dates = [datetime(2026, 12, d).date() for d in (13, 14, 15, 16, 17)]
    assert "🔁 Also Dec 13, Dec 14, Dec 15 +2 more" in build_announcement(e, TZ, NOW)


def test_quote_skips_phrases_with_missing_placeholders():
    allday = ev(all_day=True, end_datetime=None, start_datetime=datetime(2026, 12, 12, tzinfo=TZ))
    rng = random.Random(0)
    for _ in range(20):
        assert build_quote_text(["Starts at {time}:", "Today!"], allday, TZ, NOW, rng) == "Today!"
    assert build_quote_text(["Starts at {time}:"], ev(), TZ, NOW, rng) == "Starts at 5–7 PM:"
