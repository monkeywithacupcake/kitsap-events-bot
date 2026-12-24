# Kitsap Community Events Bot

A Bluesky bot that collects community events from around Kitsap County, WA, and posts them in three stages:

1. **Announcement**: when an event is first found (up to 180 days ahead): title, date and time (Pacific), location, and a link card.
2. **One week out**: a quote post of the announcement with a short reminder ("Coming up next week in Kitsap:"). Categories can turn this off with `week_out_reminder: false` (the library does).
3. **Day of**: a quote post that morning ("Happening today in Kitsap:").

It runs once a day on GitHub Actions around 8:00 AM Pacific and stores what it has posted in `posted_events.json`, which it commits back to the repo. A small Cloudflare Worker ([cloudflare/](cloudflare/README.md)) starts the run each morning, because GitHub's own scheduler turned out to be hours late or silent; GitHub's crons stay as a backup. The bot posts at most once a day no matter how many triggers fire.

This repository is setup with a lot of description and comments, so it should be straightforward for other folks to copy and use for another jurisdiction.  See the info about running locally (below) for the easist ways to test IMO.

## Event sources

Your bot will use something different.

| Source | Module | How it's read |
|---|---|---|
| Kitsap County Commissioners | `bot/sources/kitsap_commissioners.py` | The county's AgendaSuite meeting list ([agendasuite.org/iip/kitsap](https://agendasuite.org/iip/kitsap)). Only Regular Business and Special Meetings; briefings and work sessions are skipped (change `INCLUDE_TYPES`). |
| Kitsap County Hearing Examiner (land use hearings and appeals) | `bot/sources/kitsap_hearing_examiner.py` | The table on the county's [Hearing Examiner page](https://www.kitsap.gov/dcd/Pages/HearingExaminer.aspx). The bot posts only hearings in that table, which appear about two weeks ahead. The website also shows the later dates from the yearly calendar PDFs linked there, marked "confirm first" because many are cancelled. |
| Bainbridge Island and Port Orchard (council, planning commission, committees) | `bot/sources/civicclerk.py` | The cities' public CivicClerk API. One class for both; add another CivicClerk city in `bot/sources/__init__.py` with its subdomain. |
| Bremerton (council, planning commission, district town halls) | `bot/sources/bremerton.py` | The city website's calendar feeds, one per category. Add category IDs in that file to include more boards. |
| Hand-entered meetings (Poulsbo council, community advisory councils, Kitsap Transit) | `bot/sources/meetings.py` | `meetings.yaml`, for groups with no calendar feed. See [Public meetings](#public-meetings). |
| Kitsap County Parks | `bot/sources/kitsap_parks.py` | The public Google Calendar `.ics` feed behind [kitsap.gov/parks/Pages/EventsCalendar.aspx](https://www.kitsap.gov/parks/Pages/EventsCalendar.aspx) |
| Visit Kitsap Peninsula | `bot/sources/visit_kitsap.py` | WordPress REST API (`/wp-json/wp/v2/events`) plus each event's page for its date and address |
| Kitsap Regional Library | `bot/sources/kitsap_library.py` | The public BiblioCommons JSON API behind [krl.bibliocommons.com/v2/events](https://krl.bibliocommons.com/v2/events). One-time events only: recurring programs (storytimes, book groups, etc., ~700 in 6 months) are skipped so they don't bury everything else. Change `include_recurring` in `bot/sources/__init__.py` to include them. |

## Public meetings

Public meetings are the main point of this bot. They're posted differently from other events:

- **Labeled:** every announcement starts with `🏛️ PUBLIC MEETING` and ends with `🗣️ Open to all · public comment welcome`.
- **Announced 6 days before** each meeting, with a quote post on the day. They aren't announced months ahead. Not 7, because a weekly meeting would then get next week's announcement in the same batch as today's reminder.
- **Every meeting gets its own post.** A twice-monthly board meeting is never grouped or held back by the recurring-event cooldown.
- **Meetings go first** when the daily cap is hit.

County Commissioners, Hearing Examiner, Bainbridge Island, Port Orchard and Bremerton meetings are read automatically, including cancellations. Groups with no calendar feed are entered by hand in **`meetings.yaml`**. The comments at the top of that file explain each field. Real meetings don't always follow their stated rule, so check each group's page every month or two and add changes:

```yaml
    changes:
      2027-01-06: 2027-01-13        # moved
      2027-03-03: cancelled
      2027-04-07: {start: "18:00"}  # different time
```

To check your edits, run `.venv/bin/python -m bot.main --list-events --source meetings` to see the generated dates. `pytest` also validates `meetings.yaml`, so typos fail the Tests workflow on GitHub before they can break a daily run.

## Public meetings website

[meetings.openkitsap.org](https://meetings.openkitsap.org) shows the public meetings (no library or community events) as a month calendar or a scrolling list. It's a static page in `site/`, and `bot/site.py` builds its data from the same sources the bot uses, so a fix to `meetings.yaml` or a source corrects both.

- **Updates:** `.github/workflows/site.yml` rebuilds and deploys it as part of the daily run, and whenever a push to `main` changes the site, the bot code or the config. It's a separate job from posting, so neither can break the other. To update it by hand, use **Actions → Public meetings website → Run workflow**.
- **What's on it:** every source with `public_meetings = True`, for this month plus `site_months_ahead` (in `config.yaml`). `blocked_words` apply to the site; `muted_sources` don't.
- **Filters:** each source's `group`, or the `group` field in `meetings.yaml`.
- **When a source is down:** the site keeps that source's last published meetings and shows a notice.

One-time setup:

1. In **Settings → Pages → Source**, choose **GitHub Actions**.
2. Under **Custom domain** on the same page, enter `meetings.openkitsap.org`.
3. Add a DNS `CNAME` record for `meetings` pointing to `<you>.github.io`.

To adapt it for another area, change the names and links in `site/index.html` and the address in `site.yml`.

To preview it locally:

```bash
.venv/bin/python -m bot.site                 # writes site/data/meetings.json (gitignored)
python3 -m http.server 8000 --directory site # then open http://localhost:8000
```

## Categories

Each event has a category, and `categories` in `config.yaml` controls how each one is posted:

| Category | Used for | Label / extra line | Reminders |
|---|---|---|---|
| `civic` | County Commissioners, Hearing Examiner, city meetings, `meetings.yaml` | `🏛️ PUBLIC MEETING` / `🗣️ Open to all · public comment welcome` | Own phrases ("Meeting today. Public comment is open:") |
| `civic_appeal` | Hearing Examiner appeals, where only the parties may speak | `🏛️ PUBLIC HEARING: APPEAL` / `👀 Open to watch · usually no public comment` | Own phrases |
| `library` | Kitsap Regional Library | none / `🆓 Free` | Default phrases |
| `community` | Parks, Visit Kitsap | none | Default phrases |

"Free" is only shown where it's certain. Library programs are free, but Parks and Visit Kitsap mix free and paid events and don't say which, so they get no price label.

## Muting a source

To pause a source, add its name under `muted_sources` in `config.yaml`:

```yaml
muted_sources:
  - visit_kitsap
```

A muted source posts no **new** announcements, but events it already announced still get their one-week and day-of reminders, so nothing is left half-posted. Remove the name to unmute; its queued events start posting again, soonest first. Source names are listed in the comment above `muted_sources`, and a misspelled name triggers a warning in the run log.

Don't remove a source from `SOURCES` just to pause it. The bot would treat its already-announced events as cancelled and skip their reminders.

## Blocking words

To keep certain events off the feed whatever source they come from, list words under `blocked_words` in `config.yaml`:

```yaml
blocked_words:
  - block this phrase
  - monkeyface
```

An event is dropped when its title or description contains one of these as a whole word, in any capitalization. A plural "s" also counts, so `monkeyface` blocks "MonkeyFace Show" and "monkeyfaces" but not "bugmonkeyface". Phrases like `block this phrase` work too. Unlike muting, blocking also stops reminders for events that were already posted. Each blocked event is logged as `Blocked ('gun'): ...`.

NOTE if identifying a new thing to block after it has posted, you have to manually delete the first post.

## Spam safeguards to avoid being annoying

Caps and stuff are variables that can be adjusted in the config.yaml, so this is easy to fiddle with. I keep changing them, so if you are looking at kitsap events - the actual settings should be trusted over this README.

- **Current Daily cap:** at most 8 posts per run (`max_actions_per_run`), of which at most 5 are new announcements (`max_announcements_per_run`). Posts are 20 seconds apart.
- **Backlog queue:** When i first set this up, i was concerned about flooding on the first run. Prob not really a problem without followers, but solved it also prevents a bunch if a calendar gets a big dump. Events that don't fit under the cap wait in a queue and are announced over the next few days, soonest event first. With current data (all three sources), the initial backlog of about 120 events clears in about 25 days.
- **Priority when the cap is hit:** day-of reminders come first, then announcements for events in the next 7 days, then one-week reminders, then the rest of the queue.
- **Recurring events** (the same title on many dates, such as nightly holiday lights or a weekly market) are announced once, with "🔁 Also Dec 13, Dec 14 +3 more". The same series isn't announced again for 30 days (`series_cooldown_days`).
- **Duplicates across sources** (same title, same day) are posted only once. I think this could end up blocking some similar things, but is most likely not going to be an issue.
- **Late discoveries:** an event found 7 or fewer days before it starts gets its announcement and skips the one-week reminder. One found on the day itself gets only the announcement.
- **Too-late reminders:** if a run happens after an event has already started (say a manual run in the afternoon), its day-of reminder is skipped unless at least 2 hours are left, so a festival running until evening still gets one but a 90-minute class doesn't. All-day events always get theirs. Events with no listed end time are skipped once they start.
- **Cancellations:** if an announced event disappears from its source, no reminders are posted for it. (If the source is down that day, the bot uses what it stored.) NOTE: I originally wanted to post a cancellation, but proving that an event is really cancelled and not just somehow dropped from teh sources that I am using was complicated.
- **Cleanup:** events are removed from `posted_events.json` once they've ended.
- **No double posts:** state is saved after every individual post, and the workflow commits state even when a run fails partway.

## Setup

### 1. Create the Bluesky account and an app password

1. Create the bot's account at [bsky.app](https://bsky.app). It's good practice to note in the bio that it's an automated account.
2. Go to **Settings → Privacy and security → App passwords → Add App Password**, and copy the password. Use an app password, never the account's main password. This is so easy, there is no reason to risk it. You also do not need to let it have access to your direct messages.

### 2. Put the code on GitHub

I pushed an initial version after testing, but you can probably just fork this and work from there. The repo relies on Github Actions to work. 

NOTE: this was easier for me than setting up a little server locally or cloud (because it essentially is), but you could easily do the same thing outside of github. Change the gh actions code.

### 3. Add the secrets

In the GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Name | Value |
|---|---|
| `BSKY_HANDLE` | The bot's handle, e.g. `kitsapevents.bsky.social` |
| `BSKY_APP_PASSWORD` | The app password from Bluesky (described in step 1) |

### 4. Let Actions push commits

Go to **Settings → Actions → General → Workflow permissions** and choose **Read and write permissions**. (The workflow also requests `contents: write` itself.)

### 5. You are all set yay

Test a dry run first
1. Go to **Actions → Daily Kitsap events → Run workflow**. "Dry run" is checked by default. The log shows exactly what would be posted, and nothing is posted.

No longer a dry run:
2. When it looks right, run it again with "Dry run" unchecked to make the first real posts, or just wait for the next morning run.

## Configuration

Everything adjustable is in **`config.yaml`**: caps, delay, horizon, cooldown, and the **reminder phrases**. To add phrases, add lines under `phrases.one_week` or `phrases.day_of`. No code changes are needed. Phrases can use `{title}`, `{date}`, `{time}`, and `{location}`. A phrase that uses a placeholder with no value (for example `{time}` for an all-day event) is skipped automatically.

## Running locally

This is teh easiest way to test or get started to use this locally if you don't want to use github actions or are not ready to commit or whatever. Use your own sources - kitsap is kinda already covered here.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest

.venv/bin/python -m bot.main --list-events           # print every normalized event from every source
.venv/bin/python -m bot.main --list-events --source kitsap_parks
.venv/bin/python -m bot.main --list-bodies           # boards/committees of CivicClerk cities, for skip_bodies
.venv/bin/python -m bot.main --dry-run               # show what today's run would post
.venv/bin/python -m bot.main --dry-run --now 2027-01-11T08:00   # pretend it's another day
.venv/bin/python -m pytest                           # tests, including a day-by-day lifecycle simulation
```

To post for real from your machine, set `BSKY_HANDLE` and `BSKY_APP_PASSWORD` in your environment and leave off `--dry-run`. Commit the updated `posted_events.json` afterwards, or the next Actions run will repeat those posts. 

NOTE about posted_events - this holds the event info, so you have the reference for reminders. An event is removed from the .json file after it happens.

## Adding a new event source

Each source is a small module in `bot/sources/` that returns a list of `Event` objects (defined in `bot/models.py`):

| Field | Notes |
|---|---|
| `event_id` | Unique and **stable across runs**, e.g. `f"{self.name}:{native_id}"` |
| `title` | Plain text |
| `start_datetime` / `end_datetime` | Timezone-aware datetimes; `end_datetime` may be `None` |
| `location` | Plain text, can be empty |
| `description` | Plain text, used on the link card |
| `source_url` | Link card URL |
| `all_day`, `image_url`, `time_text` | Optional |

**If the calendar has an `.ics` feed** (Google Calendar, Outlook, most WordPress calendar plugins, Localist, and others), three lines are enough:

```python
# bot/sources/example_calendar.py
from bot.sources.ical import ICalSource

class ExampleCalendarSource(ICalSource): # my fake new source
    name = "example_calendar"                # never change after launch: it prefixes event IDs
    url = "https://example.org/events.ics"
    fallback_link = "https://example.org/events"  # card link for events without their own URL
```

**Anything else** (a JSON API or HTML) needs a subclass of `EventSource` with a `fetch(ctx)` method. `ctx` provides `now`, `horizon_end`, `tz`, a `session` (a `requests.Session` with a polite User-Agent), and `cache_dir` for optional caches. See `visit_kitsap.py` for a full example. If `fetch` raises an exception, that source is skipped for the day and the other sources still run.

Then register it in `bot/sources/__init__.py`:

```python
SOURCES = [
    KitsapCommissionersSource(),
    CivicClerkSource(name="bainbridge", ...),
    CivicClerkSource(name="port_orchard", ...),
    BremertonSource(),
    MeetingsSource(ROOT / "meetings.yaml"),
    KitsapParksSource(),
    VisitKitsapSource(),
    KitsapLibrarySource(include_recurring=False),
    ExampleCalendarSource(), # this is not used now and is just an example
]
```

Sources listed earlier win when two sources list the same event. Set `category=` on each `Event` (`"civic"`, `"library"` or `"community"`, the default) to choose how it's posted. A new category name works too, once it's added under `categories` in `config.yaml`. Check the new source with `--list-events --source example_calendar` and `--dry-run` before pushing.

## Project layout

```
bot/
  main.py          CLI and daily run
  scheduler.py     decides what to post (pure logic, well tested)
  formatting.py    post text and the 300-character limit
  bluesky.py       atproto client, link cards, quote posts, thumbnails
  state.py         posted_events.json load/save/prune
  models.py        the Event schema
  site.py          builds the data for the public meetings website
  sources/         one module per source + registry
site/              the public meetings website (static page)
config.yaml        settings, categories and reminder phrases
meetings.yaml      public meeting schedules (edited by hand)
posted_events.json state (committed by the bot)
data/              source caches (committed by the bot)
tests/
```
