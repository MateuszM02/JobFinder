"""Regression tests added during JobFinder upgrade loop v2 (Waves 1–4)."""
from __future__ import annotations

import json
import sqlite3
import sys
import time

import config_store
import criteria_parsers
import evaluated_cache
import search_runner
import updater
import web_ui


def test_w1_salary_k_range_parses_both_bounds():
    assert criteria_parsers.parse_salary_pln_range("15-20k PLN") == (15000.0, 20000.0)
    assert criteria_parsers.parse_salary_pln_range("12,5–18k zł") == (12500.0, 18000.0)
    assert criteria_parsers.parse_salary_pln_range("10 do 15k PLN") == (10000.0, 15000.0)
    assert criteria_parsers.parse_salary_pln_range("20k PLN") == (20000.0, 20000.0)


def test_w1_profile_name_rejects_leading_dash():
    assert config_store.profile_path("--help") is None
    assert config_store.profile_path("-cli") is None
    assert config_store.profile_path("backend-2") is not None


def test_w1_save_preset_refuses_to_wipe_corrupt_file(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_FINDER_DATA_ROOT", str(tmp_path))
    data_dir = tmp_path / "YourData"
    data_dir.mkdir()
    pfile = data_dir / "presets.json"
    pfile.write_text("{corrupt json", encoding="utf-8")
    errors = config_store.save_preset("MyPreset", {"description": "test"})
    assert errors and "could not read" in errors[0]
    assert pfile.read_text(encoding="utf-8") == "{corrupt json"


def test_w1_evaluated_cache_conflict_sidecar_and_monotonic_ts(tmp_path):
    db = tmp_path / "evaluated_offers.db"
    now = time.time()
    offer = {"firma": "Acme", "stanowisko": "Python Dev", "link": "https://example.com/1"}
    evaluated_cache.record_evaluated_offers([offer], cache_path=db, now=now)
    # Older timestamp must not roll evaluated_at backwards.
    evaluated_cache.record_evaluated_offers([offer], cache_path=db, now=now - 86400 * 10)
    conn = sqlite3.connect(db)
    ts = conn.execute("SELECT evaluated_at FROM evaluated_offers").fetchone()[0]
    conn.close()
    assert abs(ts - now) < 1.0

    # Sidecar named like a conflict-wal must be ignored, while genuine conflict merges.
    conflict = tmp_path / "evaluated_offers.db.conflict1"
    c_conn = sqlite3.connect(conflict)
    c_conn.executescript(evaluated_cache._SCHEMA_SQL)
    c_conn.execute(
        "INSERT INTO evaluated_offers VALUES (?, ?, ?, ?, ?, ?)",
        (evaluated_cache.GLOBAL_SCOPE_KEY, "job:other", "Other", "Role", "https://example.com/2", now),
    )
    c_conn.commit()
    c_conn.close()
    wal_like = tmp_path / "evaluated_offers.db.conflict1-wal"
    wal_like.write_bytes(b"not a db")

    kept, skipped, _, active = evaluated_cache.filter_cached_offers([offer], cache_path=db, now=now)
    assert kept == [] and skipped == 1 and active == 2
    assert not conflict.exists()
    assert wal_like.exists()


def test_w1_evaluated_cache_transient_error_does_not_quarantine(tmp_path, monkeypatch):
    db = tmp_path / "evaluated_offers.db"
    evaluated_cache.record_evaluated_offers(
        [{"firma": "Acme", "stanowisko": "Dev", "link": "https://example.com/a"}],
        cache_path=db,
    )
    err = sqlite3.OperationalError("database is locked")
    assert not evaluated_cache._is_corruption_error(err)
    assert evaluated_cache._is_corruption_error(sqlite3.DatabaseError("file is not a database"))


def test_w1_web_ui_requires_host_and_validates_preview_types():
    assert web_ui._validate_local_request("GET", {})[0] == 403
    assert web_ui._validate_local_request("GET", {"Host": ""})[0] == 403
    status, _, raw = web_ui.dispatch_request("POST", "/api/preview", json.dumps({"profile": "bad"}).encode())
    assert status == 400 and b"profile must be an object" in raw
    status2, _, raw2 = web_ui.dispatch_request("POST", "/api/preview", json.dumps({"offers": [123]}).encode())
    assert status2 == 400 and b"offers must be a list of objects" in raw2


def test_w1_search_runner_ring_buffer_keeps_total_cursor():
    with search_runner._lock:
        search_runner._run.update(lines=[], total_lines=0)
        for i in range(search_runner.MAX_LINES + 25):
            search_runner._add("INFO", f"line {i}")
    snap = search_runner.status(search_runner.MAX_LINES + 20)
    assert snap["next"] == search_runner.MAX_LINES + 25
    assert [row["text"] for row in snap["lines"]] == [f"line {i}" for i in range(search_runner.MAX_LINES + 20, search_runner.MAX_LINES + 25)]


def test_w1_updater_windows_defers_installed_json_write(tmp_path, monkeypatch):
    (tmp_path / "install.ps1").write_text("# noop", encoding="utf-8")
    writes = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(updater.subprocess, "Popen", lambda *a, **kw: None)
    monkeypatch.setattr(updater, "write_installed_version_info", lambda r: writes.append(r))
    assert updater._apply_installer_and_record(tmp_path) == 0
    assert writes == []


def test_w2_schema_cache_concurrent_sites_do_not_clobber(tmp_path, monkeypatch):
    import threading

    import schema_cache

    cache_file = tmp_path / "schema_cache.json"
    monkeypatch.setattr(schema_cache, "SCHEMA_CACHE_FILE", cache_file)
    schema_cache._CACHE_MEM["key"] = None
    schema_cache._CACHE_MEM["data"] = {}
    barrier = threading.Barrier(2, timeout=5)

    def fake_ask(kind, records):
        barrier.wait()  # proves both sites call ask() concurrently without global CACHE_LOCK deadlock
        col = next(k for k in records[0] if k != "url")
        return {"stanowisko": [col], "firma": [], "technologie": [], "wynagrodzenie": [], "lokalizacja": [], "tryb_pracy": [], "poziom": [], "link": []}, "10 tokens"

    errs = []

    def run_site(url, col):
        try:
            schema_cache.field_columns(url, "listing", [{"url": url, col: "Dev"}], ask=fake_ask)
        except Exception as exc:  # noqa: BLE001 - capture thread error for assertion
            errs.append(exc)

    t1 = threading.Thread(target=run_site, args=("https://site-a.example/jobs", "title_a"))
    t2 = threading.Thread(target=run_site, args=("https://site-b.example/jobs", "title_b"))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)
    assert not errs
    saved = json.loads(cache_file.read_text(encoding="utf-8"))
    assert "site-a.example" in saved and "site-b.example" in saved


