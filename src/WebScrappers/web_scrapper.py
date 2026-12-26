"""Scraping with IntelligentWebScraper (the intelligent-web-scraper command): the listing pages of every
website in YourData/websites.toml, then the kept offers' own pages. No code per website: its listing
pages (listing_finder.py) and which column holds what (schema_cache.py) are learned once and kept."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import chain, zip_longest
from pathlib import Path
from urllib.parse import quote

import configuration as config
from checkpoint import active_checkpoint
from configuration import (
    DESCRIPTION_TIMEOUT,
    DESCRIPTION_WORKERS,
    SCRAPER_COMMAND,
    SCRAPER_TIMEOUT,
)
from listing_finder import ListingError, forget_listings, listings_for
from llm import LLMError
from schema_cache import (
    all_values,
    all_values_indexed,
    field_columns,
    first_values_indexed,
    index_record,
)
from timing import Stopwatch
from utils import atomic_write_text
from utils import norm_url as _norm_url


class ScraperError(RuntimeError):
    pass


_SCRAPER_LLM_MARKERS = (
    "antigravity cli",
    "claude cli",
    "codex cli",
    "no ai chosen",
    "ai call failed",
    "the ai gave no answer",
    "the ai's reply did not",
)


def _is_llm_failure(message: str) -> bool:
    low = (message or "").lower()
    return any(marker in low for marker in _SCRAPER_LLM_MARKERS)


def web_address(url):
    """The address as a browser sends it: "city,Wrocław" -> "city,Wroc%C5%82aw" (already encoded parts stay)."""
    return quote(url, safe=":/?#[]@!$&'()*+,;=%")


def scrape(url, max_records, max_pages=None, timeout=SCRAPER_TIMEOUT, check_updates=False, quick=False):
    """Run `intelligent-web-scraper scrape` and return its records (a list of dicts).

    quick: one offer page (expected in seconds): no line before it starts, time with 2 decimals.
    """
    command = shutil.which(SCRAPER_COMMAND)
    if not command:
        raise ScraperError(f"'{SCRAPER_COMMAND}' not found. Run install.ps1 (Windows) or install.sh (macOS / Linux) first.")
    if not url.lower().startswith(("http://", "https://")):  # links come from web pages: never pass one as an option
        raise ScraperError(f"{url!r} is not a web address")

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
                                    env=env, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise ScraperError(f"{url}: no result after {timeout} s")

        log = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        for line in log:
            if line.startswith("WARNING:"):
                print(f"[WARNING] {line.removeprefix('WARNING:').strip()}")
        if result.returncode != 0 or not output.exists():
            detail = " | ".join(log[-3:]) or f"exit code {result.returncode}"
            msg = f"{url}: {detail}"
            if _is_llm_failure(detail):
                raise LLMError(msg)
            raise ScraperError(msg)

        records = json.loads(output.read_text(encoding="utf-8"))

    done = next((line for line in reversed(log) if line.startswith("Done:")), f"{len(records)} records")
    print(f"[INFO] {url}: {done.rstrip('.')} in {watch}")
    return records


def salary_text(values):
    """The salary columns as one text: ["30000.0", "45000.0", "PLN"] -> "30000 - 45000 PLN" (a range stays
    readable: "130 160" would read as one amount)."""
    text, previous_number = "", False
    for value in values:
        number = re.fullmatch(r"\d+(?:\.0+)?", value)
        value = value.split(".")[0] if number else value
        text += ("" if not text else " - " if number and previous_number else " ") + value
        previous_number = bool(number)
    return text


def to_offer(record, fields):
    """One IntelligentWebScraper record as JobFinder's offer, using the website's columns (fields:
    {field: [columns]}); None when it is not an offer (no link or no title).

    Only what the job board shows: a field it does not show stays empty, nothing is guessed.
    """
    indexed = index_record(record)
    link = record.get("url") or next(
        (v for v in first_values_indexed(indexed, fields.get("link", [])) if v.lower().startswith(("http://", "https://"))), None)
    stanowisko = ", ".join(first_values_indexed(indexed, fields.get("stanowisko", [])))
    if not link or not stanowisko:
        return None

    technologies = first_values_indexed(indexed, fields.get("technologie", []))
    return {
        "id": link,
        "firma": ", ".join(first_values_indexed(indexed, fields.get("firma", []))),
        "stanowisko": stanowisko,
        "technologie": list(dict.fromkeys(t.strip() for value in technologies for t in re.split(r"[|,]", value) if t.strip())),
        "wynagrodzenie": salary_text(all_values_indexed(indexed, fields.get("wynagrodzenie", []))),
        "lokalizacja": ", ".join(first_values_indexed(indexed, fields.get("lokalizacja", []))),
        "tryb_pracy": ", ".join(first_values_indexed(indexed, fields.get("tryb_pracy", []))),
        "poziom": ", ".join(first_values_indexed(indexed, fields.get("poziom", []))),
        "link": link,
    }


def to_offers(records, fields):
    return [offer for offer in (to_offer(record, fields) for record in records) if offer]


def description(record, columns, *, indexed=None):
    """The offer's description: the text of its description column, or of each of them with its name."""
    if indexed is None:
        parts = [(column, ", ".join(values)) for column in columns if (values := all_values(record, [column]))]
    else:
        parts = [(column, ", ".join(values)) for column in columns if (values := all_values_indexed(indexed, [column]))]
    if len(parts) == 1:
        return parts[0][1]
    return "\n".join(f"{column}: {text}" for column, text in parts)


