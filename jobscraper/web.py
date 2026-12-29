"""The website: browse internships and track applications. Runs only on this computer (python -m jobscraper web)."""
import errno
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import webbrowser
from datetime import date, datetime, timedelta
from hashlib import blake2b
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import unquote

from . import classify, config, db, schedule, settings
from .classify import HIDDEN, JUNIOR, UNPAID, describe, drop_reason, hidden, norm, same_job, worth_a_look
from .model import Job
from .sources import SOURCES

PAGE = Path(__file__).with_name("web.html")
FONTS = {f"/fonts/{f.name}": f for f in PAGE.with_name("fonts").glob("*.woff2")}
TEXT = "/api/text?key="
PORT = 8766
HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
STATUSES = {"", "saved", "applied", "screen", "interview", "offer", "rejected", "ghosted", "dropped"}
CLOSED = "it's closed"
ASKED = (UNPAID, JUNIOR)  # left out unless the user wants them, see settings.py
REPOST_DAYS = 90  # the same title found again this long after one you handled is a new round, not a copy
EDITABLE = {"title", "company", "where", "hours", "length", "pay", "skills", "description"}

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
                if why in ("", CLOSED, JUNIOR) or look:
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
    pays = db.page_pay(con)
    tracked = [{**labels, "key": r["key"], "first_seen": r["first_seen"], "description": db.job(r).description, "page_pay": pays.get(r["key"], ""),
                **db.yours(r), "tracked": True, "closed": r["source"] != "manual" and r["key"] not in still_open}
               for r, labels in sort_jobs(con, db.tracked_rows(con), describe, "tracked:")]
    return build_rows(rows, tracked)


_texts: dict[str, str] = {}


def light_rows(con: sqlite3.Connection) -> list[dict]:
    """all_rows without the jobs' texts, 80% of the weight: the page asks for one when its job is opened (job_text).
    Only jobs open to the user keep theirs, because the page looks in it for reasons they can't apply (canApply)."""
    global _texts
    rows = all_rows(con)
    _texts = {r["key"]: r["description"] for r in rows}
    return [r if r["eligible"] == "yes" and r.get("left_out") in (None, *ASKED) else {k: v for k, v in r.items() if k != "description"}
            for r in rows]


def job_text(con: sqlite3.Connection, key: str) -> str | None:
    if key not in _texts:  # the website was restarted while the page stayed open
        light_rows(con)
    return _texts.get(key)


def key_for(url: str) -> tuple[str, str]:
    """A LinkedIn link gets the scraper's own id, so a job added by hand and the scraped one are the same job."""
    m = re.search(r"linkedin\.com/.*?(?:/view/(?:[^/?]*-)?|currentJobId=)(\d{8,})", url)
    return ("linkedin", m[1]) if m else ("manual", str(time.time_ns()))


def save(con: sqlite3.Connection, d: dict) -> None:
    """Store what changed in one job: what d doesn't mention stays, as another window may have changed it.
    Raises ValueError on anything unexpected."""
    now = con.execute("SELECT status, notes, applied_on FROM tracking WHERE key = ?", (str(d.get("key")),)).fetchone() or ("",) * 3
    values = [d.get("key", ""), *(d.get(k, old) for k, old in zip(("status", "notes", "applied_on"), now))]
    if not all(isinstance(v, str) for v in values):
        raise ValueError("bad data")
    key, status, notes, applied_on = values
    contact_on = d.get("contact_on")
    if status not in STATUSES or not all(isinstance(v, str) and re.fullmatch(r"(\d{4}-\d\d-\d\d)?", v)
                                         for v in (applied_on, contact_on or "")):
        raise ValueError("bad status or date")
    deleted = d.get("deleted")
    if deleted is not None and not (isinstance(deleted, str) and re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)?", deleted)):
        raise ValueError("bad deletion time")
    edits = d.get("edits")
    if edits is not None and not (isinstance(edits, dict) and edits.keys() <= EDITABLE
                                  and all(isinstance(v, str) for v in edits.values())):
        raise ValueError("bad edits")
    if not con.execute("SELECT 1 FROM jobs WHERE key = ?", (key,)).fetchone():
        raise ValueError("unknown job")
    db.track(con, key, status, notes, applied_on, edits, contact_on, deleted)


HAD = "Our scan had found this one too."


def scan_note(con: sqlite3.Connection, job: Job) -> str:
    """Did the scans have a job the user is adding by hand, and if not, why? Shows where coverage is missing."""
    def brand(j: Job) -> str:  # shortcut: first word of the name ("Bosch Romania" = "Bosch Group"), may mix up two companies
        return norm(j.company).partition(" ")[0]
    known = [j for j in db.scanned_jobs(con) if j.key == job.key or brand(j) == brand(job)]
    same = [j for j in known if j.key == job.key or j.url == job.url != "" or norm(j.title) == norm(job.title)]
    names = settings.load(con)["hidden"]
    reasons = [HIDDEN if hidden(j.company, names) else drop_reason(j) for j in same]
    if "" in reasons:
        return HAD
    if reasons:
        return f"Our scan read this one but left it out: {reasons[0]}."
    return (f"Our scan missed this one, though it reads other jobs from {job.company}." if known
            else f"Our scan missed this one: no site we read lists {job.company}.")


