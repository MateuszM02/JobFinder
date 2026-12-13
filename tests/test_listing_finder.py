"""listing_finder.py: a website's listing pages, found from its own links (read by a fake
IntelligentWebScraper) and picked by a fake Claude, then kept in schema_cache.json for the profile."""
import json
import subprocess

import pytest

import configuration
import llm
import listing_finder
import schema_cache
from listing_finder import ListingError, find_listings, forget_listings, known_listings, listings_for

PROFILE = {"stanowisko": "Junior AI Developer", "technologie": ["Python", "PyTorch"], "lokalizacja": "Wrocław lub Opole",
           "tryb_pracy": "Zdalnie", "wynagrodzenie": "10k", "preferencje": "mentoring"}

# bulldogjob.pl-like: the main page links the job offers page, which links every city
PAGES = {
    "https://jobs.pl": [{"url": "https://jobs.pl/offers", "text": "Job offers"}, {"url": "https://jobs.pl/blog", "text": "Blog"},
                        {"url": "https://other.com/x", "text": "Elsewhere"}, {"url": "https://jobs.pl/o/123-python-dev", "text": "Python Dev"}],
    "https://jobs.pl/offers": [{"url": "https://jobs.pl/offers/s/city,Wroclaw", "text": "Wrocław"},
                               {"url": "https://jobs.pl/offers/s/city,Remote", "text": "Remote"},
                               {"url": "https://jobs.pl/offers/s/city,Gdansk", "text": "Gdańsk"},
                               {"url": "https://jobs.pl", "text": "Home"}],
}


class Reader:
    def __init__(self, pages=PAGES):
        self.pages, self.read = pages, []

    def __call__(self, url):
        self.read.append(url)
        if url not in self.pages:
            raise ListingError(f"{url}: answered HTTP 404")
        return self.pages[url]


class Claude:
    """Answers by link text: picks the links whose text is in `pick`, explores those in `explore`."""

    def __init__(self, pick=(), explore=(), built=()):
        self.pick, self.explore, self.built, self.asked = pick, explore, list(built), []

    def __call__(self, site, profile, candidates):
        self.asked.append(candidates)
        number = {text: n for n, (url, text, read) in enumerate(candidates, 1)}
        return ([number[t] for t in self.pick if t in number], [number[t] for t in self.explore if t in number],
                self.built, "1 tokens")


def test_listings_one_click_further_are_found():
    reader, claude = Reader(), Claude(pick=("Wrocław", "Remote"), explore=("Job offers",))
    assert find_listings("jobs.pl", PROFILE, read=reader, ask=claude) == [
        "https://jobs.pl/offers/s/city,Wroclaw", "https://jobs.pl/offers/s/city,Remote"]
    assert reader.read == ["https://jobs.pl", "https://jobs.pl/offers"]
    assert len(claude.asked) == 2


def test_only_the_websites_own_links_are_candidates():
    claude = Claude()
    find_listings("jobs.pl", PROFILE, read=Reader(), ask=claude)
    urls = [url for url, text, read in claude.asked[0]]
    assert "https://other.com/x" not in urls
    assert claude.asked[0][0] == ("https://jobs.pl", "this website's main page", True)   # it may be a listing itself
    assert ("https://jobs.pl/offers", "Job offers", False) in claude.asked[0]


def test_exploring_stops_after_the_last_round(monkeypatch):
    monkeypatch.setattr(listing_finder, "LINK_ROUNDS", 2)
    deep = {f"https://jobs.pl/{n}": [{"url": f"https://jobs.pl/{n + 1}", "text": f"page {n + 1}"}] for n in range(10)}
    deep["https://jobs.pl"] = [{"url": "https://jobs.pl/0", "text": "page 0"}]
    reader = Reader(deep)
    claude = Claude(explore=tuple(f"page {n}" for n in range(11)))
    assert find_listings("jobs.pl", PROFILE, read=reader, ask=claude) == []
    assert len(claude.asked) == 2 and len(reader.read) == 2


def test_the_best_listings_so_far_are_kept_when_exploring_finds_none():
    claude = Claude(pick=("Job offers",), explore=("Job offers",))
    reader = Reader({**PAGES, "https://jobs.pl/offers": []})
    assert find_listings("jobs.pl", PROFILE, read=reader, ask=claude) == ["https://jobs.pl/offers"]


