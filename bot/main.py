"""Entry point: python -m bot.main [--dry-run] [--scheduled] [--list-events] ..."""
from __future__ import annotations

import argparse
import logging
import os
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from bot import formatting
from bot.scheduler import ANNOUNCE, BUMP_1W, CategoryRule, Settings, plan_run, record_announcement, refresh_records
from bot.sources import SOURCES
from bot.sources.base import FetchContext, make_session
from bot.state import load_state, prune, save_state

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("bot")


def load_dotenv(path: Path) -> None:
    """Load KEY=value lines from a local .env file into the environment.

    For local runs only: .env is gitignored, and on GitHub Actions the secrets
    come from repository secrets instead. Variables already set in the shell win.
    Values are never printed.
    """
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def gh_annotate(level: str, msg: str) -> None:
    """Surface warnings/errors in the GitHub Actions run summary."""
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::{level}::{msg}", flush=True)


def fetch_all(ctx: FetchContext, only: str = None, sources=None):
    events, failed = [], set()
    for src in SOURCES if sources is None else sources:
        if only and src.name != only:
            continue
        try:
            got = src.fetch(ctx)
            for e in got:
                e.source = src.name
            log.info("%s: %d events", src.name, len(got))
            events.extend(got)
        except Exception as e:
            log.exception("Source %s failed", src.name)
            gh_annotate("warning", f"Source {src.name} failed: {e}")
            failed.add(src.name)
    return events, failed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Kitsap community events Bluesky bot")
    ap.add_argument("--dry-run", action="store_true", help="print what would be posted; post nothing, save no state")
    ap.add_argument("--scheduled", action="store_true", help="cron mode: run at most once per local day, after the configured time")
    ap.add_argument("--list-events", action="store_true", help="just print the normalized events from every source")
    ap.add_argument("--list-bodies", action="store_true",
                    help="list the boards/committees of CivicClerk cities, to choose skip_bodies")
    ap.add_argument("--source", help="only use this source (by name), for testing")
    ap.add_argument("--now", help="pretend it's this ISO datetime (local time if no offset), for testing")
    ap.add_argument("--state", default=str(ROOT / "posted_events.json"))
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--no-delay", action="store_true", help="skip the pause between posts")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load(Path(args.config).read_text())
    tz = ZoneInfo(cfg.get("timezone", "America/Los_Angeles"))
    now = datetime.now(tz)
    if args.now:
        now = datetime.fromisoformat(args.now)
        now = now.replace(tzinfo=tz) if now.tzinfo is None else now.astimezone(tz)

    categories = cfg.get("categories") or {}
    settings = Settings(
        horizon_days=cfg.get("announce_horizon_days", 180),
        max_actions=cfg.get("max_actions_per_run", 8),
        max_announcements=cfg.get("max_announcements_per_run", 5),
        series_cooldown_days=cfg.get("series_cooldown_days", 30),
        categories={
            name: CategoryRule(
                priority=c.get("priority", 1),
                announce_days_before=c.get("announce_days_before"),
                group_recurring=c.get("group_recurring", True),
                week_out_reminder=c.get("week_out_reminder", True),
            )
            for name, c in categories.items()
        },
        muted_sources=set(cfg.get("muted_sources") or []),
        blocked_words=[str(w) for w in (cfg.get("blocked_words") or [])],
    )
    unknown = settings.muted_sources - {s.name for s in SOURCES}
    if unknown:
        log.warning("muted_sources has names that aren't sources: %s (valid: %s)",
                    sorted(unknown), ", ".join(s.name for s in SOURCES))
    if settings.muted_sources:
        log.info("Muted (no new announcements): %s", ", ".join(sorted(settings.muted_sources)))
    state_path = Path(args.state)
    state = load_state(state_path)

    if args.scheduled and not args.dry_run:
        earliest = datetime.strptime(cfg.get("scheduled_run_earliest_local_time", "07:50"), "%H:%M").time()
        if now.time() < earliest:
            log.info("Scheduled run at %s local is before %s; skipping.", now.strftime("%H:%M"), earliest)
            return 0
        if state.get("last_scheduled_run_date") == now.date().isoformat():
            log.info("Already ran today (%s); skipping.", now.date())
            return 0

    session = make_session()
    ctx = FetchContext(now=now, horizon_end=now + timedelta(days=settings.horizon_days + 1), tz=tz,
                       session=session, cache_dir=ROOT / "data")

    if args.list_bodies:
        for src in SOURCES:
            if not hasattr(src, "list_bodies") or (args.source and src.name != args.source):
                continue
            print(f"\n{src.name}  (skip_bodies names, exactly as written below)")
            print(f"  {'past yr':>7} {'next ' + str(settings.horizon_days) + 'd':>8}  body")
            for b in src.list_bodies(ctx):
                flag = "  [skipped]" if b["skipped"] else ""
                print(f"  {b['past_year']:>7} {b['upcoming']:>8}  {b['name']}{flag}")
        return 0

    events, failed = fetch_all(ctx, args.source)

    if args.list_events:
        for e in sorted(events, key=lambda e: e.start_datetime):
            print(f"{e.start_datetime:%Y-%m-%d %H:%M}  {formatting.fmt_when(e, tz, now):<34}  {e.title}  @ {e.location}  [{e.event_id}]{'  (tentative: website only)' if e.tentative else ''}")
        print(f"\n{len(events)} events; failed sources: {sorted(failed) or 'none'}")
        return 0

    if SOURCES and len(failed) == len([s for s in SOURCES if not args.source or s.name == args.source]):
        log.error("Every source failed; nothing to do.")
        gh_annotate("error", "Every event source failed")
        return 1

    removed = prune(state, now, settings.series_cooldown_days)
    if removed:
        log.info("Pruned %d past events from state", len(removed))
    refresh_records(state, events)

    plan = plan_run(events, state, now, settings, failed)
    log.info("Plan: %d actions this run, %d deferred to later runs", len(plan.actions), len(plan.deferred))
    for a in plan.actions:
        log.info("  %s", a.describe())

    from bot.bluesky import Poster
    poster = Poster(os.environ.get("BSKY_HANDLE"), os.environ.get("BSKY_APP_PASSWORD"),
                    cfg.get("post_langs", ["en-US"]), dry_run=args.dry_run, session=session)

    rng = random.Random()
    default_phrases = cfg.get("phrases", {})
    failures = 0
    for i, a in enumerate(plan.actions):
        if i and not args.dry_run and not args.no_delay:
            time.sleep(cfg.get("post_delay_seconds", 20))
        ev = a.event
        cat = categories.get(ev.category) or {}
        try:
            if a.kind == ANNOUNCE:
                text = formatting.build_announcement(ev, tz, now, label=cat.get("label") or "",
                                                     extra_line=cat.get("extra_line") or "")
                _print_post(args.dry_run, a, text, ev.source_url)
                uri, cid = poster.announce(text, ev)
                record_announcement(state, a, uri, cid, now, settings)
            else:
                rec = state["events"][ev.event_id]
                key = "one_week" if a.kind == BUMP_1W else "day_of"
                # A category's own phrases if it has them, otherwise the default list.
                phrases = (cat.get("phrases") or {}).get(key) or default_phrases.get(key, [])
                text = formatting.build_quote_text(phrases, ev, tz, now, rng)
                _print_post(args.dry_run, a, text, rec["post_uri"])
                uri, _ = poster.quote(text, rec["post_uri"], rec["post_cid"])
                flag = "bumped_1w" if a.kind == BUMP_1W else "bumped_day_of"
                rec[flag] = True
                rec[f"{flag}_uri"] = uri
        except Exception as e:
            failures += 1
            log.exception("Failed: %s", a.describe())
            gh_annotate("error", f"Post failed for {ev.title}: {e}")
            continue
        if not args.dry_run:
            save_state(state, state_path)  # save after every post so a crash never causes a repeat

    if args.dry_run:
        log.info("Dry run: state not saved.")
        return 0
    if args.scheduled:
        state["last_scheduled_run_date"] = now.date().isoformat()
    save_state(state, state_path)
    log.info("Done: %d posted, %d failed.", len(plan.actions) - failures, failures)
    return 1 if failures else 0


def _print_post(dry: bool, action, text: str, link: str) -> None:
    tag = "[DRY RUN] " if dry else ""
    print(f"\n----- {tag}{action.kind} -----\n{text}\n  ↳ {link}\n", flush=True)


if __name__ == "__main__":
    sys.exit(main())
