"""freehire searches: a job must not be lost to freehire's own labels. No network."""
import unittest
from collections import Counter
from unittest import mock

from jobscraper.classify import classify, describe, worth_a_look
from jobscraper.sources import freehire

JOB = {"public_slug": "bosch-1", "title": "Working Student Embedded ADAS Software", "company": "Bosch Group",
       "location": "Cluj-Napoca, CJ, ro", "work_mode": "onsite", "countries": ["ro"], "description": "C++"}


class Freehire(unittest.TestCase):
    def test_untagged_stale_cluj_job_is_found(self):
        def api(url, params=None, **_):
            tagged = "seniority" in params or "employment_type" in params
            hit = not tagged and "reality_exclude" not in params and params.get("cities") == "Cluj-Napoca"
            return {"data": [JOB] if hit else [], "meta": {"total": int(hit)}}
        with mock.patch.object(freehire, "get_json", api):
            (job,) = freehire.fetch(None, None)
        self.assertEqual((job.description, classify(job)["place"]), ("C++", "Cluj-Napoca"))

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
            hits = [evowill, regular] if params.get("work_mode") == "remote" and params.get("q") == "internship" else []
            return {"data": hits, "meta": {"total": len(hits)}}
        with mock.patch.object(freehire, "get_json", api):
            self.assertEqual([j.id for j in freehire.fetch(None, lambda key: False)], ["evowill-1"])

    def test_every_internship_is_asked_for_once(self):
        """freehire's side: remote internships with one tag, the other, both or none; it returns those that fit all filters."""
        jobs = [{**JOB, "public_slug": f"{level}-{kind}", "title": "Data Intern", "work_mode": "remote", "countries": [], "seniority": level, "employment_type": kind}
                for level in ("intern", "junior") for kind in ("internship", "full_time")]
        sent = Counter()

        def api(url, params=None, **_):
            hits = [j for j in jobs if params.get("work_mode") == "remote" and params.get("q", "intern") == "intern"
                    and all(params.get(tag, j[tag]) == j[tag] and params.get(f"{tag}_exclude") != j[tag] for tag in ("seniority", "employment_type"))]
            sent.update(j["public_slug"] for j in hits)
            return {"data": hits, "meta": {"total": len(hits)}}
        with mock.patch.object(freehire, "get_json", api):
            list(freehire.fetch(None, None))
        self.assertEqual(sent, {j["public_slug"]: 1 for j in jobs})

    def test_long_search_is_split_so_no_job_is_skipped(self):
        found = [{**JOB, "public_slug": f"{source}-{i}", "source": source, "category": "qa" if i % 2 else ""}
                 for source, n in (("big", 150), ("small", 40), ("tiny", 30), ("", 20)) for i in range(n)]

        def pick(j, params):
            return all(j[f] in params[f].split(",") if f in params else True for f in ("source", "category")) and all(
                j[f] not in params[f"{f}_exclude"].split(",") for f in ("source", "category") if f"{f}_exclude" in params)

        def api(url, params, **_):
            hits = [j for j in found if pick(j, params)]
            if url.endswith("/facets"):
                return {"data": {"facets": {f: Counter(j[f] for j in hits if j[f]) for f in ("source", "category")}}}
            self.assertNotIn("offset", params, "never past the first page, and freehire answers slower when asked for one")
            return {"data": hits[:100], "meta": {"total": len(hits)}}
        with mock.patch.object(freehire, "get_json", api):
            self.assertEqual(len(freehire._query({})), 240)

    def read(self, **kw):
        with mock.patch.object(freehire, "get_json", lambda url, params=None, **_: {"data": [{**JOB, **kw}], "meta": {"total": 1}}):
            return next(freehire.fetch(None, None))

    def test_every_city_of_a_job_counts(self):
        iasi = {"title": "Java Intern", "location": "Iasi, Romania", "reality": {"mass_posting_count": 3}}
        row = classify(self.read(**iasi, cities=["Iasi", "Cluj-Napoca"]))
        self.assertEqual((row["place"], row["many_cities"]), ("Cluj-Napoca", False))
        self.assertFalse(describe(self.read(**iasi, cities=["Iasi", "Brasov"]))["many_cities"])  # freehire knows them all: no need to guess
        self.assertTrue(describe(self.read(**iasi))["many_cities"])

    def test_a_filter_freehire_no_longer_knows_is_an_error(self):  # it would answer with all its 9 million jobs
        answer = {"data": [JOB], "meta": {"total": 9101108, "ignored_params": [{"param": "cities"}]}}
        with mock.patch.object(freehire, "get_json", return_value=answer), self.assertRaisesRegex(RuntimeError, "cities"):
            freehire._query({"cities": "Cluj-Napoca"})

    def test_slower_where_freehire_allows_less(self):
        pauses = {}

        def api(url, params, delay, turn):
            pauses["offset" in params, "company_slug" in params] = delay
            return {"data": {"facets": {}}} if url.endswith("/facets") else {"data": [JOB], "meta": {"total": 150}}
        with mock.patch.object(freehire, "get_json", api), mock.patch.object(freehire, "unread", mock.Mock(pages=0)), mock.patch("builtins.print"):
            freehire._query({}), freehire._query({"company_slug": "stripe"})
        for (offset, company), delay in pauses.items():
            self.assertGreaterEqual(delay, 0.5 if offset or company else 0.2, (offset, company))  # seconds: 2 and 5 a second
        self.assertEqual(len(pauses), 4)

    def test_missing_jobs_make_the_scan_incomplete(self):
        def api(url, params, **_):  # the same page again and again
            return {"data": {"facets": {}}} if url.endswith("/facets") else {"data": [JOB] * 100, "meta": {"total": 300}}
        with mock.patch.object(freehire, "get_json", api), mock.patch.object(freehire, "unread", mock.Mock(pages=0)) as unread, mock.patch("builtins.print"):
            freehire._query({})
        self.assertEqual(unread.pages, 1)

    def test_quick_scan_goes_by_when_freehire_found_the_job(self):
        asked = []

        def api(url, params=None, **_):
            asked.append(params)
            return {"data": [], "meta": {"total": 0}}
        with mock.patch.object(freehire, "get_json", api), mock.patch.object(freehire.config, "MAX_AGE_HOURS", 24):
            list(freehire.fetch(None, None))
        self.assertEqual({p["open_within_days"] for p in asked}, {1})
        self.assertNotIn(1, [p.get("posted_within_days") for p in asked])

    def test_hours_deadline_and_job_posted_in_several_cities(self):
        intern = {**JOB, "title": "Java Intern", "location": "Craiova, Dolj, Romania", "hours_per_week_max": 16,
                  "application_deadline": "2027-01-10", "reality": {"mass_posting_count": 2}}

        def read(j):
            with mock.patch.object(freehire, "get_json", lambda url, params=None, **_: {"data": [j], "meta": {"total": 1}} if params else {}):
                return next(freehire.fetch(None, None))
        row = classify(read(intern))
        self.assertEqual((row["time"], row["deadline"], row["many_cities"], row["eligible"]), ("part-time", "2027-01-10", True, "yes"))
        for least, most, hours in ((20, 40, "full/part-time"), (15, None, "part-time"), (35, 40, "full-time"), (None, None, "")):
            self.assertEqual(freehire._time({"hours_per_week_min": least, "hours_per_week_max": most}), hours)
        self.assertIsNone(classify(read({**intern, "reality": {"mass_posting_count": 1}})))  # only in Craiova
        self.assertFalse(classify(read({**intern, "location": "Cluj-Napoca"}))["many_cities"])
        self.assertIsNone(classify(read({**intern, "location": "Dublin", "countries": ["ie"]})))


if __name__ == "__main__":
    unittest.main()