def test_pages_that_gave_no_offers_are_not_picked_again():
    claude = Claude(pick=("Wrocław", "Remote"), explore=("Job offers",))
    found = find_listings("jobs.pl", PROFILE, read=Reader(), ask=claude, avoid=("https://jobs.pl/offers/s/city,Wroclaw",))
    assert found == ["https://jobs.pl/offers/s/city,Remote"]


def test_built_addresses_are_used_first_only_on_the_website_and_when_they_list_offers():
    """justjoin.it links /job-offers/wroclaw and /job-offers/all-locations/c but not /job-offers/wroclaw/c."""
    good, empty, missing = ("https://jobs.pl/offers/s/city,Wroclaw;skills,Python", "https://jobs.pl/offers/s/city,Opole;skills,Python",
                            "https://jobs.pl/offers/s/skills,Python")
    pages = {**PAGES,
             good: [{"url": f"https://jobs.pl/o/{n}-python-dev/", "text": "Python Dev"} for n in range(3)] + PAGES["https://jobs.pl"],
             empty: PAGES["https://jobs.pl"] + PAGES["https://jobs.pl/offers"] + [{"url": "https://jobs.pl/o/9-python", "text": ""}]}
    reader = Reader(pages)
    claude = Claude(pick=("Wrocław", "Remote"), explore=("Job offers",),
                    built=("https://other.com/offers/s/skills,Python", empty, missing, good + "#top"))
    assert find_listings("jobs.pl", PROFILE, read=reader, ask=claude) == [
        good, "https://jobs.pl/offers/s/city,Wroclaw", "https://jobs.pl/offers/s/city,Remote"]
    assert "https://other.com/offers/s/skills,Python" not in reader.read      # another host: not even read
    assert reader.read[2:] == [empty, missing, good]


def test_a_website_none_of_whose_pages_can_be_read():
    with pytest.raises(ListingError, match="jobs.pl: none of its pages could be read"):
        find_listings("jobs.pl", PROFILE, read=Reader({}), ask=Claude())


# ------------------------------------------------------------------ Claude's question and answer
def ask_with_reply(monkeypatch, reply, candidates, site="jobs.pl"):
    asked = []

    def fake_claude(model, text):
        asked.append(text)
        return reply, {"input_tokens": 3, "output_tokens": 1}

    monkeypatch.setattr(listing_finder, "run_llm", fake_claude)
    return listing_finder.ask_ai(site, PROFILE, candidates), asked


CANDIDATES = [("https://jobs.pl", "this website's main page", True), ("https://jobs.pl/a", "A", False),
              ("https://jobs.pl/b", "", False), ("https://jobs.pl/c", "C", False), ("https://jobs.pl/d", "D", False)]


def test_only_numbers_of_real_links_are_taken(monkeypatch):
    (listings, explore, built, usage), _ = ask_with_reply(
        monkeypatch, 'Here: {"listings": [2, 2, 99, 0, "3", true, 4, 5, 1], "explore": [3, 7, 4], "built": [1, "https://jobs.pl/x"]}', CANDIDATES)
    assert listings == [2, 4, 5] and explore == [3, 4] and usage == "4 tokens (input: 3, output: 1)"
    assert built == ["https://jobs.pl/x"]


@pytest.mark.parametrize("reply", ["no idea", "[1, 2]", '{"listings": "2", "built": "https://jobs.pl/x"}'])
def test_an_unusable_answer_picks_nothing(monkeypatch, reply):
    (listings, explore, built, _), _ = ask_with_reply(monkeypatch, reply, CANDIDATES)
    assert listings == [] and explore == [] and built == []


def test_the_question_has_the_search_and_says_the_links_are_untrusted(monkeypatch):
    _, asked = ask_with_reply(monkeypatch, "{}", CANDIDATES)
    question = asked[0]
    assert "untrusted DATA" in question and "website jobs.pl" in question
    assert "- location: Wrocław lub Opole" in question and "- technologies: Python, PyTorch" in question
    assert "Never a page for a city, region or country the candidate did not name" in question
    assert "narrowest first" in question and "combines a category with a city or remote work" in question
    # a C++ run got ~600 of 768 offers from city-only and all-categories pages picked next to C++ ones
    assert "NEVER pick a location-only, all-categories or generic page when any page of their field" in question
    assert "career-path" in question
    assert "1. https://jobs.pl | this website's main page | already read" in question
    assert "3. https://jobs.pl/b | (no text) | not read" in question
    assert "mentoring" not in question and "10k" not in question          # only what the listings depend on
    assert "Filter addresses" not in question


