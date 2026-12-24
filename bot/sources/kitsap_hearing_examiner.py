"""Kitsap County Hearing Examiner: public hearings on land use permits and appeals.

The county's page is a hand-edited table, newest hearing first. The first column holds
the date (linked to the agenda PDF), usually the project names, and any notes:

    12/17/2026 / DRIFTWOOD KEY CLUB - Zoning Variance ... / Webinar ID: ... / Passcode: ...
    11/12/2026 / CANCELLED

A row appears once there's an agenda (usually about two weeks ahead) or a cancellation. For
dates further out, the page links a calendar PDF for each year. Many of those dates end up
cancelled, so they're returned as `tentative`: shown on the website with a "confirm first"
note, but not posted to Bluesky until they're in the table. A table row always replaces the
calendar's entry for that date.

Appeal hearings get their own category, "civic_appeal": the public can watch, but only the
parties and their witnesses may speak, so the usual "public comment welcome" would be wrong.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import datetime, time, timedelta
from typing import List
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from pypdf import PdfReader

from bot.models import Event
from bot.sources.base import EventSource, FetchContext

log = logging.getLogger(__name__)

URL = "https://www.kitsap.gov/dcd/Pages/HearingExaminer.aspx"
TITLE = "Kitsap County Hearing Examiner"

# Agendas say 9:00 AM. The page only mentions a time when it's a different one.
DEFAULT_START = time(9, 0)

CHAMBERS = "Commissioners' Chambers, 619 Division St, Port Orchard (or on Zoom)"
# Some appeals are held only on Zoom, and just the agenda says which.
APPEAL_LOCATION = "On Zoom (check the agenda for in-person access)"

DATE = r"\d{1,2}/\d{1,2}/\d{4}"
# The date(s) that open a cell, allowing for "REVISED 8/10/2023" and "**FRIDAY** 2/16/2024".
LEADING_DATES = re.compile(rf"^(?:[^\w]|revised|cancell?ed|[a-z]+day\b)*((?:{DATE}[\s,&]*)+)", re.I)
# "CANCELLED" on its own or "Hearing Cancelled", but not "Only 20-01380 has been cancelled".
CANCELLED = re.compile(r"^\W*(?:revised\W+)?(?:hearing\s+)?(?:cancell?ed|postponed)\b"
                       r"|\bhearing\s+(?:has been\s+|is\s+)?(?:cancell?ed|postponed)\W*$", re.I)
# The examiner issues a written decision that day; there's nothing to attend.
DECISION_ONLY = re.compile(r"\bdecision only\b", re.I)
START_TIME = re.compile(r"(?:\bbegins?(?: at)?|\bcommences? at|\bhearing time:)\s*"
                        r"(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?m)?", re.I)
# Calendar PDF lines: "January 14, 2027 – 9:00am", "*November 18, 2027", "November 11, 2027 - CANCELLED"
CALENDAR_LINE = re.compile(r"^\W*([A-Z][a-z]+ \d{1,2}, \d{4})(.*)$", re.M)
CALENDAR_TIME = re.compile(r"(\d{1,2}):(\d{2})\s*([ap])\.?m", re.I)
PERMIT = re.compile(r"\b\d{2}-\d{4,5}\b")
# Lines that aren't the name of a project.
NOT_A_PROJECT = re.compile(r"webinar|passcode|password|please note|click the link|\bbegins?\b|commence|"
                           r"hearing time|hearing date|land use hearing|^\W*[a-z]+day\W*$|^\W*(?:revised|corrected|continued)\b|continued to|"
                           rf"{DATE}", re.I)


class KitsapHearingExaminerSource(EventSource):
    name = "kitsap_hearing_examiner"
    public_meetings = True
    group = "Kitsap County"

    def fetch(self, ctx: FetchContext) -> List[Event]:
        r = ctx.session.get(URL, timeout=60)
        r.raise_for_status()
        first, last = ctx.now.date() - timedelta(days=1), ctx.horizon_end.date()
        events, rows_read = {}, 0
        soup = BeautifulSoup(r.text, "html.parser")
        in_table = set()  # including cancelled hearings, which must hide the calendar's entry
        for row in soup.find_all("tr"):
            cells = row.find_all(["td", "th"], recursive=False)
            lines = cell_lines(cells[0]) if cells else []
            m = LEADING_DATES.match(" ".join(lines))
            if not m:
                continue
            rows_read += 1
            for text in re.findall(DATE, m.group(1)):
                day = datetime.strptime(text, "%m/%d/%Y").date()
                in_table.add(day)
                if first <= day <= last and day not in events:
                    event = self.parse_row(day, cells, lines, ctx.tz)
                    if event:
                        events[day] = event
        if not rows_read:
            # Years of past hearings are always listed, so this means the page changed.
            raise ValueError("no hearing dates found on the Hearing Examiner page")
        for start in self.calendar(ctx, soup):
            if first <= start.date() <= last and start.date() not in in_table:
                events[start.date()] = Event(
                    event_id=f"{self.name}:{start.date().isoformat()}",
                    title=TITLE,
                    start_datetime=start,
                    end_datetime=None,
                    location=CHAMBERS,
                    description="Date held for land use hearings. The agenda is usually posted about two weeks "
                                "ahead, and many of these dates are cancelled when there are no cases.",
                    source_url=URL,
                    category="civic",
                    tentative=True,
                )
        return sorted(events.values(), key=lambda e: e.start_datetime)

    def calendar(self, ctx, soup):
        """Hearing dates from the yearly calendar PDFs linked on the page. A calendar that
        can't be read is skipped, since the table matters more."""
        dates = []
        for a in soup.find_all("a", href=re.compile(r"\.pdf", re.I)):
            m = re.search(r"(\d{4}) Hearing Examiner Meeting Schedule", " ".join(a.get_text(" ").split()), re.I)
            if not m or not ctx.now.year <= int(m[1]) <= ctx.horizon_end.year:
                continue
            link = urljoin(URL, a["href"])
            try:
                r = ctx.session.get(link, timeout=60)
                r.raise_for_status()
                text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(r.content)).pages)
                found = calendar_dates(text, ctx.tz)
                if not found:
                    raise ValueError("no dates found in it")
                dates += found
            except Exception as e:
                log.warning("Skipping the hearing calendar %s: %s", link, e)
        return dates

    def parse_row(self, day, cells, lines, tz):
        """The Event for one table row, or None if there's nothing to attend."""
        notes = [re.sub(DATE, "", line, count=1) if i == 0 else line for i, line in enumerate(lines)]
        if any(CANCELLED.search(n) or DECISION_ONLY.search(n) for n in notes):
            return None

        projects = project_names(notes)
        appeal = any(re.search(r"\bappeals?\b", p, re.I) for p in projects)
        title = f"{TITLE}: {projects[0]}" if len(projects) == 1 else TITLE
        about = ("Appeal of a county land use decision. The public can watch, but usually only the parties "
                 "and their witnesses may speak." if appeal else
                 "Public hearing on land use permits, in person or on Zoom.")
        permits = list(dict.fromkeys(PERMIT.findall(" ".join(lines + [" ".join(cell_lines(c)) for c in cells[1:2]]))))
        if projects:
            about += f" On the agenda: {'; '.join(projects)}."
        elif permits:
            about += f" Permits on the agenda: {', '.join(permits)}."

        agenda = cells[0].find("a", href=re.compile(r"/HEDocs/.*\.pdf", re.I))
        return Event(
            event_id=f"{self.name}:{day.isoformat()}",
            title=title,
            start_datetime=datetime.combine(day, start_time(" ".join(lines)), tzinfo=tz),
            end_datetime=None,
            location=APPEAL_LOCATION if appeal else CHAMBERS,
            description=about,
            source_url=urljoin(URL, agenda["href"]) if agenda else URL,
            category="civic_appeal" if appeal else "civic",
        )


