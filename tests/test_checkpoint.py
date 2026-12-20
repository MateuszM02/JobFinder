"""Tests for immediate LLM error termination and temporary checkpoint saving, plus agy login readiness."""
import json
from pathlib import Path

import pytest

import analyzer
from checkpoint import CheckpointAbort
import cli
import configuration
import file_management
import llm
import main
import preselection
from WebScrappers import web_scrapper


def _offers(n, *, opis=""):
    out = []
    for i in range(n):
        item = {
            "id": f"https://board.pl/offer/{i}",
            "link": f"https://board.pl/offer/{i}",
            "firma": "Acme",
            "stanowisko": f"Python Dev {i}",
            "technologie": ["Python"],
            "wynagrodzenie": "12000 PLN",
            "lokalizacja": "Wrocław",
            "tryb_pracy": "Zdalnie",
        }
        if opis:
            item["opis"] = opis
        out.append(item)
    return out


def test_llm_error_in_step3_saves_checkpoint_and_stops_cleanly(monkeypatch, tmp_path, capsys):
    ckpt_dir = tmp_path / "ckpts"
    monkeypatch.setenv("JOB_FINDER_CHECKPOINT_DIR", str(ckpt_dir))
    monkeypatch.setattr(llm, "ensure_ai_ready", lambda: None)

    scraped = _offers(6)
    monkeypatch.setattr(web_scrapper, "fetch_jobs", lambda profile: scraped)

    def fail_preselect(offers, profile):
        raise llm.LLMError("Gemini API error 429: quota exceeded")

    monkeypatch.setattr(preselection, "preselect_offers", fail_preselect)
    called_after = []
    monkeypatch.setattr(web_scrapper, "add_descriptions", lambda o: called_after.append("step4"))
    monkeypatch.setattr(analyzer, "analyze_offers", lambda o, p: called_after.append("step5"))

    # CLI must return 1 cleanly without printing a traceback or continuing
    assert cli.main(["--cli"]) == 1
    assert called_after == []

    cap = capsys.readouterr()
    assert "Traceback" not in cap.err and "job-finder: bug" not in cap.err
    assert "[STOPPED] Search ended in step 3/6" in cap.err
    assert "quota exceeded" in cap.err
    assert "Saved search checkpoint" in cap.out

    saved_files = list(ckpt_dir.glob("jobfinder_checkpoint_*.json"))
    assert len(saved_files) == 1
    data = json.loads(saved_files[0].read_text(encoding="utf-8"))
    assert data["status"] == "stopped_on_llm_error"
    assert data["step"] == 3
    assert "quota exceeded" in data["error"]
    assert data["counts"]["found_offers"] == 6
    assert len(data["found_offers"]) == 6


def test_llm_error_in_step5_preserves_found_preselected_and_described_offers(monkeypatch, tmp_path):
    ckpt_dir = tmp_path / "ckpts"
    monkeypatch.setenv("JOB_FINDER_CHECKPOINT_DIR", str(ckpt_dir))
    monkeypatch.setattr(llm, "ensure_ai_ready", lambda: None)

    monkeypatch.setattr(web_scrapper, "fetch_jobs", lambda profile: _offers(10))
    monkeypatch.setattr(preselection, "preselect_offers", lambda offers, profile: offers[:5])

    def add_desc(kept):
        for o in kept:
            o["opis"] = "Full description for " + o["stanowisko"]
        return kept

    monkeypatch.setattr(web_scrapper, "add_descriptions", add_desc)
    monkeypatch.setattr(
        analyzer,
        "analyze_offers",
        lambda kept, profile: (_ for _ in ()).throw(llm.LLMError("Antigravity CLI failed (exit code 1): rate limit")),
    )

    with pytest.raises(CheckpointAbort) as exc_info:
        main.full_pipeline()

    data = json.loads(exc_info.value.checkpoint_path.read_text(encoding="utf-8"))
    assert data["step"] == 5
    assert data["counts"]["found_offers"] == 10
    assert data["counts"]["preselected_offers"] == 5
    assert data["counts"]["described_offers"] == 5
    assert data["described_offers"][0]["opis"].startswith("Full description for")


