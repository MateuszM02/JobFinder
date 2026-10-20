from pathlib import Path
import tomllib

# 0. ------------------- your data (YourData/) ---------------------------

BASE_PROJECT_DIR = Path(__file__).resolve().parent
YOUR_DATA_DIR = BASE_PROJECT_DIR.parent / "YourData" # your profile and search settings (not in git)
YOUR_DATA_EXAMPLE_DIR = BASE_PROJECT_DIR.parent / "YourData.example"
SETTINGS_FILE = YOUR_DATA_DIR / "settings.toml"
USER_PROFILE = YOUR_DATA_DIR / "user_profile.json"


def _load_settings():
    if not SETTINGS_FILE.exists():
        raise SystemExit(f"{SETTINGS_FILE} not found. Run install.ps1 / install.sh, or copy "
                         f"{YOUR_DATA_EXAMPLE_DIR.name}/ to {YOUR_DATA_DIR.name}/ and edit it.")
    try:
        with open(SETTINGS_FILE, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{SETTINGS_FILE} has an error: {e}")


def _setting(*keys):
    value = SETTINGS
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            raise SystemExit(f"{SETTINGS_FILE} has no '{'.'.join(keys)}' (see {YOUR_DATA_EXAMPLE_DIR.name}/settings.toml).")
        value = value[key]
    return value


SETTINGS = _load_settings()

# 1. ------------------- analyzer.py -------------------------------------

ANALYSIS_MODEL = _setting("claude", "analysis_model") # Claude CLI model alias (sonnet = newest Sonnet)
ANALYSIS_THRESHOLD = _setting("min_offers_for_report") # don't run analysis if there are less offers than that

# 2. ------------------- preselection.py ---------------------------------

PRESELECTION_MODEL = _setting("claude", "preselection_model") # it reads every scraped offer
PRESELECTION_BATCH = 200 # offers per Claude call; each batch gives its best SUMMARIZE_MAX_COUNT
PRESELECTION_WORKERS = 4 # batches sent at the same time

# Every LLM call goes through the Claude CLI (your Claude subscription; install.ps1 / install.sh offers it)
CLAUDE_COMMAND = "claude"
CLAUDE_TIMEOUT = 10 * 60 # seconds for one Claude CLI call

# 3. ------------------- file_management.py ------------------------------

BASE_CONFIG_DIR = Path.home() / ".config"
CONFIG_DIR = BASE_CONFIG_DIR / "jobs"
OFFERS_DIR = CONFIG_DIR / "offers" # where LLM offerts will be stored

SYSTEM_PROMPT = BASE_PROJECT_DIR.parent / "jobFinderPrompt.md"

# 4. ------------------- web_scrapper.py ---------------------------------

OFFERS_MAX_COUNT = _setting("offers_to_scrape") # offers scraped from all job boards together
SUMMARIZE_MAX_COUNT = _setting("offers_in_report")
OFFSET = 0

BULLDOGJOB_CITIES = _setting("bulldogjob", "cities")
JUSTJOIN_LISTINGS = _setting("justjoin", "listings")

# Scraping is done by IntelligentWebScraper (dependencies/IntelligentWebScrapper, installed by install.ps1 / install.sh)
SCRAPER_COMMAND = "intelligent-web-scraper"
SCRAPER_MAX_PAGES = _setting("max_pages_per_board") # page limit of one job board listing (--max-pages), ~50 offers per page
SCRAPER_TIMEOUT = 20 * 60 # seconds for scraping one job board listing
DESCRIPTION_TIMEOUT = 3 * 60 # seconds for scraping one offer page
DESCRIPTION_WORKERS = 4 # offer pages scraped at the same time
