"""Tests for JobFinder's `doctor`, `config`, `version`, CHANGELOG release notes, and completions."""
import json
from pathlib import Path
import shutil

import pytest

import cli
import config_cli
import config_store
import doctor
import updater


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Redirect YourData/, FoundJobs/, and installed.json state dir to tmp_path."""
    data_root = tmp_path / "workspace"
    shutil.copytree(config_store.project_dir() / "YourData.example", data_root / "YourData")
    state_dir = tmp_path / "state"
    monkeypatch.setenv("JOB_FINDER_DATA_ROOT", str(data_root))
    monkeypatch.setenv("JOB_FINDER_STATE_DIR", str(state_dir))
    return data_root, state_dir


def test_parse_release_notes_from_changelog(tmp_path):
    cl = tmp_path / "CHANGELOG.md"
    cl.write_text(
        "# Changelog\n\n## 0.3.0\n- Third feature\n\n## 0.2.0\n- Second feature\n- Another fix\n\n## 0.1.0\n- First\n",
        encoding="utf-8",
    )
    assert updater.parse_release_notes(cl, "", "0.2.0") == ["Second feature", "Another fix"]
    assert updater.parse_release_notes(cl, "0.1.0", "0.3.0") == ["Third feature", "Second feature", "Another fix"]
    assert updater.parse_release_notes(cl, "0.2.0", "0.3.0") == ["Third feature"]


def test_version_command_and_mismatch_detection(isolated_env, monkeypatch, capsys):
    _, state_dir = isolated_env
    # Write matching installed metadata
    written = updater.write_installed_version_info(updater.PROJECT_DIR)
    assert (state_dir / "installed.json").is_file()
    assert cli.main(["version"]) == 0
    out = capsys.readouterr().out
    assert written["version"] in out
    assert "[up to date]" in out

    # Corrupt installed commit -> mismatch reported cleanly
    bad = dict(written, commit="0000000")
    (state_dir / "installed.json").write_text(json.dumps(bad), encoding="utf-8")
    assert cli.main(["version"]) == 0
    cap = capsys.readouterr()
    assert "[MISMATCH]" in cap.out
    assert "[WARNING]" in cap.err


def test_doctor_reports_ok_and_detects_missing_deps(isolated_env, monkeypatch, capsys):
    data_root, _ = isolated_env
    updater.write_installed_version_info(updater.PROJECT_DIR)
    monkeypatch.setattr(doctor, "_completion_status", lambda: ("OK", "configured (test)"))
    monkeypatch.setattr(
        doctor.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in ("uv", "intelligent-web-scraper") else None,
    )
    monkeypatch.setattr(
        doctor,
        "_run_probe",
        lambda cmd, timeout=15: (True, "ready v0.25.0"),
    )

    rc = cli.main(["doctor"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "[OK]   version" in out
    assert "[OK]   python" in out
    assert "[OK]   scraper" in out
    assert "[OK]   ai" in out
    assert "[OK]   settings" in out
    assert "[OK]   websites" in out
    assert "[OK]   profile" in out
    assert "0 failure(s)" in out

    # Missing scraper & broken settings.toml must fail without tracebacks
    (data_root / "YourData" / "settings.toml").write_text("offers_to_scrape = 'bad'\n", encoding="utf-8")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
    rc2 = cli.main(["doctor"])
    out2 = capsys.readouterr().out
    assert rc2 == 1
    assert "[FAIL] scraper" in out2
    assert "[FAIL] settings" in out2


def test_doctor_surfaces_actual_ai_and_browser_warnings_not_version_line(isolated_env, monkeypatch, capsys):
    updater.write_installed_version_info(updater.PROJECT_DIR)
    monkeypatch.setattr(doctor, "_completion_status", lambda: ("OK", "configured (test)"))
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/usr/bin/{name}")

    def fake_probe(cmd, timeout=15):
        if "doctor" in cmd:
            return False, (
                "IntelligentWebScraper 0.25.0  |  Python 3.12.16  |  darwin\n"
                "[warn] AI: No AI chosen yet. Run: intelligent-web-scraper provider\n"
                "[warn] Browser tier: Chromium is missing. Run: intelligent-web-scraper setup\n"
                "[ok]   Version 0.25.0 is the newest (GitHub has 0.25.0).\n"
            )
        return True, "ok 1.0"

    monkeypatch.setattr(doctor, "_run_probe", fake_probe)
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "No AI chosen yet" in out
    assert "Version 0.25.0 is the newest" not in out
    assert "[WARN] browser" in out


def test_doctor_fails_ai_that_is_not_logged_in_even_when_the_scraper_doctor_exits_0(isolated_env, monkeypatch, capsys):
    monkeypatch.setattr(doctor, "_completion_status", lambda: ("OK", "configured (test)"))
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(doctor, "_run_probe", lambda cmd, timeout=15: (True, (
        "[warn] AI: Claude: Claude CLI is not logged in. Run: claude auth login\n[ok]   Browser tier: Chromium is installed\n")
        if "doctor" in cmd else "ok 1.0"))
    cli.main(["doctor"])
    ai_line = next(line for line in capsys.readouterr().out.splitlines() if " ai " in line)
    assert ai_line.startswith("[FAIL]") and ai_line.endswith("Claude: Claude CLI is not logged in. Run: claude auth login")


def test_config_cli_list_get_set_reset_roundtrip(isolated_env, capsys):
    data_root, _ = isolated_env

    # list marks nothing modified initially
    assert cli.main(["config"]) == 0
    list_out = capsys.readouterr().out
    assert "offers_to_scrape" in list_out
    assert "criteria.lokalizacja.mode" in list_out

    # get alias works
    assert config_cli.run_config("get", "preselection_model") == 0
    assert capsys.readouterr().out.strip() == "fast"

    # set settings, websites, search_filters, and criteria mode/weight
    assert cli.main(["config", "set", "offers_to_scrape", "250"]) == 0
    assert cli.main(["config", "set", "websites", "justjoin.it"]) == 0
    assert cli.main(["config", "set", "criteria.lokalizacja.mode", "mandatory"]) == 0
    assert cli.main(["config", "set", "search_filters.min_salary_pln", "12000"]) == 0
    assert cli.main(["config", "set", "search_filters.excluded_companies", "Foo, Bar"]) == 0
    capsys.readouterr()

    bundle = config_store.load_all_config()
    assert bundle["settings"]["offers_to_scrape"] == 250
    assert bundle["websites"] == ["justjoin.it"]
    assert bundle["profile"]["criteria"]["lokalizacja"]["mode"] == "mandatory"
    assert bundle["profile"]["search_filters"]["min_salary_pln"] == 12000
    assert bundle["profile"]["search_filters"]["excluded_companies"] == ["Foo", "Bar"]

    # list now marks overridden keys with '*'
    assert cli.main(["config", "list"]) == 0
    marked = capsys.readouterr().out
    assert "* offers_to_scrape" in marked
    assert "* websites" in marked

    # invalid cross-field update must fail cleanly without altering TOML
    assert cli.main(["config", "set", "offers_in_report", "999"]) == 1
    assert "can't be more than offers_to_scrape" in capsys.readouterr().err
    assert config_store.load_all_config()["settings"]["offers_in_report"] == 10

    # reset single key and reset all
    assert cli.main(["config", "reset", "offers_to_scrape"]) == 0
    capsys.readouterr()
    assert config_store.load_all_config()["settings"]["offers_to_scrape"] == 1000

    assert cli.main(["config", "reset", "all"]) == 0
    capsys.readouterr()
    reset_bundle = config_store.load_all_config()
    assert reset_bundle["websites"] == ["bulldogjob.pl", "justjoin.it"]
    assert reset_bundle["profile"]["criteria"]["lokalizacja"]["mode"] == "preference"


def test_completions_cover_all_commands():
    root = config_store.project_dir() / "completions"
    zsh_txt = (root / "_job-finder").read_text(encoding="utf-8")
    bash_txt = (root / "job-finder.bash").read_text(encoding="utf-8")
    ps1_txt = (root / "job-finder-completer.ps1").read_text(encoding="utf-8")
    for cmd in ("help", "version", "update", "doctor", "config", "web"):
        assert cmd in zsh_txt
        assert cmd in bash_txt
        assert cmd in ps1_txt


def test_completion_is_found_in_a_profile_outside_documents(tmp_path, monkeypatch):
    """Documents redirected to OneDrive: install.ps1 wrote the completion to $PROFILE there, doctor warned anyway."""
    profile = tmp_path / "OneDrive" / "Dokumenty" / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1"
    profile.parent.mkdir(parents=True)
    profile.write_text("if (Test-Path 'x') { . 'C:\\JobFinder\\completions\\job-finder-completer.ps1' }", encoding="utf-8")
    monkeypatch.setattr(doctor.sys, "platform", "win32")
    monkeypatch.setattr(doctor.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": f"{profile}\r\n"})())
    assert doctor._completion_status() == ("OK", f"PowerShell completion registered ({profile})")