def test_llm_error_during_step2_or_step4_is_not_swallowed_by_scraper(monkeypatch, tmp_path):
    ckpt_dir = tmp_path / "ckpts"
    monkeypatch.setenv("JOB_FINDER_CHECKPOINT_DIR", str(ckpt_dir))
    monkeypatch.setattr(llm, "ensure_ai_ready", lambda: None)

    # Simulate 1st listing succeeding (giving 2 offers) and 2nd failing inside field_columns with LLMError
    calls = []

    def fake_scrape_offers(url, max_records):
        calls.append(url)
        if len(calls) == 1:
            return _offers(2)
        raise llm.LLMError("schema matching AI call failed")

    monkeypatch.setattr(web_scrapper, "scrape_offers", fake_scrape_offers)
    monkeypatch.setattr(configuration, "WEBSITES", ["site-a.pl"])
    monkeypatch.setattr(
        web_scrapper,
        "listings_for",
        lambda site, profile, fresh=False, avoid=(): (["https://site-a.pl/1", "https://site-a.pl/2"], False),
    )

    # Actually fetch_website defaults listings=listings_for at def time, so call with monkeypatched fetch_jobs helper:
    def fetch_via_scrape_listings(profile):
        return web_scrapper.fetch_website(
            "site-a.pl", 20, profile,
            listings=lambda site, prof, fresh=False, avoid=(): (["https://site-a.pl/1", "https://site-a.pl/2"], False),
        )

    monkeypatch.setattr(web_scrapper, "fetch_jobs", fetch_via_scrape_listings)
    with pytest.raises(CheckpointAbort) as exc_info:
        main.full_pipeline()

    data = json.loads(exc_info.value.checkpoint_path.read_text(encoding="utf-8"))
    assert data["step"] == 2
    assert "schema matching AI call failed" in data["error"]
    assert data["counts"]["found_offers"] == 2  # offers from first listing preserved!

    # Now test step 4: fetch_description must re-raise LLMError instead of printing [WARNING]
    monkeypatch.setattr(
        web_scrapper,
        "scrape",
        lambda *a, **kw: [{"url": "https://board.pl/offer/0", "description": "text"}],
    )
    monkeypatch.setattr(
        web_scrapper,
        "field_columns",
        lambda *a, **kw: (_ for _ in ()).throw(llm.LLMError("offer schema LLM failure")),
    )
    with pytest.raises(llm.LLMError, match="offer schema LLM failure"):
        web_scrapper.add_descriptions(_offers(2))


def test_ensure_ai_ready_supports_antigravity_agy_login(monkeypatch):
    answers = ["Antigravity: Antigravity CLI is not logged in. Run: agy login", None]
    monkeypatch.setattr(llm, "ai_problem", lambda: answers.pop(0))
    monkeypatch.setattr(llm.shutil, "which", lambda name: "/usr/local/bin/agy" if name == "agy" else None)
    runs = []
    monkeypatch.setattr(llm.subprocess, "run", lambda args, **kw: runs.append(args))

    assert llm.ensure_ai_ready() is None
    assert runs == [["/usr/local/bin/agy", "login"]]


def test_scraper_subprocess_llm_error_stops_immediately_and_saves_checkpoint(monkeypatch, tmp_path):
    ckpt_dir = tmp_path / "ckpts"
    monkeypatch.setenv("JOB_FINDER_CHECKPOINT_DIR", str(ckpt_dir))
    monkeypatch.setattr(llm, "ensure_ai_ready", lambda: None)
    monkeypatch.setattr(configuration, "WEBSITES", ["bulldogjob.pl"])
    monkeypatch.setattr(web_scrapper.shutil, "which", lambda name: "/usr/local/bin/intelligent-web-scraper")

    calls = []

    def fake_subprocess_run(args, **kw):
        calls.append(args)
        if len(calls) == 1:
            out_idx = args.index("--output") + 1
            Path(args[out_idx]).write_text(json.dumps([
                {"url": "https://bulldogjob.pl/offer/1", "title": "Python Dev", "company": "Acme"}
            ]), encoding="utf-8")
            return type("R", (), {"returncode": 0, "stderr": "Done: 1 records.\n", "stdout": ""})()
        return type("R", (), {
            "returncode": 1,
            "stderr": "Asking the AI for a schema (attempt 1)…\nFailed: Antigravity CLI failed (exit code 1): Error: quota exceeded\n",
            "stdout": "",
        })()

    monkeypatch.setattr(web_scrapper.subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(web_scrapper, "field_columns", lambda url, kind, recs, announce=True: {"link": ["url"], "stanowisko": ["title"], "firma": ["company"]})

    def fetch_via_scrape(profile):
        return web_scrapper.fetch_website(
            "bulldogjob.pl", 20, profile,
            listings=lambda site, prof, fresh=False, avoid=(): (["https://bulldogjob.pl/1", "https://bulldogjob.pl/2"], False),
        )

    monkeypatch.setattr(web_scrapper, "fetch_jobs", fetch_via_scrape)

    with pytest.raises(CheckpointAbort) as exc_info:
        main.full_pipeline()

    assert len(calls) == 2
    data = json.loads(exc_info.value.checkpoint_path.read_text(encoding="utf-8"))
    assert data["step"] == 2
    assert "Antigravity CLI failed" in data["error"]
    assert data["counts"]["found_offers"] == 1
