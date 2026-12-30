"""UTCN's two faculties: which announcements are read and opened, on hand-made pages with the site's fields (Dec 2026). No network."""
import contextlib
import unittest
from datetime import datetime, timedelta
from unittest import mock

from jobscraper.classify import classify
from jobscraper.model import Job
from jobscraper.sources import utcn


def day(ago):
    return (datetime.now() - timedelta(days=ago)).strftime("%Y-%m-%d")


def page(*rows, more=""):
    return "".join(f"""<div class="row"><time datetime="{day(ago)}T10:56:00+00:00" itemprop="datePublished">x</time>
                       <div id="titlu-la-anunt"><a href="anunt/{slug}.html">{title}</a></div></div>""" for slug, title, ago in rows) + (
        f'<nav><ul class="pagination"><li><a class="page-link" href="{more}">Next</a></li></ul></nav>' if more else "")


class Utcn(unittest.TestCase):
    def read(self, pages, have=lambda key: False):
        self.asked = []

        def answer(url, **_):
            self.asked.append(url.removeprefix("https://"))
            return pages.get(self.asked[-1], page())
        with mock.patch.object(utcn, "get_text", answer), contextlib.redirect_stdout(None):
            return list(utcn.SOURCES["utcn"].read(None, have))

    def test_reads_both_faculties_and_opens_only_new_offers(self):
        offer = '<main><h1>Acme Internship 2027</h1><div class="ce_text"><p>Java în Cluj</p><p>Paid</p></div></main>'
        jobs = self.read({
            "ac.utcluj.ro/anunturi.html": page(("burse", "Burse sociale", 1), ("acme", "Acme Internship 2027", 2), more="anunturi.html?page_n32=2"),
            "ac.utcluj.ro/anunturi.html?page_n32=2": page(("sfc", "Ofertă practică SFC", 30), ("old", "Old Internship", 300), more="anunturi.html?page_n32=3"),
            "ac.utcluj.ro/anunt/acme.html": offer}, have=lambda key: key == "utcn:sfc")
        self.assertEqual(self.asked, ["ac.utcluj.ro/anunturi.html", "ac.utcluj.ro/anunt/acme.html", "ac.utcluj.ro/anunturi.html?page_n32=2", "etti.utcluj.ro/anunturi.html"])
        self.assertEqual(jobs[1], Job("utcn", "acme", "https://ac.utcluj.ro/anunt/acme.html", "Acme Internship 2027", location="Cluj-Napoca", posted=day(2), description="Java în Cluj\n\nPaid"))
        self.assertEqual([j.title for j in jobs], ["Burse sociale", "Acme Internship 2027", "Ofertă practică SFC"])
        self.assertEqual([bool(classify(j)) for j in jobs], [False, True, True])


if __name__ == "__main__":
    unittest.main()
