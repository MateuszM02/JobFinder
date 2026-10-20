from concurrent.futures import ThreadPoolExecutor
from itertools import chain, zip_longest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from configuration import (
    DESCRIPTION_TIMEOUT, DESCRIPTION_WORKERS, OFFERS_MAX_COUNT,
    SCRAPER_COMMAND, SCRAPER_MAX_PAGES, SCRAPER_TIMEOUT,
)
from WebScrappers.bulldogjob import fetch_bulldog_jobs
from WebScrappers.just_join import fetch_justjoin_jobs

# IntelligentWebScraper names the columns itself, per site (e.g. "company", "skills", "work_mode"),
# so an offer is built from the columns whose names contain these words.
OFFER_COLUMNS = {
    "firma": ("company", "employer", "firma"),
    "stanowisko": ("title", "position", "stanowisko"),
    "technologie": ("skill", "tag", "technologie", "stack"),
    "wynagrodzenie": ("salary", "wynagrodzenie"),
    "lokalizacja": ("location", "city", "lokalizacja"),
    "tryb_pracy": ("work_mode", "workplace", "remote", "tryb"),
    "opis": ("description", "opis"),
}
NOT_TEXT_COLUMNS = ("url", "logo", "link", "typename")


class ScraperError(RuntimeError):
    pass


def scrape(url, max_records, max_pages=None, timeout=SCRAPER_TIMEOUT, check_updates=True, announce=True):
    """Run `intelligent-web-scraper scrape` and return its records (a list of dicts).

    announce: say before it starts (for long scrapes; the result is always reported).
    """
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

        if announce:
            pages = f", at most {max_pages} pages" if max_pages else ""
            print(f"[INFO] {url}: scraping up to {max_records} records{pages} (can take a few minutes, gives up after {timeout // 60} min)...")
        start_time = time.perf_counter()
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
    print(f"[INFO] {url}: {done.rstrip('.')} in {time.perf_counter() - start_time:.0f} s")
    return records


def text_columns(record):
    """(name, text) of the columns holding text; flags and numbers (showSalary: false, ...) are not text."""
    return [
        (name, value.strip())
        for name, value in record.items()
        if isinstance(value, str) and value.strip()
        and not any(word in name.lower() for word in NOT_TEXT_COLUMNS)
    ]


def column_values(record, field):
    words = OFFER_COLUMNS[field]
    return [value for name, value in text_columns(record) if any(word in name.lower() for word in words)]


def first_value(record, field):
    return next(iter(column_values(record, field)), "")


def work_mode(record):
    """The work mode the board names, or "remote" when it flags the offer remote (remote: true)."""
    flagged = any(value is True and name.lower().rsplit(".", 1)[-1] == "remote" for name, value in record.items())
    return first_value(record, "tryb_pracy") or ("remote" if flagged else "")


def to_offer(record, offer_url=None):
    """Turn one IntelligentWebScraper record into JobFinder's offer, or None when it is not an offer.

    Only what the job board shows: a field it does not show stays empty, nothing is guessed.
    offer_url (e.g. "https://site/jobs/{id}") gives the link of records that carry only the board's offer id.
    """
    link = record.get("url") or (offer_url.format(id=record["id"]) if offer_url and record.get("id") else None)
    stanowisko = first_value(record, "stanowisko")
    if not link or not stanowisko:
        return None

    technologie = first_value(record, "technologie")

    return {
        "id": link,
        "firma": first_value(record, "firma"),
        "stanowisko": stanowisko,
        "technologie": [t.strip() for t in re.split(r"[|,]", technologie) if t.strip()],
        "wynagrodzenie": " ".join(column_values(record, "wynagrodzenie")),
        "lokalizacja": first_value(record, "lokalizacja"),
        "tryb_pracy": work_mode(record),
        "link": link,
    }


def to_offers(records, offer_url=None):
    return [offer for offer in (to_offer(record, offer_url) for record in records) if offer]


def description(record):
    """The offer page's description, or else every other text it has (e.g. responsibilities, requirements)."""
    text = first_value(record, "opis")
    if text:
        return text
    known = OFFER_COLUMNS["stanowisko"] + OFFER_COLUMNS["firma"]
    return "\n".join(
        f"{name}: {value}"
        for name, value in text_columns(record)
        if not any(word in name.lower() for word in known)
    )


def fetch_jobs():
    """Offers from every job board, taken in turns so no board crowds out the others."""
    boards = [fetch_bulldog_jobs, fetch_justjoin_jobs]
    per_board = OFFERS_MAX_COUNT // len(boards)
    results = [fetch(scrape_offers, per_board) for fetch in boards]

    offers, seen = [], set()
    for offer in chain.from_iterable(zip_longest(*results)):
        if offer and offer["link"] not in seen:
            seen.add(offer["link"])
            offers.append(offer)

    found = sum(len(result) for result in results)
    print(f"[INFO] Offers from all job boards: {len(offers)} ({found - len(offers)} duplicates dropped)")
    return offers


def scrape_offers(url, max_records, offer_url=None):
    """Offers from one job board listing (offer_url: see to_offer)."""
    return to_offers(scrape(url, max_records, max_pages=SCRAPER_MAX_PAGES), offer_url)


def fetch_description(offer):
    try:
        records = scrape(offer["link"], 1, timeout=DESCRIPTION_TIMEOUT, check_updates=False, announce=False)
        offer["opis"] = description(records[0]) if records else ""
    except Exception as e:
        print(f"[WARNING] No description for {offer['link']}: {e}")
        offer["opis"] = ""
    return offer


def add_descriptions(offers):
    print(f"[INFO] Reading the full descriptions of {len(offers)} offers from their own pages ({DESCRIPTION_WORKERS} at a time)...")
    start_time = time.perf_counter()
    with ThreadPoolExecutor(max_workers=DESCRIPTION_WORKERS) as pool:
        offers = list(pool.map(fetch_description, offers))
    found = sum(1 for offer in offers if offer["opis"])
    print(f"[INFO] Descriptions found for {found}/{len(offers)} offers in {time.perf_counter() - start_time:.0f} s")
    return offers
