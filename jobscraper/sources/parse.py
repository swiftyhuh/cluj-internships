"""What several readers need to turn a site's page or answer into the fields of a Job."""
import html
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from ..classify import norm

RO_MONTHS = {"ian": 1, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mai": 5, "may": 5, "iun": 6, "jun": 6, "iul": 7,
             "jul": 7, "aug": 8, "sep": 9, "oct": 10, "noi": 11, "nov": 11, "dec": 12}


def without_menus(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "lxml")
    for menu in soup(["nav", "header", "footer", "script", "style"]):
        menu.decompose()
    return soup


def text_of(el) -> str:
    return el.get_text(" ", strip=True) if el else ""


def date_of(s: str) -> str:
    """'18 Dec. 2026' or '19-12-2026' -> '2026-12-18'."""
    if m := re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})", s):
        return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    if (m := re.search(r"(\d{1,2})\s+([a-z]{3})\w*\.?\s+(\d{4})", norm(s))) and m[2] in RO_MONTHS:
        return f"{m[3]}-{RO_MONTHS[m[2]]:02d}-{int(m[1]):02d}"
    return ""


def mode_of(s: str) -> str:
    s = norm(s)
    return ("hybrid" if "hibrid" in s or "hybrid" in s else "remote" if "remote" in s or "de acasa" in s or "la distanta" in s
            else "on-site" if "la birou" in s or "on-site" in s or "la sediu" in s else "")


def hours_of(s: str | None) -> str:
    s = norm(s)
    return "part-time" if re.search(r"part[ _-]?time", s) else "full-time" if re.search(r"full[ _-]?time", s) else ""


def plain(s) -> str:
    """HTML to text that keeps paragraphs and list items on their own lines."""
    s = s or ""
    if re.search(r"(?i)&lt;/?(?:p|div|li|ul|ol|br|strong|h\d)\b", s):  # Arbeitnow sends some of its HTML written as text
        s = html.unescape(s)
    s = re.sub(r"(?i)<li[^>]*>", "\n• ", s)
    s = re.sub(r"(?i)<br[^>]*>|</?(?:p|div|ul|ol|h\d|tr|section)\b[^>]*>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")
    return re.sub(r"\s*\n\s*\n\s*", "\n\n", re.sub(r"[ \t]+", " ", s)).strip()


def day_of(value) -> str:
    """ISO string or unix seconds -> YYYY-MM-DD."""
    if not value:
        return ""
    if str(value).isdigit():
        return datetime.fromtimestamp(int(value), timezone.utc).strftime("%Y-%m-%d")
    return str(value)[:10]
