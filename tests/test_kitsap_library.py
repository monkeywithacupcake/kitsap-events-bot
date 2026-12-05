from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bot.sources.base import FetchContext
from bot.sources.kitsap_library import KitsapLibrarySource

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 12, 5, 8, tzinfo=TZ)

ENTITIES = {
    "locations": {"11": {"name": "Poulsbo", "address": {"number": "700", "street": "NE Lincoln Road", "city": "Poulsbo"}}},
    "places": {"p1": {"name": "Firehouse Theater", "address": {"number": "11171", "street": "NE State Hwy 104", "city": "Kingston"}}},
    "images": {"img1": {"url": "https://example.org/a.jpg"}},
}


def raw(id, title="Sound Bath", start="2026-12-08T17:00", end="2026-12-08T18:30", recurring=False, **defn):
    d = {"title": title, "start": start, "end": end, "description": "<p>Relax &amp; listen.</p>", "branchLocationId": "11"}
    d.update(defn)
    return {"id": id, "isRecurring": recurring, "definition": d}


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, events):
        self.events = events

    def get(self, url, params=None, timeout=None):
        ents = dict(ENTITIES, events={e["id"]: e for e in self.events})
        return FakeResponse({"events": {"items": [e["id"] for e in self.events], "pagination": {"pages": 1}},
                             "entities": ents})


def fetch(events, **kw):
    ctx = FetchContext(now=NOW, horizon_end=datetime(2027, 6, 1, tzinfo=TZ), tz=TZ,
                       session=FakeSession(events), cache_dir=Path("/nonexistent"))
    return KitsapLibrarySource(**kw).fetch(ctx)


def test_basic_event():
    [e] = fetch([raw("a")])
    assert e.event_id == "kitsap_library:a"
    assert e.start_datetime == datetime(2026, 12, 8, 17, tzinfo=TZ)
    assert e.end_datetime == datetime(2026, 12, 8, 18, 30, tzinfo=TZ)
    assert e.location == "Poulsbo Library, 700 NE Lincoln Road, Poulsbo"
    assert e.description == "Relax & listen."
    assert e.source_url == "https://krl.bibliocommons.com/v2/events/a"


def test_filters_and_locations():
    events = [
        raw("rec", recurring=True),
        raw("cancel", isCancelled=True),
        raw("far", start="2028-01-01T10:00", end=None),
        raw("offsite", branchLocationId=None, nonBranchLocationId="p1", featuredImageId="img1"),
        raw("online", isVirtual=True),
    ]
    got = {e.event_id.split(":")[1]: e for e in fetch(events)}
    assert set(got) == {"offsite", "online"}
    assert got["offsite"].location == "Firehouse Theater, 11171 NE State Hwy 104, Kingston"
    assert got["offsite"].image_url == "https://example.org/a.jpg"
    assert got["online"].location == "Online"


def test_include_recurring():
    assert len(fetch([raw("rec", recurring=True)], include_recurring=True)) == 1
