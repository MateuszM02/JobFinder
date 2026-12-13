"""From IntelligentWebScraper's records to JobFinder's offers, and how the websites share the offers.
The scraper is replaced: nothing is fetched."""
import pytest

import configuration
from cost_optimizer import compact_offer_for_preselection, prepare_offers_for_analysis
from criteria_engine import _eval_seniority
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
        "poziom": "", "link": "https://justjoin.it/o/1",
    }


def test_a_level_only_in_the_boards_data_reaches_the_seniority_check_and_the_ai(monkeypatch):
    """nofluffjobs.com: "AI Engineer" says no level; its listing's "seniority" and its page's JSON-LD say Senior."""
    profile = {"search_filters": {"seniority": ["junior", "mid"]}}
    cfg = {"mode": "preference", "weight": 30}
    offer = to_offer({"url": "https://nofluffjobs.com/pl/job/ai-engineer-scalo", "title": "AI Engineer", "seniority": "Senior"},
                     dict(FIELDS, poziom=["seniority"]))
    assert offer["poziom"] == "Senior" and _eval_seniority(offer, profile, cfg).status == "fail"
    assert compact_offer_for_preselection(offer)["poziom"] == "Senior"

    page = [{"title": "AI Engineer", "description": "We build agents.", "experienceRequirements.description": "Senior"}]
    monkeypatch.setattr(web_scrapper, "scrape", lambda *a, **k: page)
    monkeypatch.setattr(web_scrapper, "field_columns",
                        lambda *a, **k: {"opis": ["description"], "poziom": ["experienceRequirements.description"]})
    offer = web_scrapper.fetch_description({"link": "https://nofluffjobs.com/pl/job/x", "stanowisko": "AI Engineer", "poziom": ""})
    assert offer["poziom"] == "Senior" and prepare_offers_for_analysis([offer])[0]["poziom"] == "Senior"

    unlevelled = {"stanowisko": "AI Engineer", "poziom": "", "opis": "We build agents."}   # no level: as before
    assert _eval_seniority(unlevelled, profile, cfg).status == "missing_llm"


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


PROFILE = {"stanowisko": "Dev", "technologie": ["Python"], "lokalizacja": "Wrocław", "tryb_pracy": "Zdalnie"}


def test_offers_are_shared_evenly_and_taken_in_turns():
    configuration.OFFERS_MAX_COUNT = 9
    asked = []

    def fetch(site, max_records, profile):
        asked.append((site, max_records, profile["lokalizacja"]))
        return offers(site, 3)

    result = fetch_jobs(PROFILE, fetch)
    assert asked == [("bulldogjob.pl", 4, "Wrocław"), ("justjoin.it", 4, "Wrocław")]
    assert [o["link"] for o in result] == ["https://bulldogjob.pl/0", "https://justjoin.it/0", "https://bulldogjob.pl/1",
                                           "https://justjoin.it/1", "https://bulldogjob.pl/2", "https://justjoin.it/2"]


def run_batch(monkeypatch, batch, lists):
    """fetch_jobs for offers_to_scrape = 8 on 2 websites (4 each); lists: {site: its offers' numbers, in order}."""
    monkeypatch.setattr(configuration, "OFFERS_MAX_COUNT", 8)
    monkeypatch.setattr(configuration, "BATCH", batch)
    asked = []

    def fetch(site, max_records, profile):
        asked.append(max_records)
        return [{"link": f"https://{site}/{n}"} for n in lists.get(site, [])][:max_records]

    links = [o["link"].rsplit("/", 1)[1] for o in fetch_jobs(PROFILE, fetch)]
    return asked, links


@pytest.fixture
def your_data(tmp_path, monkeypatch):
    monkeypatch.setattr(configuration, "YOUR_DATA_DIR", tmp_path)
    return tmp_path