def test_w2_listing_finder_cap_tracking_and_anchor_truncation():
    import listing_finder

    assert listing_finder.MAX_LINKS == 250
    clean = listing_finder._strip_tracking_params(
        "https://board.pl/jobs?role=ai&utm_source=x&fbclid=123&ref=abc"
    )
    assert clean == "https://board.pl/jobs?role=ai"
    long_text = "A" * 120
    formatted = listing_finder._format_links_for_prompt(
        [("https://board.pl/j?utm_medium=email", long_text, False)]
    )
    assert "utm_medium" not in formatted
    assert formatted.endswith("… | not read")


def test_w2_preselection_round_robin_batches():
    import preselection

    items = [{"id": i} for i in range(10)]
    batches = preselection._split_batches(items, 4)
    assert [len(b) for b in batches] == [4, 3, 3]
    # Top 3 items land in different batches instead of all crowding batch 0.
    assert [b[0]["id"] for b in batches] == [0, 1, 2]


def test_w2_cost_optimizer_whitespace_and_allowlist():
    import cost_optimizer

    cleaned = cost_optimizer.clean_description("A\n \n \n\nB\t \n \nC")
    assert cleaned == "A\n\nB\n\nC"
    compact, mapping = cost_optimizer.prepare_analysis_payload([
        {"stanowisko": "Dev", "link": "https://x.pl/1", "internal_secret": "drop-me", "opis": "Hi"},
    ])
    assert "internal_secret" not in compact[0]
    assert compact[0]["id"] == 1 and compact[0]["opis"] == "Hi"
    assert mapping["1"]["link"] == "https://x.pl/1"


