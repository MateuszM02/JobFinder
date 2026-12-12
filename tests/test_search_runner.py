"""The web UI's online search: run in its own process, its lines labelled, its report found. A fake job-finder
stands in for the real one, so no website or AI is used."""
import json
import time

import pytest

import search_runner
import web_ui

FAKE_CLI = '''
import sys, time
print("[STEP 2/6] Fetching offers from the websites (at 0:01)")
print("[INFO] justjoin.it: searching for up to 500 offers...")
print("[WARNING] pracuj.pl: could not be scraped")
if "--profile" in sys.argv:
    print("profile=" + sys.argv[sys.argv.index("--profile") + 1])
if "slow" in sys.argv:
    time.sleep(30)
print("[INFO] Saved offers 11-30 (no summary) to C:/x/FoundJobs/best_offers_1_2_0_20261212_120000_cpp_ranks11-30.txt")
print("[INFO] Saved results to C:/x/FoundJobs/best_offers_1_2_0_20261212_120000_cpp.txt")
'''


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    path = tmp_path / "cli.py"
    path.write_text(FAKE_CLI, encoding="utf-8")
    monkeypatch.setattr(search_runner, "CLI", path)
    yield path
    if search_runner.status()["state"] in ("running", "stopping"):
        search_runner.stop()
    _wait_until_over()


def _wait_until_over():
    for _ in range(200):
        if search_runner.status()["state"] not in ("running", "stopping"):
            return search_runner.status()
        time.sleep(0.05)
    raise AssertionError("the search did not end")


@pytest.mark.parametrize("line, expected", [
    ("[STEP 2/6] Fetching offers (at 0:01)", ("STEP", "STEP 2/6 Fetching offers (at 0:01)")),
    ("[INFO] justjoin.it: found 120 offers", ("INFO", "justjoin.it: found 120 offers")),
    ("[WARNING] no description", ("WARNING", "no description")),
    ("job-finder: error in step 2/6: no offers", ("ERROR", "job-finder: error in step 2/6: no offers")),
    ("ValueError: bad", ("ERROR", "ValueError: bad")),
    ("plain text", ("INFO", "plain text")),
])
def test_lines_are_labelled(line, expected):
    assert search_runner.label(line) == expected


def test_a_search_runs_with_the_profile_and_finds_its_report(fake_cli):
    assert search_runner.start("cpp") == []
    assert search_runner.start("cpp") == ["a search is already running"]
    end = _wait_until_over()
    assert end["state"] == "done" and end["exit_code"] == 0 and end["profile"] == "cpp"
    assert end["report"] == "best_offers_1_2_0_20261212_120000_cpp.txt"
    assert end["list"] == "best_offers_1_2_0_20261212_120000_cpp_ranks11-30.txt"
    levels = [(line["level"], line["text"]) for line in end["lines"]]
    assert ("WARNING", "pracuj.pl: could not be scraped") in levels and ("INFO", "profile=cpp") in levels
    assert all(len(line["time"]) == 8 for line in end["lines"])           # HH:MM:SS
    assert search_runner.status(since=end["next"])["lines"] == []         # the page asks only for new lines


def test_a_search_can_be_stopped(fake_cli):
    assert search_runner.start("slow") == []
    time.sleep(0.5)
    assert search_runner.stop() == []
    end = _wait_until_over()
    assert end["state"] == "stopped" and end["report"] is None
    assert search_runner.stop() == ["no search is running"]


def test_the_search_api_refuses_an_unknown_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("JOB_FINDER_DATA_ROOT", str(tmp_path))
    status, _, body = web_ui.dispatch_request("POST", "/api/search", json.dumps({"profile": "nope"}).encode())
    assert status == 400 and "no profile called 'nope'" in body.decode()
    status, _, body = web_ui.dispatch_request("GET", "/api/search?since=0")
    assert status == 200 and "state" in json.loads(body)
