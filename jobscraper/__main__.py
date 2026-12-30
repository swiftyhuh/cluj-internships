import argparse
import contextlib
import fcntl
import os
import sqlite3
import subprocess
import sys
import threading
import traceback
from collections.abc import Iterator
from datetime import datetime, timedelta

from . import classify, config, db, links, listing, settings, web
from .fetch import Browser, login, unread
from .sources import SOURCES

NOT_SMALL = {"linkedin", "indeed", "bestjobs"}  # they limit or block who comes often: once a day, in the main scan
GUESTS = 3  # browsers that read the company sites side by side
EXAMPLES = """examples:
  internships                                     open the website, from any folder (same as: python -m jobscraper web)
  internships --scan                              and look for what is new in the last 24 hours
  internships --scan 72                           the last 3 days
  uv run python -m jobscraper                     scrape everything
  uv run python -m jobscraper --hours 24          only what is new in the last 24 hours
  uv run python -m jobscraper --small             all sites except LinkedIn, Indeed and BestJobs, and only what is new on freehire
  uv run python -m jobscraper freehire ejobs      only these sources
  uv run python -m jobscraper --show              watch the browser while it scrapes
  uv run python -m jobscraper links               only check that the jobs you could take are still open
  uv run python -m jobscraper login               open the browser profile to sign in to job sites by hand"""


def _save(con, read, run_started: str) -> tuple[int, bool]:
    """Save a site's jobs one by one, as they come. Returns how many, and whether reading it failed."""
    unread.pages = saved = 0
    try:
        for job in read():
            db.upsert(con, job, run_started)
            con.commit()  # per job: never hold the write lock while a slow source waits on a site
            saved += 1
    except Exception:  # one broken site must not stop the others; the traceback says what changed
        traceback.print_exc()
        return saved, True
    return saved, False


def _warning(name: str, saved: int, failed: bool, low: bool = False) -> str:
    if failed or low:
        return f"{name}: {'failed' if failed else db.LOW}, only {saved} postings"
    return f"{name}: {unread.pages} pages couldn't be read, some jobs may be missing until the next scan" if unread.pages else ""


def scan(con, browser, name: str, run_started: str) -> str:
    """Read one site and save its jobs. Returns a warning, '' if all went well."""
    print(f"[{name}]")
    source = SOURCES[name]
    if source.hours_apart and db.last_run(con, name) > (datetime.now() - timedelta(hours=source.hours_apart)).isoformat():
        print(f"    {name}: skipped, it was read less than {source.hours_apart} hours ago")
        return ""
    usual = db.usual_count(con, name)
    db.record_run(con, name, run_started, 0, False)
    saved, failed = _save(con, lambda: source.read(browser, lambda key: db.has_description(con, key)), run_started)
    # far fewer postings than usual = the site blocked us or changed, not that its jobs closed
    # (a site with a handful of jobs can halve in a day, so there only zero is suspicious)
    least = 1 if source.partial or usual < 10 else usual / 2
    warning = _warning(name, saved, failed, low=not config.MAX_AGE_HOURS and bool(usual) and saved < least)
    # only a scan that read everything can tell that a job is gone
    db.record_run(con, name, run_started, saved, not (warning or config.MAX_AGE_HOURS or source.partial), warning)
    print(f"[{name}] {saved} postings saved")
    return warning


def look_again(con, browser, name: str, run_started: str) -> str:
    """The second look of a site that has one, added to the same run. Returns a warning, as scan does."""
    warning = _warning(name, *_save(con, lambda: SOURCES[name].more(browser, db.found(con, name, run_started)), run_started))
    db.record_run(con, name, run_started, len(db.found(con, name, run_started)), False, warning)
    return warning


