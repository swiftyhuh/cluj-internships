"""When a job leaves the website."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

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
        return sorted(j.id for j in map(db.job, db.each_open_row(self.con, oldest)))

    def test_dropped_after_two_complete_scans_miss_it(self):
        self.scan("2026-12-02", ["a"])
        self.assertEqual(self.ids(), ["a", "b"])  # one miss can be a glitch
        self.scan("2026-12-03", ["a"])
        self.assertEqual(self.ids(), ["a"])

    def test_shortened_text_never_replaces_the_full_one(self):
        for text in ("full text of the job", "full te"):
            db.upsert(self.con, Job("s", "a", "u", "a", description=text), "2026-12-01")
        self.assertEqual(db.job(next(db.each_open_row(self.con, ""))).description, "full text of the job")

    def test_a_corrected_text_replaces_the_one_with_broken_letters(self):  # RemoteOK, stored before we mended them
        for text in ("We don\u00e2\u0080\u0099t mind where you live, as long as you like Java.", "We don\u2019t mind where you live, as long as you like Java."):
            db.upsert(self.con, Job("s", "a", "u", "a", description=text), "2026-12-01")
        self.assertNotIn("\u00e2", db.job(next(db.each_open_row(self.con, ""))).description)

    def test_a_watched_page_read_again_replaces_its_text(self):  # shorter, now that the cookie banner is cut
        for title, text in (("Software internship page, check if it's open", "We use cookies. Internship"), ("", "Internship")):
            db.upsert(self.con, Job("s", "page", "u", title, description=text), "2026-12-01")
        job = next(j for j in map(db.job, db.each_open_row(self.con, "")) if j.id == "page")
        self.assertEqual((job.title[:8], job.description), ("Software", "Internship"))

    def test_ejobs_text_without_the_sites_menus(self):  # "Reactualizat" once made every eJobs job ask for React
        page = ("Java Intern Acme Aplică extern Criterii job Full time Vezi mai multe Descrierea jobului You know Java.\n Good luck. "
                "Publicat 11 Dec. 2026 Reactualizat 28 Dec. 2026 Joburi similare Angular Developer Globex")
        db.upsert(self.con, Job("ejobs", "1", "u", "Java Intern", description=page), "2026-12-01")
        job = next(j for j in map(db.job, db.each_open_row(self.con, "")) if j.source == "ejobs")
        self.assertEqual(job.description, "You know Java.\n Good luck.")
        job.description = "Reactualizat, reactive, ReactJS"
        self.assertIn("React", describe(job)["tech"])
        job.description = "Reactualizat, reactive"
        self.assertNotIn("React", describe(job)["tech"])

    def test_found_when_saved_not_when_the_scan_began(self):
        # or a page opened during the scan counts the later jobs as already seen, and New never shows them
        self.assertGreater(next(db.each_open_row(self.con, ""))["first_seen"], "2026-12-01T23:59:59")
        first = next(db.each_open_row(self.con, ""))["first_seen"]
        self.scan("2026-12-02", ["a"])
        self.assertEqual(next(db.each_open_row(self.con, ""))["first_seen"], first)  # finding it again doesn't make it new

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
            self.assertEqual([(j.deadline, j.copies) for j in map(db.job, db.each_open_row(con, ""))], [("2027-01-10", "3")])


class Size(unittest.TestCase):
    TEXT = "Știi Java? You will write Java with our team in Cluj. " * 200

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "jobs.db"
        self.con = db.connect(str(self.path))
        self.addCleanup(self.con.close)

    def texts(self):
        return {j.id: j.description for j in map(db.job, db.each_open_row(self.con, ""))}

    def test_texts_take_less_room_and_come_back_whole(self):
        for i in range(100):
            db.upsert(self.con, Job("s", str(i), "u", "Java Intern", description=self.TEXT + str(i)), "2026-12-01")
        self.con.commit()
        self.assertEqual(self.texts(), {str(i): self.TEXT + str(i) for i in range(100)})
        self.assertLess(self.path.stat().st_size, 100 * len(self.TEXT) / 5)

    def test_an_older_database_keeps_its_texts_and_shrinks(self):
        for i in range(100):
            db.upsert(self.con, Job("s", str(i), "u", "Java Intern"), datetime.now().isoformat())
        self.con.execute("UPDATE jobs SET description = ?", (self.TEXT,))  # as it was stored before
        self.con.commit()
        self.assertEqual(self.texts()["7"], self.TEXT)
        before = self.path.stat().st_size
        db.tidy(self.con)
        self.assertEqual(set(self.texts().values()), {self.TEXT})
        self.assertLess(self.path.stat().st_size, before / 3)

    def test_only_jobs_long_gone_and_never_touched_are_removed(self):
        old, new = ((datetime.now() - timedelta(days=d)).isoformat() for d in (91, 89))
        for i, seen in (("old", old), ("applied", old), ("noted", old), ("deleted", old), ("unsaved", old), ("recent", new)):
            db.upsert(self.con, Job("s", i, "u", "Java Intern"), seen)
        db.track(self.con, "s:applied", "applied", "", "2026-09-01")
        db.track(self.con, "s:noted", "", "call Ana", "")
        db.track(self.con, "s:deleted", "", "", "", deleted="2026-09-01T10:00:00")
        db.track(self.con, "s:unsaved", "", "", "")
        db.record_link(self.con, "s:old", True, old)
        db.remember_sorted(self.con, [("s:old", "m", "{}"), ("tracked:s:applied", "m", "{}")])
        db.tidy(self.con)
        self.assertEqual(sorted(self.texts()), ["applied", "deleted", "noted", "recent", "unsaved"])
        self.assertEqual(db.closed_links(self.con), set())
        self.assertEqual((db.sorted_before(self.con, "s:"), len(db.sorted_before(self.con, "tracked:"))), ({}, 1))


if __name__ == "__main__":
    unittest.main()