def scrape_offers(url, max_records):
    """Offers from one listing address."""
    records = scrape(url, max_records, max_pages=config.SCRAPER_MAX_PAGES * config.BATCH)
    if not records:
        return []
    offers = to_offers(records, field_columns(url, "listing", records))
    if len(offers) < len(records):
        print(f"[WARNING] {url}: {len(records) - len(offers)} of {len(records)} records have no link or job title "
              "on the columns JobFinder knows, so they are skipped")
    return offers


def scrape_listings(site, urls, max_records):
    """(offers, listing pages that gave none): max_records shared evenly by the listing pages, in order, what a
    page lacks going to the next ones, so a broad first page can't take the whole share. Same link: kept once."""
    offers, failed, seen = [], [], set()
    ckpt = active_checkpoint()
    for n, url in enumerate(urls):
        if len(offers) >= max_records:
            break
        try:
            found = scrape_offers(url, -(-(max_records - len(offers)) // (len(urls) - n)))
        except LLMError:
            raise
        except Exception as e:  # noqa: BLE001 - one bad listing page must not abort others
            print(f"[WARNING] {site}: {url} could not be scraped: {e}")
            found = []
        if ckpt and found:
            ckpt.record_found_offers(found)
        for offer in found:
            if not (key := _norm_url(offer.get("link"))) or key not in seen:   # no link: can't tell, keep it
                seen.add(key)
                offers.append(offer)
        if not found:
            failed.append(url)
    return offers, failed


def fetch_website(site, max_records, profile, listings=listings_for):
    """Up to max_records offers from one website of websites.toml: its listing pages (found once for
    your profile and kept), sharing max_records."""
    print(f"[INFO] {site}: searching for up to {max_records} offers...")
    ckpt = active_checkpoint()
    try:
        urls, cached = listings(site, profile)
    except ListingError as e:
        print(f"[WARNING] {e}")
        return []
    if ckpt and urls:
        ckpt.record_listings(site, urls)
    offers, failed = scrape_listings(site, urls, max_records)
    if not offers and cached:
        print(f"[WARNING] {site}: its known listing pages gave no offers: looking for them again")
        try:
            urls, _ = listings(site, profile, fresh=True, avoid=failed)
            if ckpt and urls:
                ckpt.record_listings(site, urls)
            offers, _ = scrape_listings(site, urls, max_records)
        except ListingError as e:
            print(f"[WARNING] {e}")
    if not offers:
        forget_listings(site, profile)   # the next run looks for them again
    print(f"[INFO] {site}: found {len(offers)} offers")
    return offers


def seen_file():
    """The links of the offers this profile was given since its last batch 1."""
    return config.YOUR_DATA_DIR / (f"seen_offers_{config.PROFILE_NAME}.json" if config.PROFILE_NAME else "seen_offers.json")


def fetch_jobs(profile, fetch=fetch_website):
    """Offers from every website, shared evenly and taken in turns so no website crowds out the others.
    Batch 2 and later take each website's first offers this profile was not given yet (batch 1 starts over):
    by link, as lists shift between runs."""
    websites = config.WEBSITES
    per_website = max(1, config.OFFERS_MAX_COUNT // len(websites))
    if len(websites) > 1:
        results_by_idx = {}
        stop_event = threading.Event()

        def _run_site(idx, site):
            if stop_event.is_set():
                return []
            try:
                return fetch(site, config.BATCH * per_website, profile)
            except LLMError:
                stop_event.set()
                raise

        with ThreadPoolExecutor(max_workers=min(3, len(websites))) as pool:
            future_to_idx = {
                pool.submit(_run_site, idx, site): idx
                for idx, site in enumerate(websites)
            }
            try:
                for future in as_completed(future_to_idx):
                    idx = future_to_idx[future]
                    results_by_idx[idx] = future.result()
            except LLMError:
                stop_event.set()
                for pending in future_to_idx:
                    pending.cancel()
                raise
        fetched = [results_by_idx[i] for i in range(len(websites))]
    else:
        fetched = [fetch(site, config.BATCH * per_website, profile) for site in websites]
    given = set()
    if config.BATCH > 1 and seen_file().exists():
        try:
            loaded_seen = json.loads(seen_file().read_text(encoding="utf-8"))
            if isinstance(loaded_seen, list):
                given = {str(x) for x in loaded_seen if isinstance(x, str)}
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[WARNING] Could not read {seen_file().name} ({exc}); starting batch dedupe fresh")
    elif config.BATCH > 1:   # earlier batches ran before this file existed: they gave each website's first offers
        given = {_norm_url(o["link"]) for result in fetched for o in result[:(config.BATCH - 1) * per_website]}
    results = [[o for o in result if _norm_url(o["link"]) not in given][:per_website] for result in fetched]
    if config.BATCH > 1:
        print(f"[INFO] Batch {config.BATCH}: offers this profile was not given before ({len(given)} were): "
              + ", ".join(f"{site} {len(result)}" for site, result in zip(websites, results)))

    offers, seen = [], set()
    for offer in chain.from_iterable(zip_longest(*results)):
        if offer:
            key = _norm_url(offer.get("link")) or offer.get("link")
            if key not in seen:
                seen.add(key)
                offers.append(offer)

    found = sum(len(result) for result in results)
    print(f"[INFO] Offers from all websites: {len(offers)} ({found - len(offers)} duplicates dropped)")
    atomic_write_text(seen_file(), json.dumps(sorted(given | {_norm_url(o["link"]) for o in offers} - {""}), indent=0))
    return offers


def record_about(records, offer):
    """The record of an offer page that is about this offer: the same address, else one naming its job
    title; None when the page's data is about other offers (e.g. a list of similar offers)."""
    target_url = _norm_url(offer.get("link"))
    if target_url:
        for r in records:
            if _norm_url(r.get("url")) == target_url:
                return r
    title = (offer.get("stanowisko") or "").strip().casefold()
    if title:
        for r in records:
            if any(isinstance(v, str) and title in v.casefold() for v in r.values()):
                return r
    return None


def fetch_description(offer, stop_event=None):
    offer.setdefault("opis", "")
    if stop_event is not None and stop_event.is_set():
        return offer
    try:
        records = scrape(offer["link"], 5, timeout=DESCRIPTION_TIMEOUT, check_updates=False, quick=True)
    except LLMError:
        raise
    except Exception as e:  # noqa: BLE001 - one failed offer page must not abort others
        print(f"[WARNING] No description for {offer['link']}: {e}")
        return offer
    if stop_event is not None and stop_event.is_set():
        return offer
    record = record_about(records, offer)
    if record is None:
        print(f"[WARNING] No description for {offer['link']}: "
              + ("the page gave nothing" if not records else f"its {len(records)} record(s) are about other offers"))
        return offer
    fields = field_columns(offer["link"], "offer", [record], announce=False)
    indexed = index_record(record)
    fetched_opis = description(record, fields.get("opis", []), indexed=indexed)
    if fetched_opis:
        offer["opis"] = fetched_opis
    offer["poziom"] = ", ".join(first_values_indexed(indexed, fields.get("poziom", []))) or offer.get("poziom", "")
    if not offer["opis"]:
        print(f"[WARNING] No description for {offer['link']}: its page has no description column JobFinder knows")
    return offer


def add_descriptions(offers):
    print(f"[INFO] Reading the full descriptions of {len(offers)} offers from their own pages ({DESCRIPTION_WORKERS} at a time)...")
    watch = Stopwatch(quick=True)
    ckpt = active_checkpoint()
    if ckpt:
        ckpt.set_described_offers(offers)
    stop_event = threading.Event()
    results = {}
    with ThreadPoolExecutor(max_workers=DESCRIPTION_WORKERS) as pool:
        future_to_idx = {
            pool.submit(fetch_description, offer, stop_event): idx
            for idx, offer in enumerate(offers)
        }
        try:
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                results[idx] = future.result()
                if ckpt:
                    ckpt.set_described_offers([results.get(i, offers[i]) for i in range(len(offers))])
        except LLMError:
            stop_event.set()
            for pending in future_to_idx:
                pending.cancel()
            raise
    offers = [results[i] for i in range(len(offers))]
    if ckpt:
        ckpt.set_described_offers(offers)
    found = sum(1 for offer in offers if offer["opis"])
    print(f"[INFO] Descriptions found for {found}/{len(offers)} offers in {watch}")
    return offers
