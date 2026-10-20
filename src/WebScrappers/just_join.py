from configuration import JUSTJOIN_LISTINGS

# JustJoin.it lists each location (and remote offers) separately: they are scraped in the order of
# YourData/settings.toml, the later ones filling the rest.
LISTING_URLS = [f"https://justjoin.it/job-offers/{listing}" for listing in JUSTJOIN_LISTINGS]


def fetch_justjoin_jobs(scrape_offers, max_records):
    """Main entry point: up to max_records offers, scraped by IntelligentWebScraper."""
    print(f"[INFO] JustJoin.it ({', '.join(JUSTJOIN_LISTINGS)}): scraping up to {max_records} offers...")
    offers = []
    for url in LISTING_URLS:
        if len(offers) >= max_records:
            break
        try:
            offers += scrape_offers(url, max_records - len(offers))
        except Exception as e:
            print(f"[WARNING] Couldn't fetch JustJoin offers: {e}")

    print(f"[INFO] JustJoin offers: {len(offers)}")
    return offers
