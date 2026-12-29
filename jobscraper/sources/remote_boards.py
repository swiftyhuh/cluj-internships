"""Remote-only job boards with free JSON APIs. Every job here is remote; `region` says who may apply."""
import re

from .. import config
from ..fetch import get_json, pages
from ..model import Job, Source
from .parse import day_of, hours_of, plain

MAX_PAGES = 100  # so that a site that never ends can't hold up the scan


def _mended(s: str | None) -> str:
    """RemoteOK reads its UTF-8 as Latin-1: "hasnâ\x80\x99t" -> "hasn’t"."""
    def mend(m: re.Match) -> str:
        try:
            return m[0].encode("latin-1").decode()
        except UnicodeDecodeError:  # these letters were right
            return m[0]
    return re.sub(r"[\x80-\xff]{2,}", mend, s or "")


def remotive(_browser, _have) -> list[Job]:
    jobs = {}
    for q in ("intern", "internship", "trainee"):
        for j in (get_json("https://remotive.com/api/remote-jobs", {"search": q}) or {}).get("jobs", []):
            jobs[j["id"]] = Job(
                "remotive", str(j["id"]), j["url"], j["title"], j.get("company_name", ""), "Remote", "remote",
                hours_of(j.get("job_type")), "internship" if j.get("job_type") == "internship" else "",
                j.get("candidate_required_location", ""), day_of(j.get("publication_date")), plain(j.get("description")))
    return list(jobs.values())


def remoteok(_browser, _have) -> list[Job]:
    data = get_json("https://remoteok.com/api") or []
    return [Job("remoteok", str(j["id"]), j["url"], _mended(j.get("position")), _mended(j.get("company")), "Remote", "remote",
                region=_mended(j.get("location")), posted=day_of(j.get("date")), description=plain(_mended(j.get("description"))))
            for j in data if "position" in j]


def jobicy(_browser, _have) -> list[Job]:
    jobs = {}
    for tag in ("intern", "internship", "trainee"):  # "intern" matches nearly every job, so it's a long list
        more = {}
        for _ in pages(MAX_PAGES):
            data = get_json("https://jobicy.com/api/v2/remote-jobs", {"count": 100, "tag": tag, **more}) or {}
            for j in data.get("jobs", []):
                jobs[j["id"]] = Job(
                    "jobicy", str(j["id"]), j["url"], plain(j.get("jobTitle")), j.get("companyName", ""), "Remote", "remote",
                    hours_of(" ".join(j.get("jobType") or [])), region=j.get("jobGeo", ""), posted=day_of(j.get("pubDate")),
                    description=plain(j.get("jobDescription") or j.get("jobExcerpt")))
            if not data.get("hasMore") or not data.get("nextCursor"):
                break
            more = {"cursor": data["nextCursor"]}
    return list(jobs.values())


def arbeitnow(_browser, _have) -> list[Job]:
    jobs = {}
    for page in pages(MAX_PAGES):  # up to 300 jobs per page, mostly Germany; only the remote ones matter to us
        data = get_json("https://www.arbeitnow.com/api/job-board-api", {"page": page}, delay=2)  # it refuses faster readers
        if not data or not data.get("data"):
            break
        for j in data["data"]:
            if j.get("remote"):
                jobs[j["slug"]] = Job(
                    "arbeitnow", j["slug"], j["url"], j["title"], j.get("company_name", ""), j.get("location", ""),
                    "remote", hours_of(" ".join(j.get("job_types") or [])), posted=day_of(j.get("created_at")),
                    region=j.get("location", ""), description=plain(j.get("description")))
    return list(jobs.values())


def himalayas(_browser, _have) -> list[Job]:
    jobs = {}
    for q in ["intern", "internship"] + [f"{k} intern" for k in config.REMOTE_KEYWORDS]:
        for page in range(1, 4):  # 20 per page
            data = get_json("https://himalayas.app/jobs/api/search", {"q": q, "page": page}) or {}
            for j in data.get("jobs", []):
                limits = j.get("locationRestrictions")  # an empty list = no limits; without it, we don't know
                where = "" if limits is None else ", ".join(limits) or "Worldwide"
                jobs[j["guid"]] = Job(
                    "himalayas", j["guid"], j.get("applicationLink") or j["guid"], j["title"], j.get("companyName", ""),
                    "Remote", "remote", hours_of(j.get("employmentType")),
                    "internship" if j.get("employmentType") == "Intern" else "", where, day_of(j.get("pubDate")),
                    plain(j.get("description") or j.get("excerpt")))
            if len(data.get("jobs", [])) < 20:
                break
    return list(jobs.values())


SOURCES = {
    "remotive": Source(remotive, via="http"),
    "remoteok": Source(remoteok, via="http", partial=True),    # these three list only the last week
    "jobicy": Source(jobicy, via="http", partial=True),
    "arbeitnow": Source(arbeitnow, via="http", partial=True),
    "himalayas": Source(himalayas, via="http", partial=True),  # only the first pages of each search
}
