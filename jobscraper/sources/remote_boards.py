"""Remote-only job boards with free JSON APIs. Every job here is remote; `region` says who may apply."""
import html
import re
from datetime import datetime, timezone

from .. import config
from ..fetch import get_json
from ..model import Job


def _plain(s) -> str:
    """HTML to text that keeps paragraphs and list items on their own lines."""
    s = re.sub(r"(?i)<li[^>]*>", "\n• ", s or "")
    s = re.sub(r"(?i)<br[^>]*>|</?(?:p|div|ul|ol|h\d|tr|section)\b[^>]*>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")
    return re.sub(r"\s*\n\s*\n\s*", "\n\n", re.sub(r"[ \t]+", " ", s)).strip()


def _day(value) -> str:
    """ISO string or unix seconds -> YYYY-MM-DD."""
    if not value:
        return ""
    if str(value).isdigit():
        return datetime.fromtimestamp(int(value), timezone.utc).strftime("%Y-%m-%d")
    return str(value)[:10]


def _time(s: str) -> str:
    s = (s or "").lower().replace("_", "-")
    return "part-time" if "part" in s else "full-time" if "full" in s else ""


def remotive(_browser, _have) -> list[Job]:
    jobs = {}
    for q in ("intern", "internship", "trainee"):
        for j in (get_json("https://remotive.com/api/remote-jobs", {"search": q}) or {}).get("jobs", []):
            jobs[j["id"]] = Job(
                "remotive", str(j["id"]), j["url"], j["title"], j.get("company_name", ""), "Remote", "remote",
                _time(j.get("job_type")), "internship" if j.get("job_type") == "internship" else "",
                j.get("candidate_required_location", ""), _day(j.get("publication_date")), _plain(j.get("description")))
    return list(jobs.values())


def remoteok(_browser, _have) -> list[Job]:
    data = get_json("https://remoteok.com/api") or []
    return [Job("remoteok", str(j["id"]), j["url"], j.get("position", ""), j.get("company", ""), "Remote", "remote",
                region=j.get("location") or "", posted=_day(j.get("date")), description=_plain(j.get("description")))
            for j in data if "position" in j]


def jobicy(_browser, _have) -> list[Job]:
    jobs = {}
    for tag in ("intern", "internship", "trainee"):
        for j in (get_json("https://jobicy.com/api/v2/remote-jobs", {"count": 100, "tag": tag}) or {}).get("jobs", []):
            jobs[j["id"]] = Job(
                "jobicy", str(j["id"]), j["url"], _plain(j.get("jobTitle")), j.get("companyName", ""), "Remote", "remote",
                _time(" ".join(j.get("jobType") or [])), region=j.get("jobGeo", ""), posted=_day(j.get("pubDate")),
                description=_plain(j.get("jobDescription") or j.get("jobExcerpt")))
    return list(jobs.values())


def arbeitnow(_browser, _have) -> list[Job]:
    jobs, page = [], 1
    while page <= 10:  # ~100 jobs per page, mostly Germany; only the remote ones matter to us
        data = get_json("https://www.arbeitnow.com/api/job-board-api", {"page": page})
        if not data or not data.get("data"):
            break
        jobs += [Job("arbeitnow", j["slug"], j["url"], j["title"], j.get("company_name", ""), j.get("location", ""),
                     "remote", _time(" ".join(j.get("job_types") or [])), posted=_day(j.get("created_at")),
                     region=j.get("location", ""), description=_plain(j.get("description")))
                 for j in data["data"] if j.get("remote")]
        page += 1
    return jobs


def himalayas(_browser, _have) -> list[Job]:
    jobs = {}
    for q in ["intern", "internship"] + [f"{k} intern" for k in config.REMOTE_KEYWORDS]:
        for page in range(1, 4):  # 20 per page
            data = get_json("https://himalayas.app/jobs/api/search", {"q": q, "page": page}) or {}
            for j in data.get("jobs", []):
                where = ", ".join(j.get("locationRestrictions") or []) or "Worldwide"
                jobs[j["guid"]] = Job(
                    "himalayas", j["guid"], j.get("applicationLink") or j["guid"], j["title"], j.get("companyName", ""),
                    "Remote", "remote", _time(j.get("employmentType")),
                    "internship" if j.get("employmentType") == "Intern" else "", where, _day(j.get("pubDate")),
                    _plain(j.get("description") or j.get("excerpt")))
            if len(data.get("jobs", [])) < 20:
                break
    return list(jobs.values())
