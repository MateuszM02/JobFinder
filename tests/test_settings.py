"""YourData/settings.toml, websites.toml and user_profile.toml: what is accepted, and how a mistake is reported."""
import shutil

import pytest

import configuration
from configuration import host, problems, websites_from
from conftest import PROJECT, run_cli


def example_settings():
    return {"offers_to_scrape": 1000, "offers_in_report": 10, "min_offers_for_report": 5, "max_pages_per_board": 20,
            "claude": {"preselection_model": "haiku", "analysis_model": "sonnet"}}


def test_the_example_settings_are_valid():
    assert problems(example_settings()) == []
    assert configuration.SETTINGS == example_settings()


@pytest.mark.parametrize("change, message", [
    (lambda s: s.pop("offers_to_scrape"), "offers_to_scrape is missing (see YourData.example/settings.toml)"),
    (lambda s: s.pop("claude"), "claude.preselection_model is missing"),
    (lambda s: s.update(offers_to_scrape="1000"), "offers_to_scrape must be a whole number, 1 or more (it is '1000')"),
    (lambda s: s.update(offers_to_scrape=0), "offers_to_scrape must be a whole number, 1 or more (it is 0)"),
    (lambda s: s.update(offers_in_report=True), "offers_in_report must be a whole number, 1 or more (it is True)"),
    (lambda s: s.update(max_pages_per_board=2.5), "max_pages_per_board must be a whole number, 1 or more (it is 2.5)"),
    (lambda s: s["claude"].update(analysis_model=""), 'claude.analysis_model must be a name in quotes, e.g. "sonnet"'),
    (lambda s: s["claude"].update(analysis_model=3), 'claude.analysis_model must be a name in quotes'),
    (lambda s: s.update(offers_in_report=11, offers_to_scrape=10), "offers_in_report (11) can't be more than offers_to_scrape (10)"),
    (lambda s: s.update(min_offers_for_report=11), "min_offers_for_report (11) can't be more than offers_in_report (10)"),
])
def test_a_wrong_setting_is_named_with_what_it_should_be(change, message):
    settings = example_settings()
    change(settings)
    assert any(message in problem for problem in problems(settings)), problems(settings)


def test_equal_limits_are_fine():
    settings = example_settings()
    settings.update(offers_to_scrape=10, offers_in_report=10, min_offers_for_report=10)
    assert problems(settings) == []


# ------------------------------------------------------------------ websites.toml
def test_the_example_websites():
    assert configuration.ALL_WEBSITES == [
        {"name": "Bulldogjob", "listings": ["https://bulldogjob.pl/companies/jobs/s/city,Wrocław,Remote"]},
        {"name": "JustJoin.it", "listings": ["https://justjoin.it/job-offers/wroclaw", "https://justjoin.it/job-offers/remote"]},
    ]


def test_a_website_without_a_name_is_called_by_its_address():
    websites, found = websites_from({"website": [{"listings": ["https://www.pracuj.pl/praca/wroclaw?rd=0"]}]})
    assert found == [] and websites == [{"name": "pracuj.pl", "listings": ["https://www.pracuj.pl/praca/wroclaw?rd=0"]}]


@pytest.mark.parametrize("data, message", [
    ({}, "no websites: add at least one [[website]]"),
    ({"website": []}, "no websites"),
    ({"website": [{"name": "A"}]}, "website 1: listings must be a list of addresses"),
    ({"website": [{"listings": "https://justjoin.it"}]}, "website 1: listings must be a list of addresses"),
    ({"website": [{"listings": []}]}, "website 1: listings must be a list of addresses"),
    ({"website": [{"listings": ["justjoin.it/job-offers"]}]}, "website 1: these listings are not web addresses (https://...): ['justjoin.it/job-offers']"),
    ({"website": [{"listings": ["ftp://x.pl/a"]}]}, "these listings are not web addresses"),
    ({"website": [{"listings": ["https://a.pl/x"]}, {"name": 5, "listings": ["https://b.pl"]}]}, "website 2: name must be text in quotes"),
    ({"website": [{"name": "Jobs", "listings": ["https://a.pl"]}, {"name": "jobs", "listings": ["https://b.pl"]}]},
     'two websites are called "jobs": give them different names'),
])
def test_a_wrong_website_entry_is_explained(data, message):
    _, found = websites_from(data)
    assert any(message in problem for problem in found), found


@pytest.mark.parametrize("url, expected", [
    ("https://justjoin.it/job-offers/wroclaw?remote=yes&page=2", "justjoin.it"),
    ("https://www.BulldogJob.pl/companies/jobs/s/city,Wrocław", "bulldogjob.pl"),
    ("http://nofluffjobs.com:8080/pl#top", "nofluffjobs.com"),
    ("not an address", ""),
])
def test_a_website_is_known_by_its_address_alone(url, expected):
    assert host(url) == expected


# ------------------------------------------------------------------ the files, as the real command reads them
def your_data(data_root, **files):
    """data_root/YourData/ with the example files, some of them replaced: name=text (None = no such file)."""
    folder = data_root / "YourData"
    for example in (PROJECT / "YourData.example").iterdir():
        shutil.copy(example, folder / example.name)
    for name, text in files.items():
        path = folder / name.replace("_toml", ".toml")
        if text is None:
            path.unlink()
        else:
            path.write_text(text, encoding="utf-8")
    return data_root


@pytest.mark.parametrize("files, message", [
    ({"settings_toml": "offers_to_scrape = \n"}, "settings.toml has an error: Invalid value (at line 1, column 20)"),
    ({"settings_toml": None}, "settings.toml not found"),
    ({"settings_toml": 'offers_to_scrape = "lots"\noffers_in_report = 10\nmin_offers_for_report = 5\nmax_pages_per_board = 2\n'
                       '[claude]\npreselection_model = "haiku"\nanalysis_model = "sonnet"\n'},
     "settings.toml needs fixing:\n  - offers_to_scrape must be a whole number, 1 or more (it is 'lots')"),
    ({"websites_toml": None}, "websites.toml not found"),
    ({"websites_toml": "[[website]]\nname = \"A\"\n"}, "websites.toml needs fixing:\n  - website 1: listings must be a list of addresses"),
])
def test_a_broken_file_is_explained_before_anything_runs(data_root, files, message):
    result = run_cli(data_root=your_data(data_root, **files))
    assert result.returncode == 1
    assert message in result.stderr and "Traceback" not in result.stderr
