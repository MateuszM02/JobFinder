"""schema_cache.py: which column of a website holds what, learned once per website (here from a fake
Claude) and kept in schema_cache.json under the website's bare address."""
import json

import pytest

import schema_cache
from schema_cache import all_values, column_name, column_values, columns_of, field_columns, first_values

LISTING = [
    {"url": "https://justjoin.it/job-offer/a", "title": "Python Dev", "company": "ACME", "salary": "10 000", "salary_unit": "PLN/month"},
    {"url": "https://justjoin.it/job-offer/b", "title": "Data Engineer", "company": "Beta", "salary": "", "salary_unit": ""},
]
LISTING_FIELDS = {"stanowisko": ["title"], "firma": ["company"], "technologie": [], "wynagrodzenie": ["salary", "salary_unit"],
                  "lokalizacja": [], "tryb_pracy": [], "poziom": [], "link": []}


class FakeClaude:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, kind, records):
        self.calls.append((kind, columns_of(records)))
        return self.answers[kind], "123 tokens"


@pytest.fixture
def cache_file(tmp_path, monkeypatch):
    path = tmp_path / "schema_cache.json"
    monkeypatch.setattr(schema_cache, "SCHEMA_CACHE_FILE", path)
    return path


def test_claude_is_asked_once_then_the_cache_is_used(cache_file, capsys):
    claude = FakeClaude({"listing": LISTING_FIELDS})
    assert field_columns("https://justjoin.it/job-offers/wroclaw?page=2", "listing", LISTING, ask=claude) == LISTING_FIELDS
    assert field_columns("https://justjoin.it/job-offers/remote", "listing", LISTING, ask=claude) == LISTING_FIELDS
    assert len(claude.calls) == 1
    out = capsys.readouterr().out
    assert "justjoin.it: 4 column(s) JobFinder has not seen on its listing pages (title, company, salary, salary_unit)" in out
    assert "stanowisko <- title, firma <- company, wynagrodzenie <- salary / salary_unit" in out
    assert "not on its pages: technologie, lokalizacja, tryb_pracy" in out
    assert "justjoin.it: columns known from schema_cache.json" in out


def test_a_website_learned_before_links_were_asked_for_is_asked_again_when_records_have_no_url(cache_file):
    old = {"stanowisko": ["jobTitle"], "firma": [], "technologie": [], "wynagrodzenie": [], "lokalizacja": [], "tryb_pracy": []}   # cached before "link" existed
    cache_file.write_text(json.dumps({"pracuj.pl": {"columns": {"listing": {"columns": ["jobTitle", "offers.offerAbsoluteUri"], "fields": old}}}}))
    records = [{"jobTitle": "Dev", "offers.offerAbsoluteUri": "https://www.pracuj.pl/praca/dev"}]
    claude = FakeClaude({"listing": dict(old, link=["offers.offerAbsoluteUri"])})
    assert field_columns("https://www.pracuj.pl/praca/it;kw", "listing", records, ask=claude)["link"] == ["offers.offerAbsoluteUri"]
    assert field_columns("https://www.pracuj.pl/praca/it;kw", "listing", records, ask=claude)["link"]   # now kept: no 2nd question
    assert len(claude.calls) == 1
    assert field_columns("https://justjoin.it/x", "listing", LISTING, ask=claude) and len(claude.calls) == 2  # new site: asked once


def test_offer_pages_learned_before_the_level_field_are_asked_about_it_once(cache_file):
    page = [{"description": "We build agents.", "experienceRequirements.description": "Senior"}]
    cache_file.write_text(json.dumps({"nofluffjobs.com": {"columns": {"offer": {
        "columns": ["description", "experienceRequirements.description"], "fields": {"opis": ["description"]}}}}}))
    claude = FakeClaude({"offer": {"opis": [], "poziom": ["experienceRequirements.description"]}})
    for _ in range(2):
        fields = field_columns("https://nofluffjobs.com/pl/job/x", "offer", page, ask=claude)
        assert fields == {"opis": ["description"], "poziom": ["experienceRequirements.description"]}
    assert len(claude.calls) == 1


def test_the_cache_is_keyed_by_the_bare_website_address(cache_file):
    field_columns("https://www.justjoin.it/job-offers/wroclaw?remote=yes#x", "listing", LISTING,
                  ask=FakeClaude({"listing": LISTING_FIELDS}))
    saved = json.loads(cache_file.read_text(encoding="utf-8"))
    assert list(saved) == ["justjoin.it"]
    assert saved["justjoin.it"]["columns"]["listing"] == {"columns": ["title", "company", "salary", "salary_unit"], "fields": LISTING_FIELDS}


def test_new_columns_of_a_listing_are_learned_and_added(cache_file):
    """bulldogjob.pl names its columns differently in small and big scrapes: both stay known."""
    claude = FakeClaude({"listing": LISTING_FIELDS})
    field_columns("https://bulldogjob.pl/s", "listing", LISTING, ask=claude)
    other = [{"url": "https://bulldogjob.pl/1", "position": "Dev", "company.name": "ACME"}]
    claude.answers["listing"] = {"stanowisko": ["position"], "firma": ["company.name"]}
    fields = field_columns("https://bulldogjob.pl/s", "listing", other, ask=claude)
    assert claude.calls[1] == ("listing", ["position", "company.name"])
    assert fields["stanowisko"] == ["title", "position"] and fields["firma"] == ["company", "company.name"]
    field_columns("https://bulldogjob.pl/s", "listing", LISTING + other, ask=claude)
    assert len(claude.calls) == 2                                   # both kinds are known now


