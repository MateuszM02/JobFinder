"""YourData/settings.toml, websites.toml and user_profile.toml: what is accepted, and how a mistake is reported."""
import shutil

import pytest

import configuration
from configuration import host, problems, websites_from
from conftest import PROJECT, run_cli


def example_settings():
    return {"offers_to_scrape": 1000, "offers_in_report": 10, "min_offers_for_report": 5, "max_pages_per_board": 20,
            "llm": {"preselection_model": "fast", "analysis_model": "strong"}}


def test_the_example_settings_are_valid():
    assert problems(example_settings()) == []
    assert configuration.SETTINGS == example_settings()


@pytest.mark.parametrize("change, message", [
    (lambda s: s.pop("offers_to_scrape"), "offers_to_scrape is missing (see YourData.example/settings.toml)"),
    (lambda s: s.pop("llm"), "llm.preselection_model is missing"),
    (lambda s: s.update(offers_to_scrape="1000"), "offers_to_scrape must be a whole number, 1 or more (it is '1000')"),
    (lambda s: s.update(offers_to_scrape=0), "offers_to_scrape must be a whole number, 1 or more (it is 0)"),
    (lambda s: s.update(offers_in_report=True), "offers_in_report must be a whole number, 1 or more (it is True)"),
    (lambda s: s.update(max_pages_per_board=2.5), "max_pages_per_board must be a whole number, 1 or more (it is 2.5)"),
    (lambda s: s["llm"].update(analysis_model=""), 'llm.analysis_model must be a name in quotes, e.g. "strong"'),
    (lambda s: s["llm"].update(analysis_model=3), 'llm.analysis_model must be a name in quotes'),
    (lambda s: s.update(offers_in_report=11, offers_to_scrape=10), "offers_in_report (11) can't be more than offers_to_scrape (10)"),
    (lambda s: s.update(min_offers_for_report=11), "min_offers_for_report (11) can't be more than offers_in_report (10)"),
    (lambda s: s.update(offers_in_list=9), "offers_in_list (9) can't be less than offers_in_report (10)"),
    (lambda s: s.update(offers_in_list=101), "offers_in_list (101) can be at most 100"),
    (lambda s: s.update(offers_in_report=150, min_offers_for_report=5), "offers_in_report (150) can be at most 100"),  # else preselection never ends
    (lambda s: s.update(offers_in_list=30, offers_to_scrape=20), "offers_in_list (30) can't be more than offers_to_scrape (20)"),
    (lambda s: s.update(offers_in_list=0), "offers_in_list must be a whole number, 1 or more (it is 0)"),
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
    assert configuration.ALL_WEBSITES == ["bulldogjob.pl", "justjoin.it"]


def test_websites_are_kept_as_bare_addresses():
    websites, found = websites_from({"websites": ["https://www.JustJoin.it/", "nofluffjobs.com", " pracuj.pl "]})
    assert found == [] and websites == ["justjoin.it", "nofluffjobs.com", "pracuj.pl"]


@pytest.mark.parametrize("data, message", [
    ({}, 'no websites: write them as websites = ["justjoin.it", "bulldogjob.pl"]'),
    ({"websites": []}, "no websites"),
    ({"websites": "justjoin.it"}, "no websites"),
    ({"website": [{"listings": ["https://justjoin.it"]}]}, "no websites"),           # the old format
    ({"websites": ["justjoin.it/job-offers/wroclaw"]},
     '"justjoin.it/job-offers/wroclaw": write only the website address, "justjoin.it" (its listing pages are found automatically)'),
    ({"websites": ["https://justjoin.it?page=2"]}, 'write only the website address, "justjoin.it"'),
    ({"websites": ["justjoin"]}, '"justjoin" is not a website address, e.g. "justjoin.it"'),
    ({"websites": ["ftp://x.pl"]}, '"ftp://x.pl" is not a website address'),
    ({"websites": [5]}, "5 is not a website address: write it in quotes"),
    ({"websites": [""]}, "is not a website address"),
    ({"websites": ["x.pl", "https://www.x.pl"]}, '"x.pl" is listed twice'),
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
    ({"websites_toml": 'websites = ["justjoin.it/job-offers"]\n'},
     'websites.toml needs fixing:\n  - "justjoin.it/job-offers": write only the website address, "justjoin.it"'),
])
def test_a_broken_file_is_explained_before_anything_runs(data_root, files, message):
    result = run_cli("--cli", data_root=your_data(data_root, **files))
    assert result.returncode == 1
    assert message in result.stderr and "Traceback" not in result.stderr
