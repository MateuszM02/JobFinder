"""From IntelligentWebScraper's records to JobFinder's offers, and how the websites share the offers.
The scraper is replaced: nothing is fetched."""
import pytest

import configuration
from WebScrappers import web_scrapper
from WebScrappers.web_scrapper import description, fetch_jobs, fetch_website, to_offer, to_offers, web_address

FIELDS = {"stanowisko": ["title", "position"], "firma": ["company"], "technologie": ["skills"],
          "wynagrodzenie": ["salary", "salary_unit"], "lokalizacja": ["loc[].city"], "tryb_pracy": ["work_mode", "remote"]}


def test_a_record_becomes_an_offer():
    record = {"url": "https://justjoin.it/o/1", "title": "Python Dev", "company": "ACME", "skills": "Python | SQL, Docker | Python",
              "salary": "10 000 - 15 000", "salary_unit": "PLN/month", "loc[0].city": "Wrocław", "loc[1].city": "Kraków",
              "work_mode": "Hybrid"}
    assert to_offer(record, FIELDS) == {
        "id": "https://justjoin.it/o/1", "firma": "ACME", "stanowisko": "Python Dev", "technologie": ["Python", "SQL", "Docker"],
        "wynagrodzenie": "10 000 - 15 000 PLN/month", "lokalizacja": "Wrocław, Kraków", "tryb_pracy": "Hybrid",
        "link": "https://justjoin.it/o/1",
    }


def test_what_the_website_does_not_show_stays_empty():
    offer = to_offer({"url": "https://x.pl/1", "position": "Dev", "salary": "", "remote": False}, FIELDS)
    assert offer["stanowisko"] == "Dev"                       # the second title column, as the first is missing
    assert (offer["firma"], offer["technologie"], offer["wynagrodzenie"], offer["lokalizacja"], offer["tryb_pracy"]) == ("", [], "", "", "")


def test_a_remote_flag_says_remote():
    assert to_offer({"url": "u", "title": "Dev", "remote": True}, FIELDS)["tryb_pracy"] == "remote"


@pytest.mark.parametrize("record", [
    {"title": "Dev"},                                        # no link to the offer
    {"url": "https://x.pl/1"},                               # no title
    {"url": "https://x.pl/1", "title": "  "},
])
def test_a_record_without_link_or_title_is_not_an_offer(record):
    assert to_offer(record, FIELDS) is None
    assert to_offers([record], FIELDS) == []


def test_unknown_columns_of_a_website_give_no_offers():
    assert to_offers([{"url": "u", "title": "Dev"}], {}) == []


@pytest.mark.parametrize("record, columns, text", [
    ({"description": "We build."}, ["description"], "We build."),
    ({"duties": "Code", "requirements": "Python"}, ["duties", "requirements"], "duties: Code\nrequirements: Python"),
    ({"duties": "Code", "requirements": ""}, ["duties", "requirements"], "Code"),
    ({"other": "x"}, ["description"], ""),
    ({"description": "x"}, [], ""),
])
def test_description(record, columns, text):
    assert description(record, columns) == text


def test_web_address_encodes_like_a_browser():
    assert web_address("https://bulldogjob.pl/companies/jobs/s/city,Wrocław,Remote") == \
        "https://bulldogjob.pl/companies/jobs/s/city,Wroc%C5%82aw,Remote"
    already = "https://bulldogjob.pl/s/city,Wroc%C5%82aw?a=1&b=2"
    assert web_address(already) == already


# ------------------------------------------------------------------ websites
def offers(prefix, count):
    return [{"link": f"https://{prefix}/{n}"} for n in range(count)]


def test_offers_are_shared_evenly_and_taken_in_turns(monkeypatch):
    configuration.OFFERS_MAX_COUNT = 9
    asked = []

    def fetch(website, max_records):
        asked.append((website["name"], max_records))
        return offers(website["name"], 3)

    result = fetch_jobs(fetch)
    assert asked == [("Bulldogjob", 4), ("JustJoin.it", 4)]
    assert [o["link"] for o in result] == ["https://Bulldogjob/0", "https://JustJoin.it/0", "https://Bulldogjob/1",
                                           "https://JustJoin.it/1", "https://Bulldogjob/2", "https://JustJoin.it/2"]


def test_the_same_offer_on_two_websites_is_kept_once(capsys):
    def fetch(website, max_records):
        return [{"link": "https://same/1"}, {"link": f"https://{website['name']}/2"}]

    assert len(fetch_jobs(fetch)) == 3
    assert "Offers from all websites: 3 (1 duplicates dropped)" in capsys.readouterr().out


def test_a_website_gets_at_least_one_offer(monkeypatch):
    configuration.OFFERS_MAX_COUNT = 1
    asked = []
    fetch_jobs(lambda website, n: asked.append(n) or [])
    assert asked == [1, 1]


def test_listings_of_a_website_are_read_in_order_until_there_are_enough(monkeypatch):
    read = []

    def scrape_offers(url, max_records):
        read.append((url, max_records))
        return offers(url, 3)

    monkeypatch.setattr(web_scrapper, "scrape_offers", scrape_offers)
    website = {"name": "Jobs", "listings": ["a.pl", "b.pl", "c.pl"]}
    assert len(fetch_website(website, 5)) == 6
    assert read == [("a.pl", 5), ("b.pl", 2)]                 # c.pl not needed


def test_a_listing_that_fails_does_not_stop_the_others(monkeypatch, capsys):
    def scrape_offers(url, max_records):
        if url == "a.pl":
            raise web_scrapper.ScraperError("a.pl: 403 Forbidden")
        return offers(url, 2)

    monkeypatch.setattr(web_scrapper, "scrape_offers", scrape_offers)
    assert len(fetch_website({"name": "Jobs", "listings": ["a.pl", "b.pl"]}, 10)) == 2
    assert "Jobs: a.pl could not be scraped: a.pl: 403 Forbidden" in capsys.readouterr().out


def test_scrape_offers_uses_the_websites_columns(monkeypatch):
    records = [{"url": "https://x.pl/1", "position": "Dev"}]
    monkeypatch.setattr(web_scrapper, "scrape", lambda url, n, max_pages: records)
    monkeypatch.setattr(web_scrapper, "field_columns", lambda url, kind, recs: {"stanowisko": ["position"]})
    assert web_scrapper.scrape_offers("https://x.pl/list", 10)[0]["stanowisko"] == "Dev"


def test_a_description_that_cannot_be_read_stays_empty(monkeypatch, capsys):
    def scrape(*args, **kwargs):
        raise web_scrapper.ScraperError("timeout")

    monkeypatch.setattr(web_scrapper, "scrape", scrape)
    offer = web_scrapper.fetch_description({"link": "https://x.pl/1"})
    assert offer["opis"] == "" and "No description for https://x.pl/1: timeout" in capsys.readouterr().out


def test_a_description_comes_from_the_offer_pages_columns(monkeypatch):
    monkeypatch.setattr(web_scrapper, "scrape", lambda *a, **k: [{"url": "u", "description": "We build."}])
    monkeypatch.setattr(web_scrapper, "field_columns", lambda url, kind, recs, announce: {"opis": ["description"]})
    assert web_scrapper.fetch_description({"link": "https://x.pl/1"})["opis"] == "We build."
