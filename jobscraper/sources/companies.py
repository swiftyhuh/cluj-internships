"""Career pages of Cluj companies that freehire doesn't read, each its own source, so a broken page or a closed job is
noticed per company. Two ways to read one:
- lists: take the links that look like jobs;
- watched pages, for companies that keep one internship page and rewrite it when applications open: whenever its lines
  about internships change, that counts as a new job. One already there on the first look is shown too, to be checked by hand.
Most of them posted internships for UBB students before (ubb.py's feed goes back to 2023).

Checked 2026-12-22, not here because freehire reads them: Betfair (as Flutter), Tora (LSEG), Medius, Telenav.
Not readable: Publicis Sapient (first 20 jobs only), GlobalLogic (refuses us), dotLumen (no list)."""
import hashlib
import re
from datetime import date
from functools import partial
from urllib.parse import urljoin

import requests

from ..classify import CLUJ, INTERN, norm, worth_details
from ..fetch import GONE, UA, get_text
from ..model import Job, Source
from .parse import mode_of, text_of, without_menus

LISTS = {  # source name: (company, city when the page doesn't say, pages)
    "evozon": ("Evozon", "Cluj-Napoca", ["https://www.evozon.com/internship-info/", "https://evozon.recruitee.com/"]),
    "codespring": ("Codespring", "Cluj-Napoca", ["https://www.codespring.ro/career/job-opportunities"]),
    "datavid": ("Datavid", "", ["https://datavid.com/careers"]),
    "zenitech": ("Zenitech", "", ["https://zenitech.co.uk/careers/open-positions/"]),
    "yonder": ("Yonder", "", ["https://tss-yonder.com/job"]),
    "mhp": ("MHP", "", ["https://jobs.mhp.com/index.php?ac=search_result&search_criterion_keyword%5B%5D=Cluj"]),
    "sioux": ("Sioux Technologies", "", ["https://vacancy.sioux.eu/vacancies"]),
    # its Cluj page; when Cluj has no jobs it shows other cities'
    "synopsys": ("Synopsys", "", ["https://careers.synopsys.com/location/cluj-jobs/44408/798549-681291/3"]),
}
NEWEST_ONLY = {"mhp"}  # its page shows 10 jobs
NO_CHROME = {"yonder", "blankfactor"}  # they refuse a hidden Chrome, but answer a program that says it is one
WATCHED = {  # source name: (company in Cluj, page)
    "axonsoft": ("AXON Soft", "https://axon-soft.com/careers/"),
    "transart": ("Transart", "https://www.transart.ro/internship/"),
    "stratec": ("STRATEC", "https://internship.stratec.ro/"),
    "lynx": ("Lynx Solutions", "https://www.lynxsolutions.eu/careers"),
    "softech": ("Softech", "https://softech.ro/careers/"),
    "cosys": ("Cosys", "https://www.cosys.ro/cariere"),
    "ddroidd": ("ddroidd", "https://www.ddroidd.com/careers"),
    "qubiz": ("Qubiz", "https://qubiz.com/careers"),
    "sectorlabs": ("Sector Labs", "https://www.sectorlabs.ro/jobs"),
    "fundmore": ("FundMore", "https://fundmore.ai/careers"),
    "globant": ("Globant", "https://pregatitpentrumaine.ro/"),  # its student programme, a few rounds a year
    "arobs": ("Arobs", "https://arobs.com/careers-at-arobs/arobs-junior-academy-internship/"),
    "computacenter": ("Computacenter", "https://careers.computacenter.com/ro/early-careers-internship"),
    "webgurus": ("WebGurus", "https://webgurus.io/careers/"),
    # From the company registry (data.gov.ro, Dec 2026): Cluj software firms with 10+ employees that freehire doesn't read
    # and whose careers page could be found. 237 firms in all; most of the rest have no page we could find
    # or refuse programs (GlobalLogic, Globant, Smedix).
    "agprime": ("AG Prime", "https://ag-prime.com/careers/"),
    "ascentcore": ("AscentCore", "https://ascentcore.com/careers/"),
    "bbht": ("BBHT", "https://bbhtsolutions.ro/careers.html"),
    "bitstone": ("BitStone", "https://bitstone.com/en/careers/"),
    "blankfactor": ("Blankfactor", "https://blankfactor.com/careers/"),
    "cadran": ("Cadran", "https://www.cadran.eu/careers"),
    "clardata": ("ClarData", "https://www.clardata.com/karriere/"),
    "cloudflight": ("Cloudflight", "https://www.cloudflight.io/en/career/"),
    "cososys": ("CoSoSys", "https://www.endpointprotector.com/company/careers"),
    "craftingsoftware": ("Crafting Software", "https://craftingsoftware.com/careers"),
    "ctdefense": ("Cyber Threat Defense", "https://ctdefense.com/job-openings/"),
    "erpcontact": ("ERP Contact", "https://erpcontact.ro/index.php/about/careers.html"),
    "esprit": ("Esprit Engineering", "https://www.esprit-engineering.de/de/jobs/"),
    "flowmatters": ("Flowmatters", "https://www.flowmatters.com/careers/"),
    "halcyon": ("Halcyon Mobile", "https://halcyonmobile.com/careers"),
    "heits": ("Heits.digital", "https://heits.digital/careers"),
    "hosterion": ("Hosterion", "https://hosterion.ro/cariere"),
    "hypermedia": ("Hypermedia", "https://hpm.ro/careers/"),
    "ikonsoft": ("Ikonsoft", "https://www.ikon-software.com/careers/"),
    "ingtes": ("INGTES", "https://www.ingtes-development.ro/career/"),
    "innovatorspark": ("InnovatorSpark", "https://innovatorspark.com/careers/"),
    "jpard": ("jpard", "https://www.jpard.com/careers/"),
    "lifeishard": ("Life is Hard", "https://lifeishard.ro/careers"),
    "linnify": ("Linnify", "https://www.linnify.com/company/careers"),
    "masabi": ("Masabi", "https://www.masabi.com/company/careers/"),
    "mejix": ("Mejix", "https://www.mejix.com/jobs"),
    "montran": ("Montran", "https://www.montran.com/careers/"),
    "netlogiq": ("Netlogiq", "https://www.netlogiq.ro/jobs/"),
    "netmatch": ("NetMatch", "https://www.netmatch.nl/jobs/internship"),
    "neusoft": ("Neusoft EDC", "https://www.neusoft.ro/careers"),
    "nordlogic": ("Nordlogic", "https://nordlogic.com/careers/"),
    "ontegra": ("Ontegra", "https://ontegra.ro/careers/"),
    "recognos": ("Recognos", "https://www.recognos.com/internship/"),
    "redtoblue": ("Red to Blue", "https://www.red-to-blue.com/careers/"),
    "saltandpepper": ("Salt & Pepper", "https://saltandpepper.co/careers"),
    "stonesoup": ("Stone Soup Tech", "https://stonesouptech.ro/about/careers/"),
    "takeofflabs": ("Take Off Labs", "https://www.takeofflabs.com/careers"),
    "tapptitude": ("Tapptitude", "https://tapptitude.com/careers"),
    "usource": ("USource", "https://www.usource.ro/careers/development"),
    "vivajo": ("Vivajo", "https://vivajo.com/career/"),
    "wirtek": ("Wirtek", "https://www.wirtek.com/company/careers"),
    "wolfpack": ("Wolfpack Digital", "https://www.wolfpack-digital.com/jobs"),
    "yopeso": ("Yopeso", "https://www.yopeso.com/careers-and-culture"),
    "zynk": ("Zynk", "https://www.zynksoftware.com/careers"),
    # Found by searching for each firm's name; the big ones among them turned out to be on freehire already.
    "archive360": ("Archive360", "https://www.archive360.com/careers"),
    "codemart": ("Codemart", "https://codemart.ro/codemart/zwei/chronicle/list"),  # its news: a paid internship every summer, announced in March
    "automatify": ("Automatify", "https://automatify.ch/karriere"),
    "betterqa": ("BetterQA", "https://betterqa.co/careers-opportunities/"),
    "brinel": ("Brinel", "https://www.brinel.ro/cariere"),
    "erni": ("ERNI", "https://www.betterask.erni/careers-global/"),
    "fortechsyngenuity": ("Fortech Syngenuity", "https://fortechsyngenuity.com/careers/"),
    "jibe": ("Jibe", "https://jibecompany.com/careers"),
    "kinaxis": ("Kinaxis", "https://www.kinaxis.com/en/internships"),
    "minicrm": ("MiniCRM", "https://www.minicrm.ro/cariera/"),
    "quanticlab": ("Quantic Lab", "https://business.quanticlab.com/jobs"),
    "quantrabbit": ("Quant Rabbit", "https://quantrabbit.com/blog/"),
    "artsoft": ("ArtSoft Consult", "https://www.artsoft-consult.ro/careers/internship"),
    "provablyfair": ("Provably Fair", "https://www.provablyfair.ro/careers"),
    "breakpointit": ("Breakpoint IT", "https://breakpointit.eu/careers"),
    "deviqon": ("Deviqon Labs", "https://deviqon.com/career"),
    "x2mobile": ("X2 Mobile", "https://www.x2mobile.net/careers"),
    "winnow": ("Winnow", "https://www.winnowsolutions.com/why-winnow/careers"),
    "exemptec": ("Exemptec", "https://exemptec.eu/karriere"),
    "jwx": ("JWX (Connatix)", "https://jwx.com/careers"),
    # From UTCN's partners, directories, the Cluj IT Cluster and employers that aren't software firms (30 December 2026).
    # 327 firms were looked at: 96 have no site we could find, and most of the others no careers page or no office in Cluj (Nerds.sh: in Sibiu).
    "msg": ("msg systems", "https://www.msg-systems.ro/en/careers/student-programs/"),  # Java, Python and SAP programmes, March to April
    "bt": ("Banca Transilvania", "https://cariere.bancatransilvania.ro/internships"),
    "btjobs": ("Banca Transilvania", "https://cariere.bancatransilvania.ro/joburi-disponibile"),  # each job there says if it's an internship
    "tecknoworks": ("Tecknoworks", "https://tecknoworks.com/careers"),
    "cicada": ("Cicada Technologies", "https://cicadatech.eu/cariere/"),
    "deer": ("Distribuție Energie Electrică", "https://www.distributie-energie.ro/internship/"),  # SCADA, IT and security, in summer
    "energobit": ("EnergoBit", "https://energobit.com/careers/"),
    "cleverhouse": ("Clever House Engineering", "https://www.cleverhouse-engineering.com/"),
    "airi": ("AIRi@UTCN", "https://airi.utcluj.ro/news&events/careers"),
    "optimaize": ("Optimaize", "https://optimaize.com/careers"),
    "8west": ("8 West", "https://8west.ie/about-us/careers"),
    "around25": ("Around25", "https://www.around25.com/careers"),
    "socialbee": ("SocialBee", "https://socialbee.com/jobs/"),
    "softing": ("Softing", "https://career.softing.com/index.html"),
    "clinomic": ("Clinomic", "https://clinomic.ai/careers"),
    "seniorsoftware": ("Senior Software", "https://seniorsoftware.ro/cariere/"),
    "techtalent": ("TechTalent", "https://www.techtalent.ro/careers/"),
    "moonlysoft": ("Moonlysoft", "https://moonlysoft.com/careers"),
    "fxbits": ("FXBITS", "https://fxbits.io/careers"),
    "7code": ("7code", "https://www.7code.tech/careers"),
    "emotionstudios": ("EMOTIONstudios", "https://emotionstudios.net/careers/"),
    "floatingdots": ("Floating Dots", "https://careers.floatingdots.co/"),
    "logicode": ("Logicode", "https://logicode.ro/cariere.html"),
    "softland": ("Softland", "https://www.softlandro.com/jobs.html"),
    "taz": ("TAZ", "https://taz.ro/careers"),
    "efect": ("Efect", "https://www.efect.ro/angajari/"),
    "knm": ("KNM Concept", "https://knm.ro/cariere/"),
    "eta2u": ("ETA2U", "https://eta2u.ro/careers"),
}
# complete without Chrome: read all at once instead of one after another
PLAIN = set("""deer energobit cleverhouse airi optimaize 8west around25 socialbee softing clinomic seniorsoftware techtalent moonlysoft fxbits
 7code emotionstudios floatingdots logicode softland taz efect knm eta2u""".split())
