# JustJoin.it lists Wrocław and remote offers separately; Wrocław first, remote ones fill the rest.
# The location is used for offers whose card shows none.
LISTINGS = [
    ("https://justjoin.it/job-offers/wroclaw", "Wrocław"),
    ("https://justjoin.it/job-offers/remote", "Remote"),
]


def fetch_justjoin_jobs(scrape_offers, max_records):
    """Main entry point: up to max_records offers, scraped by IntelligentWebScraper."""
    offers = []
    for url, location in LISTINGS:
        if len(offers) >= max_records:
            break
        try:
            offers += scrape_offers(url, max_records - len(offers), default_location=location)
        except Exception as e:
            print(f"[WARNING] Couldn't fetch JustJoin offers: {e}")

    print(f"[INFO] JustJoin offers: {len(offers)}")
    return offers
