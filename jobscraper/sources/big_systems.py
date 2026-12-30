"""The big companies' job systems. Their lists have thousands of jobs worldwide and no texts: we ask only for Romania, and open a job for its
text only if it's a new internship. Which companies: as in job_systems.py."""
import re
from collections.abc import Iterator
from functools import partial

from bs4 import BeautifulSoup

from ..classify import CLUJ, norm
from ..fetch import allowed, get_json, get_text
from ..model import Job, Source
from .job_systems import read_boards, rows_of
from .parse import date_of, day_of, hours_of, mode_of, plain, text_of

ORACLE = "https://{}/hcmRestApi/resources/latest/recruitingCEJobRequisition"
ORACLE_MODES = {"ORA_REMOTE": "remote", "ORA_HYBRID": "hybrid", "ORA_ON_SITE": "on-site"}


def _oracle(board: str) -> Iterator[dict]:
    host, site = board.split("/")
    if not allowed(ORACLE.format(host)):
        return

    def page(where: str, have: int):
        found = get_json(ORACLE.format(host) + "s", {"onlyData": "true", "expand": "requisitionList.secondaryLocations",
                                                     "finder": f"findReqs;siteNumber={site},{where}limit=200,offset={have},sortBy=POSTING_DATES_DESC"}, delay=1)
        return found and (found["items"][0]["TotalJobsCount"], found["items"][0]["requisitionList"])
    # E.ON's list finds nothing by country: then all of it
    for j in list(rows_of(partial(page, "location=Romania,"))) or rows_of(partial(page, "")):
        yield {"id": f"{board}/{j['Id']}", "url": f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{j['Id']}", "title": j["Title"].strip(),
               "location": "; ".join([j["PrimaryLocation"], *(p["Name"] for p in j["secondaryLocations"])]), "mode": ORACLE_MODES.get(j["WorkplaceTypeCode"], ""),
               "posted": day_of(j["PostedDate"])}


def _oracle_text(job: Job) -> None:
    host, site, number = job.id.split("/")
    if page := get_json(ORACLE.format(host) + "Details", {"onlyData": "true", "expand": "all", "finder": f'ById;Id="{number}",siteNumber={site}'}, delay=1):
        about = page["items"][0]
        job.description = plain("".join(about.get(f"External{part}Str") or "" for part in ("Description", "Responsibilities", "Qualifications")))
        job.time = hours_of(about.get("JobSchedule"))


def _phenom_ask(host: str, what: str, **more):
    return get_json(f"https://{host}/widgets", body={"deviceType": "desktop", "ddoKey": what, **more}, delay=1)


def _phenom(board: str) -> Iterator[dict]:
    if not allowed(f"https://{board}/widgets"):
        return

    def page(have: int):
        found = _phenom_ask(board, "refineSearch", jobs=True, size=500, selected_fields={"country": ["Romania"]}, **{"from": have})
        return found and (found["refineSearch"]["totalHits"], found["refineSearch"]["data"]["jobs"])
    for j in rows_of(page):
        lang, _, country = j["locale"].lower().partition("_")
        yield {"id": j["jobSeqNo"], "url": f"https://{board}/{country}/{lang}/job/{j['jobSeqNo']}", "title": j["title"].strip(), "location": "; ".join(j["multi_location"]),
               "mode": mode_of(j.get("remoteType") or ""), "time": hours_of(j.get("type")), "posted": day_of(j["postedDate"])}


def _phenom_text(job: Job) -> None:
    if page := _phenom_ask(job.board.partition(":")[2], "jobDetail", pageName="job-details", jobSeqNo=job.id):
        job.description = plain(page["jobDetail"]["data"]["job"]["description"])


# shortcut: Lidl and Kaufland find nothing in Romania by this address; read job_sitemap.xml if a company with such a site ever takes CS interns
def _successfactors(board: str) -> Iterator[dict]:
    if not allowed(f"https://{board}/search/"):
        return

    def page(have: int):
        html = get_text(f"https://{board}/search/", {"q": "", "locationsearch": "Romania", "startrow": have}, delay=1)
        if not html:
            return None
        soup = BeautifulSoup(html, "lxml")
        total = re.findall(r"\d[\d.,]*", text_of(soup.select_one(".paginationLabel, #tile-search-results-label")))
        return int(re.sub(r"\D", "", total[-1])) if total else 0, soup.select("tr.data-row, li.job-tile")
    for row in rows_of(page):
        link = row.select_one("a.jobTitle-link")
        day = re.sub(r"(\w+) (\d+), (\d{4})", r"\2 \1 \3", text_of(row.select_one(".jobDate, .date [id$=-value]")))  # "Dec 16, 2026" on some sites
        where = text_of(row.select_one(".jobLocation, .location [id$=-value]"))
        if re.search(r" \+\d+ ", where) and not CLUJ.search(norm(where)):  # "Bucharest +3 more…": Cluj may be one of them, the job's own page says
            where = ""
        yield {"id": f"{board}/{link['href'].rstrip('/').rsplit('/', 1)[1]}", "url": f"https://{board}{link['href']}", "title": text_of(link),
               "location": where, "posted": date_of(day)}


def _successfactors_text(job: Job) -> None:
    if html := get_text(job.url, delay=1):
        page = BeautifulSoup(html, "lxml")
        job.description = plain(str(page.select_one("[itemprop=description]") or ""))
        job.location = "; ".join(place["content"] for place in page.select("[itemprop=streetAddress]")) or job.location


SYSTEMS = {"oracle": (_oracle, _oracle_text), "phenom": (_phenom, _phenom_text), "successfactors": (_successfactors, _successfactors_text)}  # name in freehire: (a company's jobs, what adds a job's text)


def _read(system: str, _browser, have_details) -> Iterator[Job]:
    postings, open_text = SYSTEMS[system]
    return read_boards(system, postings, have_details, open_text)


SOURCES = {name: Source(partial(_read, name), via="http") for name in SYSTEMS}
