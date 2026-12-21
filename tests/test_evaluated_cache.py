"""Unit and sync tests for the 60-day SQLite evaluated-offer cache."""
import json
import sqlite3
from pathlib import Path

import evaluated_cache as ec


def _offer(company: str, title: str, url: str = "https://justjoin.it/offer/1") -> dict:
    return {
        "id": url,
        "link": url,
        "firma": company,
        "stanowisko": title,
        "technologie": ["Python"],
        "wynagrodzenie": "15000 PLN",
        "lokalizacja": "Wrocław",
        "tryb_pracy": "Zdalnie",
    }


def test_cross_board_key_matches_same_job_across_websites():
    o1 = _offer("Acme Sp. z o.o.", "Junior Python Developer!", "https://justjoin.it/job/123")
    o2 = _offer("acme sp z o o", "junior python developer", "https://bulldogjob.pl/companies/jobs/456")
    o3 = _offer("OtherCo", "Junior Python Developer", "https://nofluffjobs.com/pl/job/789")
    o_cpp = _offer("Acme", "C++ Developer", "https://justjoin.it/cpp")
    o_cs = _offer("Acme", "C# Developer", "https://justjoin.it/cs")

    assert ec.offer_cache_key(o1) == ec.offer_cache_key(o2)
    assert ec.offer_cache_key(o1) != ec.offer_cache_key(o3)
    assert ec.offer_cache_key(o_cpp) != ec.offer_cache_key(o_cs)


def test_url_fallback_key_used_only_when_company_or_title_missing():
    anon1 = _offer("", "Python Dev", "https://NoFluffJobs.com/job/abc/")
    anon2 = _offer("", "Python Dev", "https://nofluffjobs.com/job/abc")
    anon3 = _offer("", "Python Dev", "https://bulldogjob.pl/job/xyz")

    k1 = ec.offer_cache_key(anon1)
    assert k1.startswith("url:")
    assert k1 == ec.offer_cache_key(anon2)
    assert k1 != ec.offer_cache_key(anon3)


def test_60_day_ttl_records_skips_and_prunes_expired(tmp_path):
    db = tmp_path / "cache" / "evaluated_offers.db"
    profile = {"stanowisko": "Python Developer"}
    t0 = 1_700_000_000.0

    # Record 2 evaluated offers at t0
    saved = ec.record_evaluated_offers(
        [
            _offer("Acme", "Python Dev", "https://justjoin.it/1"),
            _offer("Beta", "Backend Engineer", "https://justjoin.it/2"),
        ],
        profile,
        profile_name="",
        cache_path=db,
        now=t0,
    )
    assert saved == 2
    assert not (tmp_path / "cache" / "evaluated_offers.db-wal").exists()

    # 30 days later: cross-board copy of Acme Python Dev is skipped; new Gamma stays
    t30 = t0 + 30 * 86400
    kept, skipped, expired, active = ec.filter_cached_offers(
        [
            _offer("ACME", "Python Dev", "https://bulldogjob.pl/offers/acme-py"),
            _offer("Gamma", "AI Engineer", "https://justjoin.it/3"),
        ],
        profile,
        profile_name="",
        cache_path=db,
        now=t30,
    )
    assert skipped == 1 and expired == 0 and active == 2
    assert [o["firma"] for o in kept] == ["Gamma"]

    # 61 days later: expired entries are deleted from SQLite during next run
    t61 = t0 + 61 * 86400
    kept2, skipped2, expired2, active2 = ec.filter_cached_offers(
        [_offer("Acme", "Python Dev", "https://bulldogjob.pl/offers/acme-py")],
        profile,
        profile_name="",
        cache_path=db,
        now=t61,
    )
    assert expired2 == 2 and skipped2 == 0 and active2 == 0
    assert len(kept2) == 1
    assert ec.cache_stats(cache_path=db, now=t61)["active"] == 0
    assert ec.cache_stats(cache_path=db, now=t61)["expired"] == 0


