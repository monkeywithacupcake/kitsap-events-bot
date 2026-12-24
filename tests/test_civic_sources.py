from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from bot.sources.base import FetchContext
from bot.sources.bremerton import BremertonSource
from bot.sources.civicclerk import CivicClerkSource
from bot.sources.kitsap_commissioners import KitsapCommissionersSource
from bot.sources.kitsap_hearing_examiner import KitsapHearingExaminerSource, calendar_dates

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 12, 5, 8, tzinfo=TZ)


class Resp:
    def __init__(self, json_data=None, text="", content=b""):
        self._json, self.text, self.content = json_data, text, content

    def raise_for_status(self):
        pass

    def json(self):
        return self._json


class Session:
    def __init__(self, resp):
        self.resp = resp

    def get(self, *a, **kw):
        return self.resp


def ctx(resp):
    return FetchContext(now=NOW, horizon_end=datetime(2027, 3, 5, tzinfo=TZ), tz=TZ,
                        session=Session(resp), cache_dir=Path("/nonexistent"))


# -- CivicClerk -------------------------------------------------------------------

def cc(id, name, start, body="City Council", addr="Council Chambers", city=None):
    return {"id": id, "eventName": name, "startDateTime": start, "categoryName": body, "isPublished": "Published",
            "durationHrs": 0, "durationMin": 0, "eventDescription": "",
            "eventLocation": {"address1": addr, "city": city}}


def po(events):
    src = CivicClerkSource("port_orchard", "portorchardwa", "Port Orchard", "Port Orchard City Hall, 216 Prospect St")
    return src.fetch(ctx(Resp({"value": events})))


def test_civicclerk_local_time_and_title():
    [e] = po([cc(1, "City Council Regular Meeting -2nd Tuesday", "2026-12-08T18:30:00Z")])
    assert e.start_datetime == datetime(2026, 12, 8, 18, 30, tzinfo=TZ)  # "Z" is really local time
    assert e.title == "Port Orchard City Council Regular Meeting"
    assert e.location == "Council Chambers, Port Orchard City Hall, 216 Prospect St"
    assert e.source_url == "https://portorchardwa.portal.civicclerk.com/event/1"
    assert e.category == "civic"


def test_civicclerk_skips_cancelled_and_closed():
    got = po([
        cc(1, "Land Use Committee Meeting, CANCELLED", "2026-12-16T16:45:00Z"),
        cc(2, "Special City Council Meeting - Executive Session", "2026-12-08T17:00:00Z"),
        cc(3, "ETAC - Cancelled", "2026-12-23T16:00:00Z"),
    ])
    assert got == []


def test_civicclerk_merges_duplicates():
    got = po([
        cc(10, "Sewer (SAC)", "2027-01-12T15:00:00Z", body="Utility Committee", addr="SKWRF"),
        cc(11, "Sewer Advisory Committee Meeting", "2027-01-12T15:00:00Z", body="Utility Committee",
           addr="South Kitsap Water Reclamation Facility"),
    ])
    assert len(got) == 1
    assert got[0].title == "Port Orchard Sewer Advisory Committee Meeting"
    assert got[0].location == "South Kitsap Water Reclamation Facility, Port Orchard"


def test_civicclerk_locations():
    zoom, street, hall = po([
        cc(1, "Finance", "2026-12-15T16:30:00Z", body="A", addr="Meeting is being held via Zoom; link to meeting is on the Agenda"),
        cc(2, "Ethics", "2026-12-16T18:30:00Z", body="B", addr="280 Madison Ave N", city="BAINBRIDGE ISLAND"),
        cc(3, "Council", "2026-12-17T18:30:00Z", body="C", addr="City Hall, Council Chambers"),
    ])
    assert zoom.location == "Online (Zoom link on the agenda)"
    assert street.location == "280 Madison Ave N, Bainbridge Island"
    assert hall.location == "Council Chambers, Port Orchard City Hall, 216 Prospect St"


# -- County Commissioners (AgendaSuite) ---------------------------------------------

