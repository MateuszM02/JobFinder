"""JobFinder's settings: your search from YourData/settings.toml and YourData/websites.toml (which
`job-finder` options can override), and the technical ones below.

Other modules read the constants with `from configuration import X` when they are first imported, so
overrides must be applied (apply_overrides, select_websites) before the pipeline modules are imported:
cli.py does that.
"""
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

from settings_spec import SETTINGS_SPEC, list_problems, problem_with

# 0. ------------------- your data (YourData/) and results (FoundJobs/) --

BASE_PROJECT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_PROJECT_DIR.parent
# Where YourData/ and FoundJobs/ are: this folder, unless JOB_FINDER_DATA_ROOT says otherwise (the tests use it).
DATA_ROOT = Path(os.environ.get("JOB_FINDER_DATA_ROOT") or PROJECT_DIR)
YOUR_DATA_DIR = DATA_ROOT / "YourData" # your profile and search settings (not in git)
YOUR_DATA_EXAMPLE_DIR = PROJECT_DIR / "YourData.example"
SETTINGS_FILE = YOUR_DATA_DIR / "settings.toml"
WEBSITES_FILE = YOUR_DATA_DIR / "websites.toml"
USER_PROFILE = YOUR_DATA_DIR / "user_profile.toml" # job-finder --profile picks another one (select_profile)
PROFILE_NAME = "" # that profile's name, added to the report's file name; empty for user_profile.toml
SCHEMA_CACHE_FILE = YOUR_DATA_DIR / "schema_cache.json" # each website's listing pages, and which column is the title, company, ...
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
            if not setting.optional:
                found.append(f"{setting.name} is missing (see {YOUR_DATA_EXAMPLE_DIR.name}/settings.toml)")
        elif problem := problem_with(setting, value):
            found.append(problem)
    if not found:
        scrape, report, minimum = (settings["offers_to_scrape"], settings["offers_in_report"], settings["min_offers_for_report"])
        if report > scrape:
            found.append(f"offers_in_report ({report}) can't be more than offers_to_scrape ({scrape})")
        if minimum > report:
            found.append(f"min_offers_for_report ({minimum}) can't be more than offers_in_report ({report}): no report would ever be written")
        found += list_problems(settings)
    cache_dir = settings.get("offer_cache_dir")
    if cache_dir is not None and (not isinstance(cache_dir, str) or "\x00" in cache_dir):
        found.append(f"offer_cache_dir must be a folder path in quotes (got {cache_dir!r})")
    return found


def host(url):
    """The website a page belongs to, without "www." or anything after the domain: "justjoin.it"."""
    if not isinstance(url, str) or not url.strip():
        return ""
    name = (urlsplit(url).hostname or "").lower()
    return name.removeprefix("www.")


def websites_from(data):
    """(websites, problems) from the contents of websites.toml: the websites' bare addresses, e.g.
    ["bulldogjob.pl", "justjoin.it"]. Their listing pages are found automatically (listing_finder.py)."""
    entries = data.get("websites")
    if not isinstance(entries, list) or not entries:
        return [], [f'no websites: write them as websites = ["justjoin.it", "bulldogjob.pl"] (see {YOUR_DATA_EXAMPLE_DIR.name}/websites.toml)']
    websites, found = [], []
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            found.append(f'{entry!r} is not a website address: write it in quotes, e.g. "justjoin.it"')
            continue
        text = entry.strip()
        address = text if "://" in text else "https://" + text
        parts = urlsplit(address)
        site = host(address)
        if parts.scheme not in ("http", "https") or not site or "." not in site:
            found.append(f'"{text}" is not a website address, e.g. "justjoin.it"')
        elif parts.path.strip("/") or parts.query or parts.fragment:
            found.append(f'"{text}": write only the website address, "{site}" (its listing pages are found automatically)')
        elif site in websites:
            found.append(f'"{site}" is listed twice')
        else:
            websites.append(site)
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
    """Search only these websites of websites.toml this run (any letter case, with or without www. or https://).
    Returns what is wrong (nothing is changed then), or an empty list."""
    global WEBSITES
    wanted = [host(name if "://" in name else "https://" + name) for name in names]
    unknown = [name for name, site in zip(names, wanted) if site not in ALL_WEBSITES]
    if unknown:
        return [f"no website called {', '.join(unknown)} in websites.toml (there are: {', '.join(ALL_WEBSITES)})"]
    WEBSITES = [site for site in ALL_WEBSITES if site in wanted]
    return []