# narrower than INTERN, which has words like "stage" that also mean something else in running text
ABOUT_INTERNS = re.compile(r"\binterns?(?:hips?)?\b|\bstagi(?:u|i|ar)\w*|\bpractica\b|\btrainees?\b|\bstudents?\b|\bacademy\b|\bwerkstudent|\bpraktik")
COOKIES = ", ".join([f"[{where}*='{word}' i]" for where in ("id", "class") for word in ("cookie", "consent", "gdpr", "cmplz", "onetrust")]
                    + ["[id^='cky-']", "[class^='cky-']", "[class*=' cky-']"])  # not "sticky-"
JOB_LINK = re.compile(r"job|career|position|vacanc|/o/", re.I)


def _open(browser, url: str, **how) -> str | None:
    return browser.html(url, **how) if browser else get_text(url, delay=1.5)


def _gone(url: str) -> bool:
    """Asked without Chrome, before it opens the page: a short link to a job that is gone can show Chrome a human check."""
    try:
        return requests.get(url, headers={"User-Agent": UA}, timeout=15).status_code in GONE
    except requests.RequestException:
        return False


def _read(name: str, browser, have_details) -> list[Job]:
    company, city, pages = LISTS[name]
    jobs: dict[str, Job] = {}
    for page in pages:
        html = _open(browser, page, wait_for="a[href*='job'], a[href*='/o/'], a[href*='career']")
        if html is None:
            raise RuntimeError(f"couldn't open {page}")
        for a in without_menus(html).select("a[href]"):
            url = urljoin(page, a["href"]).split("#")[0]
            title = text_of(a.select_one("h1, h2, h3, h4, h5, h6")) or text_of(a)
            years = re.findall(r"\b20\d\d\b", f"{title} {url}")
            if (url in pages or url in jobs or not url.startswith("http") or len(title) < 5
                    or not (JOB_LINK.search(url) or INTERN.search(norm(title)))
                    or years and int(max(years)) < date.today().year):  # last year's internship, still linked
                continue
            card = text_of(a.find_parent(["li", "tr", "article"]) or a.parent)
            jobs[url] = Job(name, url, url, title, company, "Cluj-Napoca" if CLUJ.search(norm(card)) else city, mode_of(card))
    for job in list(jobs.values()):
        if worth_details(job) and not have_details(job.key):
            if _gone(job.url):  # companies leave links to closed internships on their pages
                del jobs[job.url]
                continue
            html = _open(browser, job.url)
            if html is None:
                continue
            job.description = text_of(without_menus(html).body)
            if not job.location and CLUJ.search(norm(job.description)):
                job.location = "Cluj-Napoca"
    return list(jobs.values())


