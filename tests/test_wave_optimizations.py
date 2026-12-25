"""Regression tests covering Waves 1-4 optimization fixes."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

import config_store
import configuration
import cost_optimizer
import doctor
import listing_finder
import updater
import web_ui
from WebScrappers import web_scrapper


def _offer(company: str, title: str, url: str) -> dict:
    return {
        "id": url,
        "link": url,
        "firma": company,
        "stanowisko": title,
        "technologie": ["Python"],
        "wynagrodzenie": "12000 PLN",
        "lokalizacja": "Wrocław",
        "tryb_pracy": "Zdalnie",
    }


def test_wave1_dedup_preserves_cpp_csharp_and_c():
    offers = [
        _offer("Acme", "C++ Developer", "https://justjoin.it/1"),
        _offer("Acme", "C# Developer", "https://justjoin.it/2"),
        _offer("Acme", "C Developer", "https://justjoin.it/3"),
        _offer("ACME", "C++ Developer!", "https://bulldogjob.pl/copy"),
    ]
    deduped, dropped = cost_optimizer.deduplicate_offers(offers)
    assert dropped == 1
    assert sorted(o["stanowisko"] for o in deduped) == ["C Developer", "C# Developer", "C++ Developer"]


def test_wave1_doctor_reads_settings_cache_dir_even_when_profile_invalid(tmp_path, monkeypatch, capsys):
    yd = tmp_path / "YourData"
    yd.mkdir()
    custom_cache = tmp_path / "my_offer_cache"
    custom_cache.mkdir()
    (yd / "settings.toml").write_text(
        f'offers_to_scrape = 100\noffers_in_report = 10\nmin_offers_for_report = 2\n'
        f'max_pages_per_board = 5\noffer_cache_dir = "{custom_cache.as_posix()}"\n\n'
        f'[llm]\npreselection_model = "fast"\nanalysis_model = "strong"\n',
        encoding="utf-8",
    )
    (yd / "websites.toml").write_text('websites = ["justjoin.it"]\n', encoding="utf-8")
    (yd / "user_profile.toml").write_text("broken = [unclosed", encoding="utf-8")
    monkeypatch.setenv("JOB_FINDER_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("JOB_FINDER_OFFER_CACHE_DIR", raising=False)

    doctor.run_doctor()
    out = capsys.readouterr().out
    assert "FAIL" in out and "profile" in out
    assert str(custom_cache.resolve()) in out


def test_wave1_fetch_jobs_deduplicates_normalized_urls(monkeypatch, tmp_path):
    monkeypatch.setattr(configuration, "WEBSITES", ["a.pl", "b.pl"])
    monkeypatch.setattr(configuration, "OFFERS_MAX_COUNT", 10)
    monkeypatch.setattr(configuration, "BATCH", 1)
    monkeypatch.setattr(configuration, "YOUR_DATA_DIR", tmp_path)

    def fake_fetch(site, max_records, profile):
        if site == "a.pl":
            return [_offer("Acme", "Dev", "https://JustJoin.it/offer/1/")]
        return [_offer("Beta", "Other", "https://justjoin.it/offer/1")]

    offers = web_scrapper.fetch_jobs({}, fetch=fake_fetch)
    assert len(offers) == 1


def test_wave1_listing_finder_rejects_non_http_schemes():
    links = [
        {"url": "file://justjoin.it/etc/passwd", "text": "sneaky"},
        {"url": "javascript:alert(1)", "text": "xss"},
        {"url": "https://justjoin.it/job-offers/wroclaw", "text": "Wrocław"},
    ]
    kept = list(listing_finder.own_links(links, "justjoin.it"))
    assert kept == [("https://justjoin.it/job-offers/wroclaw", "Wrocław")]
    assert not listing_finder.lists_offers("file://justjoin.it/etc/passwd", "justjoin.it", set(), lambda u: links)
    with pytest.raises(listing_finder.ListingError, match="unsupported URL scheme"):
        listing_finder.read_links("file://justjoin.it/etc/passwd")


def test_wave1_web_ui_rejects_foreign_host_and_origin():
    assert web_ui._validate_local_request("GET", {"Host": "127.0.0.1:8765"}) is None
    assert web_ui._validate_local_request("POST", {"Host": "localhost:8765", "Origin": "http://localhost:8765", "Content-Type": "application/json"}, 12) is None
    assert web_ui._validate_local_request("GET", {"Host": "evil.example:8765"})[0] == 403
    assert web_ui._validate_local_request("POST", {"Host": "127.0.0.1:8765", "Origin": "https://evil.example"}, 12)[0] == 403
    assert web_ui._validate_local_request("PUT", {"Host": "127.0.0.1:8765", "Content-Type": "text/plain"}, 12)[0] == 415


def test_wave1_updater_escapes_single_quotes_in_powershell_path(tmp_path, monkeypatch):
    repo = tmp_path / "O'Brien JobFinder"
    repo.mkdir()
    (repo / "install.ps1").write_text("# noop", encoding="utf-8")
    monkeypatch.delenv("JOB_FINDER_TEST_INSTALLER", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    seen_cmd = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: seen_cmd.extend(cmd))
    assert updater._run_installer(repo) is True
    script = seen_cmd[seen_cmd.index("-Command") + 1]
    assert "O''Brien JobFinder" in script


def test_wave2_pipe_table_and_scaled_batches_reduce_tokens_and_calls(monkeypatch):
    import preselection

    sample = [
        _offer(f"Co{i}", f"Python Developer {i}", f"https://justjoin.it/{i}")
        for i in range(37)
    ]
    profile = {
        "stanowisko": "Python Dev",
        "criteria": {"wynagrodzenie": {"mode": "mandatory", "weight": 30}},
        "search_filters": {"excluded_keywords": ["PHP"]},
    }
    captured = []
    monkeypatch.setattr(preselection, "run_llm", lambda m, t: (captured.append(t), ("[1,2]", {}))[1])
    preselection.pick(sample, profile, "t")
    prompt = captured[0]
    offers_block = prompt.split("OFFERS:\n", 1)[1]
    assert '"stanowisko":' not in offers_block
    assert '"criteria":' not in prompt and '"search_filters":' not in prompt
    assert "1. Python Developer 0|" in offers_block

    # 1,000 offers with LIST_MAX_COUNT=100 -> 6 calls / 2 rounds (down from 11 calls / 4 rounds)
    batch_sizes = []
    monkeypatch.setattr(preselection, "LIST_MAX_COUNT", 100)

    def fake_tournament(m, t):
        import re as _re
        lim = int(_re.search(r"Pick at most (\d+) offers", t).group(1))
        rows = [ln for ln in t.split("OFFERS:\n", 1)[1].splitlines() if ln.strip()]
        batch_sizes.append((len(rows), lim))
        return json.dumps(list(range(1, min(lim, len(rows)) + 1))), {}

    monkeypatch.setattr(preselection, "run_llm", fake_tournament)
    preselection.preselect([_offer(f"C{i}", f"Role {i}", f"https://x/{i}") for i in range(1000)], profile)
    assert len(batch_sizes) == 6
    assert batch_sizes[-1] == (150, 100)

    # 201 offers rebalance to [101, 100] instead of [200, 1]
    assert [len(b) for b in preselection._split_batches(list(range(201)), 200)] == [101, 100]


def test_wave2_analyzer_hydrates_slim_ids_and_strips_rodo(monkeypatch):
    import analyzer
    import report_checks

    rodo = "\n\nKlauzula informacyjna RODO: Administratorem danych osobowych jest Example Sp. z o.o. " + ("x " * 300)
    offers = [{
        "id": "https://justjoin.it/o/1",
        "link": "https://justjoin.it/o/1",
        "firma": "Acme Sp. z o.o.",
        "stanowisko": "Python Engineer",
        "technologie": ["Python", "SQL"],
        "wynagrodzenie": "12000 - 15000 PLN",
        "lokalizacja": "Wrocław",
        "tryb_pracy": "Zdalnie",
        "opis": ("Great Python backend role building APIs. " * 25) + rodo,
    }]
    profile = {"stanowisko": "Python", "criteria": {"wynagrodzenie": {"mode": "mandatory"}}}
    seen = []

    def fake_llm(model, text):
        seen.append(text)
        reply = {
            "raport": [{
                "miejsce": 1,
                "id": 1,
                "streszczenie_opisu": "Backend Python APIs.",
                "dopasowanie_procent": 90,
                "dopasowanie_szczegoly": {"technologie": "ok"},
                "zalety": ["Python", "Remote"],
                "wady_ryzyka": ["None", "Check team"],
                "uwagi_koncowe": "Good fit.",
            }],
            "informacja_o_mniejszej_liczbie_ofert": "",
        }
        return json.dumps(reply), {}

    monkeypatch.setattr(analyzer, "run_llm", fake_llm)
    report, _ = analyzer.analyze_offers(offers, profile)
    assert "Klauzula informacyjna RODO" not in seen[0]
    assert "https://justjoin.it/o/1" not in seen[0]
    assert report_checks.check_report(report, offers) == []
    assert report["raport"][0]["firma"] == "Acme Sp. z o.o."
    assert report["raport"][0]["szczegoly"]["link"] == "https://justjoin.it/o/1"


def test_wave2_fetch_jobs_runs_concurrently_and_preserves_order(monkeypatch, tmp_path):
    import threading

    monkeypatch.setattr(configuration, "WEBSITES", ["first.pl", "second.pl", "third.pl"])
    monkeypatch.setattr(configuration, "OFFERS_MAX_COUNT", 30)
    monkeypatch.setattr(configuration, "BATCH", 1)
    monkeypatch.setattr(configuration, "YOUR_DATA_DIR", tmp_path)

    barrier = threading.Barrier(3, timeout=3.0)

    def parallel_fetch(site, max_records, profile):
        barrier.wait()  # proves all 3 run concurrently
        return [_offer(site, f"Role on {site}", f"https://{site}/1")]

    offers = web_scrapper.fetch_jobs({}, fetch=parallel_fetch)
    assert [o["firma"] for o in offers] == ["first.pl", "second.pl", "third.pl"]


def test_wave2_listing_finder_filters_non_listing_paths():
    links = [
        {"url": "https://jobs.pl/login", "text": "Login"},
        {"url": "https://jobs.pl/privacy", "text": "Privacy"},
        {"url": "https://jobs.pl/assets/logo.png", "text": "Logo"},
        {"url": "https://jobs.pl/offers/python", "text": "Python"},
    ]
    assert list(listing_finder.own_links(links, "jobs.pl")) == [("https://jobs.pl/offers/python", "Python")]


def test_wave3_collect_samples_and_compiled_profile_match_exact_results():
    import criteria_engine
    import llm
    import schema_cache

    records = [
        {"title": "Dev 1", "loc[0].city": "Wrocław", "loc[1].city": "Remote", "flag": True},
        {"title": "Dev 2", "loc[0].city": "Kraków", "flag": False},
        {"title": "Dev 3", "loc[0].city": "Gdańsk"},
        {"title": "Dev 4", "loc[0].city": "Poznań"},
    ]
    cols = schema_cache.columns_of(records)
    collected = schema_cache._collect_samples(records, cols, limit=2)
    for col in cols:
        assert collected[col] == schema_cache._samples(records, col, limit=2)

    profile = {
        "stanowisko": "Junior Python Developer",
        "technologie": ["Python", "SQL"],
        "wynagrodzenie": "9000 PLN",
        "lokalizacja": "Wrocław",
        "tryb_pracy": ["remote", "hybrid"],
        "criteria": {
            "wynagrodzenie": {"mode": "mandatory", "weight": 20},
            "technologie": {"mode": "preference", "weight": 30},
        },
        "search_filters": {"excluded_keywords": ["PHP"]},
    }
    test_offers = [
        _offer("A", "Junior Python Developer", "https://x/1"),
        {**_offer("B", "Senior PHP Developer", "https://x/2"), "technologie": ["PHP"], "wynagrodzenie": "5000 PLN"},
    ]
    rep = criteria_engine.filter_offers(test_offers, profile)
    for ev in rep.evaluations:
        single = criteria_engine.evaluate_offer(ev.offer, profile)
        assert ev.accepted == single.accepted
        assert ev.preference_points == single.preference_points
        assert ev.rejection_reasons == single.rejection_reasons

    # Single-pass report reuse in estimate_pipeline_savings
    s_auto = cost_optimizer.estimate_pipeline_savings(test_offers, profile)
    s_reused = cost_optimizer.estimate_pipeline_savings(test_offers, profile, report=rep)
    assert s_auto == s_reused

    # extract_json handles large prefixed chatter cleanly
    chatter = ("x {bad " * 500) + ("y" * 50_000) + ' {"ok": 42}'
    assert llm.extract_json(chatter) == {"ok": 42}


def test_verifier_fixes_search_filters_cache_snapshot_and_local_host_edge_cases(tmp_path, monkeypatch):
    import criteria_engine
    import schema_cache

    # 1. Preference search_filters values remain visible to LLMs via describe_criteria_for_llm
    profile = {
        "stanowisko": "Python Dev",
        "search_filters": {
            "contract_types": ["b2b"],
            "required_keywords": ["FastAPI"],
            "min_salary_pln": 12000,
        },
        "criteria": {
            "wynagrodzenie": {"mode": "preference", "weight": 20},
            "contract_types": {"mode": "preference", "weight": 10},
        },
    }
    policy = criteria_engine.describe_criteria_for_llm(profile)
    assert "contract_types=b2b" in policy
    assert "required_keywords=FastAPI" in policy
    assert "min_salary_pln=12000" in policy

    # 2. load_cache returns an isolated copy so concurrent callers cannot mutate _CACHE_MEM["data"]
    cache_path = tmp_path / "schema_cache.json"
    monkeypatch.setattr(schema_cache, "SCHEMA_CACHE_FILE", cache_path)
    schema_cache.save_cache({"site.pl": {"listings": []}})
    c1 = schema_cache.load_cache()
    c1["site.pl"]["mutated"] = True
    c2 = schema_cache.load_cache()
    assert "mutated" not in c2["site.pl"]

    # 3. _validate_local_request catches malformed Host, empty hostname, and missing Content-Type
    assert web_ui._validate_local_request("GET", {"Host": "[invalid"})[0] == 400
    assert web_ui._validate_local_request("GET", {"Host": ":8765"})[0] == 403
    assert web_ui._validate_local_request("POST", {"Host": "127.0.0.1:8765"}, 12)[0] == 415



