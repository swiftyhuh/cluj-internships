"""Decide if a posting is a CS internship we want, and label it for the website."""
import contextlib
import re
import unicodedata
from collections import Counter
from datetime import date
from functools import lru_cache

from .model import Job


@lru_cache(maxsize=16)  # the checks of one job read the same few texts again and again
def norm(s: str) -> str:
    """lowercase, one line, Romanian diacritics stripped (ș -> s), so one regex covers RO and EN text."""
    return " ".join(unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().split())


def rx(pattern: str) -> re.Pattern:
    return re.compile(pattern)


INTERN = rx(r"\b(interns?|internships?|interships?|stagiar\w*|stagi[ui]|practica|practicant\w*|trainee\w*|working student|werkstudent\w*"
            r"|summer (?:student|analyst|practice)|student researcher|industrial placement|placement (?:year|student)|year in industry|co-?op|apprentice\w*|student (?:job|program\w*|position|worker|assistant)|studentische\w*"
            r"|academy|bootcamp|pre-?employment"  # company academies / training programs
            # other languages: FR/NL stage(-iaire), alternance, DE Praktikum, ES practicas/practicante/becario,
            # PT estagio/estagiario, IT tirocinio, PL staz/stazysta
            r"|stage|stagiaire|stagiair|alternance|praktik\w*|practicas|practicante|becari[oa]|estagi\w*|tirocin\w*"
            # HU gyakornok, TR stajyer, FR PFE (the project that ends a degree)
            r"|stagista|staz\w*|apprentie?|pasant\w*|gyakornok\w*|stajyer\w*|pfe)\b")
NOT_INTERN = rx(r"\b(senior|sr|lead|principal|staff|manager|head|director|architect|coordinator|mentor|recruiter)\b"
                r"(?!.* intern(?:ship)?\b(?! program))"  # "Cloud Architect Internship" is one, "Internship Manager" isn't
                r"|^(?!.*\binternships?\b).*graduate (?:program|programme|scheme)")  # they need a finished degree, unless it's "Internship and Graduate Programme"
# After "Intern -" or "Intern," such a word names the field: "Internship - Cloud Architect", "Intern, Lead Generation".
INTERN_FIRST = rx(r"\binterns?(?:hips?)? ?[-,|:(/]")
# The text itself calls the job an internship ("previous internship" or "our interns" in a regular job don't count).
INTERN_TEXT = rx(r"\binternship (?:duration|type|period)\b|\b(?:month|months|week|weeks|remote|paid|engineering|this) internship\b"
                 r"|\b(?:as an?|seeking an?|looking for an?)\b[^.]{0,80} intern\b|\b(?:type|level|employment)\W+intern(?:ship)?\b")
# Jobs for beginners that aren't internships: left out unless the user asks for them. "Engineer" alone is often not CS.
JUNIOR_TITLE = rx(r"\b(?:junior|jr|graduate|entry[- ]level|absolvent\w*|debutant\w*)\b")
JUNIOR_CS = rx(r"software|develop|programm|programator|dezvoltator|informatic")
# Explicitly unpaid postings go to the "Left out" tab. Postings that don't mention pay stay.
UNPAID_TITLE = rx(r"\b(unpaid|voluntar\w*|volunteer\w*|neplatit\w*|neremunerat\w*)\b")
UNPAID_DESC = rx(r"\bunpaid\b(?! (?:leave|time off|vacation|holidays?|days?|overtime|breaks?)\b)|\bneplatit|\bneremunerat|fara (?:remuneratie|plata)|pe baza de voluntariat"
                 r"|(?:is|are) not paid|volunteer (?:position|role|basis|internship)|on a voluntary basis")
# ...unless that is about something else, or denied: "not an unpaid internship", "concediu neplatit", "unpaid leave"
NOT_THE_PAY = rx(r"\b(?:not|never|no|concedi\w+|zile|parcare\w*)\b[^.,;:!?]*$")

