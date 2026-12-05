from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from bot.sources.visit_kitsap import parse_date_text

TZ = ZoneInfo("America/Los_Angeles")


def hm(dt):
    return dt.strftime("%H:%M") if dt else None


@pytest.mark.parametrize("text,start,end,all_day,time_text", [
    ("December 12, 2026 | 5:00 pm to 7:00pm", "17:00", "19:00", False, None),
    ("December 18, 2026 | 6:00 pm", "18:00", None, False, None),
    ("December 11, 2026 | 5:30pm-7:30pm", "17:30", "19:30", False, None),
    ("December 5, 2026 | 4:30 to 6:30 pm", "16:30", "18:30", False, None),
    ("November 12, 2026 | 6pm-8:30pm", "18:00", "20:30", False, None),
    ("December 5, 2026 | 10:00 AM to 11:30 AM", "10:00", "11:30", False, None),
    ("December 5, 2026 | 3:00 PM & 7:30 PM", "15:00", None, False, "3 PM & 7:30 PM"),
    ("November 28, 2026 | 9:30 AM to 4:15 pm", "09:30", "16:15", False, None),
    # data-entry slip: "10:00 PM to 5:00 PM" almost certainly meant 10 AM
    ("November 14, 2026 | 10:00 PM to 5:00 PM", "10:00", "17:00", False, None),
    ("June 1, 2027 | 11 - 1 pm", "11:00", "13:00", False, None),
    ("June 1, 2027 | 7:00 PM start", "19:00", None, False, None),
    ("June 1, 2027 | noon to 2pm", "12:00", "14:00", False, None),
    ("February 26, 2027", "00:00", None, True, None),
])
def test_parse_single_day(text, start, end, all_day, time_text):
    s, e, ad, tt = parse_date_text(text, TZ)
    assert (hm(s), hm(e), ad, tt) == (start, end, all_day, time_text)


def test_parse_date_range():
    s, e, ad, _ = parse_date_text("December 5-7, 2026 | 10am-4pm", TZ)
    assert ad and s.day == 5 and e.day == 8  # exclusive end


def test_parse_garbage():
    assert parse_date_text("TBD", TZ) is None
