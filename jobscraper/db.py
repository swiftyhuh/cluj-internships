import json
import re
import sqlite3
import zlib
from collections.abc import Iterator
from dataclasses import fields
from datetime import datetime, timedelta

from .classify import CLUJ, norm
from .model import Job

COLS = [f.name for f in fields(Job) if f.name != "board"]
LOW = "looks broken"  # in the warning of a scan that found far fewer postings than usual
KEEP_DAYS = 90  # they left the website long before, see REPORT_DAYS
# An eJobs page repeats its menus before the text and lists other companies' jobs after it. Cut when read, so stored jobs are clean too.
EJOBS_TEXT = re.compile(r"Descrierea jobului\s+(.+?)\s*(?:Publicat \d{1,2} \w+\.? \d{4}\b.*)?$", re.S)


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=60)  # another run may be writing; wait instead of failing
    con.row_factory = sqlite3.Row
    con.execute(
        f"CREATE TABLE IF NOT EXISTS jobs (key TEXT PRIMARY KEY, {', '.join(c + ' TEXT' for c in COLS)},"
        " first_seen TEXT, last_seen TEXT)"
    )
    con.execute("CREATE TABLE IF NOT EXISTS sorted (key TEXT PRIMARY KEY, mark TEXT, result TEXT)")
    con.execute("CREATE INDEX IF NOT EXISTS jobs_seen ON jobs (last_seen, source)")  # is there anything new? asked on every load
    # complete = the scan covered everything the site lists, so a job it didn't return is probably closed
    con.execute("CREATE TABLE IF NOT EXISTS runs (source TEXT, started TEXT, saved INTEGER, complete INTEGER,"
                " warning TEXT, PRIMARY KEY (source, started))")
    # jobs whose own page we opened (links.py)
    con.execute("CREATE TABLE IF NOT EXISTS links (key TEXT PRIMARY KEY, closed INTEGER, checked TEXT)")
    # the user's applications; status '' = none
    con.execute("CREATE TABLE IF NOT EXISTS tracking (key TEXT PRIMARY KEY, status TEXT, notes TEXT, applied_on TEXT,"
                " edits TEXT, contact_on TEXT, scan_note TEXT, deleted TEXT)")
    # companies that had a job in Cluj, on a job system: read directly from then on (sources/job_systems.py)
    con.execute("CREATE TABLE IF NOT EXISTS boards (board TEXT PRIMARY KEY, company TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, data TEXT)")  # one row, see settings.py
    for table, columns in (("tracking", ("edits", "contact_on", "scan_note", "deleted")), ("jobs", COLS), ("links", ("pay",))):
        have = [c["name"] for c in con.execute(f"PRAGMA table_info({table})")]
        for column in columns:  # added after the first version
            if column not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    # until 29 December 2026 these counted as complete; they list only a week, and those scans would keep hiding open jobs
    wrong = "complete AND source IN ('arbeitnow', 'jobicy', 'remoteok')"
    if con.execute(f"SELECT 1 FROM runs WHERE {wrong}").fetchone():
        con.execute(f"UPDATE runs SET complete = 0 WHERE {wrong}")
        con.commit()
    return con


def _pack(text: str) -> bytes | str:
    """Job texts are most of the database, and take less than half the room packed."""
    return zlib.compress(text.encode()) if text else ""


def _unpack(stored: bytes | str | None) -> str:
    return zlib.decompress(stored).decode() if isinstance(stored, bytes) else stored or ""  # str: from an older version


def has_description(con: sqlite3.Connection, key: str) -> bool:
    row = con.execute("SELECT description FROM jobs WHERE key = ?", (key,)).fetchone()
    return bool(row and row["description"])