# Areas found in the title. Order matters only for display.
TITLE_AREAS = {
    "Backend": r"back-?end|server-side|\bapi\b|\bjava\b(?!script)|\.net\b|c#|golang|node\.?js|django|spring boot|spring framework|\bphp\b|\bruby\b|\brust\b",
    "Frontend": r"front-?end|\breact|angular|\bvue|javascript|typescript|web develop|\bweb\b|\bui developer|\bui ?/ ?ux\b|\bux ?/ ?ui\b",
    "Full-stack": r"full[- ]?stack",
    "Mobile": r"mobile|android|\bios\b|flutter|kotlin|\bswift\b",
    "Data / AI": r"\bdata\b|machine learning|\bml\b|\bai\b|artificial intelligence|deep learning|\bllm|computer vision|\bnlp\b"
                 r"|analytics|business intelligence|\bbi\b|statistic",
    "Cybersecurity": r"secur|cyber|\bsoc\b|penetration|pentest|infosec|threat|malware|digital forensic|incident response",
    "Database": r"database|\bdba\b|\bsql\b|postgres|mongodb",
    "DevOps / Cloud": r"devops|cloud|\bsre\b|site reliability|infrastructure|kubernetes|\baws\b|azure|\bgcp\b|platform engineer"
                      r"|linux|network",
    "QA / Testing": r"\bqa\b|quality assurance|\btest(?:er|ing)?\b|\bsdet\b",
    "Embedded / Hardware": r"embedded|firmware|hardware|fpga|electronic|electrical|\bvlsi\b|\basic\b|semiconductor|automotive"
                           r"|autosar|microcontroller|robotic|\bpcb\b|digital design|analog",
    "Software (general)": r"software|develop|programmer|programar|programming|engineer|inginer|\bit\b|computer science"
                          r"|informati[ck]|\bcoding\b|\btech\b|technolog|r&d|research|python|c\+\+"
                          # RO, ES, PT, DE, IT, NL, PL
                          r"|programator|dezvoltator|desarrollador|desarrollo|desenvolv|programad|entwickl|sviluppator|sviluppo|ontwikkel|programist",
}
# Description text is noisier ("ai" is Romanian for "you have", "data" means "date"), so only strong phrases here.
DESC_AREAS = {
    "Backend": r"back-?end develop|\bjava\b(?!script)|spring boot|\.net\b|node\.?js|django|golang",
    "Frontend": r"front-?end develop|\breact\b|angular|\bvue\b|typescript",
    "Full-stack": r"full[- ]?stack",
    "Mobile": r"android develop|ios develop|flutter|kotlin|mobile develop",
    "Data / AI": r"machine learning|data scien|data engineer|data analy|deep learning|artificial intelligence|computer vision",
    "Cybersecurity": r"cyber ?secur|information security|penetration test|security operations",
    "Database": r"database|\bsql\b",
    "DevOps / Cloud": r"devops|kubernetes|\baws\b|azure|\bgcp\b|ci/cd|terraform",
    "QA / Testing": r"quality assurance|test automation|software testing|\bqa\b",
    "Embedded / Hardware": r"embedded|firmware|microcontroller|fpga|autosar",
    "Software (general)": r"software develop|software engineer|programming|computer science|informatica|python|c\+\+",
}
TITLE_AREAS = {k: rx(v) for k, v in TITLE_AREAS.items()}
DESC_AREAS = {k: rx(v) for k, v in DESC_AREAS.items()}

# Signs in a text that the work itself is CS. One loose word isn't: a fundraiser keeps a "database", a buyer does "data analysis".
CS_SIGNS = {k: rx(v) for k, v in {
    "language": r"\bpython\b|\bjava\b(?!script)|javascript|typescript|c\+\+|c#|\.net\b|\bphp\b|golang|kotlin|\bsql\b",
    "building": r"software develop|software engineer|web develop|app develop|(?:back|front)-?end|full[- ]?stack|\bcoding\b|programming (?:language|skill|experience|knowledge)",
    "tools": r"\bgit(?:hub|lab)?\b|docker|kubernetes|devops|ci/cd|\blinux\b|\breact\b|angular|node\.?js|spring boot|\baws\b",
    "field": r"machine learning|deep learning|data scien|data engineer|cyber ?secur|penetration test|embedded (?:software|systems)|firmware|fpga|test automation|software testing",
    "studies": r"computer science|informatica|software engineering degree",
}.items()}
# A title made only of these says nothing about the work ("Summer Internship 2027"), so one sign in the text is enough.
SAYS_NOTHING = rx(r"\b(?:interns?|internships?|trainees?|traineeships?|stagi\w*|practica|students?|working|program\w*|positions?|opportunit\w+|openings?|open|intake|summer|winter|spring|fall|autumn"
                  r"|year|final|junior|juniors|paid|remote|part|full|time|academy|graduate|master|bachelor|20\d\d|for|the|in|at|of|and|a|our|m|f|d|w|x)\b|[^a-z]")
