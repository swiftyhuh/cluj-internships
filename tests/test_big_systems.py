"""The big companies' job systems: each against a hand-made sample with the system's fields (Dec 2026) and an invented company. No network."""
import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobscraper import config, db
from jobscraper.model import Job
from jobscraper.sources import SOURCES, big_systems, job_systems


class BigSystems(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.object(config, "DB_PATH", Path(folder.name) / "jobs.db"), mock.patch.object(job_systems, "BY_HAND", {}),
                      mock.patch.object(big_systems, "allowed", lambda url: "closed" not in url)):
            patch.start()
            self.addCleanup(patch.stop)
        self.con = db.connect(str(config.DB_PATH))
        self.addCleanup(self.con.close)

    def read(self, system, board, answer, have=lambda key: False):
        """What the reader finds; answer: (url, params, body) -> what the site says."""
        db.upsert(self.con, Job("freehire", board, "u", "Accountant", "Acme", "Cluj-Napoca", board=f"{system}:{board}"), "2026-12-30")
        self.con.commit()
        self.asked = []

        def ask(url, params=None, *, body=None, **_):
            self.asked.append((url, params, body))
            return answer(url, params, body)
        with mock.patch.object(big_systems, "get_json", ask), mock.patch.object(big_systems, "get_text", ask), contextlib.redirect_stdout(None):
            return list(SOURCES[system].read(None, have))

    def test_a_company_that_asks_programs_to_stay_out_is_not_read(self):
        for system, board in (("oracle", "closed.oraclecloud.com/CX_1"), ("phenom", "closed.phenompeople.com"), ("successfactors", "jobs.closed.com")):
            self.assertEqual((self.read(system, board, None), self.asked), ([], []))

    def oracle(self, finder_answers):
        """answers: what the finder has to contain -> (total, titles) of a page, or a job's own page."""
        def job(title):
            return {"Id": title[:2], "Title": title, "PostedDate": "2026-12-21", "PrimaryLocation": "Vienna, Austria", "WorkplaceTypeCode": "ORA_HYBRID",
                    "secondaryLocations": [{"Name": "CLUJ NAPOCA, Romania"}]}

        def answer(url, params, _):
            found = next(a for part, a in finder_answers.items() if part in params["finder"])
            return {"items": [found if isinstance(found, dict) else {"TotalJobsCount": found[0], "requisitionList": [job(t) for t in found[1]]}]}
        return self.read("oracle", "acme.oraclecloud.com/CX_1", answer, have=lambda key: key.endswith("/QA"))

    def test_oracle(self):
        page = {"ExternalDescriptionStr": "<p>Paid</p>", "ExternalQualificationsStr": "<p>Java</p>", "ExternalResponsibilitiesStr": None, "JobSchedule": "Part time"}
        jobs = self.oracle({"ById;Id=\"Ja\"": page, "location=Romania,limit=200,offset=0": (3, ["Java Intern", "QA Intern"]), "offset=2": (3, ["Accountant"])})
        self.assertEqual(jobs[0], Job("oracle", "acme.oraclecloud.com/CX_1/Ja", "https://acme.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/Ja", "Java Intern", "Acme",
                                      "Vienna, Austria; CLUJ NAPOCA, Romania", "hybrid", "part-time", posted="2026-12-21", description="Paid\n\nJava", board="oracle:acme.oraclecloud.com/CX_1"))
        self.assertEqual([j.title for j in jobs[1:]], ["QA Intern", "Accountant"])
        self.assertEqual(len(self.asked), 3)

    def test_oracle_reads_everything_where_asking_for_a_country_finds_nothing(self):
        jobs = self.oracle({"location=Romania": (0, []), "CX_1,limit": (1, ["Accountant"])})
        self.assertEqual([j.title for j in jobs], ["Accountant"])

    def test_phenom(self):
        def job(id, title, *places):
            return {"jobSeqNo": id, "title": title, "locale": "en_GLOBAL", "multi_location": places, "type": "Part time", "remoteType": "Hybrid", "postedDate": "2026-12-23T00:00:00.000+0000"}

        def answer(url, _, body):
            if body["ddoKey"] == "jobDetail":
                return {"jobDetail": {"data": {"job": {"description": "<p>Paid</p>"}}}}
            self.assertEqual(body["selected_fields"], {"country": ["Romania"]})
            return {"refineSearch": {"totalHits": 2, "data": {"jobs": [job("A1", "Java Intern", "Madrid, Spain", "Cluj, Romania"), job("B2", "Accountant", "Iasi, Romania")]}}}
        jobs = self.read("phenom", "careers.acme.com", answer)
        self.assertEqual(jobs, [Job("phenom", "A1", "https://careers.acme.com/global/en/job/A1", "Java Intern", "Acme", "Madrid, Spain; Cluj, Romania", "hybrid", "part-time",
                                    posted="2026-12-23", description="Paid", board="phenom:careers.acme.com")])
        self.assertEqual(len(self.asked), 2)

    def successfactors(self, *pages, have=lambda key: False):
        """pages: the rows of each page of the list, one on each."""
        def answer(url, params, _):
            if "search" not in url:
                return """<meta itemprop="streetAddress" content="Bucharest, RO"><meta itemprop="streetAddress" content="Cluj, RO">
                          <span itemprop="description"><p>Paid</p><ul><li>Java</li></ul></span>"""
            return f'<span class="paginationLabel">Results <b>1 – 1</b> of <b>{len(pages)}</b></span><table>{pages[params["startrow"]]}</table>'
        return self.read("successfactors", "jobs.acme.com", answer, have)

    def row(self, id, title, day="Dec 16, 2026", place="Cluj, RO"):
        return f"""<tr class="data-row"><td><a class="jobTitle-link" href="/acme/job/Cluj/{id}/">{title}</a><span class="jobLocation visible-phone">{place}</span></td>
                   <td><span class="jobLocation"> {place} </span></td><td><span class="jobDate">{day}</span></td></tr>"""

    def test_successfactors(self):
        jobs = self.successfactors(self.row(1, "Java Intern"), self.row(2, "Accountant", "28 Dec 2026"))
        self.assertEqual(jobs[0], Job("successfactors", "jobs.acme.com/1", "https://jobs.acme.com/acme/job/Cluj/1/", "Java Intern", "Acme", "Bucharest, RO; Cluj, RO",
                                      posted="2026-12-16", description="Paid\n\n• Java", board="successfactors:jobs.acme.com"))
        self.assertEqual([(j.title, j.posted) for j in jobs[1:]], [("Accountant", "2026-12-28")])

    def test_successfactors_never_calls_a_job_elsewhere_when_its_list_hides_some_cities(self):
        job, = self.successfactors(self.row(1, "Java Intern", place="Bucharest, RO, 011171 +1 more…"), have=lambda key: True)
        self.assertEqual(job.location, "")  # so the stored places stay, from the job's own page

    def test_successfactors_in_tiles(self):
        tile = """<ul><li class="job-tile"><a class="jobTitle-link" href="/job/Cluj/5/">Accountant</a><div class="section-field location"><span id="a-label">Location</span>
                  <div id="a-value">CLUJ, RO</div></div><div class="section-field date"><div id="b-value">Dec 22, 2026</div></div></li></ul>"""
        job, = self.successfactors(tile)
        self.assertEqual((job.title, job.location, job.posted), ("Accountant", "CLUJ, RO", "2026-12-22"))


if __name__ == "__main__":
    unittest.main()