def read_sites(con, browser, names: list[str], run_started: str, headless: bool, whole: bool) -> list[str]:
    """Read different sites at the same time, never sending two requests at once to one that limits us. Returns the warnings."""
    warnings = {}

    def read(sites: Iterator[str], browser) -> None:
        own = db.connect(str(config.DB_PATH))  # a connection belongs to one thread
        try:
            for name in sites:
                warnings[name] = scan(own, browser, name, run_started)
        finally:
            own.close()

    def read_as_guest(sites: Iterator[str]) -> None:
        with Browser(headless=headless, logins=False) as guest:
            read(sites, guest)

    by_way = {way: [n for n in names if SOURCES[n].via == way] for way in ("http", "guest", "logins")}
    waiting = iter(by_way["guest"])  # shared: each browser takes the next site
    # daemon: Ctrl+C stops them too
    threads = [threading.Thread(target=read, args=(iter([n]), None), daemon=True) for n in by_way["http"]]
    threads += [threading.Thread(target=read_as_guest, args=(waiting,), daemon=True) for _ in by_way["guest"][:GUESTS]]
    for t in threads:
        t.start()
    again = []
    for name in by_way["logins"]:
        warnings[name] = scan(con, browser, name, run_started)
        if SOURCES[name].more and whole and not warnings[name]:  # not after a refusal, nor right after the first look
            again.append(name)
    for t in threads:
        t.join()
    for name in names:
        if name not in warnings:  # its thread died, or no guest browser could start
            saved = len(db.found(con, name, run_started))
            warnings[name] = _warning(name, saved, failed=True)
            db.record_run(con, name, run_started, saved, False, warnings[name])
    return [*warnings.values()] + [look_again(con, browser, name, run_started) for name in again]


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m jobscraper", epilog=EXAMPLES,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", metavar="source|web|login|links",
                    help=f"sources to scrape (default: all): {', '.join(SOURCES)}")
    ap.add_argument("--hours", type=int, metavar="N", help="only what is new in the last N hours; sites that can't tell are read as usual")
    ap.add_argument("--small", action="store_true", help=f"a scan between two main ones: the last 24 hours, without {', '.join(sorted(NOT_SMALL))}")
    ap.add_argument("--wait", action="store_true", help="if another scan is running, start after it")
    ap.add_argument("--show", action="store_true", help="show the browser window while scraping")
    ap.add_argument("--scan", type=int, nargs="?", const=24, metavar="N",
                    help="with web: also scan for what is new in the last N hours (default 24)")
    args = ap.parse_args()

    if args.targets == ["login"]:
        return login(config.LOGIN_URLS)
    if args.scan is not None and (args.targets != ["web"] or args.scan < 1):
        ap.error("--scan goes with web and needs at least 1 hour")
    if args.targets == ["web"]:
        child = args.scan and subprocess.Popen([sys.executable, "-u", "-m", "jobscraper", "--hours", str(args.scan)])
        web.serve()
        if child:  # the site was already open in another window: stay until the scan is done
            child.wait()
        return
    bad = [t for t in args.targets if t not in SOURCES and args.targets != ["links"]]
    if bad:
        ap.error(f"unknown source {bad}; sources are: {', '.join(SOURCES)}")
    if args.hours is not None and args.hours < 1:
        ap.error("--hours must be at least 1")
    if args.small and args.targets:
        ap.error("--small chooses the sites itself")
    config.MAX_AGE_HOURS = args.hours or (24 if args.small else None)
    whole = not args.targets and not args.small

    lock = os.open(config.ROOT, os.O_RDONLY)  # held until we exit; two scans can't share the browser profile
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | (0 if args.wait else fcntl.LOCK_NB))
    except BlockingIOError:
        sys.exit("Another scan is running. Its jobs will show on the website; try again when it's done.")

    con = db.connect(str(config.DB_PATH))
    run_started = datetime.now().isoformat(timespec="seconds")
    names = [] if args.targets == ["links"] else args.targets or [n for n in SOURCES if not (args.small and n in NOT_SMALL)]
    headless = config.HEADLESS and not args.show
    with Browser(headless=headless) as browser:
        warnings = read_sites(con, browser, names, run_started, headless, whole=whole)
        if whole or args.targets == ["links"]:
            tracked = {r["key"] for r in db.tracked_rows(con) if r["status"] or r["deleted"]}
            shown = {None, listing.CLOSED} | ({classify.JUNIOR} if settings.load(con)["junior"] else set())
            links.check(con, browser, [r for r in listing.open_rows(con) if r["eligible"] != "restricted" and r["key"] not in tracked
                                       and r.get("left_out") in shown])
        if whole:
            with contextlib.suppress(sqlite3.OperationalError):  # the disk is full, or something else is writing: the next scan does it
                db.tidy(con)

    new = [r for r in listing.open_rows(con) if r["first_seen"] >= run_started and "left_out" not in r and r["eligible"] != "restricted"]
    print(f"{len(new)} new internships open to people in Romania. See them: uv run python -m jobscraper web")
    if whole:
        only = listing.only_on(con, "freehire")
        print(f"{len(only)} internships in Cluj only on freehire" + "".join(f"\n  {r['title']} | {r['company']}" for r in only))
    for w in filter(None, warnings):
        print(f"! {w}")


if __name__ == "__main__":
    main()
