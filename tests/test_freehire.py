"""freehire searches: a job must not be lost to freehire's own labels. No network."""
import unittest
from unittest import mock

from jobscraper.classify import classify, worth_a_look
from jobscraper.sources import freehire

JOB = {"public_slug": "bosch-1", "title": "Working Student Embedded ADAS Software", "company": "Bosch Group",
       "location": "Cluj-Napoca, CJ, ro", "work_mode": "onsite", "countries": ["ro"], "description": "C++"}


class Freehire(unittest.TestCase):
    def test_untagged_stale_cluj_job_is_found(self):
        def api(url, params=None, **_):
            if params is None:
                return {"data": {"description": "C++ and Python"}}
            tagged = "seniority" in params or "employment_type" in params
            hit = not tagged and "reality_exclude" not in params and params.get("cities") == "Cluj-Napoca"
            return {"data": [JOB] if hit else [], "meta": {"total": int(hit)}}
        with mock.patch.object(freehire, "get_json", api):
            (job,) = freehire.fetch(None, None)
        self.assertEqual((job.description, classify(job)["place"]), ("C++ and Python", "Cluj-Napoca"))

    def test_big_company_on_site_in_the_eu_is_asked_for(self):
        stripe = {**JOB, "public_slug": "stripe-1", "title": "Software Engineer, Intern", "company": "Stripe", "location": "Dublin", "countries": ["ie"]}

        def api(url, params=None, **_):
            hit = params and "stripe" in params.get("company_slug", "") and "IE" in params["countries"]
            return {"data": [stripe] if hit else [], "meta": {"total": int(bool(hit))}}
        with mock.patch.object(freehire, "get_json", api):
            (job,) = freehire.fetch(None, lambda key: False)
        self.assertTrue(worth_a_look(job))

    def test_untagged_remote_internship_is_found_by_word(self):
        evowill = {**JOB, "public_slug": "evowill-1", "title": "Junior Python AI Developer(Internship)", "work_mode": "remote", "countries": []}
        regular = {**evowill, "public_slug": "regular-1", "title": "Python Developer"}  # only its text has the word

        def api(url, params=None, **_):
            if params is None:
                return {}
            hits = [evowill, regular] if params.get("work_mode") == "remote" and params.get("q") == "internship" else []
            return {"data": hits, "meta": {"total": len(hits)}}
        with mock.patch.object(freehire, "get_json", api):
            self.assertEqual([j.id for j in freehire.fetch(None, lambda key: False)], ["evowill-1"])

    def test_new_foreign_job_gets_its_full_text_once(self):
        acme = {**JOB, "public_slug": "acme-1", "title": "Frontend Engineer - Internship", "company": "Acme", "location": "India",
                 "work_mode": "remote", "countries": ["in"], "description": "React and"}
        opened = []

        def api(url, params=None, **_):
            if params is None:
                opened.append(url)
                return {"data": {"description": "React and more. We are remote-first and we hire globally."}}
            return {"data": [acme], "meta": {"total": 1}}
        with mock.patch.object(freehire, "get_json", api):
            (new,) = freehire.fetch(None, lambda key: False)
            (known,) = freehire.fetch(None, lambda key: key == "freehire:acme-1")
        self.assertEqual((classify(new)["eligible"], len(opened)), ("unclear", 1))
        self.assertEqual(classify(known)["eligible"], "restricted")  # the database keeps the longer text it already has

    def test_quick_scan_goes_by_when_freehire_found_the_job(self):
        asked = []

        def api(url, params=None, **_):
            asked.append(params)
            return {"data": [], "meta": {"total": 0}}
        with mock.patch.object(freehire, "get_json", api), mock.patch.object(freehire.config, "MAX_AGE_HOURS", 24):
            freehire.fetch(None, None)
        self.assertEqual({p["open_within_days"] for p in asked}, {1})
        self.assertNotIn(1, [p.get("posted_within_days") for p in asked])

    def test_hours_deadline_and_job_posted_in_several_cities(self):
        intern = {**JOB, "title": "Java Intern", "location": "Craiova, Dolj, Romania", "hours_per_week_max": 16,
                  "application_deadline": "2027-01-10", "reality": {"mass_posting_count": 2}}

        def read(j):
            with mock.patch.object(freehire, "get_json", lambda url, params=None, **_: {"data": [j], "meta": {"total": 1}} if params else {}):
                return freehire.fetch(None, lambda key: False)[0]
        row = classify(read(intern))
        self.assertEqual((row["time"], row["deadline"], row["many_cities"], row["eligible"]), ("part-time", "2027-01-10", True, "yes"))
        for least, most, hours in ((20, 40, "full/part-time"), (15, None, "part-time"), (35, 40, "full-time"), (None, None, "")):
            self.assertEqual(freehire._time({"hours_per_week_min": least, "hours_per_week_max": most}), hours)
        self.assertIsNone(classify(read({**intern, "reality": {"mass_posting_count": 1}})))  # only in Craiova
        self.assertFalse(classify(read({**intern, "location": "Cluj-Napoca"}))["many_cities"])
        self.assertIsNone(classify(read({**intern, "location": "Dublin", "countries": ["ie"]})))


if __name__ == "__main__":
    unittest.main()