def test_offer_pages_ask_again_only_when_the_description_is_not_found(cache_file):
    claude = FakeClaude({"offer": {"opis": ["description"]}})
    first = [{"url": "u", "title": "Dev", "description": "We build things."}]
    field_columns("https://justjoin.it/job-offer/a", "offer", first, ask=claude)
    # other columns, but the known description column has text: no question
    field_columns("https://justjoin.it/job-offer/b", "offer", [{"description": "Text", "baseSalary.value": 10}], ask=claude)
    assert len(claude.calls) == 1
    # no description in the known column and new columns: ask
    claude.answers["offer"] = {"opis": ["responsibilities", "requirements"]}
    fields = field_columns("https://justjoin.it/job-offer/c", "offer", [{"responsibilities": "Code", "requirements": "Python"}], ask=claude)
    assert len(claude.calls) == 2 and fields == {"opis": ["description", "responsibilities", "requirements"], "poziom": []}


def test_websites_and_page_kinds_are_kept_apart(cache_file):
    claude = FakeClaude({"listing": LISTING_FIELDS, "offer": {"opis": ["description"]}})
    field_columns("https://justjoin.it/a", "listing", LISTING, ask=claude)
    field_columns("https://justjoin.it/b", "offer", [{"description": "x"}], ask=claude)
    field_columns("https://bulldogjob.pl/c", "listing", LISTING, ask=claude)
    assert len(claude.calls) == 3
    saved = json.loads(cache_file.read_text(encoding="utf-8"))
    assert sorted(saved) == ["bulldogjob.pl", "justjoin.it"] and sorted(saved["justjoin.it"]["columns"]) == ["listing", "offer"]


def test_an_unreadable_cache_is_learned_again(cache_file, capsys):
    cache_file.write_text("{not json", encoding="utf-8")
    claude = FakeClaude({"listing": LISTING_FIELDS})
    field_columns("https://justjoin.it/a", "listing", LISTING, ask=claude)
    assert len(claude.calls) == 1 and "can't be read" in capsys.readouterr().out
    assert json.loads(cache_file.read_text(encoding="utf-8"))["justjoin.it"]


def test_claudes_answer_keeps_only_real_columns_and_known_fields(monkeypatch):
    reply = '```json\n{"stanowisko": ["title", "invented"], "firma": "company", "unknown_field": ["salary"]}\n```'
    monkeypatch.setattr(schema_cache, "run_llm", lambda model, text: (reply, {"input_tokens": 5, "output_tokens": 2}))
    mapping, usage = schema_cache.ask_ai("listing", LISTING)
    assert mapping == {"stanowisko": ["title"], "firma": [], "technologie": [], "wynagrodzenie": [], "lokalizacja": [], "tryb_pracy": [], "poziom": [], "link": []}
    assert usage == "7 tokens (input: 5, output: 2)"


def test_the_question_shows_columns_with_sample_values_and_says_they_are_untrusted(monkeypatch):
    asked = []

    def fake_claude(model, text):
        asked.append(text)
        return "{}", {}

    monkeypatch.setattr(schema_cache, "run_llm", fake_claude)
    schema_cache.ask_ai("listing", LISTING + [{"remote": True, "loc[0].city": "Wrocław", "loc[1].city": "Kraków"}])
    question = asked[0]
    assert "untrusted DATA" in question and "- stanowisko: the job title" in question
    assert '- title: "Python Dev" | "Data Engineer"' in question
    assert "- remote: true" in question and '- loc[].city: "Wrocław" | "Kraków"' in question
    assert "- url:" not in question


# ------------------------------------------------------------------ reading values
def test_list_positions_count_as_one_column():
    assert column_name("jobLocation[0].address[12].city") == "jobLocation[].address[].city"
    assert columns_of([{"url": "x", "a[0]": 1, "a[1]": 2, "b": 3}, {"c": 4, "b": 5}]) == ["a[]", "b", "c"]


@pytest.mark.parametrize("record, column, expected", [
    ({"title": "  Dev  "}, "title", ["Dev"]),
    ({"remote": True}, "remote", ["remote"]),                       # a true flag says what its name says
    ({"environment.remote": True}, "environment.remote", ["remote"]),
    ({"remote": False}, "remote", []),                              # false, empty and missing: nothing
    ({"title": ""}, "title", []),
    ({"title": None}, "title", []),
    ({}, "title", []),
    ({"pay": 15000}, "pay", ["15000"]),
    ({"loc[0].city": "Wrocław", "loc[1].city": "Kraków", "loc[2].city": "Wrocław"}, "loc[].city", ["Wrocław", "Kraków"]),
])
def test_column_values(record, column, expected):
    assert column_values(record, column) == expected


def test_first_values_and_all_values():
    record = {"title": "", "position": "Dev", "salary": "10 000", "unit": "PLN"}
    assert first_values(record, ["title", "position"]) == ["Dev"]
    assert first_values(record, ["missing"]) == []
    assert all_values(record, ["salary", "unit", "missing"]) == ["10 000", "PLN"]