ROW = """<tr><td>Board</td><td>- 1/2026</td><td>{date}</td><td>{time}</td><td>{kind}</td><td>{room}</td>
<td><a href="/iip/kitsap/meeting/details/{id}">Details</a></td></tr>"""


def test_commissioners_only_public_sessions():
    rows = "".join([
        ROW.format(date="12/07/2026", time="9:00 AM", kind="AM Briefing", room="Port Blakely Conference Room", id=171),
        ROW.format(date="12/07/2026", time="5:30 PM", kind="Regular Business Meeting", room="Commissioners Chambers", id=44),
        ROW.format(date="12/09/2026", time="1:30 PM", kind="Special Meeting", room="Long Lake Community Building", id=194),
    ])
    html = f"<table><tbody>{rows}</tbody></table>"
    got = KitsapCommissionersSource().fetch(ctx(Resp(text=html)))
    assert [(e.event_id, e.title) for e in got] == [
        ("kitsap_commissioners:44", "Kitsap County Commissioners Regular Business Meeting"),
        ("kitsap_commissioners:194", "Kitsap County Commissioners Special Meeting"),
    ]
    assert got[0].start_datetime == datetime(2026, 12, 7, 17, 30, tzinfo=TZ)
    assert got[0].source_url == "https://agendasuite.org/iip/kitsap/meeting/details/44"
    assert got[1].location == "Long Lake Community Building"


def test_commissioners_skips_cancelled():
    row = ROW.format(date="12/07/2026", time="5:30 PM", kind="Regular Business Meeting", room="Commissioners Chambers", id=44)
    html = f"<table><tbody>{row.replace('Details</a>', 'Details</a> ❌')}</tbody></table>"
    assert KitsapCommissionersSource().fetch(ctx(Resp(text=html))) == []


# -- Hearing Examiner -----------------------------------------------------------------

def hearings(*first_cells, reports=""):
    rows = "".join(f"<tr><td>{c}</td><td>{reports}</td><td></td><td></td></tr>" for c in first_cells)
    html = f"<table><tr><td>Hearing Date Agenda</td></tr>{rows}</table>"
    return KitsapHearingExaminerSource().fetch(ctx(Resp(text=html)))


def test_hearing_examiner_regular_hearing():
    one, several, unnamed = hearings(
        '\u200b<a href="/dcd/HEDocs/2026.12.17%20-%20Agenda.pdf">\u200b12/17/2026</a><br/><br/>KEY CLUB - Zoning\n  Variance'
        '<br/><br/>Webinar ID: 813 6786 5080<br/>Passcode: 205440',
        "12/18/2026<br/>Morgan<br/>Kingston Rd Estrada<br/><div>Webinar ID: 1</div>",
        "12/22/2026<br/>Webinar ID: 1<br/>Passcode: 2",
        reports="22-00\u200b530 26-01067")
    assert one.event_id == "kitsap_hearing_examiner:2026-12-17"
    assert one.title == "Kitsap County Hearing Examiner: KEY CLUB - Zoning Variance"
    assert one.start_datetime == datetime(2026, 12, 17, 9, tzinfo=TZ)
    assert one.source_url == "https://www.kitsap.gov/dcd/HEDocs/2026.12.17%20-%20Agenda.pdf"
    assert one.category == "civic"
    assert several.title == unnamed.title == "Kitsap County Hearing Examiner"
    assert "Morgan; Kingston Rd Estrada." in several.description
    assert "22-00530, 26-01067" in unnamed.description


def test_hearing_examiner_appeals_do_not_invite_comment():
    [e] = hearings("12/14/2026*<br/><em>Woodspring Suites SEPA &amp; Admin Appeals<br/></em>(26-00922, &amp; 26-01678)<br/>"
                   "Webinar ID: 1<br/>*The <strong>12/14/2026</strong> Hearing Date will begin at <strong>10:30AM</strong>")
    assert e.category == "civic_appeal"
    assert e.title == "Kitsap County Hearing Examiner: Woodspring Suites SEPA & Admin Appeals"
    assert (e.start_datetime.hour, e.start_datetime.minute) == (10, 30)
    assert "Zoom" in e.location


