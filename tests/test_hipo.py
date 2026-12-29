"""Hipo source against made-up pages: which job pages get opened for their description. No network."""
import unittest
from unittest import mock

from jobscraper.classify import classify
from jobscraper.sources import ro_boards

LIST = "".join(
    f'<div class="g-4"><a class="job-title" href="/locuri-de-munca/locuri_de_munca/{i}/x/y"><h5>{title}</h5></a>'
    f'<span>Acme</span><b class="badge-type">{city}</b></div>'
    for i, title, city in [(1, "Internship 2027", "Cluj Napoca"), (2, "Internship 2028", "Iasi"),
                           (3, "Marketing Intern", "Cluj Napoca"), (4, "Internship 2029", "Cluj Napoca")])


class Hipo(unittest.TestCase):
    def test_opens_only_new_plausible_cluj_jobs(self):
        opened = []

        def page(url, **_):
            if "/locuri_de_munca/" not in url:
                return LIST
            opened.append(url.split("/")[-3])
            return '<div id="anunt-content">You will write Python and SQL.</div>'
        with mock.patch.object(ro_boards, "get_text", page):
            jobs = {j.id: j for j in ro_boards.hipo(None, lambda key: key == "hipo:4")}
        self.assertEqual(opened, ["1"])  # 2 isn't Cluj or remote, 3 isn't CS, 4 was read on an earlier scan
        self.assertEqual(len(jobs), 4)
        self.assertIsNotNone(classify(jobs["1"]))  # the title alone would be dropped


if __name__ == "__main__":
    unittest.main()