def test_batch_2_takes_each_websites_next_offers(monkeypatch, your_data):
    """Batch 2 skips the offers batch 1 gave, wherever they are now: a new posting on top, a longer first page."""
    bulldog = [str(n) for n in range(10)]
    assert run_batch(monkeypatch, 1, {"bulldogjob.pl": bulldog, "justjoin.it": ["a", "b"]}) == \
        ([4, 4], ["0", "a", "1", "b", "2", "3"])
    asked, links = run_batch(monkeypatch, 2, {"bulldogjob.pl": ["new"] + bulldog, "justjoin.it": ["b", "c", "a"]})
    assert asked == [8, 8]
    assert links == ["new", "c", "4", "5", "6"]   # not 3 again (batch 1 gave it), nor b or a


def test_batch_1_starts_over(monkeypatch, your_data):
    bulldog = {"bulldogjob.pl": [str(n) for n in range(20)]}
    run_batch(monkeypatch, 1, bulldog)
    run_batch(monkeypatch, 2, bulldog)                          # 4-7
    assert run_batch(monkeypatch, 1, bulldog)[1] == ["0", "1", "2", "3"]
    assert run_batch(monkeypatch, 2, {"bulldogjob.pl": ["new"] + bulldog["bulldogjob.pl"]})[1] == ["new", "4", "5", "6"]
    assert (your_data / "seen_offers.json").exists()
    monkeypatch.setattr(configuration, "PROFILE_NAME", "ai")    # another profile has its own, none yet: by position
    assert run_batch(monkeypatch, 3, bulldog)[1] == ["8", "9", "10", "11"]
    assert run_batch(monkeypatch, 4, bulldog)[1] == ["12", "13", "14", "15"]


def test_the_batch_is_a_setting_named_in_the_report_file():
    import tomllib

    import file_management
    from config_store import serialize_settings_toml, validate_settings

    assert configuration.apply_overrides({("offers_to_scrape",): 100, ("batch",): 3}) == []
    assert (configuration.BATCH, configuration.OFFSET) == (3, 200)
    assert "_200_" in file_management.generate_report_filename(stamp="20261212_120000").name
    assert configuration.apply_overrides({("batch",): 0}) == ["batch must be a whole number, 1 or more (it is 0)"]
    saved = tomllib.loads(serialize_settings_toml(configuration.SETTINGS))
    assert saved["batch"] == 3 and validate_settings(saved) == []


def test_the_same_offer_on_two_websites_is_kept_once(capsys):
    def fetch(site, max_records, profile):
        return [{"link": "https://same/1"}, {"link": f"https://{site}/2"}]

    assert len(fetch_jobs(PROFILE, fetch)) == 3
    assert "Offers from all websites: 3 (1 duplicates dropped)" in capsys.readouterr().out


def test_a_website_gets_at_least_one_offer():
    configuration.OFFERS_MAX_COUNT = 1
    asked = []
    fetch_jobs(PROFILE, lambda site, n, profile: asked.append(n) or [])
    assert asked == [1, 1]


class Listings:
    """Stands in for listing_finder.listings_for: the known pages first, then those found again."""

    def __init__(self, known, found_again=(), cached=True):
        self.known, self.found_again, self.cached, self.calls = known, list(found_again), cached, []

    def __call__(self, site, profile, fresh=False, avoid=()):
        self.calls.append({"fresh": fresh, "avoid": list(avoid)})
        return (self.found_again, False) if fresh else (self.known, self.cached)


@pytest.fixture
def forgotten(monkeypatch):
    sites = []
    monkeypatch.setattr(web_scrapper, "forget_listings", lambda site, profile: sites.append(site))
    return sites


