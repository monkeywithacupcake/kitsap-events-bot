"""City of Bremerton public meetings.

bremertonwa.gov is a CivicPlus site whose calendar publishes an iCal feed per
category: /common/modules/iCalendar/iCalendar.aspx?catID=N&feed=calendar
The category IDs are listed on bremertonwa.gov/calendar.aspx (checkbox values).

Placeholder entries like "NO MEETING - City Council Fifth Wednesday" are skipped.
"""
from bot.sources.ical import ICalSource

FEED = "https://www.bremertonwa.gov/common/modules/iCalendar/iCalendar.aspx?catID={}&feed=calendar"

# Add more category IDs here to include other boards and committees, e.g.
# 41 Design Review Board, 30 Parks & Recreation Commission, 51 Complete Streets Committee.
CATEGORIES = {
    14: "City Council",
    24: "Council Districts (town halls)",
    25: "Finance, Investment and Parking Committee",
    27: "Public Works Committee",
    29: "Planning Commission",
    49: "Public Safety and Parks Committee",
    51: "Complete Streets"
}


class BremertonSource(ICalSource):
    name = "bremerton"
    urls = [FEED.format(c) for c in CATEGORIES]
    fallback_link = "https://www.bremertonwa.gov/calendar.aspx"
    category = "civic"
    public_meetings = True
    group = "Bremerton"
    title_prefix = "Bremerton"
    skip_title = r"no meeting|cancel"

    def event_link(self, uid: str):
        # CivicPlus UIDs are the event's numeric ID, which has its own page.
        return f"https://www.bremertonwa.gov/Calendar.aspx?EID={uid}" if uid.isdigit() else None