SOUNDS_TECHNICAL = rx(r"technical|technolog|tecnolog|\bsap\b|\bsystem|\bsistem|\bdigital health|schwachstellen|math")

# Titles that are clearly not CS. They only drop a job whose title matched nothing more specific than "Software (general)".
NON_CS = rx(r"financ|account|audit|\btax\b|legal|lawyer|\bhr\b|human resources|recruit|talent|marketing|\bsales\b|procurement"
            r"|purchas|buyer|supply chain|logistic|customer|communication|\bpr\b|office|administrativ|mechanical|civil\b"
            r"|chemical|process engineer|manufacturing|production|quality engineer|constructi|constructor|graphic|interior|\bux\b"
            r"|product design|business analyst|product (?:manag|owner)|project manag|consult|operation|treasury"
            r"|controlling|payroll|business develop|negocio|ventas|vendas|vertrieb|advisory|help ?desk|service desk|it support|technical support|desktop support|pre-?sales")

# Clearly CS whatever else the title says ("Software Engineer Intern, Trading Systems", "Working Student Production IT").
CS_ANYWAY = rx(r"software (?:engineer|develop|intern)|developer intern|softwareentwick|programmer|programming|computer science|(?:production|manufacturing) it\b")

# Titles with these are never CS internships, even with a tech word in them ("Area Sales Engineer (Electronic...)").
NON_CS_HARD = rx(r"\bsales\b|marketing|procurement|purchas|buyer|legal|lawyer|juridic|accountant|contabil|recruit|market research|\btrad(?:er|ing)\b|evenimente"
                 r"|finanzas|surveyor|electrician|electrical apprentice|field service|digital media|ecolog|network management")

TECH = {
    "Java": r"\bjava\b(?!script)", "Python": r"python", "C/C++": r"c\+\+|\bembedded c\b|\bc programming",
    "C#/.NET": r"c#|\.net\b", "JavaScript/TS": r"javascript|typescript", "React": r"\breact(?:\.?js)?\b", "Angular": r"angular",
    "Node.js": r"node\.?js", "SQL": r"\bsql\b|postgres|mysql", "Go": r"golang", "Rust": r"\brust\b",
    "Kotlin": r"kotlin", "Swift": r"\bswift\b", "PHP": r"\bphp\b", "Cloud": r"\baws\b|azure|\bgcp\b|google cloud",
    "Linux": r"linux", "Docker/K8s": r"docker|kubernetes",
}
TECH = {k: rx(v) for k, v in TECH.items()}

LANGS = {"German": "german|deutsch|germana", "Hungarian": "hungarian|magyar|maghiara", "French": "french|francais|franceza",
         "Dutch": "dutch", "Italian": "italian|italiana", "Spanish": "spanish|spaniola", "Polish": "polish",
         "Czech": "czech", "Swedish": "swedish", "Danish": "danish", "Norwegian": "norwegian", "Finnish": "finnish",
         "Japanese": "japanese", "Chinese": "chinese|mandarin", "Portuguese": "portuguese", "Russian": "russian",
         "Turkish": "turkish", "Greek": "greek", "Korean": "korean", "Arabic": "arabic", "Hebrew": "hebrew",
         "Ukrainian": "ukrainian|ucraineana", "Hindi": "hindi"}
