"""When a job leaves the website."""
import sqlite3
import tempfile
import unittest

from jobscraper import db
from jobscraper.classify import describe
from jobscraper.model import Job


class OpenJobs(unittest.TestCase):
    def setUp(self):
        self.con = db.connect(":memory:")
        self.addCleanup(self.con.close)
        self.scan("2026-12-01", ["a", "b"])

    def scan(self, day, ids, complete=True):
        for i in ids:
            db.upsert(self.con, Job("s", i, "u", i), day)
        db.record_run(self.con, "s", day, len(ids), complete)

    def ids(self, oldest="2026-11-15"):
        return sorted(j.id for j, _ in db.open_jobs(self.con, oldest))

    def test_dropped_after_two_complete_scans_miss_it(self):
        self.scan("2026-12-02", ["a"])
        self.assertEqual(self.ids(), ["a", "b"])  # one miss can be a glitch
        self.scan("2026-12-03", ["a"])
        self.assertEqual(self.ids(), ["a"])

    def test_shortened_text_never_replaces_the_full_one(self):
        for text in ("full text of the job", "full te"):
            db.upsert(self.con, Job("s", "a", "u", "a", description=text), "2026-12-01")
        self.assertEqual(db.open_jobs(self.con, "")[0][0].description, "full text of the job")

    def test_a_watched_page_read_again_replaces_its_text(self):  # shorter, now that the cookie banner is cut
        for title, text in (("Software internship page, check if it's open", "We use cookies. Internship"), ("", "Internship")):
            db.upsert(self.con, Job("s", "page", "u", title, description=text), "2026-12-01")
        job = next(j for j, _ in db.open_jobs(self.con, "") if j.id == "page")
        self.assertEqual((job.title[:8], job.description), ("Software", "Internship"))

    def test_ejobs_text_without_the_sites_menus(self):  # "Reactualizat" once made every eJobs job ask for React
        page = ("Java Intern Acme Aplică extern Criterii job Full time Vezi mai multe Descrierea jobului You know Java.\n Good luck. "
                "Publicat 11 Dec. 2026 Reactualizat 28 Dec. 2026 Joburi similare Angular Developer Globex")
        db.upsert(self.con, Job("ejobs", "1", "u", "Java Intern", description=page), "2026-12-01")
        job = next(j for j, _ in db.open_jobs(self.con, "") if j.source == "ejobs")
        self.assertEqual(job.description, "You know Java.\n Good luck.")
        job.description = "Reactualizat, reactive, ReactJS"
        self.assertIn("React", describe(job)["tech"])
        job.description = "Reactualizat, reactive"
        self.assertNotIn("React", describe(job)["tech"])

    def test_found_when_saved_not_when_the_scan_began(self):
        # or a page opened during the scan counts the later jobs as already seen, and New never shows them
        self.assertGreater(db.open_jobs(self.con, "")[0][1], "2026-12-01T23:59:59")
        first = db.open_jobs(self.con, "")[0][1]
        self.scan("2026-12-02", ["a"])
        self.assertEqual(db.open_jobs(self.con, "")[0][1], first)  # finding it again doesn't make it new

    def test_partial_or_broken_scans_drop_nothing(self):
        for day in ("2026-12-02", "2026-12-03", "2026-12-04"):
            self.scan(day, [], complete=False)
        self.assertEqual(self.ids(), ["a", "b"])
        self.assertEqual(self.ids(oldest="2026-12-02"), [])  # but nothing stays unseen forever
        self.assertEqual(db.usual_count(self.con, "s"), 2)

    def test_older_database_gets_the_new_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = sqlite3.connect(f"{tmp}/jobs.db")
            old.execute(f"CREATE TABLE jobs (key TEXT PRIMARY KEY, {', '.join(c + ' TEXT' for c in db.COLS[:-2])}, first_seen TEXT, last_seen TEXT)")
            old.close()
            con = db.connect(f"{tmp}/jobs.db")
            self.addCleanup(con.close)
            db.upsert(con, Job("s", "a", "u", "a", deadline="2027-01-10", copies="3"), "2026-12-01")
            self.assertEqual([(j.deadline, j.copies) for j, _ in db.open_jobs(con, "")], [("2027-01-10", "3")])


if __name__ == "__main__":
    unittest.main()
