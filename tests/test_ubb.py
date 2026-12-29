"""The UBB faculty's feed: which posts are kept. No network."""
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import mock

from jobscraper.classify import classify
from jobscraper.sources import ubb


class Feed(unittest.TestCase):
    def test_faculty_announcements_are_shown_too(self):
        now = format_datetime(datetime.now(timezone.utc))
        feed = "<rss><channel>" + "".join(
            f"<item><title>{t}</title><link>https://x.y/{n}/</link><pubDate>{now}</pubDate><category>{c}</category>"
            f"<description>d</description></item>" for n, t, c in
            [(1, "Garmin Internship", "Anunțuri firme"), (2, "Workshop-ul de practică", "Studenti")]) + "</channel></rss>"
        with mock.patch.object(ubb, "get_text", lambda url: "" if "paged" in url else feed):
            jobs = ubb.fetch(None, None)
        self.assertEqual([(j.company, bool(classify(j))) for j in jobs], [("", True), ("UBB announcement", True)])

    def test_reads_back_to_the_oldest_offer_that_counts(self):
        asked = []

        def page(url):  # one post a page, each 50 days older
            posted = format_datetime(datetime.now(timezone.utc) - timedelta(days=50 * len(asked)))
            asked.append(url)
            return f"<rss><channel><item><title>Offer</title><link>https://x.y/{len(asked)}/</link><pubDate>{posted}</pubDate><description>d</description></item></channel></rss>"
        with mock.patch.object(ubb, "get_text", page):
            self.assertEqual([j.id for j in ubb.fetch(None, None)], ["1", "2", "3"])
        self.assertEqual([u.removeprefix(ubb.FEED) for u in asked], ["", "?paged=2", "?paged=3", "?paged=4"])


if __name__ == "__main__":
    unittest.main()
