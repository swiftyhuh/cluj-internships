"""The UBB faculty's feed: which posts are kept. No network."""
import unittest
from datetime import datetime, timezone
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


if __name__ == "__main__":
    unittest.main()
