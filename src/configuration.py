"""JobFinder's settings: your search from YourData/settings.toml and YourData/websites.toml (which
`job-finder` options can override), and the technical ones below.

Other modules read the constants with `from configuration import X` when they are first imported, so
overrides must be applied (apply_overrides, select_websites) before the pipeline modules are imported:
cli.py does that.
"""
import os
from pathlib import Path
import tomllib
from urllib.parse import urlsplit

from settings_spec import SETTINGS_SPEC, problem_with

# 0. ------------------- your data (YourData/) and results (FoundJobs/) --

BASE_PROJECT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_PROJECT_DIR.parent
# Where YourData/ and FoundJobs/ are: this folder, unless JOB_FINDER_DATA_ROOT says otherwise (the tests use it).
DATA_ROOT = Path(os.environ.get("JOB_FINDER_DATA_ROOT") or PROJECT_DIR)
YOUR_DATA_DIR = DATA_ROOT / "YourData" # your profile and search settings (not in git)
YOUR_DATA_EXAMPLE_DIR = PROJECT_DIR / "YourData.example"
SETTINGS_FILE = YOUR_DATA_DIR / "settings.toml"
WEBSITES_FILE = YOUR_DATA_DIR / "websites.toml"
USER_PROFILE = YOUR_DATA_DIR / "user_profile.toml"
SCHEMA_CACHE_FILE = YOUR_DATA_DIR / "schema_cache.json" # which column of each website is the title, company, ...
OFFERS_DIR = DATA_ROOT / "FoundJobs" # where the reports are saved (not in git)


def _load_toml(path):
    if not path.exists():
        raise SystemExit(f"{path} not found. Run install.ps1 / install.sh, or copy it from "
                         f"{YOUR_DATA_EXAMPLE_DIR.name}/ to {YOUR_DATA_DIR.name}/ and edit it.")
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{path} has an error: {e}")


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


def host(url):
    """The website a page belongs to, without "www." or anything after the domain: "justjoin.it"."""
    name = (urlsplit(url).hostname or "").lower()
    return name.removeprefix("www.")


def websites_from(data):
    """(websites, problems) from the contents of websites.toml. Each website: {"name": ..., "listings": [...]}."""
    entries = data.get("website")
    if not isinstance(entries, list) or not entries:
        return [], [f'no websites: add at least one [[website]] with listings = ["https://..."] (see {YOUR_DATA_EXAMPLE_DIR.name}/websites.toml)']
    websites, found = [], []
    for number, entry in enumerate(entries, 1):
        listings = entry.get("listings") if isinstance(entry, dict) else None
        if not isinstance(listings, list) or not listings:
            found.append(f'website {number}: listings must be a list of addresses, e.g. listings = ["https://justjoin.it/job-offers/wroclaw"]')
            continue
        bad = [url for url in listings if not isinstance(url, str) or urlsplit(url).scheme not in ("http", "https") or not host(url)]
        if bad:
            found.append(f"website {number}: these listings are not web addresses (https://...): {bad}")
            continue
        name = entry.get("name") or host(listings[0])
        if not isinstance(name, str):
            found.append(f"website {number}: name must be text in quotes (it is {name!r})")
            continue
        websites.append({"name": name, "listings": listings})
    names = [w["name"].lower() for w in websites]
    found += [f'two websites are called "{n}": give them different names' for n in sorted({n for n in names if names.count(n) > 1})]
    return websites, found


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


def select_websites(names):
    """Search only these websites of websites.toml this run (by name or address, any letter case).
    Returns what is wrong (nothing is changed then), or an empty list."""
    global WEBSITES
    known = {key: website for website in ALL_WEBSITES
             for key in (website["name"].lower(), *(host(url) for url in website["listings"]))}
    unknown = [name for name in names if name.lower().removeprefix("www.") not in known]
    if unknown:
        choices = ", ".join(website["name"] for website in ALL_WEBSITES)
        return [f"no website called {', '.join(unknown)} in websites.toml (there are: {choices})"]
    chosen = [known[name.lower().removeprefix("www.")] for name in names]
    WEBSITES = [website for website in ALL_WEBSITES if website in chosen]
    return []


def _set_constants():
    global ANALYSIS_MODEL, ANALYSIS_THRESHOLD, PRESELECTION_MODEL, OFFERS_MAX_COUNT, SUMMARIZE_MAX_COUNT, SCRAPER_MAX_PAGES

    # 1. analyzer.py
    ANALYSIS_MODEL = SETTINGS["claude"]["analysis_model"] # Claude CLI model alias (sonnet = newest Sonnet)
    ANALYSIS_THRESHOLD = SETTINGS["min_offers_for_report"] # don't run analysis if there are less offers than that

    # 2. preselection.py, schema_cache.py
    PRESELECTION_MODEL = SETTINGS["claude"]["preselection_model"] # it reads every scraped offer

    # 4. web_scrapper.py
    OFFERS_MAX_COUNT = SETTINGS["offers_to_scrape"] # offers scraped from all websites together
    SUMMARIZE_MAX_COUNT = SETTINGS["offers_in_report"]
    SCRAPER_MAX_PAGES = SETTINGS["max_pages_per_board"] # page limit of one listing address (--max-pages), ~50 offers per page


SETTINGS = _load_toml(SETTINGS_FILE)
if _found := problems(SETTINGS):
    raise SystemExit(f"{SETTINGS_FILE} needs fixing:\n" + "\n".join(f"  - {p}" for p in _found))
_set_constants()

ALL_WEBSITES, _found = websites_from(_load_toml(WEBSITES_FILE))
if _found:
    raise SystemExit(f"{WEBSITES_FILE} needs fixing:\n" + "\n".join(f"  - {p}" for p in _found))
WEBSITES = list(ALL_WEBSITES) # the ones searched this run (job-finder --websites picks some)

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
SCRAPER_TIMEOUT = 20 * 60 # seconds for scraping one listing address
DESCRIPTION_TIMEOUT = 3 * 60 # seconds for scraping one offer page
DESCRIPTION_WORKERS = 4 # offer pages scraped at the same time
