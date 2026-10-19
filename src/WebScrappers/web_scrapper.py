from concurrent.futures import ThreadPoolExecutor
from itertools import chain, zip_longest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from configuration import (
    DESCRIPTION_TIMEOUT, DESCRIPTION_WORKERS, EMBEDDING_MAX_COUNT,
    SCRAPER_COMMAND, SCRAPER_MAX_PAGES, SCRAPER_TIMEOUT,
)
from WebScrappers.bulldogjob import fetch_bulldog_jobs
from WebScrappers.just_join import fetch_justjoin_jobs

# IntelligentWebScraper names the columns itself, per site (e.g. "company", "skills", "work_mode"),
# so an offer is built from the columns whose names contain these words.
OFFER_COLUMNS = {
    "firma": ("company", "employer", "firma"),
    "stanowisko": ("title", "position", "stanowisko"),
    "technologie": ("skill", "tag", "technolog", "stack"),
    "wynagrodzenie": ("salary", "wynagrodzenie"),
    "lokalizacja": ("location", "city", "lokalizacja"),
    "tryb_pracy": ("work_mode", "workplace", "remote", "tryb"),
    "opis": ("description", "opis"),
}
NOT_TEXT_COLUMNS = ("url", "logo", "link")


class ScraperError(RuntimeError):
    pass


def scrape(url, max_records, max_pages=None, timeout=SCRAPER_TIMEOUT, check_updates=True):
    """Run `intelligent-web-scraper scrape` and return its records (a list of dicts)."""
    command = shutil.which(SCRAPER_COMMAND)
    if not command:
        raise ScraperError(f"'{SCRAPER_COMMAND}' not found. Run install.ps1 (Windows) or install.sh (macOS / Linux) first.")

    env = dict(os.environ, CRAWL4AI_NO_CLOUD_NOTICE="1")
    if not check_updates:
        env["INTELLIGENT_WEB_SCRAPER_NO_UPDATE_CHECK"] = "1"

    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "records.json"
        args = [command, "scrape", url, "--max-records", str(max_records), "--format", "json", "--output", str(output)]
        if max_pages:
            args += ["--max-pages", str(max_pages)]

        try:
            result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    env=env, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ScraperError(f"{url}: no result after {timeout} s")

        log = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        for line in log:
            if line.startswith("WARNING:"):
                print(f"[WARNING] {line.removeprefix('WARNING:').strip()}")
        if result.returncode != 0 or not output.exists():
            raise ScraperError(f"{url}: {' | '.join(log[-3:]) or f'exit code {result.returncode}'}")

        records = json.loads(output.read_text(encoding="utf-8"))

    done = next((line for line in reversed(log) if line.startswith("Done:")), f"{len(records)} records")
    print(f"[INFO] {url}: {done}")
    return records


def column_values(record, field):
    words = OFFER_COLUMNS[field]
    return [
        str(value).strip()
        for name, value in record.items()
        if value not in (None, "")
        and any(word in name.lower() for word in words)
        and not any(word in name.lower() for word in NOT_TEXT_COLUMNS)
    ]


def first_value(record, field):
    return next(iter(column_values(record, field)), "")


def to_offer(record, default_location=""):
    """Turn one IntelligentWebScraper record into JobFinder's offer, or None when it is not an offer."""
    link = record.get("url")
    stanowisko = first_value(record, "stanowisko")
    if not link or not stanowisko:
        return None

    lokalizacja = first_value(record, "lokalizacja") or default_location
    remote = any(word in lokalizacja.lower() for word in ("remote", "zdal"))
    technologie = first_value(record, "technologie")

    return {
        "id": link,
        "firma": first_value(record, "firma"),
        "stanowisko": stanowisko,
        "technologie": [t.strip() for t in re.split(r"[|,]", technologie) if t.strip()],
        "wynagrodzenie": " ".join(column_values(record, "wynagrodzenie")) or "unknown salary",
        "lokalizacja": lokalizacja,
        "tryb_pracy": first_value(record, "tryb_pracy") or ("remote" if remote else "office"),
        "link": link,
    }


def to_offers(records, default_location=""):
    return [offer for offer in (to_offer(record, default_location) for record in records) if offer]


def description(record):
    """The offer page's description, or else every other text it has (e.g. responsibilities, requirements)."""
    text = first_value(record, "opis")
    if text:
        return text
    known = OFFER_COLUMNS["stanowisko"] + OFFER_COLUMNS["firma"] + NOT_TEXT_COLUMNS
    return "\n".join(
        f"{name}: {value}"
        for name, value in record.items()
        if value not in (None, "") and not any(word in name.lower() for word in known)
    )


def fetch_jobs():
    """Offers from every job board, taken in turns so no board crowds out the others."""
    boards = [fetch_bulldog_jobs, fetch_justjoin_jobs]
    per_board = EMBEDDING_MAX_COUNT // len(boards)
    results = [fetch(scrape_offers, per_board) for fetch in boards]

    offers, seen = [], set()
    for offer in chain.from_iterable(zip_longest(*results)):
        if offer and offer["link"] not in seen:
            seen.add(offer["link"])
            offers.append(offer)

    return offers


def scrape_offers(url, max_records, default_location=""):
    """Offers from one job board listing; default_location fills offers whose location the page does not show."""
    return to_offers(scrape(url, max_records, max_pages=SCRAPER_MAX_PAGES), default_location)


def fetch_description(offer):
    try:
        records = scrape(offer["link"], 1, timeout=DESCRIPTION_TIMEOUT, check_updates=False)
        offer["opis"] = description(records[0]) if records else ""
    except Exception as e:
        print(f"[WARNING] No description for {offer['link']}: {e}")
        offer["opis"] = ""
    return offer


def add_descriptions(offers):
    with ThreadPoolExecutor(max_workers=DESCRIPTION_WORKERS) as pool:
        return list(pool.map(fetch_description, offers))
