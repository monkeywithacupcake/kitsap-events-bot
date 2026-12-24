"""Simulates the bot day by day to check the full announce → 1-week → day-of lifecycle."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bot.models import Event
from bot.scheduler import (ANNOUNCE, BUMP_1W, BUMP_DAY_OF, CategoryRule, Settings, new_record, plan_run,
                           record_announcement)
from bot.state import prune

TZ = ZoneInfo("America/Los_Angeles")
START = datetime(2026, 12, 1, 8, 0, tzinfo=TZ)
CIVIC = {"civic": CategoryRule(priority=0, announce_days_before=7, group_recurring=False)}


def ev(eid, title, days, hour=18, all_day=False, category="community"):
    start = (START + timedelta(days=days)).replace(hour=0 if all_day else hour)
    return Event(event_id=eid, title=title, start_datetime=start, end_datetime=None, location="Here",
                 description="", source_url="https://x", all_day=all_day, category=category)


def run(events, state, now, settings=None, failed=None):
    """One daily run: prune, plan, and pretend to post everything planned."""
    settings = settings or Settings()
    prune(state, now, settings.series_cooldown_days)
    plan = plan_run(events, state, now, settings, failed)
    for a in plan.actions:
        if a.kind == ANNOUNCE:
            record_announcement(state, a, "at://p", "cid", now, settings)
        else:
            state["events"][a.event.event_id]["bumped_1w" if a.kind == BUMP_1W else "bumped_day_of"] = True
    return plan


def simulate(events, days, settings=None):
    state = {"events": {}, "series": {}}
    log = []
    for d in range(days):
        now = START + timedelta(days=d)
        plan = run(events, state, now, settings)
        log += [(d, a.kind, a.event.event_id) for a in plan.actions]
    return log, state


def test_full_lifecycle():
    log, state = simulate([ev("s:1", "Parade", days=20)], 25)
    assert log == [(0, ANNOUNCE, "s:1"), (13, BUMP_1W, "s:1"), (20, BUMP_DAY_OF, "s:1")]
    assert state["events"] == {}  # pruned after it ended


def test_late_discovery_skips_week_reminder():
    log, _ = simulate([ev("s:1", "Pop-up", days=3)], 5)
    assert log == [(0, ANNOUNCE, "s:1"), (3, BUMP_DAY_OF, "s:1")]


def test_discovered_same_day_posts_once():
    log, _ = simulate([ev("s:1", "Tonight", days=0)], 2)
    assert log == [(0, ANNOUNCE, "s:1")]


def test_beyond_horizon_waits():
    log, _ = simulate([ev("s:1", "Far", days=200)], 30)
    assert log == [(20, ANNOUNCE, "s:1")]  # announced once it's within 180 days


def test_backlog_is_capped_and_drains_soonest_first():
    events = [ev(f"s:{i}", f"Event {i}", days=30 + i) for i in range(20)]
    log, _ = simulate(events, 5, Settings(max_actions=8, max_announcements=5))
    per_day = {}
    for d, kind, _ in log:
        per_day[d] = per_day.get(d, 0) + 1
    assert all(n <= 5 for n in per_day.values())
    assert [e for _, _, e in log[:5]] == [f"s:{i}" for i in range(5)]
    assert len(log) == 20


def test_total_cap_and_priority():
    # 3 events today already announced need day-of reminders; 10 new events to announce.
    state = {"events": {}, "series": {}}
    today = [ev(f"t:{i}", f"Today {i}", days=0) for i in range(3)]
    for e in today:
        state["events"][e.event_id] = new_record(e, 10, "at://p", "cid", START - timedelta(days=10))
    new = [ev(f"n:{i}", f"New {i}", days=30 + i) for i in range(10)]
    plan = plan_run(today + new, state, START, Settings(max_actions=6, max_announcements=5))
    kinds = [a.kind for a in plan.actions]
    assert kinds == [BUMP_DAY_OF] * 3 + [ANNOUNCE] * 3
    assert len(plan.deferred) == 7


def test_series_collapsed_and_cooldown():
    nightly = [ev(f"s:{i}", "Holiday Lights", days=10 + i) for i in range(40)]
    log, _ = simulate(nightly, 50, Settings(series_cooldown_days=30))
    announces = [(d, e) for d, k, e in log if k == ANNOUNCE]
    assert announces[0] == (0, "s:0")
    assert len(announces) == 2  # once at start, once more after the 30-day cooldown


def test_cross_source_duplicates():
    a = ev("parks:1", "Polar Bear Plunge", days=20, hour=10)
    b = ev("vk:9", "Polar Bear Plunge!", days=20, hour=11)
    log, _ = simulate([a, b], 1)
    assert log == [(0, ANNOUNCE, "parks:1")]


def test_cancelled_event_not_reminded_but_kept_if_source_down():
    e = ev("s:1", "Concert", days=10)
    state = {"events": {}, "series": {}}
    run([e], state, START)
    on_day_3 = START + timedelta(days=3)  # 7 days before
    assert run([], state, on_day_3).actions == []  # vanished from a working source: no reminder
    state["events"]["s:1"]["bumped_1w"] = False
    plan = run([], state, on_day_3, failed={"s"})  # source down: trust what we stored
    assert [a.kind for a in plan.actions] == [BUMP_1W]


def test_started_events_not_announced():
    now = START.replace(hour=19)
    timed = ev("s:1", "Started", days=0, hour=18)
    allday = ev("s:2", "Fair", days=0, all_day=True)
    plan = plan_run([timed, allday], {"events": {}, "series": {}}, now, Settings())
    assert [a.event.event_id for a in plan.actions] == ["s:2"]


# -- categories ---------------------------------------------------------------

def test_meetings_announced_a_week_ahead_then_day_of():
    meetings = [ev(f"m:{d}", "Community Council", days=d, category="civic") for d in (14, 42)]
    log, _ = simulate(meetings, 45, Settings(categories=CIVIC))
    assert log == [(7, ANNOUNCE, "m:14"), (14, BUMP_DAY_OF, "m:14"),
                   (35, ANNOUNCE, "m:42"), (42, BUMP_DAY_OF, "m:42")]


def test_meetings_not_grouped_even_twice_a_month():
    board = [ev(f"b:{d}", "Transit Board", days=d, category="civic") for d in (3, 17)]
    log, state = simulate(board, 18, Settings(categories=CIVIC))
    assert [e for _, k, e in log if k == ANNOUNCE] == ["b:3", "b:17"]
    assert state["series"] == {}  # no cooldown memory for ungrouped categories


def test_meetings_go_first_under_the_cap():
    fun = [ev(f"f:{i}", f"Fun {i}", days=1) for i in range(5)]
    meeting = ev("m:1", "Council", days=5, category="civic")
    plan = plan_run(fun + [meeting], {"events": {}, "series": {}}, START,
                    Settings(max_actions=3, max_announcements=3, categories=CIVIC))
    assert [a.event.event_id for a in plan.actions] == ["m:1", "f:0", "f:1"]


# -- muting -------------------------------------------------------------------

def test_tentative_events_are_never_posted():
    planned = ev("he:1", "Hearing", days=3, category="civic")
    planned.tentative = True
    log, _ = simulate([planned], 5, Settings(categories=CIVIC))
    assert log == []


def test_muted_source_keeps_reminders_and_resumes():
    old = ev("vk:1", "Already Announced", days=7)
    new = ev("vk:2", "Not Yet", days=20)
    other = ev("parks:1", "Not Yet", days=20)   # same event listed by an unmuted source
    state = {"events": {}, "series": {}}
    state["events"]["vk:1"] = new_record(old, 30, "at://p", "cid", START - timedelta(days=30))
    muted = Settings(muted_sources={"vk"})

    plan = plan_run([old, new, other], state, START, muted)
    assert [(a.kind, a.event.event_id) for a in plan.actions] == [
        (BUMP_1W, "vk:1"),         # reminder for the already-announced event still happens
        (ANNOUNCE, "parks:1"),     # the muted copy doesn't hide the unmuted one
    ]

    plan = plan_run([new], {"events": {}, "series": {}}, START, Settings())
    assert [a.event.event_id for a in plan.actions] == ["vk:2"]  # unmuted: queue resumes


def test_blocked_words_drop_events_and_reminders():
    settings = Settings(blocked_words=["gun", "firearm"])
    posted = ev("parks:1", "Big Top Gun Show", days=0, hour=12)
    state = {"events": {"parks:1": new_record(posted, 3, "at://p", "cid", START - timedelta(days=3))},
             "series": {}}
    state["events"]["parks:1"]["bumped_day_of"] = False
    events = [posted,
              ev("parks:2", "Firearms Safety Expo", days=3),
              ev("parks:3", "Begun Again: a play", days=3),
              ev("parks:4", "Craft Fair", days=3)]
    plan = plan_run(events, state, START, settings)
    assert [a.event.event_id for a in plan.actions] == ["parks:3", "parks:4"]
    # Also holds when the source failed and the event comes back from state.
    plan = plan_run([], state, START, settings, failed_sources={"parks"})
    assert plan.actions == []


def test_day_of_reminder_skipped_once_event_is_mostly_over():
    from bot.scheduler import worth_day_of_reminder
    now = START.replace(hour=14)
    def timed(h_start, h_end):
        return Event(event_id="x:1", title="T", start_datetime=now.replace(hour=h_start),
                     end_datetime=now.replace(hour=h_end) if h_end else None, location="", description="",
                     source_url="")
    assert worth_day_of_reminder(timed(16, 17), now)          # hasn't started
    assert not worth_day_of_reminder(timed(13, 15), now)      # 90-min class, 1h left
    assert worth_day_of_reminder(timed(10, 18), now)          # festival, 4h left
    assert not worth_day_of_reminder(timed(13, None), now)    # started, end unknown
    all_day = Event(event_id="x:2", title="T", start_datetime=now.replace(hour=0), end_datetime=None,
                    location="", description="", source_url="", all_day=True)
    assert worth_day_of_reminder(all_day, now)


def test_category_can_skip_week_out_reminder():
    settings = Settings(categories={"library": CategoryRule(week_out_reminder=False)})
    log, _ = simulate([ev("krl:1", "Story Time", days=20, category="library")], 25, settings)
    assert log == [(0, ANNOUNCE, "krl:1"), (20, BUMP_DAY_OF, "krl:1")]
