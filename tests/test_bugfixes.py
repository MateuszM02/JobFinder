"""Regression tests for audited JobFinder bugs (Iteration 1)."""
import json

import analyzer
import configuration
import file_management
import listing_finder
import llm
import preselection
import report_checks
import schema_cache
from WebScrappers import web_scrapper


def _offer(idx=1, **extra):
    base = {
        "id": f"https://x.pl/{idx}",
        "link": f"https://x.pl/{idx}",
        "firma": "ACME",
        "stanowisko": f"Job {idx}",
        "technologie": ["Python"],
        "wynagrodzenie": "10 000 PLN",
        "lokalizacja": "Wrocław",
        "tryb_pracy": "Zdalnie",
    }
    base.update(extra)
    return base


def test_bug1_preselection_ignores_booleans_in_llm_reply(monkeypatch):
    monkeypatch.setattr(preselection, "run_llm", lambda model, text: ("[true, false, 2]", {}))
    kept = preselection.pick([_offer(1), _offer(2), _offer(3)], {}, "test")
    assert [o["stanowisko"] for o in kept] == ["Job 2"]


def test_bug2_preselection_does_not_call_llm_on_empty_offers_or_empty_survivors(monkeypatch):
    calls = []

    def fake_llm(model, text):
        calls.append(text)
        return "[]", {}

    monkeypatch.setattr(preselection, "run_llm", fake_llm)
    assert preselection.preselect_offers([], {}) == []
    assert calls == []

    # Multi-batch round where every batch returns []: final round must NOT fire an empty LLM call
    many = [_offer(i) for i in range(250)]
    assert preselection.preselect_offers(many, {}) == []
    assert len(calls) == 2  # only the 2 round-1 batches, no 3rd empty final-round call


def test_bug3_llm_tokens_handles_none_values_and_reset_totals():
    assert llm.describe_usage({"input_tokens": 50, "cache_read_input_tokens": None, "output_tokens": None}) == (
        "50 tokens (input: 50, output: 0)"
    )
    assert llm.describe_usage(None) == "0 tokens (input: 0, output: 0)"
    llm.TOTALS["fast"] = {"calls": 1, "input": 10, "output": 5}
    llm.reset_totals()
    assert llm.TOTALS == {} and llm.describe_totals() == "no AI calls"


def test_bug4_report_formatter_and_save_output_tolerate_null_and_wrong_types(tmp_path, monkeypatch):
    malformed = {
        "raport": [
            "not-a-dict",
            {
                "miejsce": 1,
                "firma": None,
                "stanowisko": "Python Dev",
                "szczegoly": None,
                "dopasowanie_procent": None,
                "dopasowanie_szczegoly": None,
                "zalety": "Good team",
                "wady_ryzyka": None,
                "uwagi_koncowe": None,
            },
            {
                "miejsce": 2,
                "firma": "Beta",
                "stanowisko": "Data Dev",
                "szczegoly": {"technologie": "Python, SQL", "wynagrodzenie": None},
                "zalety": ["A", None],
                "wady_ryzyka": ["B"],
            },
        ],
        "informacja_o_mniejszej_liczbie_ofert": None,
    }
    rendered = file_management.json_to_human_report(malformed)
    assert "Python Dev" in rendered and "- Technologie: Python, SQL" in rendered
    assert "- Good team" in rendered

    # Null raport does not crash
    assert file_management.json_to_human_report({"raport": None}) == ""

    # Non-dict JSON in save_output does not crash with AttributeError
    monkeypatch.setattr(file_management, "OFFERS_DIR", tmp_path / "FoundJobs")
    file_management.save_output('["not", "a", "dict"]')
    saved = list((tmp_path / "FoundJobs").glob("best_offers_*.txt"))
    assert len(saved) == 1 and '["not", "a", "dict"]' in saved[0].read_text(encoding="utf-8")