def test_evaluated_offer_not_re_evaluated_regardless_of_profile(tmp_path):
    db = tmp_path / "evaluated_offers.db"
    py_profile = {"stanowisko": "Python Developer"}
    cpp_profile = {"stanowisko": "C++ Developer"}
    offer = _offer("Acme", "Software Engineer", "https://justjoin.it/se-1")

    ec.record_evaluated_offers([offer], py_profile, profile_name="py", cache_path=db, now=1000.0)

    # Same offer is skipped even under a different profile or changed target role
    kept_cpp, skipped_cpp, _, _ = ec.filter_cached_offers([offer], cpp_profile, profile_name="cpp", cache_path=db, now=1001.0)
    assert skipped_cpp == 1 and kept_cpp == []

    # Matching canonical URL also catches minor company formatting differences across logs
    variant_company = _offer("Acme Sp. z o.o.", "Software Engineer", "https://justjoin.it/se-1/")
    kept_var, skipped_var, _, _ = ec.filter_cached_offers([variant_company], {"stanowisko": "AI"}, profile_name="ai", cache_path=db, now=1001.0)
    assert skipped_var == 1 and kept_var == []


def test_cache_dir_precedence_user_defined_backup321_and_fallback(tmp_path):
    home = tmp_path / "home"
    b321_cfg_dir = home / "Library" / "Application Support" / "backup321"
    b321_cfg_dir.mkdir(parents=True)
    sync_root = tmp_path / "cloud_backup321"
    (sync_root / "common").mkdir(parents=True)
    (b321_cfg_dir / "config.json").write_text(json.dumps({"localRoot": str(sync_root)}), encoding="utf-8")
    your_data = tmp_path / "repo" / "YourData"
    data_root = tmp_path / "repo"

    # 1. Explicit env wins over everything
    p_env, src_env = ec.resolve_cache_dir(
        "~/custom_cfg",
        home=home,
        env={"JOB_FINDER_OFFER_CACHE_DIR": str(tmp_path / "env_cache")},
        platform_name="darwin",
        your_data_dir=your_data,
        data_root=data_root,
    )
    assert src_env == "env" and p_env == (tmp_path / "env_cache").resolve()

    # 2. User-defined setting wins over backup321 & YourData
    p_cfg, src_cfg = ec.resolve_cache_dir(
        str(tmp_path / "user_dir"),
        home=home,
        env={},
        platform_name="darwin",
        your_data_dir=your_data,
        data_root=data_root,
    )
    assert src_cfg == "configured" and p_cfg == (tmp_path / "user_dir").resolve()

    # 3. backup321 common folder is auto-detected when no user override is set
    p_b321, src_b321 = ec.resolve_cache_dir(
        "",
        home=home,
        env={},
        platform_name="darwin",
        your_data_dir=your_data,
        data_root=data_root,
    )
    assert src_b321 == "backup321" and p_b321 == (sync_root / "common" / "projects" / "JobFinder" / "YourData").resolve()

    # 4. Fallback to YourData/ when backup321 common folder does not exist
    (sync_root / "common").rmdir()
    p_yd, src_yd = ec.resolve_cache_dir(
        "",
        home=home,
        env={},
        platform_name="darwin",
        your_data_dir=your_data,
        data_root=data_root,
    )
    assert src_yd == "YourData" and p_yd == your_data.resolve()


def test_reconciles_backup321_conflict_db_copies(tmp_path):
    db = tmp_path / "evaluated_offers.db"
    conflict = tmp_path / "evaluated_offers.db.conflict1"
    prof = {"stanowisko": "Python Dev"}

    ec.record_evaluated_offers([_offer("Acme", "Role A", "https://justjoin.it/a")], prof, profile_name="", cache_path=db, now=1000.0)
    ec.record_evaluated_offers([_offer("Beta", "Role B", "https://justjoin.it/b")], prof, profile_name="", cache_path=conflict, now=2000.0)

    kept, skipped, _, active = ec.filter_cached_offers(
        [
            _offer("Acme", "Role A", "https://justjoin.it/a"),
            _offer("Beta", "Role B", "https://justjoin.it/b"),
            _offer("Gamma", "Role C", "https://justjoin.it/c"),
        ],
        prof,
        profile_name="",
        cache_path=db,
        now=2100.0,
    )
    assert not conflict.exists()
    assert skipped == 2 and active == 2
    assert [o["firma"] for o in kept] == ["Gamma"]
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT COUNT(*) FROM evaluated_offers").fetchone()[0] == 2