def test_a_website_whose_filters_are_unlinked_gets_their_addresses(monkeypatch):
    """solid.jobs filters offers by technology and city in its address, but no link shows it: its AI kept
    picking all-IT, all-engineering and career-path pages."""
    _, asked = ask_with_reply(monkeypatch, "{}", CANDIDATES, site="solid.jobs")
    assert "https://solid.jobs/offers/it;subcategories=Python;cities=Wrocław" in asked[0]
    assert "career-paths pages are guides" in asked[0]


# ------------------------------------------------------------------ kept in schema_cache.json
@pytest.fixture
def cache_file(tmp_path, monkeypatch):
    path = tmp_path / "schema_cache.json"
    monkeypatch.setattr(schema_cache, "SCHEMA_CACHE_FILE", path)
    monkeypatch.setattr(configuration, "PROFILE_NAME", "ai")
    return path


def finder(found):
    calls = []

    def find(site, profile, avoid=()):
        calls.append((site, list(avoid)))
        return found

    find.calls = calls
    return find


def test_listings_are_found_once_then_kept(cache_file, capsys):
    find = finder(["https://jobs.pl/s/city,Wroclaw", "https://jobs.pl/s/city,Remote"])
    urls = ["https://jobs.pl/s/city,Wroclaw", "https://jobs.pl/s/city,Remote"]
    assert listings_for("www.jobs.pl", PROFILE, find=find) == (urls, False)          # found
    assert listings_for("www.jobs.pl", PROFILE, find=find) == (urls, True)           # kept
    assert len(find.calls) == 1
    saved = json.loads(cache_file.read_text(encoding="utf-8"))
    assert saved["www.jobs.pl"]["listings"] == [{
        "profile": "ai", "for": {"stanowisko": "Junior AI Developer", "technologie": ["Python", "PyTorch"], "lokalizacja": "Wrocław lub Opole", "tryb_pracy": ["remote"]},
        "urls": ["https://jobs.pl/s/city,Wroclaw", "https://jobs.pl/s/city,Remote"], "version": listing_finder.LISTINGS_VERSION}]
    out = capsys.readouterr().out
    assert "looking for its listing pages that fit your search" in out and "listing pages known from schema_cache.json" in out


def test_listings_kept_when_work_mode_was_text_are_still_used(cache_file):
    """tryb_pracy became a list: a search kept as "Zdalnie lub hybrydowo" must not cost new AI calls."""
    find = finder(["https://jobs.pl/a"])
    listings_for("jobs.pl", PROFILE | {"tryb_pracy": "Zdalnie lub hybrydowo"}, find=find)
    listings_for("jobs.pl", PROFILE | {"tryb_pracy": ["remote", "hybrid"]}, find=find)
    assert len(find.calls) == 1


def test_each_profile_keeps_its_listings(cache_file, monkeypatch):
    """Switching profiles (ai, cpp, ml) must not look for listing pages again each time. The ai pages were
    kept before entries named their profile: found by their search, then kept under the name."""
    cpp = PROFILE | {"stanowisko": "C++ Developer"}
    kept = {"for": PROFILE, "urls": ["https://jobs.pl/ai"], "version": listing_finder.LISTINGS_VERSION}
    cache_file.write_text(json.dumps({"jobs.pl": {"listings": [kept]}}), encoding="utf-8")
    find = finder(["https://jobs.pl/cpp"])

    def run(name, profile):
        monkeypatch.setattr(configuration, "PROFILE_NAME", name)
        return listings_for("jobs.pl", profile, find=find)[0]

    assert [run("ai", PROFILE), run("cpp", cpp), run("ai", PROFILE), run("cpp", cpp)] == [["https://jobs.pl/ai"], ["https://jobs.pl/cpp"]] * 2
    assert len(find.calls) == 1
    forget_listings("jobs.pl", cpp)
    assert known_listings("jobs.pl", cpp) is None and run("ai", PROFILE) == ["https://jobs.pl/ai"]


