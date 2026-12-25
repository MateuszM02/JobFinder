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