def test_hearing_examiner_skips_what_you_cannot_attend():
    got = hearings(
        "12/10/2026<br/><strong>CANCELLED</strong>",
        "12/11/2026<br/>24-02908 Appeal of Royal Valley<br/>Withdrawn - Hearing Cancelled",
        "REVISED/CANCELLED 12/14/2026",
        "12/15/2026<br/>*DECISION ONLY",
        "11/19/2026<br/>Long past",
        "12/16/2026 revised<br/>Only 20-01380 has been cancelled",  # the rest still goes ahead
    )
    assert [e.event_id[-10:] for e in got] == ["2026-12-16"]


def test_hearing_examiner_calendar(monkeypatch):
    text = ("2027 Hearing Examiner  Calendar\nJanuary 14, 2027 – 9:00am\nJanuary 28, 2027 – 1:30pm\n"
            "November 11, 2027 - CANCELLED\n*November 18, 2027\n*Dates differ from standard")
    dates = calendar_dates(text, TZ)
    assert [f"{d:%m-%d %H:%M}" for d in dates] == ["01-14 09:00", "01-28 13:30", "11-18 09:00"]

    # The table wins for any date it lists, even a cancelled one; the rest are tentative.
    monkeypatch.setattr(KitsapHearingExaminerSource, "calendar", lambda *a: dates)
    got = hearings("1/14/2027<br/>CANCELLED")
    assert [(e.event_id[-10:], e.tentative) for e in got] == [("2027-01-28", True)]
    [first, second] = hearings("1/14/2027<br/>Morgan")
    assert (first.title, first.tentative) == ("Kitsap County Hearing Examiner: Morgan", False)


def test_hearing_examiner_unreadable_calendar_keeps_the_table():
    got = hearings("12/17/2026<br/>Morgan", '<a href="/x.pdf">2027 Hearing Examiner Meeting Schedule</a>')
    assert len(got) == 1


def test_hearing_examiner_page_change_is_an_error():
    with pytest.raises(ValueError):
        hearings()


# -- Bremerton (CivicPlus iCal) ---------------------------------------------------

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:3718
SUMMARY:City Council Meeting
DTSTART;TZID=America/Los_Angeles:20261216T173000
DTEND;TZID=America/Los_Angeles:20261216T235900
LOCATION:<p>Norm Dicks Government Center</p> - Meeting Chambers
URL:/common/modules/iCalendar/iCalendar.aspx?feed=calendar&catID=14
END:VEVENT
BEGIN:VEVENT
UID:3999
SUMMARY:NO MEETING - City Council Fifth Wednesday
DTSTART;TZID=America/Los_Angeles:20261230T173000
END:VEVENT
END:VCALENDAR
"""


def test_bremerton_feed_cleanup():
    src = BremertonSource()
    src.urls = ["x"]
    [e] = src.fetch(ctx(Resp(content=ICS)))
    assert e.title == "Bremerton City Council Meeting"
    assert e.end_datetime is None                      # 11:59 PM placeholder dropped
    assert e.location == "Norm Dicks Government Center - Meeting Chambers"
    assert e.source_url == "https://www.bremertonwa.gov/Calendar.aspx?EID=3718"
    assert e.category == "civic"


class PagedSession:
    """Mimics CivicClerk: a fixed page size with an @odata.nextLink."""
    def __init__(self, events, page=15):
        self.pages = [events[i:i + page] for i in range(0, len(events), page)] or [[]]

    def get(self, url, params=None, timeout=None):
        i = int(url.rsplit("page=", 1)[1]) if "page=" in url else 0
        data = {"value": self.pages[i]}
        if i + 1 < len(self.pages):
            data["@odata.nextLink"] = f"https://next?page={i + 1}"
        return Resp(data)


def test_civicclerk_follows_pages():
    events = [cc(i, f"Meeting {i}", f"2026-12-{10 + i % 15:02d}T18:00:00Z", body=f"B{i}") for i in range(40)]
    src = CivicClerkSource("port_orchard", "portorchardwa", "Port Orchard", "City Hall")
    c = ctx(None)
    c.session = PagedSession(events)
    assert len(src.fetch(c)) == 40
