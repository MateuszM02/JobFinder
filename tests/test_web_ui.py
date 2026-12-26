"""HTTP API, TOML persistence, preset, and simulator tests for the stdlib localhost Web UI."""
import json
import tomllib

import cli
import pytest
import web_ui


@pytest.fixture
def isolated_data_root(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_FINDER_DATA_ROOT", str(tmp_path))
    return tmp_path


def _call(method: str, path: str, body=None):
    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    status, ctype, resp = web_ui.dispatch_request(method, path, raw)
    return status, ctype, resp.decode("utf-8")


def test_homepage_and_health_return_200(isolated_data_root):
    status, ctype, html = _call("GET", "/")
    assert status == 200 and "text/html" in ctype
    assert "JobFinder Config &amp; Filter Studio" in html
    assert "Preference" in html and "Mandatory" in html

    h_status, _, h_body = _call("GET", "/api/health")
    assert h_status == 200 and json.loads(h_body) == {"ok": True}


def test_get_and_put_config_persists_all_toml_files_and_2mode_criteria(isolated_data_root):
    status, _, body = _call("GET", "/api/config")
    assert status == 200
    bundle = json.loads(body)
    assert bundle["settings"]["offers_to_scrape"] == 1000
    assert bundle["websites"] == ["bulldogjob.pl", "justjoin.it"]
    assert bundle["profile"]["stanowisko"] == "Junior Python Developer"
    assert bundle["profile"]["criteria"]["wynagrodzenie"]["mode"] == "preference"

    # Modify settings, websites, profile, 2-mode criteria, and advanced search filters
    bundle["settings"]["offers_to_scrape"] = 350
    bundle["settings"]["offers_in_report"] = 8
    bundle["settings"]["min_offers_for_report"] = 3
    bundle["settings"]["llm"]["analysis_model"] = "sonnet"
    bundle["websites"] = ["bulldogjob.pl", "justjoin.it", "nofluffjobs.com"]
    bundle["profile"]["stanowisko"] = "Junior AI Engineer"
    bundle["profile"]["technologie"] = ["Python", "PyTorch", "SQL"]
    bundle["profile"]["criteria"]["wynagrodzenie"] = {"mode": "mandatory", "weight": 30}
    bundle["profile"]["criteria"]["tryb_pracy"] = {"mode": "mandatory", "weight": 20}
    bundle["profile"]["criteria"]["technologie"] = {"mode": "mandatory", "weight": 25, "match_mode": "min", "min_match": 2}
    bundle["profile"]["search_filters"]["excluded_keywords"] = ["PHP", "COBOL"]
    bundle["profile"]["search_filters"]["min_salary_pln"] = 9000

    put_status, _, put_body = _call("PUT", "/api/config", body={
        "settings": bundle["settings"],
        "websites": bundle["websites"],
        "profile": bundle["profile"],
    })
    assert put_status == 200, put_body

    # Verify disk TOML files parse cleanly and match saved values
    saved_settings = tomllib.loads((isolated_data_root / "YourData" / "settings.toml").read_text(encoding="utf-8"))
    saved_websites = tomllib.loads((isolated_data_root / "YourData" / "websites.toml").read_text(encoding="utf-8"))
    saved_profile = tomllib.loads((isolated_data_root / "YourData" / "user_profile.toml").read_text(encoding="utf-8"))

    assert saved_settings["offers_to_scrape"] == 350 and saved_settings["llm"]["analysis_model"] == "sonnet"
    assert saved_websites["websites"] == ["bulldogjob.pl", "justjoin.it", "nofluffjobs.com"]
    assert saved_profile["stanowisko"] == "Junior AI Engineer"
    assert saved_profile["criteria"]["wynagrodzenie"]["mode"] == "mandatory"
    assert saved_profile["criteria"]["wynagrodzenie"]["weight"] == 30
    assert saved_profile["criteria"]["technologie"]["match_mode"] == "min"
    assert saved_profile["criteria"]["technologie"]["min_match"] == 2
    assert saved_profile["search_filters"]["excluded_keywords"] == ["PHP", "COBOL"]
    assert saved_profile["search_filters"]["min_salary_pln"] == 9000

    # Reload via GET /api/config reflects exact saved values
    reload_status, _, reload_body = _call("GET", "/api/config")
    assert reload_status == 200
    reloaded = json.loads(reload_body)
    assert reloaded["settings"]["offers_to_scrape"] == 350
    assert reloaded["profile"]["criteria"]["wynagrodzenie"]["mode"] == "mandatory"


def test_invalid_config_returns_400_without_corrupting_disk(isolated_data_root):
    _, _, body = _call("GET", "/api/config")
    bundle = json.loads(body)
    before_toml = (isolated_data_root / "YourData" / "settings.toml").read_text(encoding="utf-8")

    bundle["settings"]["min_offers_for_report"] = 999  # invalid: > offers_in_report
    bundle["profile"]["criteria"]["wynagrodzenie"]["mode"] = "invalid_mode"
    status, _, err_body = _call("PUT", "/api/config", body={
        "settings": bundle["settings"],
        "websites": bundle["websites"],
        "profile": bundle["profile"],
    })
    assert status == 400
    errors = json.loads(err_body)["errors"]
    assert any("min_offers_for_report" in e for e in errors)
    assert any("mode must be 'preference' or 'mandatory'" in e for e in errors)
    assert (isolated_data_root / "YourData" / "settings.toml").read_text(encoding="utf-8") == before_toml


def test_preview_endpoint_simulates_mandatory_rejections_and_savings(isolated_data_root):
    _, _, body = _call("GET", "/api/config")
    profile = json.loads(body)["profile"]
    profile["criteria"]["stanowisko"]["mode"] = "mandatory"
    profile["criteria"]["technologie"]["mode"] = "mandatory"
    profile["criteria"]["tryb_pracy"]["mode"] = "mandatory"

    status, _, preview_body = _call("POST", "/api/preview", body={"profile": profile})
    assert status == 200
    data = json.loads(preview_body)
    assert data["savings"]["total_offers"] == 37
    assert data["savings"]["mandatory_rejected"] == 29
    assert data["savings"]["sent_to_llm"] == 8
    assert len(data["items"]) == 37


def test_presets_and_reports_endpoints_and_traversal_guard(isolated_data_root):
    # Save custom preset
    st, _, body = _call("POST", "/api/presets", body={
        "name": "My Nightly Filter",
        "criteria": {"wynagrodzenie": {"mode": "mandatory", "weight": 30}},
        "search_filters": {"excluded_keywords": ["PHP"]},
    })
    assert st == 200 and "My Nightly Filter" in json.loads(body)["presets"]

    # Cannot delete built-in preset
    st_bi, _, _ = _call("DELETE", "/api/presets/Balanced%20(Preference%20Scoring)")
    assert st_bi == 400

    # Delete custom preset
    st_del, _, body_del = _call("DELETE", "/api/presets/My%20Nightly%20Filter")
    assert st_del == 200 and "My Nightly Filter" not in json.loads(body_del)["presets"]

    # Reports endpoint & path traversal protection
    reports_dir = isolated_data_root / "FoundJobs"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "best_offers_test.txt").write_text("[1]\n- Firma: Odra\n", encoding="utf-8")
    r_st, _, r_txt = _call("GET", "/api/reports/best_offers_test.txt")
    assert r_st == 200 and "Firma: Odra" in r_txt

    trav_st, _, _ = _call("GET", "/api/reports/..%2FYourData%2Fsettings.toml")
    assert trav_st == 404


