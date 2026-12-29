"""Romanian job boards: eJobs and Hipo over plain HTTP, BestJobs and juniors.ro through the logged-in Chrome profile."""
import re
from datetime import date, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..classify import CLUJ, norm, worth_details
from ..fetch import get_text, unread
from ..model import Job, Source

PAUSE = 1.5  # seconds between two pages of a site, plus up to the same again at random
RO_MONTHS = {"ian": 1, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mai": 5, "may": 5, "iun": 6, "jun": 6, "iul": 7,
             "jul": 7, "aug": 8, "sep": 9, "oct": 10, "noi": 11, "nov": 11, "dec": 12}


def _text(el) -> str:
    return el.get_text(" ", strip=True) if el else ""


def _date(s: str) -> str:
    """'18 Dec. 2026' or '19-12-2026' -> '2026-12-18'."""
    if m := re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})", s):
        return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    if (m := re.search(r"(\d{1,2})\s+([a-z]{3})\w*\.?\s+(\d{4})", norm(s))) and m[2] in RO_MONTHS:
        return f"{m[3]}-{RO_MONTHS[m[2]]:02d}-{int(m[1]):02d}"
    return ""


def _mode(s: str) -> str:
    s = norm(s)
    return ("hybrid" if "hibrid" in s or "hybrid" in s else "remote" if "remote" in s or "de acasa" in s or "la distanta" in s
            else "on-site" if "la birou" in s or "on-site" in s or "la sediu" in s else "")


def _time(s: str) -> str:
    s = norm(s)
    return "part-time" if "part time" in s or "part-time" in s else "full-time" if "full time" in s or "full-time" in s else ""


# ---------- eJobs: career level "internship" pages, Cluj + remote; work mode lives on the detail page ----------
def ejobs(_browser, have_details) -> list[Job]:
    jobs: dict[str, Job] = {}
    for path in ("cluj-napoca/internship", "remote/internship"):
        here = set()  # of this search only: its first page may hold only jobs another search already found
        for page in range(1, 11):  # its robots.txt allows programs ten pages
            url = f"https://www.ejobs.ro/locuri-de-munca/{path}" + (f"/pagina{page}" if page > 1 else "")
            cards = BeautifulSoup(get_text(url, delay=PAUSE) or "", "lxml").select(".job-card-wrapper")  # wraps full cards and lazy placeholders
            before = len(here)
            for c in cards:
                link = c.select_one("a[href*='/user/locuri-de-munca/']")
                if not link:
                    continue
                jid = link["href"].rstrip("/").rsplit("/", 1)[-1]
                here.add(jid)
                jobs.setdefault(jid, Job(
                    "ejobs", jid, urljoin("https://www.ejobs.ro", link["href"]), _text(link) or _text(c.select_one("span")),
                    _text(c.select_one("a[href^='/company/'], .job-card-wrapper__temp > strong")),
                    next((_text(i) for i in c.select(".job-card-content-middle__info") if not i.find("a")), "")
                    or ("Remote" if path.startswith("remote") else "Cluj-Napoca"),  # placeholder cards have no city
                    "remote" if path.startswith("remote") else "", level="internship",
                    posted=_date(_text(c.select_one(".job-card-content-top__date")))))
            if len(here) == before:  # past the last page eJobs repeats a page instead of returning nothing
                break
        else:
            unread.pages += 1  # there may be more
    for job in jobs.values():
        if worth_details(job) and not have_details(job.key):
            s = BeautifulSoup(get_text(job.url, delay=PAUSE) or "", "lxml")
            crit = s.find(string=re.compile("Criterii job"))
            crit_text = _text(crit.find_parent("section") or crit.parent.parent) if crit else ""
            job.mode = job.mode or _mode(crit_text)
            job.time = _time(crit_text)
            job.description = _text(s.select_one(".job-description-page"))
    return list(jobs.values())


# ---------- Hipo: student/graduate board; "Internship" search covers all of Romania ----------
def hipo(_browser, have_details) -> list[Job]:
    jobs: dict[str, Job] = {}
    # (path, remote, level, city): the Internship category (all Romania), remote jobs, and keyword searches in Cluj.
    # Keyword hits are noisy (Hipo also matches descriptions), so they get no level: the title must say intern.
    lists = [("cautajob/Internship", False, "internship", ""), ("job_remote", True, "", "")]
    lists += [(f"cautajob/Toate-Domeniile/Cluj-Napoca/{kw}", False, "", "Cluj-Napoca")
              for kw in ("intern", "internship", "Stagii-de-practica", "trainee", "working-student", "academy")]
    for base, remote, level, city in lists:
        here = set()
        for n in range(1, 20):
            soup = BeautifulSoup(get_text(f"https://www.hipo.ro/locuri-de-munca/{base}/{n}", delay=PAUSE) or "", "lxml")
            before = len(here)
            for a in soup.select("a.job-title[href*='/locuri_de_munca/']"):
                m = re.search(r"/locuri_de_munca/(\d+)/", a["href"])
                if not m:
                    continue
                here.add(m[1])
                if m[1] in jobs:
                    continue
                card = a.find_parent(class_="g-4") or a.parent
                where = ", ".join(_text(b) for b in card.select(".badge-type")) or city  # city-filtered search
                jobs[m[1]] = Job(
                    "hipo", m[1], urljoin("https://www.hipo.ro", a["href"]), (_text(a.select_one("h5")) or _text(a)).replace("\ufffd", "–"),  # Hipo breaks its own dashes
                    _text(card.select_one("span")), where, "remote" if remote or "remote" in norm(where) else "",
                    level=level, posted=_date(_text(card.select_one("small"))))
            if len(here) == before:
                break
    for job in jobs.values():  # generic titles like "Internship 2027" need the text to tell if they're CS
        here = job.mode == "remote" or not job.location or CLUJ.search(norm(job.location))  # others are dropped anyway
        if here and worth_details(job) and not have_details(job.key):
            job.description = _text(BeautifulSoup(get_text(job.url, delay=PAUSE) or "", "lxml").select_one("#anunt-content"))
    return list(jobs.values())


