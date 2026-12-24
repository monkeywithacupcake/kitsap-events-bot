"""Registry of event sources.

To add a source, write a module in this folder and add an instance below.
Order matters: when two sources list the same event (same title, same day),
the one listed first wins.
"""
from pathlib import Path

from bot.sources.bremerton import BremertonSource
from bot.sources.civicclerk import CivicClerkSource
from bot.sources.kitsap_commissioners import KitsapCommissionersSource
from bot.sources.kitsap_hearing_examiner import KitsapHearingExaminerSource
from bot.sources.kitsap_library import KitsapLibrarySource
from bot.sources.kitsap_parks import KitsapParksSource
from bot.sources.meetings import MeetingsSource
#from bot.sources.visit_kitsap import VisitKitsapSource

ROOT = Path(__file__).resolve().parents[2]

SOURCES = [
    # ── Public meetings (category "civic") ──
    KitsapCommissionersSource(),
    KitsapHearingExaminerSource(),  # land use hearings and appeals
    CivicClerkSource(
        name="bainbridge", tenant="bainbridgeislandwa", city="Bainbridge Island",
        city_hall="Bainbridge Island City Hall, 280 Madison Ave N",
        skip_bodies=["Civil Service Commission","Design Review Board","Ethics Board","Steering Committee","Test"],  # e.g. ["Design Review Board"] to leave a board out
    ),
    CivicClerkSource(
        name="port_orchard", tenant="portorchardwa", city="Port Orchard",
        city_hall="Port Orchard City Hall, 216 Prospect St",
        skip_bodies=["Utility Committee","Finance Committee","City Council Retreat"],
    ),
    BremertonSource(),
    MeetingsSource(ROOT / "meetings.yaml"),  # hand-entered: Poulsbo, advisory councils, Kitsap Transit

    # ── Community events ──
    KitsapParksSource(),
    #VisitKitsapSource(),
    # include_recurring=True would add ~700 weekly storytimes, book groups, etc.
    KitsapLibrarySource(include_recurring=False),
]