_L = "|".join(LANGS.values())
LANG_REQ = [
    rx(rf"(?:fluent|native|proficien\w*|excellent|very good|good|business|working|advanced|strong|command of|knowledge of)"
       rf"\W+(?:\w+\W+){{0,2}}?({_L})\b"),
    rx(rf"\b({_L})(?: language)?(?: skills)?(?: is)? (?:required|mandatory|a must|is a must|\(?(?:[bc][12]|native|fluent)\b)"),
    rx(rf"\blimba (?:\w+ )?({_L})"),
]
# "German is a plus", "no German required": nice to have, or not needed at all. "Nice to have:" is the next heading
OPTIONAL = rx(r"^[^.;,]{0,25}\b(?:plus|nice[- ]to[- ]have(?!s?:)|advantage|asset|bonus|optional|not (?:required|needed|necessary|mandatory)|preferred|desirable|helpful|beneficial|avantaj)")
# "Spanish, French, or Russian is a plus" is about all of them; "fluent German, French is a plus" isn't
MORE_LANGS = rx(rf"^(?:, ?(?:{_L}))*,? (?:or|and) (?:{_L})\b")
NOT_NEEDED = rx(r"\bno (?:\w+ ){0,2}$")
# Common short words per language, to tell which language a posting is written in.
STOPWORDS = {
    "English": "the and to of for with you we are our is in on will your this",
    "Romanian": "si de la in pentru cu este sau care din pe vei ai nostru noastra",
    "German": "und wir sie mit fur der die das ist bei auf ein eine zu",
    "French": "le la les des et vous nous pour avec une est dans sur du au",
    "Spanish": "el los las y para con una es del por nuestro tu como",
    "Italian": "il gli per con una della sono che nel alla dei",
    "Dutch": "het een en van wij jij voor met zijn je onze",
    "Portuguese": "nao voce para com uma os das dos nosso sua",
    "Polish": "i w na z do jest sie ze nie oraz dla",
}
STOPWORDS = {k: set(v.split()) for k, v in STOPWORDS.items()}


def posting_language(text: str) -> str:
    words = re.findall(r"[a-z]+", text)
    if len(words) < 40:
        return ""
    count = Counter(words)
    return max(STOPWORDS, key=lambda lang: sum(count[w] for w in STOPWORDS[lang]))

US_ONLY = rx(r"\b(?:us|u\.s\.|usa|united states|uk|canada)[- ]only|must (?:be )?(?:located|based|reside|live) in the"
             r" (?:us|u\.s\.|united states|uk|canada)|authori[sz]ed to work in the (?:us|u\.s\.|united states)"
             r"|\bu\.?s\.? citizen|green card|security clearance")
OPEN_REGION = rx(r"anywhere|worldwide|global|europe|\beu\b|\beea\b|\bcee\b|emea|romania|\bcet\b|\beet\b|international")
# The text says anyone can apply, whatever country the site put on the job ("anywhere in India" and "for up to 3 weeks" don't count).
_ANYWHERE = (r"(?:anywhere|any (?:country|location)|worldwide|globally)\b"
             r"(?! (?:in|within|across|inside) (?!(?:the )?(?:world|globe|europe|eu\b))| for (?:up to|\d)| where we)")
OPEN_TEXT = rx(rf"\bhir(?:e|es|ing) (?:(?:people|talent|remotely) )?(?:from |in )?{_ANYWHERE}"
               rf"|\b(?:work|working|apply|join us|join)[- ]from[- ]{_ANYWHERE}|\bbased {_ANYWHERE}"
               rf"|\bopen to (?:all )?(?:\w+ ){{0,2}}{_ANYWHERE}"
               r"|\bremote ?[(,:/-]+ ?(?:global|worldwide|anywhere|europe|emea)\b(?! (?:in|within) (?!(?:the )?(?:world|europe)))|\bopen worldwide"
               rf"|\b(?:students|candidates|applicants|researchers)[^.]{{0,40}} {_ANYWHERE} (?:are|can|may)\b"
               r"|available from: (?:europe|emea|worldwide|anywhere)|fully remote (?:in|within|across) europe")
# Countries in a title, outside the EU: there the job is for people who live in them.
TITLE_ABROAD = rx(r"\b(?:nepal|india|pakistan|bangladesh|sri lanka|indonesia|philippines|malaysia|singapore|vietnam|thailand|china|hong kong|taiwan|japan|korea"
                  r"|nigeria|kenya|ghana|egypt|morocco|south africa|usa|united states|canada|mexico|brazil|argentina|colombia|chile|peru|australia|new zealand"
                  r"|united kingdom|uk|london|dubai|uae|saudi arabia|israel|turkey)\b")