def test_cli_bare_and_web_flags_invoke_web_ui(monkeypatch):
    calls = []
    monkeypatch.setattr(web_ui, "serve", lambda host, port, open_browser: (calls.append((host, port, open_browser)), 0)[1])
    assert cli.main([]) == 0
    assert cli.main(["--port", "9000", "--no-browser"]) == 0
    assert cli.main(["--web", "--port", "9001", "--no-browser"]) == 0
    assert cli.main(["web", "--port", "9002", "--no-browser"]) == 0
    assert calls == [
        ("127.0.0.1", 8765, True),
        ("127.0.0.1", 9000, False),
        ("127.0.0.1", 9001, False),
        ("127.0.0.1", 9002, False),
    ]


def test_verifier_edge_cases_null_byte_report_and_quadruple_quotes_in_preferences(isolated_data_root):
    # Null byte in report name returns 404 cleanly (never raises ValueError)
    st, _, _ = _call("GET", "/api/reports/foo%00bar.txt")
    assert st == 404

    # Multiline preferencje containing 4+ consecutive double quotes round-trips through TOML cleanly
    _, _, body = _call("GET", "/api/config")
    bundle = json.loads(body)
    tricky = 'Line 1\nQuotes """" here and trailing"'
    bundle["profile"]["preferencje"] = tricky
    put_st, _, put_body = _call("PUT", "/api/config", body={
        "settings": bundle["settings"],
        "websites": bundle["websites"],
        "profile": bundle["profile"],
    })
    assert put_st == 200, put_body
    _, _, reloaded = _call("GET", "/api/config")
    assert json.loads(reloaded)["profile"]["preferencje"] == tricky


def test_profiles_can_be_created_opened_shown_and_saved_separately(isolated_data_root):
    status, _, body = _call("POST", "/api/profiles", {"name": "cpp", "copy_from": ""})
    assert status == 200 and json.loads(body)["profiles"] == ["", "cpp"]
    assert _call("POST", "/api/profiles", {"name": "cpp"})[0] == 400                 # already there
    assert _call("POST", "/api/profiles", {"name": "../evil"})[0] == 400             # not a file name
    assert _call("GET", "/api/config?profile=missing")[0] == 404

    bundle = json.loads(_call("GET", "/api/config?profile=cpp")[2])
    assert bundle["profile_name"] == "cpp" and bundle["profile_file"] == "user_profile_cpp.toml"
    assert 'stanowisko = "Junior Python Developer"' in bundle["profile_toml"]       # the file as on disk

    bundle["profile"]["stanowisko"] = "C++ Developer"
    payload = {k: bundle[k] for k in ("settings", "websites", "profile", "profile_name")}
    status, _, body = _call("PUT", "/api/config", payload)
    assert status == 200 and 'stanowisko = "C++ Developer"' in json.loads(body)["config"]["profile_toml"]
    yd = isolated_data_root / "YourData"
    assert tomllib.loads((yd / "user_profile_cpp.toml").read_text(encoding="utf-8"))["stanowisko"] == "C++ Developer"
    assert tomllib.loads((yd / "user_profile.toml").read_text(encoding="utf-8"))["stanowisko"] == "Junior Python Developer"
    assert _call("PUT", "/api/config", dict(payload, profile_name="missing"))[0] == 400


def test_web_ui_search_artifact_rows_wrap_for_small_monitors(isolated_data_root):
    status, _, html = _call("GET", "/")
    assert status == 200
    assert 'class="artifact-stack"' in html
    assert 'id="search-report-row"' in html
    assert 'id="search-list-row"' in html
    assert 'id="btn-view-list"' in html and 'id="btn-download-list"' in html
    assert 'id="btn-download-selected-report"' in html
    assert "overflow-wrap: anywhere" in html
    assert "flex-wrap: wrap" in html
    assert "prefers-color-scheme: dark" in html