# ---------- BestJobs: keyword search in Cluj and remote; cards carry work mode ----------
def bestjobs(browser, _have) -> list[Job]:
    jobs: dict[str, Job] = {}
    for where in ("cluj", "remote"):
        for kw in ("intern", "internship", "stagiu", "trainee"):
            here = set()
            for page in range(1, 6):
                url = (f"https://www.bestjobs.eu/ro/locuri-de-munca-in-cluj-napoca/{kw}?page={page}" if where == "cluj"
                       else f"https://www.bestjobs.eu/ro/locuri-de-munca/remote?keyword={kw}&page={page}")
                soup = BeautifulSoup(browser.html(url) or "", "lxml")
                before = len(here)
                for a in soup.select("a[href^='/loc-de-munca/']"):
                    slug = a["href"].rsplit("/", 1)[-1]
                    card = a.find_parent(lambda t: t.name == "div" and "rounded-2xl" in t.get("class", [])) or a.parent
                    here.add(slug)
                    if slug in jobs:
                        continue
                    spans = [_text(s) for s in card.select("span")]
                    jobs[slug] = Job(
                        "bestjobs", slug, urljoin("https://www.bestjobs.eu", a["href"]),
                        _text(card.select_one("h2")) or _text(a), _text(card.select_one("span.font-semibold.truncate")),
                        _text(card.select_one("a[href*='locuri-de-munca-in-']")) or ("Remote" if where == "remote" else ""),
                        _mode(" ".join(spans)) or ("remote" if where == "remote" else ""))
                if len(here) == before:
                    break
    return list(jobs.values())


# ---------- juniors.ro: entry-level IT board. Logged-out visitors only see the first 6 jobs. ----------
JUNIORS_TYPES = {"200": "Internship", "300": "Intern", "400": "Trainee", "500": "Pre-Employment", "650": "Academy Programs"}


def _ago(s: str) -> str:
    """'3 zile în urmă' / '2 weeks ago' -> the date that many days back."""
    m = re.search(r"\b(\d+|o|un|una|an?)\s+(?:de\s+)?(minut|or[ae]|hour|zi|day|sapt|week|lun|month)", norm(s))
    if not m:
        return ""
    unit = {"zi": 1, "day": 1, "sapt": 7, "week": 7, "lun": 30, "month": 30}.get(m[2], 0)
    return (date.today() - timedelta(days=unit * (int(m[1]) if m[1].isdigit() else 1))).isoformat()


def juniors(browser, _have) -> list[Job]:
    jobs: dict[str, Job] = {}
    login_wall = False
    for code in JUNIORS_TYPES:
        here = set()
        for page in range(1, 30):
            url = f"https://juniors.ro/jobs/tip-job:{code}" + (f"?page={page}" if page > 1 else "")
            soup = BeautifulSoup(browser.html(url) or "", "lxml")
            login_wall |= "creeaza cont gratuit" in norm(soup.get_text())
            before = len(here)
            for head in soup.select(".job_header_title"):
                card = head.find_parent(class_="job") or head.parent
                link = card.select_one("a[href$='/link']")
                m = re.search(r"/jobs/(\d+)/link", link["href"]) if link else None
                if not m:
                    continue
                here.add(m[1])
                if m[1] in jobs:
                    continue
                where, _, ago = _text(head.select_one("strong")).partition("|")
                company = re.search(r"Companie:\s*(.+?)\s*(?:Experien|Tip ofert|Sursa|Raporteaz|$)", _text(card))
                jobs[m[1]] = Job(
                    "juniors", m[1], link["href"], _text(head.select_one("h3")), company[1] if company else "",
                    where.strip(), "remote" if "remote" in norm(where) else "", level="internship", posted=_ago(ago))
            if len(here) == before:
                break
    if login_wall:
        unread.pages += 1  # the rest of the list is behind the login
        print("    ! juniors.ro showed its logged-out preview (6 jobs max). Run `uv run python -m jobscraper login`"
              " and sign in to juniors.ro once to see every listing.")
    return list(jobs.values())


SOURCES = {"ejobs": Source(ejobs, via="http"), "hipo": Source(hipo, via="http"), "bestjobs": Source(bestjobs), "juniors": Source(juniors)}
