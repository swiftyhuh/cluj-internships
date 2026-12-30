"""The list of jobs, as the website shows it: which of the stored ones, why the others were left out, and one row for each job
found on several sites. A scan uses it too, to know which links to check."""
import json
import sqlite3
from datetime import date, datetime, timedelta
from hashlib import blake2b
from pathlib import Path
from threading import Lock

from . import classify, config, db, settings
from .classify import JUNIOR, UNPAID, describe, drop_reason, hidden, norm, same_job, worth_a_look
from .model import Job

CLOSED = "it's closed"
PASSED = "its last day to apply has passed"
ASKED = (UNPAID, JUNIOR)  # left out unless the user wants them, see settings.py
REPOST_DAYS = 90  # the same title found again this long after one you handled is a new round, not a copy

_lock = Lock()
_open: tuple = (None, [])


# the code that decides what a stored job becomes: a change to it sorts every job again
RULES = blake2b(b"".join(Path(f).read_bytes() for f in (classify.__file__, db.__file__, __file__)), digest_size=16).digest()


def sort_job(job: Job) -> tuple:
    """Why we don't want it ('' if we do), if it's worth a look anyway, and its labels when either may show it."""
    why = drop_reason(job)
    look = bool(why) and worth_a_look(job)
    return why, look, describe(job) if look or why in ("", *ASKED) else None


def sort_jobs(con: sqlite3.Connection, rows, sort, prefix: str = ""):
    """Yields (stored job, what sort says). Reading every text takes 10 seconds, 30 on battery, so each result is kept in the
    database, marked with the job's fields and the rules: only what changed is worked out again."""
    known, fresh = db.sorted_before(con, prefix), []
    for r in rows:
        fields = (v if isinstance(v, bytes) else (v or "").encode(errors="replace") for v in (r[c] for c in db.COLS))
        mark = blake2b(b"\0".join(fields), digest_size=16, key=RULES).hexdigest()
        old = known.get(prefix + r["key"])
        if old and old[0] == mark:
            yield r, json.loads(old[1])
            continue
        result = sort(db.job(r))
        fresh.append((prefix + r["key"], mark, json.dumps(result, ensure_ascii=False)))
        yield r, result
    if fresh:
        db.remember_sorted(con, fresh)


def open_rows(con: sqlite3.Connection) -> list[dict]:
    """Every wanted internship still open, plus those we left out but the user may check (left_out = why). Kept until a scan changes the jobs."""
    global _open
    with _lock:
        stamp = (*con.execute("SELECT MAX(last_seen), COUNT(*) FROM jobs WHERE source <> 'manual'").fetchone(),
                 *con.execute("SELECT COUNT(*) FROM jobs WHERE last_seen = (SELECT MAX(last_seen) FROM jobs)").fetchone(),
                 *con.execute("SELECT COUNT(*), SUM(complete) FROM runs").fetchone(),
                 *con.execute("SELECT MAX(checked), SUM(closed) FROM links").fetchone(), date.today())
        if _open[0] != stamp:
            oldest = (datetime.now() - timedelta(days=config.REPORT_DAYS)).isoformat(timespec="seconds")
            closed, pays, rows = db.closed_links(con), db.page_pay(con), []
            for r, (why, look, labels) in sort_jobs(con, db.each_open_row(con, oldest), sort_job):
                pay = pays.get(r["key"], "")
                if pay == "Unpaid" and not why:  # its text doesn't say so, its page does
                    why, look = UNPAID, True
                if r["key"] in closed and why in ("", *ASKED):
                    why = CLOSED
                elif why in ("", *ASKED) and "" < labels["deadline"] < date.today().isoformat():
                    why = PASSED
                if why in ("", CLOSED, PASSED, JUNIOR) or look:
                    rows.append({**labels, "key": r["key"], "first_seen": r["first_seen"], "description": db.job(r).description, "page_pay": pay,
                                 **({"left_out": why} if why else {})})
            _open = stamp, rows
        return _open[1]


def _days_between(earlier: str, later: str) -> int:
    return (date.fromisoformat(later[:10]) - date.fromisoformat(earlier[:10])).days


def build_rows(rows: list[dict], tracked: list[dict]) -> list[dict]:
    """Merge the same posting found on several sites. tracked: rows with a status, kept even when closed or unwanted."""
    keys = {t["key"] for t in tracked}
    rest = [r for r in rows if r["key"] not in keys]
    # the most useful copy represents the others
    rest.sort(key=lambda r: ("left_out" in r, r["place"] != "Cluj-Napoca", r["eligible"] != "yes", -len(r["description"])))
    merged: dict[tuple, dict] = {}
    for r in tracked + rest:
        # on-site in two cities is two jobs; so are two without a company's name
        here = r["mode"] == "remote" or r["place"] in ("Cluj-Napoca", "Not stated") or r["no_city"] or r["many_cities"]
        title, company = same_job(r["title"], r["company"])
        key = (title, company or r["key"], "" if here else norm(r["location"] or r["region"]))
        m = merged.get(key)
        if m and r.get("tracked"):  # two tracked applications never merge into one
            key, m = (*key, r["key"]), None
        elif m and m.get("tracked") and _days_between(m["first_seen"], r["first_seen"]) > REPOST_DAYS:
            key = (*key, "again")
            m = merged.get(key)
        if not m:
            merged[key] = {**r, "sources": [r["source"]]}
            continue
        m["sources"] = sorted({*m["sources"], r["source"]})
        for f in ("mode", "time"):
            if m[f] == "unknown":
                m[f] = r[f]
        for f in ("posted", "description", "deadline", "page_pay"):
            m[f] = m[f] or r[f]
        if r.get("left_out") != CLOSED:
            m["closed"] = False  # this copy is still listed
    return list(merged.values())


def all_rows(con: sqlite3.Connection) -> list[dict]:
    names = settings.load(con)["hidden"]
    rows = [r for r in open_rows(con) if not hidden(r["company"], names)]
    still_open = {r["key"] for r in rows if r.get("left_out") != CLOSED}
    pays, closed = db.page_pay(con), db.closed_links(con)
    unsure = ("manual", "linkedin")  # no scan reads all of these, so only a job's own page can say that it's closed
    tracked = [{**labels, "key": r["key"], "first_seen": r["first_seen"], "description": db.job(r).description, "page_pay": pays.get(r["key"], ""),
                **db.yours(r), "tracked": True, "closed": r["key"] in closed or r["source"] not in unsure and r["key"] not in still_open}
               for r, labels in sort_jobs(con, db.tracked_rows(con), describe, "tracked:")]
    return build_rows(rows, tracked)


def only_on(con: sqlite3.Connection, source: str) -> list[dict]:
    """The internships in Cluj that no other site has: what we would lose without this one."""
    return [r for r in all_rows(con) if r["sources"] == [source] and r["place"] == "Cluj-Napoca" and r["eligible"] != "restricted" and "left_out" not in r and not r.get("closed")]