def test_preselection_drops_cached_offers_after_filter_and_before_small_llm(monkeypatch, tmp_path, capsys):
    import preselection

    db = tmp_path / "isolated_cache" / "evaluated_offers.db"
    monkeypatch.setenv("JOB_FINDER_OFFER_CACHE_DIR", str(db.parent))
    profile = {
        "stanowisko": "Python Developer",
        "search_filters": {"excluded_keywords": ["java"]},
    }
    ec.record_evaluated_offers(
        [_offer("OldCo", "Python Developer", "https://justjoin.it/1")],
        profile,
        profile_name="",
        cache_path=db,
    )

    seen_by_llm = []

    def fake_run_llm(model, stdin_text):
        seen_by_llm.append(stdin_text)
        return "[1]", {}

    monkeypatch.setattr(preselection, "run_llm", fake_run_llm)

    offers = [
        {**_offer("JavaCo", "Java Developer", "https://justjoin.it/0"), "technologie": ["Java"]},
        _offer("OldCo", "Python Developer", "https://bulldogjob.pl/99"), # cross-board cached -> removed before small LLM
        _offer("NewCo", "Python Developer", "https://nofluffjobs.com/2"), # uncached -> reaches small LLM
    ]
    kept = preselection.preselect_offers(offers, profile)
    out = capsys.readouterr().out
    assert "Evaluated cache: skipped 1/2" in out
    assert len(seen_by_llm) == 1
    assert "OldCo" not in seen_by_llm[0]
    assert "JavaCo" not in seen_by_llm[0]
    assert "NewCo" in seen_by_llm[0]
    assert [o["firma"] for o in kept] == ["NewCo"]


