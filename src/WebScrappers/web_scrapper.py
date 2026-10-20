"""Scraping with IntelligentWebScraper (the intelligent-web-scraper command): the listings of every
website in YourData/websites.toml, then the kept offers' own pages. No code per website: which column
holds what is learned once per website (schema_cache.py)."""
from concurrent.futures import ThreadPoolExecutor
from itertools import chain, zip_longest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote

import configuration as config
from configuration import DESCRIPTION_TIMEOUT, DESCRIPTION_WORKERS, SCRAPER_COMMAND, SCRAPER_TIMEOUT
from schema_cache import all_values, field_columns, first_values
from timing import Stopwatch


class ScraperError(RuntimeError):
    pass


def web_address(url):
    """The address as a browser sends it: "city,Wrocław" -> "city,Wroc%C5%82aw" (already encoded parts stay)."""
    return quote(url, safe=":/?#[]@!$&'()*+,;=%")


def scrape(url, max_records, max_pages=None, timeout=SCRAPER_TIMEOUT, check_updates=True, quick=False):
    """Run `intelligent-web-scraper scrape` and return its records (a list of dicts).

    quick: one offer page (expected in seconds): no line before it starts, time with 2 decimals.
    """
    command = shutil.which(SCRAPER_COMMAND)
    if not command:
        raise ScraperError(f"'{SCRAPER_COMMAND}' not found. Run install.ps1 (Windows) or install.sh (macOS / Linux) first.")

    env = dict(os.environ, CRAWL4AI_NO_CLOUD_NOTICE="1")
    if not check_updates:
        env["INTELLIGENT_WEB_SCRAPER_NO_UPDATE_CHECK"] = "1"

    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "records.json"
        args = [command, "scrape", web_address(url), "--max-records", str(max_records), "--format", "json", "--output", str(output)]
        if max_pages:
            args += ["--max-pages", str(max_pages)]

        if not quick:
            pages = f", at most {max_pages} pages" if max_pages else ""
            print(f"[INFO] {url}: scraping up to {max_records} records{pages} (can take a few minutes, gives up after {timeout // 60} min)...")
        watch = Stopwatch(quick)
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
    print(f"[INFO] {url}: {done.rstrip('.')} in {watch}")
    return records


def to_offer(record, fields):
    """One IntelligentWebScraper record as JobFinder's offer, using the website's columns (fields:
    {field: [columns]}); None when it is not an offer (no link or no title).

    Only what the job board shows: a field it does not show stays empty, nothing is guessed.
    """
    link = record.get("url")
    stanowisko = ", ".join(first_values(record, fields.get("stanowisko", [])))
    if not link or not stanowisko:
        return None

    technologies = first_values(record, fields.get("technologie", []))
    return {
        "id": link,
        "firma": ", ".join(first_values(record, fields.get("firma", []))),
        "stanowisko": stanowisko,
        "technologie": list(dict.fromkeys(t.strip() for value in technologies for t in re.split(r"[|,]", value) if t.strip())),
        "wynagrodzenie": " ".join(all_values(record, fields.get("wynagrodzenie", []))),
        "lokalizacja": ", ".join(first_values(record, fields.get("lokalizacja", []))),
        "tryb_pracy": ", ".join(first_values(record, fields.get("tryb_pracy", []))),
        "link": link,
    }


def to_offers(records, fields):
    return [offer for offer in (to_offer(record, fields) for record in records) if offer]


def description(record, columns):
    """The offer's description: the text of its description column, or of each of them with its name."""
    parts = [(column, ", ".join(values)) for column in columns if (values := all_values(record, [column]))]
    if len(parts) == 1:
        return parts[0][1]
    return "\n".join(f"{column}: {text}" for column, text in parts)


def scrape_offers(url, max_records):
    """Offers from one listing address."""
    records = scrape(url, max_records, max_pages=config.SCRAPER_MAX_PAGES)
    if not records:
        return []
    return to_offers(records, field_columns(url, "listing", records))


def fetch_website(website, max_records):
    """Up to max_records offers from one website: its listings in order until there are enough."""
    print(f"[INFO] {website['name']}: scraping up to {max_records} offers from {len(website['listings'])} listing(s)...")
    offers = []
    for url in website["listings"]:
        if len(offers) >= max_records:
            break
        try:
            offers += scrape_offers(url, max_records - len(offers))
        except Exception as e:
            print(f"[WARNING] {website['name']}: {url} could not be scraped: {e}")
    print(f"[INFO] {website['name']} offers: {len(offers)}")
    return offers


def fetch_jobs(fetch=fetch_website):
    """Offers from every website, shared evenly and taken in turns so no website crowds out the others."""
    websites = config.WEBSITES
    per_website = max(1, config.OFFERS_MAX_COUNT // len(websites))
    results = [fetch(website, per_website) for website in websites]

    offers, seen = [], set()
    for offer in chain.from_iterable(zip_longest(*results)):
        if offer and offer["link"] not in seen:
            seen.add(offer["link"])
            offers.append(offer)

    found = sum(len(result) for result in results)
    print(f"[INFO] Offers from all websites: {len(offers)} ({found - len(offers)} duplicates dropped)")
    return offers


def fetch_description(offer):
    try:
        records = scrape(offer["link"], 1, timeout=DESCRIPTION_TIMEOUT, check_updates=False, quick=True)
        if records:
            fields = field_columns(offer["link"], "offer", records, announce=False)
            offer["opis"] = description(records[0], fields.get("opis", []))
        else:
            offer["opis"] = ""
    except Exception as e:
        print(f"[WARNING] No description for {offer['link']}: {e}")
        offer["opis"] = ""
    return offer


def add_descriptions(offers):
    print(f"[INFO] Reading the full descriptions of {len(offers)} offers from their own pages ({DESCRIPTION_WORKERS} at a time)...")
    watch = Stopwatch(quick=True)
    with ThreadPoolExecutor(max_workers=DESCRIPTION_WORKERS) as pool:
        offers = list(pool.map(fetch_description, offers))
    found = sum(1 for offer in offers if offer["opis"])
    print(f"[INFO] Descriptions found for {found}/{len(offers)} offers in {watch}")
    return offers
