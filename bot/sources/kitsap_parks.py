"""Kitsap County Parks public events.

The county's Events Calendar page (kitsap.gov/parks/Pages/EventsCalendar.aspx)
embeds a public Google Calendar, and that calendar is the real source of truth for
public parks events. We read its .ics feed directly.

(The Kitsap Parks RecDesk portal, kitsapparks.recdesk.com, has a JSON calendar
endpoint, but in Dec 2026 it returned only anonymized facility bookings, every one
titled "** RESERVED **", so it is not useful for public announcements.)
"""
from bot.sources.ical import ICalSource

CALENDAR_ID = "4aeda63bd040acf82ef2020aa8b3dd4484db2633f0f3fe3f5f4dcab962f5272b@group.calendar.google.com"


class KitsapParksSource(ICalSource):
    name = "kitsap_parks"
    url = f"https://calendar.google.com/calendar/ical/{CALENDAR_ID.replace('@', '%40')}/public/basic.ics"
    fallback_link = "https://www.kitsap.gov/parks/Pages/EventsCalendar.aspx"