def upsert(con: sqlite3.Connection, job: Job, now: str) -> None:
    # A field the source left empty this time keeps its stored value (e.g. description fetched on an earlier run).
    updates = ", ".join(f"{c} = COALESCE(NULLIF(excluded.{c}, ''), jobs.{c})" for c in COLS)
    # some lists only carry the start of the text: then keep the longer one. A little shorter is a corrected text.
    # ...except a watched company page, read again (it sends no title, see companies.py): there the newest text counts
    row = con.execute("SELECT description FROM jobs WHERE key = ?", (job.key,)).fetchone() if job.title else None
    old = _unpack(row["description"]) if row else ""
    text = old if len(job.description) < 0.9 * len(old) else job.description
    con.execute(
        f"INSERT INTO jobs (key, {', '.join(COLS)}, first_seen, last_seen)"
        f" VALUES (?, {', '.join('?' * len(COLS))}, ?, ?)"
        f" ON CONFLICT(key) DO UPDATE SET {updates}, last_seen = excluded.last_seen",
        # first_seen is the real time, not the scan's start: the site's New tab compares it with when the page was opened
        (job.key, *(_pack(text) if c == "description" else getattr(job, c) for c in COLS), datetime.now().isoformat(timespec="seconds"), now),
    )
    if job.board and CLUJ.search(norm(job.location)):
        con.execute("INSERT OR IGNORE INTO boards VALUES (?, ?)", (job.board, job.company))


def record_run(con: sqlite3.Connection, source: str, started: str, saved: int, complete: bool,
               warning: str = "") -> None:
    con.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?)", (source, started, saved, complete, warning))
    con.commit()


def sorted_before(con: sqlite3.Connection, prefix: str) -> dict[str, tuple[str, str]]:
    """Job key -> (mark, result) of the last time it was sorted, see listing.py."""
    return {r["key"]: (r["mark"], r["result"]) for r in con.execute("SELECT * FROM sorted WHERE key >= ? AND key < ?", (prefix, prefix + "\uffff"))}


def remember_sorted(con: sqlite3.Connection, results: list[tuple[str, str, str]]) -> None:
    try:
        con.executemany("INSERT OR REPLACE INTO sorted VALUES (?, ?, ?)", results)
        con.commit()
    except sqlite3.OperationalError:  # read-only, or a scan is writing: they are only worked out again next time
        con.rollback()


