from pathlib import Path

# ---------- Your settings ----------
# Jobs that ask for at least two of these get a green bookmark. Names as in TECH in classify.py, e.g. ["Python", "React", "SQL"].
SKILLS = []
# Companies you never want to see: words in their name, in lower case.
HIDDEN_COMPANIES = []
# LinkedIn forbids automated browsing and can restrict or close your account for it, even at this slow pace.
# At your own risk: set it to True, then sign in once with `python -m jobscraper login`.
LINKEDIN = False

# ---------- The rest ----------
ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "jobs.db"
REPORT_DAYS = 30         # drop jobs no scan has seen for this long (complete scans drop closed ones sooner, see db.py)
HEADLESS = True          # False = watch the browser work
MAX_AGE_HOURS = None     # set by --hours: only postings from the last N hours

# LinkedIn runs logged in with your account: keep these numbers low.
LINKEDIN_MAX_REQUESTS = 60    # pages per run, searches + job pages
LINKEDIN_JOB_PAGES = 30       # of those, kept for opening new jobs (description, full/part-time)
LINKEDIN_MAX_PAGES = 5        # per search, 25 jobs per page
LINKEDIN_DELAY = 8.0          # seconds between pages, plus up to the same again at random
LINKEDIN_INTERN = 'intern OR internship OR trainee OR "working student" OR stagiu OR academy'
LINKEDIN_AREAS = [            # remote searches, one per line and place
    'software OR developer OR backend OR frontend OR "full stack" OR mobile OR java OR python OR react',
    'data OR "machine learning" OR AI OR database OR analytics',
    'cybersecurity OR security OR devops OR cloud OR QA OR testing OR embedded OR firmware',
]
LINKEDIN_CLUJ = "90010081"                   # LinkedIn place ids; it ignores place names in the URL
LINKEDIN_REMOTE = ["91000000", "92000000"]   # European Union, Worldwide

# Well-known companies whose on-site internships in the EU are worth seeing too (in "Left out"). Names as in freehire's links.
BIG_COMPANIES = """google microsoft stripe amazon amazon-com-services meta apple nvidia adobe oracle cloudflare databricks datadog palantir
 palantir-technologies bloomberg jane-street revolut spotify uber booking-com jetbrains cisco red-hat intel qualcomm arm arm-hungary sap
 siemens optiver imc imc-trading atlassian salesforce snowflake mongodb elastic figma mistral-ai deepl celonis uipath bitdefender infineon
 infineon-technologies nxp-semiconductors-czech-republic asml nokia ericsson amd ibm tik-tok servicenow canonical gitlab github shopify
 wise klarna adyen zalando workday hubspot airbnb linkedin dropbox twilio okta crowdstrike bosch-group accenture visa mastercard
 goldman-sachs morgan-stanley jp-morgan-chase citadel hudson-river-trading flow-traders drw openai anthropic hugging-face cern ubisoft
 electronic-arts garmin dynatrace eset delivery-hero n26 trade-republic suse synopsys cadence cadence-design-systems micron
 texas-instruments st-microelectronics analog-devices philips airbus thales deutsche-bank ubs""".split()

# Keyword searches for remote internships on Himalayas.
REMOTE_KEYWORDS = [
    "software", "developer", "backend", "frontend", "full stack", "mobile", "data", "machine learning", "AI",
    "cybersecurity", "security", "database", "devops", "cloud", "QA", "testing", "embedded", "java", "python",
    "react", "c++",
]

# Opened by `python -m jobscraper login`, so you can sign in once by hand.
LOGIN_URLS = ["https://juniors.ro/login", "https://www.ejobs.ro/", "https://www.bestjobs.eu/", "https://www.hipo.ro/"]
if LINKEDIN:
    LOGIN_URLS.append("https://www.linkedin.com/login")
