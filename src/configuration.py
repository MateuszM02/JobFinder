from pathlib import Path

# 1. ------------------- analyzer.py -------------------------------------

ANALYSIS_MODEL = "sonnet" # Claude CLI model alias (sonnet = newest Sonnet)
ANALYSIS_THRESHOLD = 5 # don't run analysis if there are less offers than that

# 2. ------------------- preselection.py ---------------------------------

PRESELECTION_MODEL = "haiku" # cheap and fast: it reads every scraped offer
PRESELECTION_BATCH = 200 # offers per Claude call; each batch gives its best SUMMARIZE_MAX_COUNT
PRESELECTION_WORKERS = 4 # batches sent at the same time

# Every LLM call goes through the Claude CLI (your Claude subscription; install.ps1 / install.sh offers it)
CLAUDE_COMMAND = "claude"
CLAUDE_TIMEOUT = 10 * 60 # seconds for one Claude CLI call

# 3. ------------------- file_management.py ------------------------------

BASE_CONFIG_DIR = Path.home() / ".config"
CONFIG_DIR = BASE_CONFIG_DIR / "jobs"
OFFERS_DIR = CONFIG_DIR / "offers" # where LLM offerts will be stored

BASE_PROJECT_DIR = Path(__file__).resolve().parent
SYSTEM_PROMPT = BASE_PROJECT_DIR.parent / "jobFinderPrompt.md"
USER_PROFILE = BASE_PROJECT_DIR.parent / "user_profile.json"

# 4. ------------------- web_scrapper.py ---------------------------------

OFFERS_MAX_COUNT = 1_500 # offers scraped from all job boards together
SUMMARIZE_MAX_COUNT = 10
OFFSET = 0

# Scraping is done by IntelligentWebScraper (dependencies/IntelligentWebScrapper, installed by install.ps1 / install.sh)
SCRAPER_COMMAND = "intelligent-web-scraper"
SCRAPER_MAX_PAGES = 30 # page limit of one job board listing (--max-pages), ~50 offers per page
SCRAPER_TIMEOUT = 20 * 60 # seconds for scraping one job board listing
DESCRIPTION_TIMEOUT = 3 * 60 # seconds for scraping one offer page
DESCRIPTION_WORKERS = 4 # offer pages scraped at the same time