def test_a_broad_first_listing_does_not_starve_the_narrow_ones(monkeypatch, forgotten):
    """justjoin.it: /job-offers/wroclaw (every category) took the whole share, /ai pages were never read."""
    pages = {"all.pl": offers("all.pl", 100), "short.pl": offers("short.pl", 2) + [{"link": ""}, {"link": ""}],
             "ai.pl": [{"link": "https://all.pl/0/"}] + offers("ai.pl", 50)}   # an offer on two pages; no link: both kept
    read = []

    def scrape_offers(url, max_records):
        read.append((url, max_records))
        return pages[url][:max_records]

    monkeypatch.setattr(web_scrapper, "scrape_offers", scrape_offers)
    assert len(fetch_website("jobs.pl", 30, PROFILE, Listings(list(pages)))) == 29
    assert read == [("all.pl", 10), ("short.pl", 10), ("ai.pl", 16)]   # even shares, what short.pl lacks goes on
    assert forgotten == []


def test_a_listing_that_fails_does_not_stop_the_others(monkeypatch, capsys, forgotten):
    def scrape_offers(url, max_records):
        if url == "a.pl":
            raise web_scrapper.ScraperError("a.pl: 403 Forbidden")
        return offers(url, 2)

    monkeypatch.setattr(web_scrapper, "scrape_offers", scrape_offers)
    assert len(fetch_website("jobs.pl", 10, PROFILE, Listings(["a.pl", "b.pl"]))) == 2
    assert "jobs.pl: a.pl could not be scraped: a.pl: 403 Forbidden" in capsys.readouterr().out


def test_known_listings_that_give_nothing_are_looked_for_again(monkeypatch, capsys, forgotten):
    monkeypatch.setattr(web_scrapper, "scrape_offers", lambda url, n: offers(url, 2) if url == "new.pl" else [])
    listings = Listings(["old.pl", "gone.pl"], found_again=["new.pl"])
    assert len(fetch_website("jobs.pl", 10, PROFILE, listings)) == 2
    assert listings.calls == [{"fresh": False, "avoid": []}, {"fresh": True, "avoid": ["old.pl", "gone.pl"]}]
    assert "jobs.pl: its known listing pages gave no offers: looking for them again" in capsys.readouterr().out
    assert forgotten == []


def test_listings_that_give_nothing_are_forgotten_for_the_next_run(monkeypatch, forgotten):
    monkeypatch.setattr(web_scrapper, "scrape_offers", lambda url, n: [])
    listings = Listings(["a.pl"], cached=False)              # just found: not looked for again in this run
    assert fetch_website("jobs.pl", 10, PROFILE, listings) == []
    assert len(listings.calls) == 1 and forgotten == ["jobs.pl"]


def test_a_website_whose_listings_cannot_be_found_gives_no_offers(capsys, forgotten):
    def listings(site, profile, fresh=False, avoid=()):
        raise web_scrapper.ListingError("jobs.pl: no page listing job offers was found among its links")

    assert fetch_website("jobs.pl", 10, PROFILE, listings) == []
    assert "no page listing job offers was found" in capsys.readouterr().out


def test_scrape_offers_uses_the_websites_columns(monkeypatch):
    records = [{"url": "https://x.pl/1", "position": "Dev"}]
    monkeypatch.setattr(web_scrapper, "scrape", lambda url, n, max_pages: records)
    monkeypatch.setattr(web_scrapper, "field_columns", lambda url, kind, recs: {"stanowisko": ["position"]})
    assert web_scrapper.scrape_offers("https://x.pl/list", 10)[0]["stanowisko"] == "Dev"


def test_a_link_column_is_used_when_records_have_no_url_and_dropped_records_are_reported(monkeypatch, capsys):
    records = [{"jobTitle": "Dev", "offers.offerAbsoluteUri": "https://www.pracuj.pl/praca/dev"},
               {"jobTitle": "QA", "offers.offerAbsoluteUri": "-not-a-link"}, {"jobTitle": ""}]
    monkeypatch.setattr(web_scrapper, "scrape", lambda url, n, max_pages: records)
    monkeypatch.setattr(web_scrapper, "field_columns",
                        lambda url, kind, recs: {"stanowisko": ["jobTitle"], "link": ["offers.offerAbsoluteUri"]})
    offers = web_scrapper.scrape_offers("https://www.pracuj.pl/praca/it;kw", 10)
    assert [o["link"] for o in offers] == ["https://www.pracuj.pl/praca/dev"]
    assert "2 of 3 records have no link or job title" in capsys.readouterr().out


