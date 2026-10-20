"""JobFinder's settings: your search from YourData/settings.toml (which `job-finder` options can override),
and the technical ones below.

Other modules read the constants with `from configuration import X` when they are first imported, so
overrides must be applied (apply_overrides) before the pipeline modules are imported: cli.py does that.
"""
from pathlib import Path
import tomllib

from settings_spec import SETTINGS_SPEC, problem_with

# 0. ------------------- your data (YourData/) and results (FoundJobs/) --

BASE_PROJECT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_PROJECT_DIR.parent
YOUR_DATA_DIR = PROJECT_DIR / "YourData" # your profile and search settings (not in git)
YOUR_DATA_EXAMPLE_DIR = PROJECT_DIR / "YourData.example"
SETTINGS_FILE = YOUR_DATA_DIR / "settings.toml"
USER_PROFILE = YOUR_DATA_DIR / "user_profile.toml"
OFFERS_DIR = PROJECT_DIR / "FoundJobs" # where the reports are saved (not in git)


def _load_settings():
    if not SETTINGS_FILE.exists():
        raise SystemExit(f"{SETTINGS_FILE} not found. Run install.ps1 / install.sh, or copy "
                         f"{YOUR_DATA_EXAMPLE_DIR.name}/ to {YOUR_DATA_DIR.name}/ and edit it.")
    try:
        with open(SETTINGS_FILE, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{SETTINGS_FILE} has an error: {e}")


def _get(settings, keys):
    value = settings
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def problems(settings):
    """Everything wrong with these settings: missing or invalid values, and limits that cannot work together."""
    found = []
    for setting in SETTINGS_SPEC:
        value = _get(settings, setting.keys)
        if value is None:
            found.append(f"{setting.name} is missing (see {YOUR_DATA_EXAMPLE_DIR.name}/settings.toml)")
        elif problem := problem_with(setting, value):
            found.append(problem)
    if not found:
        scrape, report, minimum = (settings["offers_to_scrape"], settings["offers_in_report"], settings["min_offers_for_report"])
        if report > scrape:
            found.append(f"offers_in_report ({report}) can't be more than offers_to_scrape ({scrape})")
        if minimum > report:
            found.append(f"min_offers_for_report ({minimum}) can't be more than offers_in_report ({report}): no report would ever be written")
    return found


def apply_overrides(overrides):
    """Use these values instead of settings.toml's ({keys: value}). Returns what is wrong with the result
    (nothing is changed then), or an empty list."""
    merged = {k: dict(v) if isinstance(v, dict) else v for k, v in SETTINGS.items()}
    for keys, value in overrides.items():
        section = merged
        for key in keys[:-1]:
            section = section.setdefault(key, {})
        section[keys[-1]] = value
    found = problems(merged)
    if not found:
        SETTINGS.clear()
        SETTINGS.update(merged)
        _set_constants()
    return found


def _set_constants():
    global ANALYSIS_MODEL, ANALYSIS_THRESHOLD, PRESELECTION_MODEL, OFFERS_MAX_COUNT, SUMMARIZE_MAX_COUNT
    global BULLDOGJOB_CITIES, JUSTJOIN_LISTINGS, SCRAPER_MAX_PAGES

    # 1. analyzer.py
    ANALYSIS_MODEL = SETTINGS["claude"]["analysis_model"] # Claude CLI model alias (sonnet = newest Sonnet)
    ANALYSIS_THRESHOLD = SETTINGS["min_offers_for_report"] # don't run analysis if there are less offers than that

    # 2. preselection.py
    PRESELECTION_MODEL = SETTINGS["claude"]["preselection_model"] # it reads every scraped offer

    # 4. web_scrapper.py
    OFFERS_MAX_COUNT = SETTINGS["offers_to_scrape"] # offers scraped from all job boards together
    SUMMARIZE_MAX_COUNT = SETTINGS["offers_in_report"]
    BULLDOGJOB_CITIES = SETTINGS["bulldogjob"]["cities"]
    JUSTJOIN_LISTINGS = SETTINGS["justjoin"]["listings"]
    SCRAPER_MAX_PAGES = SETTINGS["max_pages_per_board"] # page limit of one job board listing (--max-pages), ~50 offers per page


SETTINGS = _load_settings()
if _found := problems(SETTINGS):
    raise SystemExit(f"{SETTINGS_FILE} needs fixing:\n" + "\n".join(f"  - {p}" for p in _found))
_set_constants()

# 2. ------------------- preselection.py ---------------------------------

PRESELECTION_BATCH = 200 # offers per Claude call; each batch gives its best SUMMARIZE_MAX_COUNT
PRESELECTION_WORKERS = 4 # batches sent at the same time

# Every LLM call goes through the Claude CLI (your Claude subscription; install.ps1 / install.sh offers it)
CLAUDE_COMMAND = "claude"
CLAUDE_TIMEOUT = 10 * 60 # seconds for one Claude CLI call

# 3. ------------------- file_management.py ------------------------------

SYSTEM_PROMPT = PROJECT_DIR / "jobFinderPrompt.md"

# 4. ------------------- web_scrapper.py ---------------------------------

OFFSET = 0

# Scraping is done by IntelligentWebScraper (dependencies/IntelligentWebScrapper, installed by install.ps1 / install.sh)
SCRAPER_COMMAND = "intelligent-web-scraper"
SCRAPER_TIMEOUT = 20 * 60 # seconds for scraping one job board listing
DESCRIPTION_TIMEOUT = 3 * 60 # seconds for scraping one offer page
DESCRIPTION_WORKERS = 4 # offer pages scraped at the same time