def test_pipeline_records_only_on_valid_strong_analysis_and_skips_next_run(monkeypatch, tmp_path):
    import analyzer
    import cli
    import llm
    import main
    import preselection
    from WebScrappers import web_scrapper

    cache_dir = tmp_path / "cache_store"
    monkeypatch.setenv("JOB_FINDER_OFFER_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(llm, "ensure_ai_ready", lambda: None)
    monkeypatch.setattr("configuration.ANALYSIS_THRESHOLD", 1)

    batch1 = [
        _offer("Alpha", "Python Developer", "https://justjoin.it/a"),
        _offer("Beta", "Python Developer", "https://justjoin.it/b"),
    ]
    monkeypatch.setattr(web_scrapper, "fetch_jobs", lambda profile: batch1)
    monkeypatch.setattr(web_scrapper, "add_descriptions", lambda kept: [o.update(opis="Desc") or o for o in kept])

    preselect_inputs = []
    monkeypatch.setattr(
        preselection,
        "run_llm",
        lambda m, s: (preselect_inputs.append(s) or "[1, 2]", {}),
    )
    # 1) Failed/malformed analysis (report=None) must NOT cache anything
    monkeypatch.setattr(analyzer, "analyze_offers", lambda kept, prof: (None, "not json"))
    assert cli.main(["--cli", "--min-offers-for-report", "1"]) == 0
    assert ec.cache_stats(cache_path=cache_dir / ec.CACHE_FILENAME)["active"] == 0

    # 2) Successful strong analysis caches all evaluated offers
    monkeypatch.setattr(analyzer, "analyze_offers", lambda kept, prof: ({"raport": []}, '{"raport": []}'))
    assert cli.main(["--cli", "--min-offers-for-report", "1"]) == 0
    assert ec.cache_stats(cache_path=cache_dir / ec.CACHE_FILENAME)["active"] == 2

    # 3) Next run sees same jobs on another job board -> both removed before small LLM!
    preselect_inputs.clear()
    batch2 = [
        _offer("Alpha", "Python Developer", "https://bulldogjob.pl/copy-a"),
        _offer("Beta", "Python Developer", "https://nofluffjobs.com/copy-b"),
    ]
    monkeypatch.setattr(web_scrapper, "fetch_jobs", lambda profile: batch2)
    assert cli.main(["--cli", "--min-offers-for-report", "1"]) == 1  # preselection kept 0 (< min_offers_for_report)
    assert preselect_inputs == []  # 0 small LLM calls made!


def test_config_cli_web_ui_and_doctor_support_offer_cache_dir(monkeypatch, tmp_path, capsys):
    import cli
    import config_store
    import web_ui

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("JOB_FINDER_DATA_ROOT", str(tmp_path / "ws"))
    monkeypatch.delenv("JOB_FINDER_OFFER_CACHE_DIR", raising=False)
    config_store.ensure_your_data()

    custom = str(tmp_path / "my_offer_cache")
    assert cli.main(["config", "set", "offer_cache_dir", custom]) == 0
    capsys.readouterr()
    assert cli.main(["config", "get", "offer_cache_dir"]) == 0
    assert custom in capsys.readouterr().out

    st, _, raw = web_ui.dispatch_request("GET", "/api/config")
    assert st == 200
    payload = json.loads(raw)
    assert payload["settings"]["offer_cache_dir"] == custom
    assert Path(payload["offer_cache_info"]["path"]).parent == Path(custom).resolve()

    assert cli.main(["doctor"]) in (0, 1)
    assert "offer_cache" in capsys.readouterr().out

    assert cli.main(["config", "reset", "offer_cache_dir"]) == 0
    capsys.readouterr()
    st2, _, raw2 = web_ui.dispatch_request("GET", "/api/config")
    assert st2 == 200
    assert "offer_cache_dir" not in json.loads(raw2)["settings"]


def test_permission_denied_backup321_and_broken_settings_do_not_crash(monkeypatch, tmp_path, capsys):
    import cli

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("JOB_FINDER_DATA_ROOT", str(tmp_path / "ws_broken"))
    monkeypatch.delenv("JOB_FINDER_OFFER_CACHE_DIR", raising=False)
    (tmp_path / "ws_broken" / "YourData").mkdir(parents=True)
    (tmp_path / "ws_broken" / "YourData" / "settings.toml").write_text("bad = [", encoding="utf-8")

    # Simulate OSError when probing backup321 config dir -> falls back cleanly to YourData
    orig_is_file = Path.is_file

    def guarded_is_file(self):
        if "backup321" in str(self):
            raise PermissionError("blocked")
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", guarded_is_file)
    resolved, source = ec.resolve_cache_dir("", home=tmp_path / "home", env={}, your_data_dir=tmp_path / "ws_broken" / "YourData", data_root=tmp_path / "ws_broken")
    assert source == "YourData" and resolved == (tmp_path / "ws_broken" / "YourData").resolve()

    # Doctor must report [FAIL] cleanly rather than raising SystemExit from configuration import
    rc = cli.main(["doctor"])
    out = capsys.readouterr().out
    assert rc == 1 and "[FAIL] settings" in out and "offer_cache" in out


def test_seed_from_reports_and_daily_application_md_logs(tmp_path):
    report = tmp_path / "best_offers_1000_20_0_20261220_183943_ai.txt"
    report.write_text(
        "[1]\n- Firma: IN4GE sp. z o.o.\n- Stanowisko: Agentic AI Engineer\n\nSzczegóły:\n- Link: https://theprotocol.it/offer/1\n",
        encoding="utf-8",
    )
    md = tmp_path / "applications_2026-12-12.md"
    md.write_text(
        "| # | Company | Position | Offer |\n"
        "|---|---|---|---|\n"
        "| 1 | Addepto | AI Engineer (Python, GenAI), 100% remote | https://nofluffjobs.com/pl/job/1 (also on https://justjoin.it/job/2) |\n",
        encoding="utf-8",
    )
    db = tmp_path / "evaluated_offers.db"
    res = ec.seed_from_paths([report, md], cache_path=db)
    assert res["files_loaded"] == 2
    assert res["offers_recorded"] == 3  # 1 from txt + 2 URL rows from md

    # Check both cross-board job match and URL match filter out incoming offers on any profile
    kept, skipped, _, _ = ec.filter_cached_offers(
        [
            _offer("Addepto", "AI Engineer (Python, GenAI)", "https://bulldogjob.pl/copy"),
            _offer("IN4GE sp. z o.o.", "Agentic AI Engineer", "https://other.pl/copy"),
            _offer("FreshCo", "Python Dev", "https://justjoin.it/new"),
        ],
        {"stanowisko": "C++ Developer"},
        profile_name="cpp",
        cache_path=db,
        now=ec._timestamp_from_path(report) + 5 * 86400,
    )
    assert skipped == 2 and [o["firma"] for o in kept] == ["FreshCo"]