def test_a_description_that_cannot_be_read_stays_empty(monkeypatch, capsys):
    def scrape(*args, **kwargs):
        raise web_scrapper.ScraperError("timeout")

    monkeypatch.setattr(web_scrapper, "scrape", scrape)
    offer = web_scrapper.fetch_description({"link": "https://x.pl/1", "stanowisko": "Dev"})
    assert offer["opis"] == "" and "No description for https://x.pl/1: timeout" in capsys.readouterr().out


def test_a_description_comes_from_the_record_about_this_offer(monkeypatch):
    records = [{"title": "Senior Angular Developer", "description": "Someone else's job."},
               {"title": "AI Engineer (Agentic)", "description": "We build agents."}]
    monkeypatch.setattr(web_scrapper, "scrape", lambda *a, **k: records)
    monkeypatch.setattr(web_scrapper, "field_columns", lambda url, kind, recs, announce: {"opis": ["description"]})
    assert web_scrapper.fetch_description({"link": "https://x.pl/1", "stanowisko": "AI Engineer (Agentic)"})["opis"] == "We build agents."


def test_an_offer_page_about_other_offers_gives_no_description(monkeypatch, capsys):
    """nofluffjobs.com: an offer page's data can be a list of similar offers, none of them this one."""
    monkeypatch.setattr(web_scrapper, "scrape", lambda *a, **k: [{"title": "Senior Angular Developer", "description": "x"}])
    offer = web_scrapper.fetch_description({"link": "https://x.pl/1", "stanowisko": "Inference Engineer"})
    assert offer["opis"] == "" and "its 1 record(s) are about other offers" in capsys.readouterr().out


def test_a_salary_range_from_number_columns_stays_two_amounts():
    """nofluffjobs.com gives 30000.0 and 45000.0: "30000.0 45000.0" read as 30000 and 450, "130 160" as 130160."""
    from report_checks import amounts
    fields = {"stanowisko": ["title"], "wynagrodzenie": ["salary.from", "salary.to", "salary.currency", "salary.period"]}
    monthly = to_offer({"url": "https://x.pl/1", "title": "Dev", "salary.from": 30000.0, "salary.to": 45000.0,
                        "salary.currency": "PLN", "salary.period": "Month"}, fields)
    hourly = to_offer({"url": "https://x.pl/2", "title": "Dev", "salary.from": 130, "salary.to": 160,
                       "salary.currency": "PLN", "salary.period": "Hour"}, fields)
    assert monthly["wynagrodzenie"] == "30000 - 45000 PLN Month"
    assert amounts(monthly["wynagrodzenie"]) == amounts("30 000 - 45 000 PLN") == {30000, 45000}
    assert amounts(hourly["wynagrodzenie"]) == {130, 160}


def test_an_offer_in_several_cities_keeps_its_link():
    """pracuj.pl: a one-city offer has "offers.offerAbsoluteUri", a several-city one "offers[0].offerAbsoluteUri"."""
    fields = {"stanowisko": ["jobTitle"], "link": ["offers.offerAbsoluteUri"], "lokalizacja": ["offers.displayWorkplace"]}
    offer = to_offer({"jobTitle": "Dev", "offers[0].offerAbsoluteUri": "https://www.pracuj.pl/praca/dev,oferta,1",
                      "offers[0].displayWorkplace": "Wrocław", "offers[1].offerAbsoluteUri": "https://www.pracuj.pl/praca/dev,oferta,2",
                      "offers[1].displayWorkplace": "Opole"}, fields)
    assert offer["link"] == "https://www.pracuj.pl/praca/dev,oferta,1"
    assert offer["lokalizacja"] == "Wrocław, Opole"
