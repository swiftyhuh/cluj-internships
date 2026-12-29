"""Rough handling: nothing may disappear without a trace, and nothing of the user's may be lost. No network."""
import contextlib
import fcntl
import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from jobscraper import __main__ as cli
from jobscraper import classify, config, db, links, listing, web
from jobscraper.model import Job, Source
from jobscraper.sources import remote_boards


def job(source, id, title="Java Intern", company="Acme", location="Cluj-Napoca", **kw):
    return Job(source, id, f"https://x.y/{source}/{id}", title, company, location, **kw)


class Site(unittest.TestCase):
    """A temporary database, filled by cli.scan from fake sources, read the way the website reads it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for p in (mock.patch.object(config, "DB_PATH", self.tmp / "jobs.db"), mock.patch.object(listing, "_open", (None, []))):
            p.start()
            self.addCleanup(p.stop)
        self.con = db.connect(str(config.DB_PATH))
        self.addCleanup(self.con.close)
        self.clock = datetime.now() - timedelta(hours=1)

    def scan(self, **sites):
        """One scan run: site name -> the jobs it lists. Returns the warnings."""
        self.clock += timedelta(minutes=1)
        started, warnings = self.clock.isoformat(timespec="seconds"), []
        for name, listed in sites.items():
            source = listed if callable(listed) else lambda *_, listed=listed: listed
            with mock.patch.dict(cli.SOURCES, {name: Source(source)}), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                warnings.append(cli.scan(self.con, None, name, started))
        return [w for w in warnings if w]

    def rows(self, without=("Other",)):
        return [r for r in listing.all_rows(self.con) if r["company"] not in without]

    def mine(self, key, **kw):
        web.save(self.con, {"key": key, "status": "applied", "applied_on": "2026-12-01", "notes": "call Ana", **kw})


FILLER = job("a", "f", "Data Intern", "Other"), job("b", "f", "Data Intern", "Other")  # so that no scan looks broken


class Life(Site):
    def test_from_found_to_back_again(self):
        def both(*a, b=()):
            self.scan(a=[FILLER[0], *a], b=[FILLER[1], *b])

        def seen():
            return [(r["title"], r["company"], r.get("status", ""), r.get("closed", False), r["sources"]) for r in self.rows()]

        both(job("a", "1"))
        self.assertEqual(seen(), [("Java Intern", "Acme", "", False, ["a"])])
        both(job("a", "1"), b=[job("b", "1")])
        self.assertEqual(seen(), [("Java Intern", "Acme", "", False, ["a", "b"])])
        both(job("a", "1", company="Acme SRL"), b=[job("b", "1", company="Acme SRL")])
        self.assertEqual(seen(), [("Java Intern", "Acme SRL", "", False, ["a", "b"])])
        self.mine("a:1")
        both(job("a", "1", "Java Intern 2027", "Acme SRL"), b=[job("b", "1", "Java Intern 2027", "Acme SRL")])
        self.assertEqual(seen(), [("Java Intern 2027", "Acme SRL", "applied", False, ["a", "b"])])
        both()
        both()  # closed: two complete scans without it
        self.assertEqual(seen(), [("Java Intern 2027", "Acme SRL", "applied", True, ["a"])])
        both(job("a", "2", "Java Intern 2027", "Acme SRL"))  # posted again within weeks: the same application
        self.assertEqual(seen(), [("Java Intern 2027", "Acme SRL", "applied", False, ["a"])])
        (row,) = self.rows()
        self.assertEqual((row["key"], row["notes"], row["applied_on"]), ("a:1", "call Ana", "2026-12-01"))

        web = job("a", "9", "Web Intern", "Beta")
        both(web)
        found = self.rows()[-1]["first_seen"]
        both()
        self.assertIn("Web Intern", [r["title"] for r in self.rows()])  # one miss can be a glitch
        both()
        self.assertNotIn("Web Intern", [r["title"] for r in self.rows()])
        both(web)
        self.assertEqual([r["first_seen"] for r in self.rows() if r["title"] == "Web Intern"], [found])

    def test_a_scan_killed_or_a_full_disk_keeps_what_was_there(self):
        self.scan(a=[job("a", "1")])
        self.mine("a:1")
        code = """