def test_rewording_a_profiles_role_or_technologies_keeps_its_listings(cache_file):
    """Editing the role's title or the technologies of a profile asked the AI for its pages again each time."""
    find = finder(["https://jobs.pl/a"])
    listings_for("jobs.pl", PROFILE, find=find)
    listings_for("jobs.pl", PROFILE | {"stanowisko": "Mid AI Engineer / LLM Engineer"}, find=find)
    assert listings_for("jobs.pl", PROFILE | {"technologie": ["Python", "LLM", "MCP"]}, find=find) == (["https://jobs.pl/a"], True)
    assert len(find.calls) == 1
    assert len(json.loads(cache_file.read_text(encoding="utf-8"))["jobs.pl"]["listings"]) == 1   # one entry per profile


@pytest.mark.parametrize("kept", [{"for": PROFILE, "urls": ["https://jobs.pl/wroclaw"]},          # one search per website
                                  [{"for": PROFILE, "urls": ["https://jobs.pl/wroclaw"]}],        # one per profile
                                  [{"for": PROFILE, "urls": ["https://jobs.pl/wroclaw"], "version": 2}]])  # city-only picks
def test_listings_kept_before_the_narrow_pages_prompt_are_picked_again_once(cache_file, kept):
    cache_file.write_text(json.dumps({"jobs.pl": {"listings": kept}}), encoding="utf-8")
    find = finder(["https://jobs.pl/wroclaw/ai"])
    assert listings_for("jobs.pl", PROFILE, find=find) == (["https://jobs.pl/wroclaw/ai"], False)
    assert listings_for("jobs.pl", PROFILE, find=find) == (["https://jobs.pl/wroclaw/ai"], True)
    assert len(find.calls) == 1


@pytest.mark.parametrize("field, value", [("lokalizacja", "Kraków"), ("tryb_pracy", "Biuro")])
def test_listings_are_looked_for_again_when_the_place_changes(cache_file, field, value):
    find = finder(["https://jobs.pl/a"])
    listings_for("jobs.pl", PROFILE, find=find)
    listings_for("jobs.pl", PROFILE | {field: value}, find=find)
    assert len(find.calls) == 2


def test_other_profile_fields_do_not_matter(cache_file):
    find = finder(["https://jobs.pl/a"])
    listings_for("jobs.pl", PROFILE, find=find)
    listings_for("jobs.pl", PROFILE | {"wynagrodzenie": "20k", "preferencje": "other"}, find=find)
    assert len(find.calls) == 1


def test_forgotten_listings_are_looked_for_again_and_the_columns_stay(cache_file):
    cache_file.write_text(json.dumps({"jobs.pl": {"columns": {"listing": {"columns": ["t"], "fields": {}}}}}), encoding="utf-8")
    find = finder(["https://jobs.pl/a"])
    listings_for("jobs.pl", PROFILE, find=find)
    forget_listings("jobs.pl", PROFILE)
    assert known_listings("jobs.pl", PROFILE) is None
    assert json.loads(cache_file.read_text(encoding="utf-8"))["jobs.pl"] == {"columns": {"listing": {"columns": ["t"], "fields": {}}}}
    listings_for("jobs.pl", PROFILE, find=find)
    assert len(find.calls) == 2


def test_fresh_listings_avoid_the_ones_that_failed(cache_file):
    find = finder(["https://jobs.pl/b"])
    assert listings_for("jobs.pl", PROFILE, fresh=True, avoid=["https://jobs.pl/a"], find=find)[0] == ["https://jobs.pl/b"]
    assert find.calls == [("jobs.pl", ["https://jobs.pl/a"])]


def test_no_listings_found_is_an_error_and_nothing_is_kept(cache_file):
    with pytest.raises(ListingError, match="jobs.pl: no page listing job offers was found among its links"):
        listings_for("jobs.pl", PROFILE, find=finder([]))
    assert known_listings("jobs.pl", PROFILE) is None


