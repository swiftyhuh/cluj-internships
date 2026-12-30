"""Siemens' own job search against hand-made pages with its fields (Dec 2026). No network."""
import contextlib
import unittest
from unittest import mock

from jobscraper.model import Job
from jobscraper.sources import siemens

JOB = "https://jobs.siemens.com/en_US/externaljobs/JobDetail/"


def row(id, title, where):
    return f"""<article class="article article--result"><h3><a class="link" href="{JOB}{id}"> {title} </a></h3><div class="article__header__text__subtitle">
               <span class="list-item-location">{where}</span> • <span class="list-item-jobId">Job ID: {id}</span></div><a href="https://wa.me?text=x">WhatsApp</a></article>"""


def field(label, value):
    return f'<div class="article__content__view__field"><div class="article__content__view__field__label">{label}</div><div class="article__content__view__field__value">{value}</div></div>'


class Siemens(unittest.TestCase):
    def test_opens_once_what_may_be_a_student_job_here(self):
        def place(city):
            return f"<span>{city}</span><span>, </span><span>{city}</span><span>, </span><span>Romania</span>"

        def page(level, *places):
            return f"""<article class="article article--details">{field("Posted since", "09-Oct-2026")}{field("Experience level", level)}{field("Job type", "Full-time/Part-time")}
                       {field("Work mode", "Hybrid (Remote/Office)")}{field("Location(s)", "<ul>" + "".join(f"<li>{p}</li>" for p in places) + "</ul>")}</article>
                       <article class="article article--details"><p>Paid</p><p>Java</p></article>"""
        rows = [row(1, "Java Trainee", "Multiple Locations"), row(2, "QA Trainee", "Multiple Locations"), row(3, "Software Developer", place("Cluj-Napoca")), row(4, "Technician", place("Sibiu"))]
        pages = {JOB + "1": page("Early Professional", "Brasov - Brasov - Romania", "Cluj-Napoca - Cluj - Romania", "Athens - Greece"), JOB + "3": page("Student (Not Yet Graduated)", "Cluj-Napoca - Cluj - Romania")}

        def answer(url, params=None, **_):
            asked.append((url, params and params["folderOffset"]))
            if not params:
                return pages[url]
            self.assertEqual(params["search"], "Romania")
            have = params["folderOffset"]
            return f"<div>{have + 1} - {have + 2} of 4\n results</div>" + "".join(rows[have:have + 2])
        asked = []
        with mock.patch.object(siemens, "get_text", answer), contextlib.redirect_stdout(None):
            jobs = list(siemens.SOURCES["siemens"].read(None, lambda key: key == "siemens:2"))
        self.assertEqual(asked, [(siemens.SEARCH, 0), (JOB + "1", None), (siemens.SEARCH, 2), (JOB + "3", None)])
        self.assertEqual(jobs[0], Job("siemens", "1", JOB + "1", "Java Trainee", "Siemens", "Brasov - Brasov - Romania; Cluj-Napoca - Cluj - Romania", "hybrid", "full/part-time",
                                      posted="2026-10-09", description="Paid\n\nJava"))
        self.assertEqual([(j.title, j.location, j.level) for j in jobs[1:]], [("QA Trainee", "", ""), ("Software Developer", "Cluj-Napoca - Cluj - Romania", "internship"), ("Technician", "Sibiu, Sibiu, Romania", "")])


if __name__ == "__main__":
    unittest.main()