def add(con: sqlite3.Connection, d: dict) -> None:
    """Add an application found elsewhere."""
    title, company, url, location = (str(d.get(k, "")).strip() for k in ("title", "company", "url", "location"))
    if not title or not company or not re.fullmatch(r"(https?://\S+)?", url):
        raise ValueError("title and company are needed, and the link must start with http")
    job = Job(*key_for(url), url, title, company, location)
    if row := con.execute("SELECT deleted, status, notes FROM tracking WHERE key = ?", (job.key,)).fetchone():
        if not row["deleted"] and (row["status"] or row["notes"]):
            raise ValueError("this job is already in your list")
        # deleted or no longer tracked: bring it back, since nothing else may show it
        con.execute("UPDATE tracking SET deleted = '', status = COALESCE(NULLIF(status, ''), 'saved') WHERE key = ?", (job.key,))
        return con.commit()
    note = scan_note(con, job)  # before the job itself is stored
    db.upsert(con, job, datetime.now().isoformat(timespec="seconds"))
    db.track(con, job.key, "saved", "", "")
    con.execute("UPDATE tracking SET scan_note = ? WHERE key = ?", (note, job.key))
    con.commit()


def change_settings(con: sqlite3.Connection, d: dict) -> None:
    d = settings.check(d)
    now = settings.load(con)
    timers = [{**now, **d}[k] for k in ("scan_at", "quick")]
    if timers != [now["scan_at"], now["quick"]]:
        schedule.apply(*timers)  # first: if systemd can't, nothing is saved
    settings.store(con, d)


SCAN = [sys.executable, "-u", "-m", "jobscraper"]
_starting = Lock()
_scan: tuple = (None, "")  # the scan started from the website, and when


def scanning() -> bool:
    if _scan[0] and _scan[0].poll() is None:
        return True
    lock = os.open(config.ROOT, os.O_RDONLY)  # an automatic scan, or one from a terminal, holds it (see __main__.py)
    try:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(lock)


def scan_state(con: sqlite3.Connection) -> dict:
    """site: how many sites our own scan has begun to read."""
    global _scan
    running = scanning()
    if running and _scan[0] and _scan[0].poll() is not None:
        _scan = (None, "")  # another scan, not from here: how ours ended no longer matters
    child, since = _scan
    ours = bool(child) and child.poll() is None
    site = con.execute("SELECT COUNT(*) FROM runs WHERE started >= ?", (since,)).fetchone()[0] if ours else 0
    return {"scanning": running, "stamp": db.scan_stamp(con), "site": site, "sites": len(SOURCES), "failed": bool(child and child.poll())}


def start_scan(_con: sqlite3.Connection, _d: dict) -> None:
    global _scan
    with _starting:
        if scanning():
            raise ValueError("a scan is already running")
        _scan = subprocess.Popen(SCAN, cwd=config.ROOT), datetime.now().isoformat(timespec="seconds")


class Handler(BaseHTTPRequestHandler):
    def reply(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind if kind.startswith("font") else f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=31536000" if kind.startswith("font") else "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline';"
                                                    " script-src 'unsafe-inline'; connect-src 'self'; font-src 'self'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.headers.get("Host") not in HOSTS:  # another site pointing its own name at this computer
            return self.reply(403, b"{}")
        if self.path == "/":
            return self.reply(200, PAGE.read_bytes(), "text/html")
        if self.path in FONTS:
            return self.reply(200, FONTS[self.path].read_bytes(), "font/woff2")
        key = unquote(self.path.removeprefix(TEXT)) if self.path.startswith(TEXT) else None
        if key is None and self.path not in ("/api/jobs", "/api/settings", "/api/scan"):
            return self.reply(404, b"{}")
        con = db.connect(str(config.DB_PATH))
        try:
            data = {"text": job_text(con, key)} if key is not None else scan_state(con) if self.path == "/api/scan" else settings.load(con) if self.path == "/api/settings" else {"jobs": light_rows(con), **db.scan_info(con), "had": HAD, "settings": settings.load(con), "choices": settings.CHOICES}
        finally:
            con.close()
        self.reply(200 if data.get("text", "") is not None else 404, json.dumps(data, ensure_ascii=False).encode())

    def do_POST(self) -> None:
        # Another website open in the browser can't send JSON here without asking first, and we never say yes.
        if self.headers.get("Host") not in HOSTS or self.headers.get("Content-Type") != "application/json":
            return self.reply(403, b"{}")
        action = {"/api/save": save, "/api/add": add, "/api/settings": change_settings, "/api/scan": start_scan}.get(self.path)
        size = int(self.headers.get("Content-Length") or 0)
        if not action or size > 100_000:
            return self.reply(404, b"{}")
        con = db.connect(str(config.DB_PATH))
        try:
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("bad data")
            action(con, data)
            self.reply(200, b"{}")
        except ValueError as e:
            self.reply(400, json.dumps({"error": str(e)}).encode())
        finally:
            con.close()

    def log_message(self, *_args) -> None:
        pass


def serve() -> None:
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        print(f"The website is already running: http://localhost:{PORT}")
        webbrowser.open(f"http://localhost:{PORT}")
        return
    con = db.connect(str(config.DB_PATH))
    open_rows(con)  # so the first page load is instant
    con.close()
    print(f"Internships: http://localhost:{PORT}  (Ctrl+C to stop)")
    webbrowser.open(f"http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