def _watch(name: str, browser, have_details) -> list[Job]:
    company, page = WATCHED[name]
    html = _open(browser, page, delay=0, wait_for="h1, h2, h3")  # one page per site: no need to wait between them
    if html is None:
        raise RuntimeError(f"couldn't open {page}")
    soup = without_menus(html)
    whole = len(soup.get_text())
    for box in soup.select(COOKIES):  # unless it holds the page itself
        if not box.decomposed and box.name not in ("html", "body") and len(box.get_text()) < whole / 2 and not ABOUT_INTERNS.search(norm(box.get_text(" "))):
            box.decompose()
    text = soup.get_text("\n", strip=True)
    # a set: pages shuffle their quotes and news; other changes on the page don't matter
    lines = sorted({norm(line) for line in text.splitlines() if ABOUT_INTERNS.search(norm(line))})
    seen = Job(name, "page", page, "Careers page", company, description=text)  # not a job: remembers we've been here
    if not lines:
        return [seen]
    now = Job(name, hashlib.sha1("\n".join(lines).encode()).hexdigest()[:12], page, "", company, "Cluj-Napoca", description=text)
    if not have_details(seen.key):  # these pages rarely say if applications are open, so let the user check
        offers = any(re.search(r"internships?\b|\bstagi(?:u|i)\b|\bpractica\b|werkstudent|praktik", line) for line in lines)
        now.title, now.level = ("Software internship page, check if it's open", "internship") if offers else (seen.title, "")
    elif not have_details(now.key):  # known versions send no title, which keeps the stored one
        now.title, now.level = f"Software internship page, new text on {date.today():%-d %B %Y}", "internship"
    return [seen, now]


def _via(name: str) -> str:
    return "http" if name in NO_CHROME | PLAIN else "guest"


SOURCES = {name: Source(partial(_read, name), via=_via(name), partial=name in NEWEST_ONLY) for name in LISTS}
SOURCES |= {name: Source(partial(_watch, name), via=_via(name)) for name in WATCHED}
