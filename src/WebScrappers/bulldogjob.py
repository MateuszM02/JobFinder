from urllib.parse import quote

CITY_FILTER = ["Wrocław", "Remote"]

# Bulldogjob's own listing, filtered like its search page does: /s/city,Wrocław,Remote
LISTING_URL = "https://bulldogjob.pl/companies/jobs/s/city," + ",".join(quote(city) for city in CITY_FILTER)

# Long listings come from the page's embedded job data, which has each offer's id but no link.
OFFER_URL = "https://bulldogjob.pl/companies/jobs/{id}"


def fetch_bulldog_jobs(scrape_offers, max_records):
    """Main entry point: up to max_records offers, scraped by IntelligentWebScraper."""
    try:
        offers = scrape_offers(LISTING_URL, max_records, offer_url=OFFER_URL)
    except Exception as e:
        print(f"[ERROR] Bulldogjob scraping failed: {e}")
        return []

    print(f"[INFO] Bulldogjob offers: {len(offers)}")
    return offers