def select_profile(name):
    """Use another profile this run: a bare name ("ai") means YourData/user_profile_ai.toml, anything else
    (a .toml file or a path) is used as given. Returns what is wrong (nothing is changed then), or an empty list."""
    global USER_PROFILE, PROFILE_NAME
    path = Path(name).expanduser()
    if path.suffix != ".toml" and len(path.parts) == 1:
        path = YOUR_DATA_DIR / f"user_profile_{name}.toml"
    if not path.is_file():
        names = sorted(p.stem.removeprefix("user_profile_") for p in YOUR_DATA_DIR.glob("user_profile_*.toml"))
        return [f"{path} not found" + (f" (profiles in {YOUR_DATA_DIR.name}/: {', '.join(names)})" if names else "")]
    USER_PROFILE = path.resolve()
    PROFILE_NAME = re.sub(r"[^\w-]+", "-", path.stem.removeprefix("user_profile_")).strip("-") or "profile"
    return []


def _set_constants():
    global ANALYSIS_MODEL, ANALYSIS_THRESHOLD, PRESELECTION_MODEL, OFFERS_MAX_COUNT, SUMMARIZE_MAX_COUNT, LIST_MAX_COUNT, SCRAPER_MAX_PAGES, BATCH, OFFSET

    # 1. analyzer.py
    ANALYSIS_MODEL = SETTINGS["llm"]["analysis_model"] # "fast", "strong" or a model name of the AI you chose
    ANALYSIS_THRESHOLD = SETTINGS["min_offers_for_report"] # don't run analysis if there are less offers than that

    # 2. preselection.py, schema_cache.py
    PRESELECTION_MODEL = SETTINGS["llm"]["preselection_model"] # it reads every scraped offer

    # 4. web_scrapper.py
    OFFERS_MAX_COUNT = SETTINGS["offers_to_scrape"] # offers scraped from all websites together
    BATCH = SETTINGS.get("batch") or 1 # 2+: the next offers this profile was not given (web_scrapper.fetch_jobs)
    OFFSET = (BATCH - 1) * OFFERS_MAX_COUNT # offers skipped (in the report's file name)
    SUMMARIZE_MAX_COUNT = SETTINGS["offers_in_report"]
    LIST_MAX_COUNT = SETTINGS.get("offers_in_list") or SUMMARIZE_MAX_COUNT # preselection keeps these; past the report: a list
    SCRAPER_MAX_PAGES = SETTINGS["max_pages_per_board"] # page limit of one listing address (--max-pages), ~50 offers per page


def reload_config() -> None:
    """Reload settings.toml and websites.toml from disk into module constants without restarting."""
    global ALL_WEBSITES, WEBSITES
    import config_store  # noqa: PLC0415

    bundle = config_store.load_all_config()
    SETTINGS.clear()
    SETTINGS.update(bundle["settings"])
    _set_constants()
    ALL_WEBSITES = list(bundle["websites"])
    WEBSITES = list(bundle["websites"])


SETTINGS = _load_toml(SETTINGS_FILE)
if "llm" not in SETTINGS and "claude" in SETTINGS: # settings.toml of versions before the choice of AI
    SETTINGS["llm"] = SETTINGS.pop("claude")
if _found := problems(SETTINGS):
    raise SystemExit(f"{SETTINGS_FILE} needs fixing:\n" + "\n".join(f"  - {p}" for p in _found))
_set_constants()

ALL_WEBSITES, _found = websites_from(_load_toml(WEBSITES_FILE))
if _found:
    raise SystemExit(f"{WEBSITES_FILE} needs fixing:\n" + "\n".join(f"  - {p}" for p in _found))
WEBSITES = list(ALL_WEBSITES) # the ones searched this run (job-finder --websites picks some)

# 5. ------------------- listing_finder.py -------------------------------

LISTINGS_PER_WEBSITE = 3 # listing pages the AI may pick on one website
LINK_PAGES_PER_ROUND = 2 # pages it may ask to read next for better listings
LINK_ROUNDS = 3 # times it may do so
LINKS_TIMEOUT = 2 * 60 # seconds for reading one page's links

# 2. ------------------- preselection.py ---------------------------------

PRESELECTION_BATCH = 200 # offers per AI call; each batch gives its best LIST_MAX_COUNT
PRESELECTION_WORKERS = 4 # batches sent at the same time

# Every LLM call goes through `intelligent-web-scraper ask`, to the AI chosen when installing (Claude, ChatGPT or Antigravity)
LLM_TIMEOUT = 10 * 60 # seconds for one call

# 3. ------------------- file_management.py ------------------------------

SYSTEM_PROMPT = PROJECT_DIR / "jobFinderPrompt.md"

# 4. ------------------- web_scrapper.py ---------------------------------


# Scraping is done by IntelligentWebScraper (dependencies/IntelligentWebScrapper, installed by install.ps1 / install.sh)
SCRAPER_COMMAND = "intelligent-web-scraper"
SCRAPER_TIMEOUT = 20 * 60 # seconds for scraping one listing address
DESCRIPTION_TIMEOUT = 3 * 60 # seconds for scraping one offer page
DESCRIPTION_WORKERS = 4 # offer pages scraped at the same time