def test_w3_shell_scripts_and_completions_syntax_and_nounset():
    import shutil
    import subprocess
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    for script in ("install.sh", "uninstall.sh"):
        res = subprocess.run(["sh", "-n", str(repo / script)], capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"sh -n {script}: {res.stderr}"

    bash_comp = repo / "completions" / "job-finder.bash"
    if shutil.which("bash"):
        assert subprocess.run(["bash", "-n", str(bash_comp)], capture_output=True, check=False).returncode == 0
        # Invoke under set -u with sparse COMP_WORDS (simulates Tab on empty/first arg).
        res = subprocess.run(
            ["bash", "-c", f'set -u; source "{bash_comp}"; COMP_WORDS=(job-finder ""); COMP_CWORD=1; _job_finder_completions; echo "${{COMPREPLY[*]}}"'],
            capture_output=True, text=True, check=False,
        )
        assert res.returncode == 0 and "config" in res.stdout and "doctor" in res.stdout

    zsh_comp = repo / "completions" / "_job-finder"
    if shutil.which("zsh"):
        assert subprocess.run(["zsh", "-n", str(zsh_comp)], capture_output=True, check=False).returncode == 0
        res = subprocess.run(
            ["zsh", "-fc", f'setopt nounset; _describe() {{ print -r -- "$@"; }}; words=(job-finder ""); CURRENT=2; source "{zsh_comp}"'],
            capture_output=True, text=True, check=False,
        )
        assert res.returncode == 0 and "commands" in res.stdout


def test_w3_uninstall_sh_preserves_symlink_zshrc_and_state_dir_isolation(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    real_rc = tmp_path / "real_zshrc"
    real_rc.write_text(
        "# keep top\n# >>> job-finder completion >>>\nfpath=(x $fpath)\n# <<< job-finder completion <<<\n# keep bottom\n",
        encoding="utf-8",
    )
    zshrc = fake_home / ".zshrc"
    zshrc.symlink_to(real_rc)

    custom_state = tmp_path / "custom-state"
    custom_state.mkdir()
    default_state = fake_home / "Library" / "Application Support" / "job-finder"
    default_state.mkdir(parents=True)
    linux_state = fake_home / ".local" / "share" / "job-finder"
    linux_state.mkdir(parents=True)

    sandbox_repo = tmp_path / "repo"
    (sandbox_repo / "src").mkdir(parents=True)
    shutil.copy2(repo / "uninstall.sh", sandbox_repo / "uninstall.sh")

    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(fake_home),
        "JOB_FINDER_STATE_DIR": str(custom_state),
        "XDG_DATA_HOME": str(fake_home / ".local" / "share"),
    }
    res = subprocess.run(
        ["sh", str(sandbox_repo / "uninstall.sh")],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert res.returncode == 0
    assert zshrc.is_symlink()
    rc_text = real_rc.read_text(encoding="utf-8")
    assert "# keep top" in rc_text and "# keep bottom" in rc_text and "job-finder completion" not in rc_text
    assert not custom_state.exists()
    assert default_state.exists() and linux_state.exists()


def test_w3_powershell_scripts_static_safety():
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    install_ps1 = (repo / "install.ps1").read_text(encoding="utf-8")
    uninstall_ps1 = (repo / "uninstall.ps1").read_text(encoding="utf-8")
    completer_ps1 = (repo / "completions" / "job-finder-completer.ps1").read_text(encoding="utf-8")

    assert "Set-Content" not in install_ps1 or "-Encoding UTF8" not in install_ps1
    assert "Set-Content" not in uninstall_ps1 or "-Encoding UTF8" not in uninstall_ps1
    assert "UTF8Encoding $false" in install_ps1 and "UTF8Encoding $false" in uninstall_ps1
    assert "$null -eq $existingProf" in install_ps1
    assert "Replace(\"'\", \"''\")" in install_ps1
    assert "job-finder-web.exe" in uninstall_ps1
    assert "$isNewArg" in completer_ps1 and "$tokens[$tokens.Count - 1]" in completer_ps1


def test_w4_settings_spec_migration_validation_and_keys_parity():
    import config_cli
    import settings_spec

    legacy = {"claude": {"preselection_model": "fast", "analysis_model": "strong"}}
    settings_spec.migrate_legacy_llm(legacy)
    assert "claude" not in legacy and legacy["llm"]["preselection_model"] == "fast"
    errs = settings_spec.validate_settings_dict({"offers_to_scrape": 50, "offers_in_report": 60, "min_offers_for_report": 5, "max_pages_per_board": 10, "llm": {"preselection_model": "fast", "analysis_model": "strong"}})
    assert any("offers_in_report" in e for e in errs)
    for setting in settings_spec.SETTINGS_SPEC:
        assert setting.name in config_cli._SETTINGS_KEYS
    assert "offer_cache_dir" in config_cli._SETTINGS_KEYS


def test_w4_web_ui_aria_nan_guard_and_error_handling():
    from pathlib import Path

    html = (Path(__file__).resolve().parent.parent / "src" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'role="status" aria-live="polite"' in html
    assert 'role="tab"' in html and 'aria-selected=' in html and 'role="tabpanel"' in html
    assert "focus-visible" in html
    assert "function apiJson(" in html
    assert "Number.isFinite(" in html
    assert "searchPollFailures" in html