US_CITY = rx(r"[a-z], (?:AZ|CA|CO|CT|FL|GA|IL|MA|MD|MI|MN|MO|NC|NJ|NV|NY|OH|PA|TN|TX|UT|VA|WA|WI)\b")  # "Seattle, WA"; states that are also words are left out
LIMITED = rx(r"(?:must|only)[^.]{0,30} (?:reside|live|located|based)\b(?![^.]{0,40}(?:europe|romania))"
             r"|(?:authori[sz]\w+|eligible|right) to work\b|(?:ready|willing|able|have) to relocate|enrolled[^.]{0,80} in the (?:us|u\.s\.|united states|uk)\b")
UBB_NOTICE = "UBB announcement"  # company name we give the faculty's own posts; always shown
NO_PLACE = {"", "remote", "remote job", "not stated"}  # says nothing about who may apply
CLUJ = rx(r"cluj|kolozsvar|klausenburg|floresti|apahida|baciu")
ROMANIA = rx(r"romania|bucure|bucharest|timisoara|\biasi\b|brasov|sibiu|craiova|oradea")
EU = set("AT BE BG CH CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT SE SI SK".split())  # Swiss rules are the same for us
NOT_ABROAD = rx(r"ph\.?d|doctora|master|\bmba\b|werkstudent|working student|apprentic|alternan")
UNPAID = "it's unpaid"
JUNIOR = "it's a junior job, not an internship"
FEE = "it asks you to pay a fee"
HIDDEN = "you hid this company"
ASKS_FEE = rx(r"\b(?:registration|certificat(?:e|ion)|enrol(?:l?ment)?|training|program(?:me)?|course|internship|joining|onboarding) fees?\b")
NO_FEE = rx(r"\b(?:no|not|never|without|free|cover\w*|reimburs\w*|sponsor\w*|waive\w*|we pay|none|paid by (?:us|the company|the employer))\b")  # "we cover certification fees"
ELSEWHERE = "it's not in Cluj or remote"

HYBRID = rx(r"\bhybrid\b(?! (?:multi-?)?cloud)|\bhibrid\b")
REMOTE = rx(r"\bremote\b|work from home|\bwfh\b|de acasa|la distanta|telemunca")
PART = rx(r"part[- ]time|half[- ]time|\b(?:16|20|24|25|30) ?(?:h|hours|ore)(?:/| per | pe |\b)|norma (?:redusa|partiala)"
          r"|\b\d\d? ?(?:-|to) ?(?:\d|[12]\d|30) ?(?:h|hrs|hours) ?(?:/|per|a) ?week|\b(?:5|10|15|20)\+? ?(?:h|hrs|hours) ?(?:/|per|a) ?week"
          r"|program redus|\b[46] ?(?:ore|hours)(?:/| per | pe )(?:zi|day)")
FULL = rx(r"full[- ]time|\b40 ?(?:- ?\d\d ?)?(?:h|hours|ore)\b|norma intreaga|\b8 ?(?:ore|hours)(?:/| per | pe )(?:zi|day)")


def is_internship(job: Job) -> bool:
    title = norm(job.title)
    # freehire guesses the level and often labels regular jobs as internships; trust it only for the few Cluj ones
    # the description comes last: reading 17,000 of them is what made the website slow to start
    return bool(INTERN_FIRST.search(title) or not NOT_INTERN.search(title)) and bool(INTERN.search(title) or job.level == "internship" and (
        job.source != "freehire" or CLUJ.search(norm(job.location)) or INTERN_TEXT.search(norm(job.description))))


def is_junior(job: Job) -> bool:
    title = norm(job.title)
    return bool(JUNIOR_TITLE.search(title)) and not NOT_INTERN.search(title) and (
        bool(JUNIOR_CS.search(title)) or any(r.search(title) for a, r in TITLE_AREAS.items() if a != "Software (general)"))


def not_cs(title: str) -> bool:
    return bool(NON_CS.search(title)) and not CS_ANYWAY.search(title)


