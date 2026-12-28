import argparse
import fcntl
import os
import subprocess
import sys
import threading
import traceback
from datetime import datetime, timedelta

from . import config, db, links, web
from .fetch import Browser, login, unread
from .sources import NO_BROWSER, PARTIAL, SOURCES

EXAMPLES = """examples:
  internships                                     open the website, from any folder (same as: python -m jobscraper web)
  internships --scan                              and look for what is new in the last 24 hours
  internships --scan 72                           the last 3 days
  uv run python -m jobscraper                     scrape everything
  uv run python -m jobscraper --hours 24          only what is new in the last 24 hours
  uv run python -m jobscraper freehire ejobs      only these sources
  uv run python -m jobscraper --show              watch the browser while it scrapes
  uv run python -m jobscraper links               only check that the jobs you could take are still open
  uv run python -m jobscraper login               open the browser profile to sign in to job sites by hand"""


def scan(con, browser, name: str, run_started: str) -> str:
    """Read one site and save its jobs. Returns a warning, '' if all went well."""
    print(f"[{name}]")
    if name == "linkedin" and db.last_run(con, name) > (datetime.now() - timedelta(hours=20)).isoformat():
        print("    linkedin: already ran today; skipped to protect your account")
        return ""
    usual, saved, failed = db.usual_count(con, name), 0, True
    unread.pages = 0
    db.record_run(con, name, run_started, 0, False)
    try:  # sources return a list or yield jobs one by one; either way each job is saved as it comes
        for job in SOURCES[name](browser, lambda key: db.has_description(con, key)):
            db.upsert(con, job, run_started)
            con.commit()  # per job: never hold the write lock while a slow source waits on a site
            saved += 1
        failed = False
    except Exception:  # one broken site must not stop the others; the traceback says what changed
        traceback.print_exc()
    # far fewer postings than usual = the site blocked us or changed, not that its jobs closed
    # (a site with a handful of jobs can halve in a day, so there only zero is suspicious)
    least = 1 if name in PARTIAL or usual < 10 else usual / 2
    low = not config.MAX_AGE_HOURS and usual and saved < least
    warning = ""
    if failed or low:
        warning = f"{name}: {'failed' if failed else 'looks broken'}, only {saved} postings"
    elif unread.pages and name not in PARTIAL:
        warning = f"{name}: {unread.pages} pages couldn't be read, some jobs may be missing until the next scan"
    # only a scan that read everything can tell that a job is gone
    db.record_run(con, name, run_started, saved, not (warning or config.MAX_AGE_HOURS or name in PARTIAL), warning)
    print(f"[{name}] {saved} postings saved")
    return warning


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m jobscraper", epilog=EXAMPLES,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", metavar="source|web|login|links",
                    help=f"sources to scrape (default: all): {', '.join(SOURCES)}")
    ap.add_argument("--hours", type=int, metavar="N", help="only what is new in the last N hours; sites that can't tell are read as usual")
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
    config.MAX_AGE_HOURS = args.hours

    lock = os.open(config.ROOT, os.O_RDONLY)  # held until we exit; two scans can't share the browser profile
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | (0 if args.wait else fcntl.LOCK_NB))
    except BlockingIOError:
        sys.exit("Another scan is running. Its jobs will show on the website; try again when it's done.")

    con = db.connect(str(config.DB_PATH))
    run_started = datetime.now().isoformat(timespec="seconds")
    names = [] if args.targets == ["links"] else args.targets or list(SOURCES)
    warnings = []

    def scan_beside(name: str) -> None:
        own = db.connect(str(config.DB_PATH))  # a connection belongs to one thread
        try:
            warnings.append(scan(own, None, name, run_started))
        finally:
            own.close()
    # different sites at the same time, never two requests to one site; daemon: Ctrl+C stops them too
    threads = [threading.Thread(target=scan_beside, args=(n,), daemon=True) for n in names if n in NO_BROWSER]
    for t in threads:
        t.start()
    with Browser(headless=config.HEADLESS and not args.show) as browser:
        for name in names:
            if name not in NO_BROWSER:
                warnings.append(scan(con, browser, name, run_started))
        for t in threads:
            t.join()
        if not args.targets or args.targets == ["links"]:
            tracked = {job.key for job, _, t in db.tracked_jobs(con) if t["status"] or t["deleted"]}
            links.check(con, browser, [r for r in web.open_rows(con) if r["eligible"] != "restricted" and r["key"] not in tracked
                                       and r.get("left_out") in (None, web.CLOSED)])

    new = [r for r in web.open_rows(con) if r["first_seen"] >= run_started and "left_out" not in r and r["eligible"] != "restricted"]
    print(f"{len(new)} new internships open to people in Romania. See them: uv run python -m jobscraper web")
    for w in filter(None, warnings):
        print(f"! {w}")


if __name__ == "__main__":
    main()