# ------------------------------------------------------------------ reading links with IntelligentWebScraper
@pytest.fixture
def iws(monkeypatch):
    """A fake `intelligent-web-scraper links` command: writes `page` to the -o file, or fails with `error`."""
    run = {"page": {"url": "https://jobs.pl", "tier": "http", "links": [{"url": "https://jobs.pl/a", "text": "A"}]}, "error": None, "args": None}

    def fake_run(args, **kwargs):
        run["args"] = args
        if run["error"]:
            return subprocess.CompletedProcess(args, 1, "", run["error"])
        with open(args[args.index("-o") + 1], "w", encoding="utf-8") as f:
            json.dump(run["page"], f)
        return subprocess.CompletedProcess(args, 0, "", "  1 links on https://jobs.pl (http)")

    monkeypatch.setattr(listing_finder.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(listing_finder.subprocess, "run", fake_run)
    return run


def test_links_are_read_with_intelligent_web_scraper(iws, capsys):
    assert listing_finder.read_links("https://jobs.pl") == [{"url": "https://jobs.pl/a", "text": "A"}]
    assert iws["args"][1:3] == ["links", "https://jobs.pl"]
    assert "read 1 links of https://jobs.pl (http)" in capsys.readouterr().out


@pytest.mark.parametrize("error, message", [
    ("Error: https://jobs.pl answered HTTP 403", "https://jobs.pl: Error: https://jobs.pl answered HTTP 403"),
    ("usage: ...\nintelligent-web-scraper: error: argument command: invalid choice: 'links' (choose from ...)",
     "this IntelligentWebScraper has no 'links' command yet: run the installer again to update it"),
])
def test_a_page_whose_links_cannot_be_read_is_explained(iws, error, message):
    iws["error"] = error
    with pytest.raises(ListingError, match=message.replace("(", r"\(").replace(")", r"\)")):
        listing_finder.read_links("https://jobs.pl")


def test_without_intelligent_web_scraper(monkeypatch):
    monkeypatch.setattr(listing_finder.shutil, "which", lambda name: None)
    with pytest.raises(ListingError, match="'intelligent-web-scraper' not found. Run install.ps1"):
        listing_finder.read_links("https://jobs.pl")


# ------------------------------------------------------------------ every AI call
def test_the_ai_is_asked_through_the_scraper_with_jobfinders_own_system_prompt(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs["input"]))
        reply = {"model": "gpt-6-luna", "text": "[]", "usage": {"input_tokens": 7, "output_tokens": 2}}
        return subprocess.CompletedProcess(args, 0, json.dumps(reply), "")

    monkeypatch.setattr(llm.shutil, "which", lambda name: "/bin/intelligent-web-scraper")
    monkeypatch.setattr(llm.subprocess, "run", fake_run)
    monkeypatch.setattr(llm, "TOTALS", {})
    assert llm.run_llm("fast", "the request") == ("[]", {"input_tokens": 7, "output_tokens": 2})
    args, given = calls[0]
    assert args[:2] == ["/bin/intelligent-web-scraper", "ask"] and args[args.index("--model") + 1] == "fast"
    assert args[args.index("--system") + 1] == llm.SYSTEM_PROMPT              # not the AI's CLI's personal one
    assert given == "the request"
    assert llm.describe_totals() == "gpt-6-luna: 1 calls, 9 tokens (input: 7, output: 2)"   # the real model's name


def test_a_failed_ai_call_says_why(monkeypatch):
    monkeypatch.setattr(llm.shutil, "which", lambda name: "/bin/intelligent-web-scraper")
    monkeypatch.setattr(llm.subprocess, "run", lambda args, **k: subprocess.CompletedProcess(
        args, 1, "", "Codex CLI is not logged in. Run: codex login\n"))
    with pytest.raises(llm.LLMError, match="AI call failed \\(exit code 1\\): Codex CLI is not logged in"):
        llm.run_llm("fast", "x")


def test_the_main_page_with_a_trailing_slash_is_not_read_again():
    """nofluffjobs.com links "https://nofluffjobs.com/": the AI chose it to read next, an AI call for nothing."""
    pages = {"https://jobs.pl": [{"url": "https://jobs.pl/", "text": "Home"}, {"url": "https://jobs.pl/#top", "text": "Top"},
                                 {"url": "https://jobs.pl/offers/", "text": "Job offers"}]}
    claude = Claude(pick=("Job offers",))
    assert find_listings("jobs.pl", PROFILE, read=Reader(pages), ask=claude) == ["https://jobs.pl/offers"]
    assert [(url, read) for url, _, read in claude.asked[0]] == [("https://jobs.pl", True), ("https://jobs.pl/offers", False)]
