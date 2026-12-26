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
