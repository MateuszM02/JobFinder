from pathlib import Path

# 1. ------------------- analyzer.py -------------------------------------

ANALYSIS_MODEL = "gpt-5-mini"
ANALYSIS_THRESHOLD = 5 # don't run analysis if there are less offers than that

# 2. ------------------- embeddings.py -----------------------------------

EMBED_MODEL = "text-embedding-3-small" # large would be overkill in this scenario
EMBEDDING_THRESHOLD = 0.7 # 0.58 - ostrożnie, 0.65 - średnio, >0.7 - agresywnie

# 3. ------------------- file_management.py ------------------------------

BASE_CONFIG_DIR = Path.home() / ".config"
CONFIG_DIR = BASE_CONFIG_DIR / "jobs"
OFFERS_DIR = CONFIG_DIR / "offers" # where LLM offerts will be stored

BASE_PROJECT_DIR = Path(__file__).resolve().parent
SYSTEM_PROMPT = BASE_PROJECT_DIR.parent / "jobFinderPrompt.md"
USER_PROFILE = BASE_PROJECT_DIR.parent / "user_profile.json"

OPENAI_API_KEY_FILE = BASE_CONFIG_DIR / "OpenAI_API_key.txt"

# 4. ------------------- web_scrapper.py ---------------------------------

EMBEDDING_MAX_COUNT = 1_500
SUMMARIZE_MAX_COUNT = 10
OFFSET = 0

# Scraping is done by IntelligentWebScraper (dependencies/IntelligentWebScrapper, installed by install.ps1 / install.sh)
SCRAPER_COMMAND = "intelligent-web-scraper"
SCRAPER_MAX_PAGES = 30 # page limit of one job board listing (--max-pages), ~50 offers per page
SCRAPER_TIMEOUT = 20 * 60 # seconds for scraping one job board listing
DESCRIPTION_TIMEOUT = 3 * 60 # seconds for scraping one offer page
DESCRIPTION_WORKERS = 4 # offer pages scraped at the same time