def test_bug4_profile_technologies_are_trimmed_and_blanks_dropped(tmp_path, monkeypatch):
    p = tmp_path / "user_profile.toml"
    p.write_text(
        'stanowisko = "Dev"\ntechnologie = [" Python ", "", "  SQL  "]\n'
        'wynagrodzenie = "8k"\nlokalizacja = "Wrocław"\ntryb_pracy = "Zdalnie"\npreferencje = ""\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(file_management, "USER_PROFILE", p)
    loaded = file_management.load_user_profile()
    assert loaded["technologie"] == ["Python", "SQL"]


def test_bug5_analyzer_prompt_respects_configured_offers_in_report(monkeypatch):
    seen = []
    monkeypatch.setattr(analyzer, "run_llm", lambda model, text: (seen.append((model, text)), ('{"raport": []}', {}))[1])
    configuration.apply_overrides({("offers_in_report",): 12, ("min_offers_for_report",): 4})
    analyzer.analyze_offers([_offer(1)], {"stanowisko": "Dev"})
    assert "maksymalnie 12 najlepiej dopasowanych" in seen[0][1]
    assert "wybierz top 12." in seen[0][1]
    assert "mniej niż 4 sensownych ofert" in seen[0][1]


def test_bug6_report_checks_accepts_decimal_percentage_strings_and_rejects_nan():
    offer = _offer(1)
    good = {
        "raport": [
            {
                "miejsce": 1,
                "id": offer["link"],
                "firma": "ACME",
                "stanowisko": "Job 1",
                "szczegoly": {"link": offer["link"], "wynagrodzenie": "10 000 PLN"},
                "dopasowanie_procent": "85.5%",
                "zalety": [],
                "wady_ryzyka": [],
            }
        ]
    }
    assert report_checks.check_report(good, [offer]) == []

    bad = json.loads(json.dumps(good))
    bad["raport"][0]["dopasowanie_procent"] = "NaN%"
    problems = report_checks.check_report(bad, [offer])
    assert any("not a number from 0 to 100" in p for p in problems)


def test_bug7_schema_cache_preserves_numeric_zero_and_writes_atomically(tmp_path, monkeypatch):
    assert schema_cache.column_values({"exp_years": 0, "remote": False}, "exp_years") == ["0"]
    assert schema_cache.column_values({"exp_years": 0.0}, "exp_years") == ["0.0"]
    assert schema_cache.column_values({"remote": False}, "remote") == []

    cache_path = tmp_path / "schema_cache.json"
    monkeypatch.setattr(schema_cache, "SCHEMA_CACHE_FILE", cache_path)
    schema_cache.save_cache({"justjoin.it": {"ok": True}})
    assert json.loads(cache_path.read_text(encoding="utf-8")) == {"justjoin.it": {"ok": True}}
    assert list(tmp_path.glob(".schema_cache_*.tmp")) == []


def test_bug8_record_about_normalizes_urls_and_handles_empty_title():
    records = [
        {"url": "https://bulldogjob.pl/offer/Wroc%C5%82aw/", "description": "Matched!"},
        {"url": "https://bulldogjob.pl/other", "description": "Other"},
    ]
    offer = {"link": "https://bulldogjob.pl/offer/Wrocław", "stanowisko": "Python Dev"}
    assert web_scrapper.record_about(records, offer)["description"] == "Matched!"

    # Empty title should NOT accidentally match unrelated records via `"" in value`
    unrelated = [{"url": "https://bulldogjob.pl/other", "title": "Java Dev"}]
    assert web_scrapper.record_about(unrelated, {"link": "https://bulldogjob.pl/x", "stanowisko": ""}) is None


def test_bug9_listing_finder_and_host_ignore_malformed_links():
    assert configuration.host(None) == ""
    assert configuration.host(123) == ""

    def fake_read(url):
        return [
            "broken-string",
            {"text": "missing url"},
            {"url": None, "text": "null url"},
            {"url": "https://jobs.pl/python", "text": "Python"},
        ]

    def fake_ask(site, profile, candidates):
        idx = next(i for i, (u, _, _) in enumerate(candidates, 1) if u == "https://jobs.pl/python")
        return [idx], [], [], "10 tokens"

    assert listing_finder.find_listings("jobs.pl", {}, read=fake_read, ask=fake_ask) == ["https://jobs.pl/python"]