def tidy(con: sqlite3.Connection) -> None:
    """Drop the jobs no scan has seen for KEEP_DAYS, except those the user ever touched, and give the room back to the disk."""
    con.execute("DELETE FROM jobs WHERE last_seen < ? AND key NOT IN (SELECT key FROM tracking)",
                ((datetime.now() - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds"),))
    con.execute("DELETE FROM links WHERE key NOT IN (SELECT key FROM jobs)")
    con.execute("DELETE FROM sorted WHERE key NOT IN (SELECT key FROM jobs UNION ALL SELECT 'tracked:' || key FROM jobs)")
    unpacked = con.execute("SELECT key, description FROM jobs WHERE typeof(description) = 'text' AND description <> ''").fetchall()
    con.executemany("UPDATE jobs SET description = ? WHERE key = ?", [(_pack(r["description"]), r["key"]) for r in unpacked])
    con.commit()
    con.execute("VACUUM")


def boards(con: sqlite3.Connection, system: str) -> list[tuple[str, str]]:
    """The lists of this job system that we know: (which one, its company)."""
    return [(r["board"].partition(":")[2], r["company"]) for r in con.execute("SELECT * FROM boards WHERE board LIKE ? ORDER BY board", (f"{system}:%",))]


def last_run(con: sqlite3.Connection, source: str) -> str:
    return con.execute("SELECT MAX(started) FROM runs WHERE source = ?", (source,)).fetchone()[0] or ""


def found(con: sqlite3.Connection, source: str, started: str) -> list[Job]:
    """What a run has saved so far."""
    return [job(r) for r in con.execute("SELECT * FROM jobs WHERE source = ? AND last_seen = ?", (source, started))]


def usual_count(con: sqlite3.Connection, source: str) -> int:
    """How many postings the last complete scan returned (before any: how many are stored). One that found far fewer counts
    too, unless it found none: if the next finds as few, the site really shrank."""
    row = con.execute("SELECT saved FROM runs WHERE source = ? AND (complete OR saved AND warning LIKE ?) ORDER BY started DESC",
                      (source, f"%{LOW}%")).fetchone()
    return row[0] if row else con.execute("SELECT COUNT(*) FROM jobs WHERE source = ?", (source,)).fetchone()[0]


def each_open_row(con: sqlite3.Connection, oldest: str) -> Iterator[sqlite3.Row]:
    """Jobs not missed by both of their source's last two complete scans, and seen since `oldest`. As stored, for job(): unpacking
    all their texts takes longer than the rest of a page load."""
    yield from con.execute(
        "SELECT * FROM jobs WHERE last_seen >= ? AND last_seen >= COALESCE((SELECT started FROM runs"
        " WHERE source = jobs.source AND complete ORDER BY started DESC LIMIT 1 OFFSET 1), '')", (oldest,))


def record_link(con: sqlite3.Connection, key: str, closed: bool | None, now: str, pay: str = "") -> None:
    """closed: None = can't tell. pay: what the page says about it, see classify.pay_on_page.
    A page that can't be read this time keeps what it said before."""
    con.execute("INSERT INTO links (key, closed, checked, pay) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET closed = COALESCE(excluded.closed, closed),"
                " checked = excluded.checked, pay = COALESCE(NULLIF(excluded.pay, ''), pay)", (key, closed, now, pay))
    con.commit()


def page_pay(con: sqlite3.Connection) -> dict[str, str]:
    return {r[0]: r[1] for r in con.execute("SELECT key, pay FROM links WHERE pay <> ''")}


def closed_links(con: sqlite3.Connection, since: str = "") -> set[str]:
    """Jobs whose own page said they're closed when we last opened it."""
    return {r[0] for r in con.execute("SELECT key FROM links WHERE closed AND checked >= ?", (since,))}


def scanned_jobs(con: sqlite3.Connection) -> list[Job]:
    """Everything the scans ever read, wanted or not."""
    # a job added by hand can carry a scraped site's key; only scans stamp last_seen with a run's start time
    return [job(r) for r in con.execute("SELECT * FROM jobs WHERE last_seen IN (SELECT started FROM runs)"
                                         " OR last_seen < (SELECT MIN(started) FROM runs)")]


def job(r: sqlite3.Row) -> Job:
    j = Job(**{c: r[c] or "" for c in COLS} | {"description": _unpack(r["description"])})
    if j.source == "ejobs" and (text := EJOBS_TEXT.search(j.description)):
        j.description = text[1]
    return j


def track(con: sqlite3.Connection, key: str, status: str, notes: str, applied_on: str, edits: dict | None = None,
          contact_on: str | None = None, deleted: str | None = None) -> None:
    """edits: texts the user rewrote, kept apart from the job so scans don't undo them. contact_on: last follow-up or
    answer. deleted: when the user put it in the trash, '' = it isn't there; the rest stays, so it can be restored.
    None = leave it as it is."""
    con.execute("INSERT INTO tracking (key, status, notes, applied_on, edits, contact_on, deleted)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET status = excluded.status, notes = excluded.notes,"
                " applied_on = excluded.applied_on, edits = COALESCE(excluded.edits, edits),"
                " contact_on = COALESCE(excluded.contact_on, contact_on), deleted = COALESCE(excluded.deleted, deleted)",
                (key, status, notes, applied_on, None if edits is None else json.dumps(edits, ensure_ascii=False), contact_on, deleted))
    con.commit()


def tracked_rows(con: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every job the user gave a status or notes, or deleted, however old. As stored, for job() and yours()."""
    return con.execute("SELECT jobs.*, status, notes, applied_on, edits, contact_on, scan_note, deleted FROM tracking JOIN jobs USING (key)"
                       " WHERE status <> '' OR notes <> '' OR deleted <> ''").fetchall()


def yours(r: sqlite3.Row) -> dict:
    """What the user did with a tracked job."""
    return {**{c: r[c] or "" for c in ("status", "notes", "applied_on", "contact_on", "scan_note", "deleted")}, "edits": json.loads(r["edits"] or "{}")}


def scan_stamp(con: sqlite3.Connection) -> str:
    """Changes with every scan, whoever started it: an open page sees that it's behind."""
    return repr([*con.execute("SELECT MAX(started), SUM(saved), SUM(complete) FROM runs").fetchone(),
                 *con.execute("SELECT MAX(checked), SUM(closed) FROM links").fetchone()])


def scan_info(con: sqlite3.Connection) -> dict:
    """When we last scanned, and what went wrong in each site's latest scan."""
    latest = con.execute("SELECT warning, MAX(started) FROM runs GROUP BY source").fetchall()
    return {"stamp": scan_stamp(con), "scanned": max((r[1] for r in latest), default=""), "warnings": [r[0] for r in latest if r[0]]}