def areas(job: Job) -> list[str]:
    title = norm(job.title)
    if NON_CS_HARD.search(title) and not CS_ANYWAY.search(title):
        return []
    found = [a for a, r in TITLE_AREAS.items() if r.search(title)]
    specific = [a for a in found if a != "Software (general)"]
    if specific:
        return specific
    if not_cs(title):
        return []
    if found:
        return found
    desc = norm(job.description)  # the title doesn't say: let the description decide
    signs = sum(bool(r.search(desc)) for r in CS_SIGNS.values())
    found = [a for a, r in DESC_AREAS.items() if r.search(desc)] if signs > 1 or signs and (SOUNDS_TECHNICAL.search(title) or not SAYS_NOTHING.sub("", title)) else []
    # UBB only carries offers aimed at computer-science students
    return found or (["Software (general)"] if job.source in ("ubb", "utcn") else [])


def worth_details(job: Job) -> bool:
    """Cheap check from list-page fields alone, so we only open the detail pages of plausible postings."""
    title = norm(job.title)
    specific = any(r.search(title) for a, r in TITLE_AREAS.items() if a != "Software (general)")
    return is_internship(job) and (specific or not not_cs(title))


def work_mode(job: Job) -> str:
    if job.mode:
        return job.mode
    text = norm(f"{job.title} {job.location} {job.description}")
    if HYBRID.search(text):
        return "hybrid"
    if REMOTE.search(norm(f"{job.title} {job.location}")):  # description mentions of "remote" are too loose
        return "remote"
    return ""


def work_time(job: Job) -> str:
    if job.time:
        return job.time
    text = norm(f"{job.title} {job.description}")
    part, full = bool(PART.search(text)), bool(FULL.search(text))
    return "full/part-time" if part and full else "part-time" if part else "full-time" if full else ""


MONTHS = {"ian": 1, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mai": 5, "may": 5, "iun": 6, "jun": 6, "iul": 7,
          "jul": 7, "aug": 8, "sep": 9, "oct": 10, "noi": 11, "nov": 11, "dec": 12}
LAST_DAY = rx(r"\b(?:deadline|clos(?:es|ing)|apply (?:by|before|until)|applications? (?:[a-z]+ ){0,4}(?:until|by)"
              r"|perioada de aplicare|termen(?:ul)? limita|data limita|(?:aplic|inscri)\w* (?:[a-z]+ ){0,4}pana)\b")
DATE = rx(r"\b(?:(?P<y>20\d\d)-(?P<m>\d\d)-(?P<d>\d\d)|(?P<a>\d{1,2})[./](?P<b>\d{1,2})[./](?P<y2>20\d\d)"
          rf"|(?P<d3>\d{{1,2}})(?:st|nd|rd|th)? (?:of )?(?P<m3>{'|'.join(MONTHS)})[a-z]*\.?,? (?P<y3>20\d\d)"
          rf"|(?P<m4>{'|'.join(MONTHS)})[a-z]*\.? (?P<d4>\d{{1,2}})(?:st|nd|rd|th)?,? (?P<y4>20\d\d))\b")


def _day(m: re.Match) -> str:
    """'' if there is no such day. 01/07/2027 is 1 July or 7 January: the later one, so that no open job is lost."""
    g = m.groupdict()
    ways = ([(g["y"], g["m"], g["d"])] if g["y"] else [(g["y2"], g["b"], g["a"]), (g["y2"], g["a"], g["b"])] if g["y2"]
            else [(g["y3"], MONTHS[g["m3"]], g["d3"])] if g["y3"] else [(g["y4"], MONTHS[g["m4"]], g["d4"])])
    days = []
    for way in ways:
        with contextlib.suppress(ValueError):
            days.append(date(*map(int, way)).isoformat())
    return max(days, default="")


def last_day(job: Job) -> str:
    """The last day to apply: what the text says, or else the site, since many sites fill in a day of their own.
    One before the job was posted is left from an earlier round. Of several rounds the last counts."""
    text = norm(job.description)
    found = [m for cue in LAST_DAY.finditer(text) if (m := DATE.search(text, cue.end(), cue.end() + 60))]
    return max((day for m in found if (day := _day(m)) >= job.posted), default="") or job.deadline


