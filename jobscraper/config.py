from pathlib import Path

# ---------- Your settings ----------
# What to show, which companies to hide and when to scan are on the website's Settings tab.
# LinkedIn forbids automated reading, also of the pages it shows without an account, which is all we open: three a day. At your own risk.
LINKEDIN = False
# BestJobs' terms forbid reading it with a program. At your own risk too.
BESTJOBS = False

# ---------- The rest ----------
ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "jobs.db"
REPORT_DAYS = 30         # drop jobs no scan has seen for this long (complete scans drop closed ones sooner, see db.py)
HEADLESS = True          # False = watch the browser work
MAX_AGE_HOURS = None     # set by --hours: only postings from the last N hours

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
LOGIN_URLS = ["https://juniors.ro/login", "https://www.ejobs.ro/", "https://www.hipo.ro/"]
if BESTJOBS:
    LOGIN_URLS.append("https://www.bestjobs.eu/")