import os, sys
from jobscraper import __main__ as cli, db
from jobscraper.model import Job, Source
def source(*_):
    yield Job("a", "2", "u", "Web Intern", "Beta", "Cluj-Napoca")
    os._exit(9)
cli.SOURCES["a"] = Source(source)
cli.scan(db.connect(sys.argv[1]), None, "a", sys.argv[2])
"""
        now = datetime.now().isoformat(timespec="seconds")
        done = subprocess.run([sys.executable, "-c", code, str(config.DB_PATH), now], capture_output=True,
                              cwd=Path(__file__).parent.parent)
        self.assertEqual(done.returncode, 9, done.stderr)
        self.assertEqual({(r["key"], r.get("notes", "")) for r in self.rows()}, {("a:1", "call Ana"), ("a:2", "")})

        self.clock = datetime.now()
        pages = self.con.execute("PRAGMA page_count").fetchone()[0]
        self.con.execute(f"PRAGMA max_page_count = {pages}")  # a full disk
        with contextlib.suppress(sqlite3.OperationalError):
            self.scan(a=[job("a", "3", description="x" * 100_000)])
        self.con.rollback()
        self.assertEqual({(r["key"], r.get("notes", "")) for r in self.rows()}, {("a:1", "call Ana"), ("a:2", "")})
        self.assertEqual(self.con.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_a_second_scan_is_refused_while_one_runs(self):
        lock = os.open(self.tmp, os.O_RDONLY)
        self.addCleanup(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        with mock.patch.object(config, "ROOT", self.tmp), mock.patch("sys.argv", ["jobscraper", "remotive"]), \
                mock.patch.object(cli, "Browser") as browser, self.assertRaisesRegex(SystemExit, "Another scan"):
            cli.main()
        browser.assert_not_called()

    def test_applications_of_an_older_database(self):
        path = self.tmp / "old.db"
        old = sqlite3.connect(path)
        old.executescript(
            f"CREATE TABLE jobs (key TEXT PRIMARY KEY, {', '.join(c + ' TEXT' for c in db.COLS[:-2])}, first_seen TEXT, last_seen TEXT);"
            "CREATE TABLE tracking (key TEXT PRIMARY KEY, status TEXT, notes TEXT, applied_on TEXT);"
            "INSERT INTO jobs (key, source, id, title, company, first_seen, last_seen)"
            " VALUES ('a:1', 'a', '1', 'Java Intern', 'Acme', '2020-01-01T10:00:00', '2020-01-01T10:00:00');"
            "INSERT INTO tracking VALUES ('a:1', 'applied', 'call Ana', '2020-01-02');")
        old.commit()
        old.close()
        con = db.connect(str(path))
        self.addCleanup(con.close)
        (row,) = listing.all_rows(con)
        self.assertEqual((row["status"], row["notes"], row["applied_on"], row["closed"]), ("applied", "call Ana", "2020-01-02", True))

    def test_odd_data_from_a_site(self):
        items = [{"id": 1, "url": "u", "position": "מתמחה Java Intern 🚀", "company": None, "location": None, "date": "2031-05-01"},
                 {"id": 2, "url": "u", "position": None, "company": "Nulls", "description": None},
                 {"id": 3, "url": "u", "position": "Web Intern", "company": "<script>x</script>", "date": "12/27/2026"},
                 {"id": 4, "url": "u", "position": "Data Intern " * 2000, "company": "Long", "description": "y" * 500_000},
                 {"id": 5, "url": "u", "position": "QA Intern", "company": "Twice"}, {"id": 5, "url": "u", "position": "QA Intern", "company": "Twice"}]
        with mock.patch.object(remote_boards, "get_json", return_value=items):
            self.assertEqual(self.scan(remoteok=remote_boards.remoteok), [])
        companies = sorted(r["company"] for r in self.rows())
        self.assertEqual(companies, ["", "<script>x</script>", "Long", "Twice"])
        with mock.patch.object(remote_boards, "get_json", return_value=[{"position": "no id"}, *items]):
            self.assertIn("failed", self.scan(remoteok=remote_boards.remoteok)[0])  # said, and nothing stored is lost
        self.assertEqual(sorted(r["company"] for r in self.rows()), companies)


class Lists(Site):
    def test_deleting_a_job_elsewhere_keeps_the_one_in_cluj(self):
        self.scan(a=[job("a", "1", "Software Engineer Intern", "Microsoft", "Iasi")])
        web.save(self.con, {"key": "a:1", "deleted": "2026-12-28T10:00:00"})
        self.scan(a=[job("a", "1", "Software Engineer Intern", "Microsoft", "Iasi"), job("a", "2", "Software Engineer Intern", "Microsoft")])
        self.assertIn(("Cluj-Napoca", ""), [(r["place"], r.get("deleted", "")) for r in self.rows()])

    def test_two_offers_without_a_company_stay_two(self):
        self.scan(ubb=[job("ubb", i, "Practica de vara", "", level="internship") for i in ("first", "second")])
        self.assertEqual(len(self.rows()), 2)

    def test_a_job_added_by_hand_can_be_found_again_after_unsaving(self):
        add = {"title": "Junior Developer", "company": "Zed", "url": "https://www.linkedin.com/jobs/view/4503104701"}
        web.add(self.con, add)
        web.save(self.con, {"key": "linkedin:4503104701", "status": ""})
        if not self.rows():
            web.add(self.con, add)
        self.assertEqual(len(self.rows()), 1)

    def test_a_job_that_came_back_shows_though_the_site_was_open_during_the_scan(self):
        first, second = job("a", "1"), job("a", "2", "Web Intern", "Beta")
        for listed in ([first, second], [first], [first]):
            self.scan(a=listed)
        self.assertEqual(len(self.rows()), 1)

        def source(*_):
            yield first
            listing.all_rows(self.con)  # the page is loaded while the scan runs
            yield second
        self.scan(a=source)
        self.assertEqual(len(self.rows()), 2)

    def test_pages_of_open_jobs_are_not_read_as_closed(self):
        texts = ("Applications are reviewed until the position is filled.",
                 "This posting stays open until the role has been filled.",
                 "The position is not available for visa sponsorship.",
                 "We are no longer accepting applications from the UK.")
        self.assertEqual([t for t in texts if links.says_closed(t)], [])


# (title, description, where) of an open, paid, CS internship in Cluj or open to Romania
def posting(title="Java Intern", description="", location="Cluj-Napoca", **kw):
    return Job("t", "1", "u", title, "Acme", location, description=description, **kw)


class Rules(unittest.TestCase):
    def wrong(self, postings):
        """Those the rules would keep out of "For me", with why."""
        out = []
        for j in postings:
            why, row = classify.drop_reason(j), classify.describe(j)
            if why or row["eligible"] != "yes" or row["langs"]:
                out.append((j.title, j.description, j.location, why or row["langs"] or row["eligible"]))
        return out

    def test_postings_read_right(self):
        self.assertEqual(self.wrong([
            posting("Working Student (m/f/d) Java"), posting("Software Engineer Co-op"), posting("Summer Internship - Software Engineer"),
            posting(location="Cluj Napoca"), posting(location="Cluj-Napoca / Bucharest"),
            posting(location="Remote", mode="remote", region="EU or Romania"), posting(description="No fee is required."),
        ]), [])

    def test_optional_languages_are_not_required(self):
        self.assertEqual(self.wrong(posting(description=d) for d in (
            "Very good English; German is a plus.", "Knowledge of German is a plus.",
            "Good English. German is nice to have.", "No German required.")), [])

    def test_paid_and_free_are_not_read_as_unpaid_or_fee(self):
        self.assertEqual(self.wrong(posting(description=d) for d in (
            "Paid internship. You can also take unpaid leave for exams.", "We never offer unpaid internships.",
            "This is not an unpaid internship.", "Parcare fără plată pentru colegi.", "Poți lua concediu neplătit în sesiune.",
            "Certification fees are paid by the company.", "Training fee: none.")), [])

    def test_internship_titles(self):
        self.assertEqual(self.wrong(posting(t) for t in (
            "Practicant Programator", "Program de stagii - Dezvoltare software", "Internship - Cloud Architect",
            "Software Engineering Intern, Lead Generation")), [])

    def test_software_titles_that_name_a_team(self):
        self.assertEqual(self.wrong([posting("Software Intern - Customer Platform"), posting("Developer Intern - Office 365")]), [])


if __name__ == "__main__":
    unittest.main()