def other_languages(job: Job) -> list[str]:
    text = norm(f"{job.title} {job.description}")
    hits = {m.group(1) for r in LANG_REQ for m in r.finditer(text)
            if not OPTIONAL.search(MORE_LANGS.sub("", text[m.end(1):m.end(1) + 120])[:60]) and not NOT_NEEDED.search(text[:m.start(1)][-40:])}
    hits |= {m.group(0) for m in re.finditer(rf"\b(?:{_L})\b", norm(job.title))}
    names = {name for name, pat in LANGS.items() for h in hits if re.fullmatch(pat, h)}
    written_in = posting_language(norm(job.description))
    if written_in not in ("", "English", "Romanian"):
        names.add(written_in)  # the posting itself is written in another language
    return sorted(names)


def no_city(job: Job) -> bool:
    """Located just "Romania": may be Cluj (IBM writes its Cluj internships like this)."""
    words = set(re.findall(r"\w+", norm(job.location)))
    return bool(words) and words <= {"romania", "ro"}


def many_cities(job: Job) -> bool:
    """freehire keeps one city of a job posted in several: if that one is in Romania, Cluj may be another."""
    return (job.copies not in ("", "1") and work_mode(job) != "remote" and not CLUJ.search(norm(job.location))
            and (job.region == "Romania" or bool(ROMANIA.search(norm(job.location)))))


def maybe_cluj(job: Job) -> bool:
    return bool(CLUJ.search(norm(job.location))) or no_city(job) or many_cities(job)


def eligibility(job: Job) -> str:
    """Can someone living in Romania take it? yes | restricted | unclear."""
    if maybe_cluj(job):
        return "yes"
    if US_ONLY.search(norm(job.description)):
        return "restricted"
    where = norm(job.region or job.location).strip()
    if OPEN_REGION.search(where):
        return "yes"
    title = norm(job.title)
    if (TITLE_ABROAD.search(title) or US_CITY.search(job.title)) and not OPEN_REGION.search(title):
        return "restricted"  # "QA Interns - Pokhara, Nepal", with no country or "we hire globally" elsewhere
    if where in NO_PLACE:
        return "unclear"
    text = norm(f"{job.title}. {job.description}")  # some are labelled India, with "we hire globally" at the end of the text
    return "unclear" if work_mode(job) == "remote" and OPEN_TEXT.search(text) and not LIMITED.search(text) else "restricted"


def place(job: Job) -> str:
    """Location bucket for the filter: Cluj-Napoca, or the country/region a remote job is tied to."""
    if CLUJ.search(norm(job.location)):
        return "Cluj-Napoca"
    if job.region.count(",") >= 2:  # a list of allowed countries, not "City, County, Country"
        return "Multiple countries"
    where = (job.region or job.location).strip()
    if norm(where) in NO_PLACE:
        return "Not stated"
    if norm(where) in ("anywhere", "worldwide"):
        return "Anywhere"
    return where.split(",")[-1].strip()


def asks_fee(job: Job) -> bool:
    text = norm(job.description)
    return any(not NO_FEE.search(text[max(0, m.start() - 50):m.end() + 40]) for m in ASKS_FEE.finditer(text))


