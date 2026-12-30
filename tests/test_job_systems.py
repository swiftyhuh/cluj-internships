"""Companies' own job systems: each against a hand-made sample with the system's fields (Dec 2026) and an invented company. No network."""
import contextlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from jobscraper import __main__ as cli
from jobscraper import config, db, listing
from jobscraper.model import Job
from jobscraper.sources import SOURCES, freehire, job_systems

RUN = "2026-12-30T13:00:00"
RUN_NOW = datetime.now().isoformat(timespec="seconds")


class JobSystems(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.object(config, "DB_PATH", Path(folder.name) / "jobs.db"), mock.patch.object(job_systems, "BY_HAND", {}),
                      mock.patch.object(job_systems, "allowed", lambda url: "closed" not in url)):
            patch.start()
            self.addCleanup(patch.stop)
        self.con = db.connect(str(config.DB_PATH))
        self.addCleanup(self.con.close)

    def freehire_found(self, board, location="Cluj-Napoca", company="Acme"):
        db.upsert(self.con, Job("freehire", board, "u", "Accountant", company, location, board=board), RUN)
        self.con.commit()

    def read(self, system, answers, have=lambda key: False):
        """What the reader finds when these addresses, and no others, answer."""
        self.asked = []

        def answer(url, *_, **__):
            self.asked.append(url)
            return answers.get(url)
        with mock.patch.object(job_systems, "get_text", answer), contextlib.redirect_stdout(None):
            return list(SOURCES[system].read(None, have))

    def test_a_company_freehire_shows_in_cluj_is_read_directly_from_then_on(self):
        def row(board, city):
            return {"public_slug": board, "title": "Accountant", "company": "Acme", "location": city, "source": "teamtailor", "external_id": f"{board}:719"}

        def api(url, params=None, **_):
            hits = [row("jobs.acme.ro", "Cluj-Napoca, CJ"), row("jobs.berlin.de", "Berlin")] if "cities" in params else []
            return {"data": hits, "meta": {"total": len(hits)}}
        with mock.patch.object(freehire, "get_json", api), contextlib.redirect_stdout(None):
            for job in freehire.fetch(None, None):
                db.upsert(self.con, job, RUN)
        self.con.commit()
        self.con.execute("DELETE FROM jobs")  # freehire no longer has it
        self.con.commit()
        self.read("teamtailor", {})
        self.assertEqual(self.asked, ["https://jobs.acme.ro/jobs.rss?per_page=500"])

    def test_a_company_added_by_hand_is_read_too_and_only_once(self):
        self.freehire_found("teamtailor:jobs.acme.ro")
        with mock.patch.object(job_systems, "BY_HAND", {"teamtailor:jobs.acme.ro": "Acme", "teamtailor:jobs.globex.ro": "Globex", "lever:initech": "Initech"}):
            self.read("teamtailor", {})
        self.assertEqual(self.asked, ["https://jobs.acme.ro/jobs.rss?per_page=500", "https://jobs.globex.ro/jobs.rss?per_page=500"])

    def test_a_company_that_asks_programs_to_stay_out_is_not_read(self):
        self.freehire_found("teamtailor:jobs.closed.ro")
        self.assertEqual((self.read("teamtailor", {}), self.asked), ([], []))

    def test_teamtailor(self):
        self.freehire_found("teamtailor:jobs.acme.ro")
        feed = """<?xml version="1.0"?><rss xmlns:tt="https://teamtailor.com/locations"><channel><item><title>QA Intern &amp; Tester</title>
          <description>&lt;p&gt;Paid internship&lt;/p&gt;</description><pubDate>Mon, 09 Feb 2026 00:17:57 +0200</pubDate>
          <link>https://jobs.acme.ro/jobs/719-qa-intern</link><remoteStatus>hybrid</remoteStatus><tt:locations>
          <tt:location><tt:name>HQ</tt:name><tt:city>Cluj-Napoca</tt:city><tt:country>Romania</tt:country></tt:location>
          <tt:location><tt:name>Office</tt:name><tt:city>Iași</tt:city><tt:country>Romania</tt:country></tt:location></tt:locations></item>
          <item><title>Junior Developer</title><description/><pubDate>Tue, 10 Feb 2026 13:17:57 +0200</pubDate>
          <link>https://jobs.acme.ro/jobs/720-developer</link><remoteStatus>fully</remoteStatus></item></channel></rss>"""
        self.assertEqual(self.read("teamtailor", {"https://jobs.acme.ro/jobs.rss?per_page=500": feed}), [
            Job("teamtailor", "719", "https://jobs.acme.ro/jobs/719-qa-intern", "QA Intern & Tester", "Acme",
                "Cluj-Napoca, Romania; Iași, Romania", "hybrid", posted="2026-02-09", description="Paid internship", board="teamtailor:jobs.acme.ro"),
            Job("teamtailor", "720", "https://jobs.acme.ro/jobs/720-developer", "Junior Developer", "Acme", "", "remote",
                posted="2026-02-10", board="teamtailor:jobs.acme.ro")])


    def test_workable(self):
        self.freehire_found("workable:acme")
        feed = json.dumps({"name": "ACME SRL", "jobs": [
            {"title": "Java Intern", "shortcode": "A9F", "url": "https://apply.workable.com/j/A9F", "telecommuting": False, "employment_type": "Part-time",
             "experience": "Internship", "published_on": "2026-03-24", "city": "Cluj-Napoca", "country": "Romania", "description": "<p>Paid</p>",
             "locations": [{"city": "Cluj-Napoca", "country": "Romania"}, {"city": "", "country": "Germany"}]},
            {"title": "Junior Tester", "shortcode": "B1", "url": "https://apply.workable.com/j/B1", "telecommuting": True, "employment_type": "", "experience": None,
             "published_on": "2026-03-25", "city": None, "country": "Romania", "locations": [], "description": None}]})
        self.assertEqual(self.read("workable", {"https://apply.workable.com/api/v1/widget/accounts/acme?details=true": feed}), [
            Job("workable", "A9F", "https://apply.workable.com/j/A9F", "Java Intern", "Acme", "Cluj-Napoca, Romania; Germany", "", "part-time", "internship",
                posted="2026-03-24", description="Paid", board="workable:acme"),
            Job("workable", "B1", "https://apply.workable.com/j/B1", "Junior Tester", "Acme", "Romania", "remote", posted="2026-03-25", board="workable:acme")])


    def test_greenhouse(self):
        self.freehire_found("greenhouse:acme")
        feed = json.dumps({"jobs": [{"id": 815, "title": "QA Intern ", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/815", "location": {"name": "Cluj-Napoca, Hybrid"},
                                     "first_published": "2026-08-25T04:00:30-04:00", "application_deadline": "2027-01-10T00:00:00-05:00", "content": "&lt;p&gt;Paid&lt;/p&gt;"}]})
        self.assertEqual(self.read("greenhouse", {"https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true": feed}), [
            Job("greenhouse", "815", "https://job-boards.greenhouse.io/acme/jobs/815", "QA Intern", "Acme", "Cluj-Napoca, Hybrid", "hybrid",
                posted="2026-08-25", description="Paid", deadline="2027-01-10", board="greenhouse:acme")])


    def test_lever(self):
        self.freehire_found("lever:acme")
        feed = json.dumps([{"id": "d86", "text": "Data Intern", "hostedUrl": "https://jobs.lever.co/acme/d86", "createdAt": 1773147420777, "workplaceType": "hybrid",
                            "categories": {"commitment": "Internship, part-time", "location": "Cluj-Napoca", "allLocations": ["Cluj-Napoca", "Iași"]},
                            "description": "<div>About</div>", "lists": [{"text": "You have", "content": "<li>SQL</li>"}], "additional": "<div>Paid</div>"}])
        self.assertEqual(self.read("lever", {"https://api.lever.co/v0/postings/acme?mode=json": feed}), [
            Job("lever", "d86", "https://jobs.lever.co/acme/d86", "Data Intern", "Acme", "Cluj-Napoca; Iași", "hybrid", "part-time", "internship",
                posted="2026-03-10", description="About\n\nYou have\n\n• SQL \nPaid", board="lever:acme")])


    def test_recruitee(self):
        self.freehire_found("recruitee:acme")
        feed = json.dumps({"offers": [{"id": 27, "title": "Web Intern", "careers_url": "https://acme.recruitee.com/o/web-intern", "location": "Cluj-Napoca, Cluj, Romania",
                                       "locations": [{"name": "Cluj-Napoca", "country": "Romania"}, {"name": "Oradea", "country": "Romania"}], "remote": False, "hybrid": True, "on_site": False,
                                       "employment_type_code": "internship", "published_at": "2026-09-15 11:52:53 UTC", "close_at": None, "description": "<p>PHP</p>", "requirements": "<p>Paid</p>"}]})
        self.assertEqual(self.read("recruitee", {"https://acme.recruitee.com/api/offers/": feed}), [
            Job("recruitee", "27", "https://acme.recruitee.com/o/web-intern", "Web Intern", "Acme", "Cluj-Napoca, Romania; Oradea, Romania", "hybrid", "", "internship",
                posted="2026-09-15", description="PHP\n\nPaid", board="recruitee:acme")])


    def test_personio(self):
        self.freehire_found("personio:acme")
        feed = """<?xml version="1.0"?><workzag-jobs><position><id>244</id><office>Cluj-Napoca</office><additionalOffices><office>Remote Germany</office></additionalOffices>
          <name>AI Working Student</name><jobDescriptions><jobDescription><name>Tasks</name><value><![CDATA[<p>Python</p>]]></value></jobDescription></jobDescriptions>
          <employmentType>working_student</employmentType><schedule>part-time</schedule><createdAt>2026-11-28T10:42:55+00:00</createdAt></position></workzag-jobs>"""
        self.assertEqual(self.read("personio", {"https://acme.jobs.personio.com/xml": feed}), [
            Job("personio", "244", "https://acme.jobs.personio.com/job/244", "AI Working Student", "Acme", "Cluj-Napoca; Remote Germany", "remote", "part-time", "internship",
                posted="2026-11-28", description="Tasks\n\nPython", board="personio:acme")])


    def test_ashby(self):
        self.freehire_found("ashby:Acme")
        job = {"id": "23c", "title": "ML Intern", "jobUrl": "https://jobs.ashbyhq.com/Acme/23c", "location": "Cluj-Napoca", "secondaryLocations": [{"location": "Romania Remote"}], "isListed": True,
               "workplaceType": "Remote", "employmentType": "Intern", "publishedAt": "2026-04-10T11:34:14.207+00:00", "descriptionHtml": "<p>Paid</p>"}
        feed = json.dumps({"jobs": [job, {**job, "id": "hidden", "isListed": False}]})
        self.assertEqual(self.read("ashby", {"https://api.ashbyhq.com/posting-api/job-board/Acme": feed}), [
            Job("ashby", "23c", "https://jobs.ashbyhq.com/Acme/23c", "ML Intern", "Acme", "Cluj-Napoca; Romania Remote", "remote", "", "internship",
                posted="2026-04-10", description="Paid", board="ashby:Acme")])


    def test_bamboohr_opens_only_new_internships_for_their_text(self):
        self.freehire_found("bamboohr:acme")
        def job(id, title, **kw):
            return {"id": id, "jobOpeningName": title, "employmentStatusLabel": "Part-Time", "locationType": "2", "location": {"city": "Cluj-Napoca", "state": "Cluj"}, "atsLocation": {"city": None, "state": None, "country": None}, **kw}
        detail = json.dumps({"result": {"jobOpening": {"description": "<p>Paid</p>", "datePosted": "2026-12-20"}}})
        jobs = self.read("bamboohr", {"https://acme.bamboohr.com/careers/list": json.dumps({"result": [job("80", "Java Internship"), job("81", "QA Internship"), job("82", "Accountant", locationType="1")]}),
                                      "https://acme.bamboohr.com/careers/80/detail": detail}, have=lambda key: key == "bamboohr:81")
        self.assertEqual(self.asked[1:], ["https://acme.bamboohr.com/careers/80/detail"])
        self.assertEqual(jobs[0], Job("bamboohr", "80", "https://acme.bamboohr.com/careers/80", "Java Internship", "Acme", "Cluj-Napoca, Cluj", "hybrid", "part-time",
                                      posted="2026-12-20", description="Paid", board="bamboohr:acme"))
        self.assertEqual([(j.title, j.mode) for j in jobs[1:]], [("QA Internship", "hybrid"), ("Accountant", "remote")])

    def test_a_company_whose_list_is_broken_stops_nobody_and_closes_no_job(self):
        for board in ("bad", "changed", "good"):
            self.freehire_found(f"greenhouse:{board}")
        good = json.dumps({"jobs": [{"id": 1, "title": "QA Intern", "absolute_url": "u", "location": {"name": "Cluj-Napoca"}, "first_published": "2026-12-01", "content": ""}]})
        answers = {"bad": "<html>Moved</html>", "changed": '{"jobs": [{"id": 2}]}', "good": good}
        with mock.patch.object(job_systems, "get_text", lambda url, **_: answers[url.split("/")[5]]), contextlib.redirect_stdout(None):
            warning = cli.scan(self.con, None, "greenhouse", RUN)
        self.assertEqual([j["title"] for j in self.con.execute("SELECT title FROM jobs WHERE source = 'greenhouse'")], ["QA Intern"])
        self.assertIn("2 pages couldn't be read", warning)

    def test_what_only_freehire_found_in_cluj_is_named(self):
        for source, title in (("freehire", "Java Intern"), ("freehire", "QA Intern"), ("greenhouse", "QA Intern")):
            db.upsert(self.con, Job(source, title, "https://acme.ro/" + title, title, "Acme", "Cluj-Napoca", description="Paid internship"), RUN_NOW)
        db.upsert(self.con, Job("freehire", "far", "https://acme.ro/far", "Data Intern", "Acme", "Remote", "remote", description="Paid internship"), RUN_NOW)
        self.con.commit()
        self.assertEqual([r["title"] for r in listing.only_on(self.con, "freehire")], ["Java Intern"])

    def test_of_a_worldwide_list_only_what_the_app_can_show_is_kept(self):
        self.freehire_found("greenhouse:acme")
        jobs = [("Accountant", "Cluj-Napoca"), ("Accountant", "Berlin"), ("Data Intern", "Berlin"), ("Junior Java Developer", "Remote"), ("Senior Java Developer", "Remote")]
        feed = json.dumps({"jobs": [{"id": i, "title": title, "absolute_url": "u", "location": {"name": where}, "first_published": "2026-12-01", "content": ""} for i, (title, where) in enumerate(jobs)]})
        got = self.read("greenhouse", {"https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true": feed})
        self.assertEqual([(j.title, j.location) for j in got], [jobs[0], jobs[2], jobs[3]])

    def test_lever_keeps_european_companies_at_another_address(self):
        self.freehire_found("lever:acme")
        self.read("lever", {})
        self.assertEqual(self.asked, ["https://api.lever.co/v0/postings/acme?mode=json", "https://api.eu.lever.co/v0/postings/acme?mode=json"])


if __name__ == "__main__":
    unittest.main()