def cell_lines(cell) -> List[str]:
    """A table cell's text, one entry per visible line. The markup is full of invisible
    characters and line breaks that don't show on the page."""
    parts = []
    for node in cell.descendants:
        if node.name in ("br", "div", "p"):
            parts.append("\0")
        elif isinstance(node, str):
            parts.append(node)
    text = re.sub("[\u200b-\u200d\ufeff]", "", "".join(parts))
    return [line for line in (" ".join(s.split()) for s in text.split("\0")) if line]


def calendar_dates(text: str, tz) -> List[datetime]:
    """Hearing dates and times from a calendar PDF's text, leaving out cancelled ones."""
    out = []
    for day, rest in CALENDAR_LINE.findall(text):
        if re.search(r"cancel", rest, re.I):
            continue
        m = CALENDAR_TIME.search(rest)
        clock = time(int(m[1]) % 12 + (12 if m[3].lower() == "p" else 0), int(m[2])) if m else DEFAULT_START
        out.append(datetime.combine(datetime.strptime(day, "%B %d, %Y").date(), clock, tzinfo=tz))
    return out


def project_names(notes: List[str]) -> List[str]:
    names = []
    for line in notes:
        line = re.sub(r"\([^)]*\)", " ", line)  # permit numbers, "(continued from 8/7/2025)"
        if NOT_A_PROJECT.search(line):
            continue
        line = " ".join(re.sub(r"^additional date for\s+", "", PERMIT.sub(" ", line).strip(" *"), flags=re.I).split())
        line = line.strip(" *&,;:-–")
        if re.search(r"[a-z]{3}", line, re.I) and line not in names:
            names.append(line)
    return names


def start_time(text: str) -> time:
    m = START_TIME.search(text)
    if not m:
        return DEFAULT_START
    hour, minute, half = int(m[1]), int(m[2] or 0), (m[3] or "").lower()
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    elif hour < 7:  # "1:30 - 5:00 pm"
        hour += 12
    return time(hour, minute) if hour < 24 and minute < 60 else DEFAULT_START