def words(name: str) -> str:
    """'Acme, Inc.' -> 'acme inc'. Unlike norm(), it keeps other alphabets."""
    return " ".join(re.findall(r"\w+", re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFKD", name or "")).lower()))


LEGAL = rx(r"(?: (?:srl|sa|inc|llc|ltd|limited|gmbh|ag|bv|plc|corp|corporation|group|technologies|romania))+$")


def same_job(title: str, company: str) -> tuple[str, str]:
    """Equal for one job written in two ways: "Bosch Group" and "Bosch Romania", "Intern - Java" and "Intern (Java)"."""
    return " ".join(re.findall(r"[\w+#]+", norm(title))), LEGAL.sub("", words(company))


def hidden(company: str, names: list[str]) -> bool:
    """names: as words() returns them. Whole words only: "acme" doesn't hide "Acmeology"."""
    return any(f" {n} " in f" {words(company)} " for n in names)


def says_unpaid(text: str, denied: re.Pattern = NOT_THE_PAY) -> bool:
    text = norm(text)
    return any(not denied.search(text[max(0, m.start() - 30):m.start()]) for m in UNPAID_DESC.finditer(text))


def unpaid(job: Job) -> bool:
    return bool(UNPAID_TITLE.search(norm(job.title))) or says_unpaid(job.description)


# On a page the facts stand side by side without a full stop ("No fixed duration Unpaid Remote"), so only a word right before counts.
NOT_UNPAID = rx(r"\b(?:not|never|no|concedi\w+|zile)(?: an?)? $")
# Below these a page lists other jobs, with their own pay.
OTHER_JOBS = re.compile(r"\b(?:similar|related|recommended|other|latest)\s+(?:jobs|roles|positions|internships|openings)\b|\bmore jobs (?:from|at|like|in|for|you)\b|\bjobs you may\b|joburi similare", re.I)
_SUM = r"[$€£₹]\s?\d[\d.,]*\s?[kl]?\b"
AMOUNT = re.compile(rf"{_SUM}(?:\s?(?:-|–|to)\s?(?:{_SUM}|\d[\d.,]*\s?[kl]?\b))?(?:\s?(?:/|per|an?)\s?(?:hour|hourly|hr|month|monthly|week|year|yr)\b)?", re.I)


def pay_on_page(title: str, text: str) -> str:
    """What the job's own page says about pay: "Unpaid", an amount right after the title, or "". Many sites show it above the
    text, and the site we have the job from doesn't pass it on."""
    at = text.lower().find(title.lower())
    text = text[max(at, 0):]
    if end := OTHER_JOBS.search(text, len(title)):
        text = text[:end.start()]
    if says_unpaid(text, NOT_UNPAID):
        return "Unpaid"
    amount = at >= 0 and AMOUNT.search(text[len(title):len(title) + 200])
    return amount[0].strip() if amount else ""


def drop_reason(job: Job) -> str:
    """Why we don't want this job, '' if we do. Rule: Cluj = any work mode, everywhere else = remote only."""
    if job.company == UBB_NOTICE:
        return ""
    internship = is_internship(job)
    if not internship and not is_junior(job):
        return "its title names a job that isn't an internship" if INTERN.search(norm(job.title)) else "the title doesn't say internship"
    if asks_fee(job):  # before unpaid, which the user can allow
        return FEE
    if unpaid(job):
        return UNPAID
    if not areas(job):
        return "it doesn't look like CS"
    nowhere = norm(job.region or job.location) in NO_PLACE  # says neither where nor how: to be checked, not dropped
    if work_mode(job) != "remote" and not maybe_cluj(job) and not nowhere:
        return ELSEWHERE
    return "" if internship else JUNIOR  # last: a junior job left out for another reason stays out


def worth_a_look(job: Job) -> bool:
    """A job we left out that the user should be able to check: any internship in Cluj or maybe in Cluj, and CS ones that are
    unpaid or ask for a fee but open to the user, on-site elsewhere in Romania, or on-site in the EU (freehire.py only asks for well-known companies)."""
    title = norm(job.title)
    if (INTERN.search(title) or is_internship(job)) and (CLUJ.search(norm(job.location)) or no_city(job)):
        return True
    if not is_internship(job) or not areas(job):
        return False
    if work_mode(job) == "remote":
        return drop_reason(job) in (UNPAID, FEE) and eligibility(job) != "restricted"
    if ROMANIA.search(norm(f"{job.location} {job.region}")):
        return True
    # abroad: a student job during the term, a doctorate or another language rules the user out
    return bool(set(job.region.split(", ")) & EU) and not NOT_ABROAD.search(title) and not other_languages(job)


def classify(job: Job) -> dict | None:
    """Row for a wanted job, or None."""
    return None if drop_reason(job) else describe(job)


def describe(job: Job) -> dict:
    """The labels the website shows and filters by."""
    text = norm(f"{job.title} {job.description}")
    return {
        "title": job.title, "url": job.url, "company": job.company, "location": job.location,
        "place": place(job), "mode": work_mode(job) or "unknown", "time": work_time(job) or "unknown",
        "areas": areas(job), "tech": [t for t, r in TECH.items() if r.search(text)],
        "langs": other_languages(job), "eligible": eligibility(job), "region": job.region,
        "source": job.source, "posted": job.posted, "deadline": last_day(job), "many_cities": many_cities(job), "no_city": no_city(job) and work_mode(job) != "remote",
    }
