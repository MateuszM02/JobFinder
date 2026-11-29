"""The job-finder command: options, their checks, and what a mistake prints. The pipeline itself is
replaced, so nothing is scraped and Claude is never called."""
import pytest

import cli
import configuration
import main
from conftest import run_cli


@pytest.fixture
def pipeline(monkeypatch):
    """Replaces the run; records the settings it would have run with."""
    seen = []
    monkeypatch.setattr(main, "full_pipeline", lambda: seen.append({
        "offers": configuration.OFFERS_MAX_COUNT, "report": configuration.SUMMARIZE_MAX_COUNT,
        "minimum": configuration.ANALYSIS_THRESHOLD, "pages": configuration.SCRAPER_MAX_PAGES,
        "preselection": configuration.PRESELECTION_MODEL, "analysis": configuration.ANALYSIS_MODEL,
        "websites": list(configuration.WEBSITES),
    }))
    return seen


def error_of(capsys, *args):
    """job-finder ARGS must stop with exit code 2 before running; returns what it printed."""
    with pytest.raises(SystemExit) as stop:
        cli.main(list(args))
    assert stop.value.code == 2
    return capsys.readouterr().err


# ------------------------------------------------------------------ runs
def test_no_options_runs_with_the_settings_file(pipeline):
    assert cli.main([]) == 0
    assert pipeline == [{"offers": 1000, "report": 10, "minimum": 5, "pages": 20, "preselection": "haiku",
                         "analysis": "sonnet", "websites": ["bulldogjob.pl", "justjoin.it"]}]


def test_options_override_the_settings_file_for_this_run(pipeline, capsys):
    assert cli.main(["--offers-to-scrape", "200", "--offers-in-report", "6", "--min-offers-for-report=2",
                     "--max-pages-per-board", "3", "--preselection-model", "sonnet", "--analysis-model", " opus "]) == 0
    assert pipeline[0] == {"offers": 200, "report": 6, "minimum": 2, "pages": 3, "preselection": "sonnet",
                           "analysis": "opus", "websites": ["bulldogjob.pl", "justjoin.it"]}
    assert "For this run: offers_to_scrape = 200, offers_in_report = 6" in capsys.readouterr().out
    assert configuration.SETTINGS_FILE.read_text(encoding="utf-8").count("offers_to_scrape = 1000") == 1   # file unchanged


@pytest.mark.parametrize("given, chosen", [
    ("justjoin.it", ["justjoin.it"]),
    ("JUSTJOIN.IT", ["justjoin.it"]),                    # any letter case
    ("www.bulldogjob.pl", ["bulldogjob.pl"]),            # with or without www. / https://
    ("https://justjoin.it/", ["justjoin.it"]),
    ("justjoin.it,bulldogjob.pl", ["bulldogjob.pl", "justjoin.it"]),   # in websites.toml's order
])
def test_websites_picks_some_of_websites_toml(pipeline, given, chosen):
    assert cli.main(["--websites", given]) == 0
    assert pipeline[0]["websites"] == chosen


# ------------------------------------------------------------------ mistakes: explained, nothing runs
@pytest.mark.parametrize("typed, meant", [
    ("--ofers-to-scrape", "--offers-to-scrape"),
    ("--offers-in-raport", "--offers-in-report"),
    ("--website", "--websites"),
    ("--analysis-modle", "--analysis-model"),
])
def test_a_mistyped_option_gets_the_closest_one(pipeline, capsys, typed, meant):
    err = error_of(capsys, typed, "5")
    assert f"did you mean {meant} instead of {typed}?" in err
    assert "Run 'job-finder --help' to see every option." in err
    assert pipeline == []


def test_a_shortened_option_is_not_guessed(pipeline, capsys):
    """--offers could be any of three options: it is refused, not taken as one of them."""
    err = error_of(capsys, "--offers", "5")
    assert "unrecognized arguments: --offers 5" in err and "did you mean --offers-" in err
    assert pipeline == []


def test_a_plain_word_is_explained(pipeline, capsys):
    err = error_of(capsys, "200")
    assert "job-finder takes only --options with their values, e.g. --offers-to-scrape 200" in err


@pytest.mark.parametrize("args, message", [
    (["--offers-to-scrape", "abc"], "argument --offers-to-scrape: must be a whole number, 1 or more (got 'abc')"),
    (["--offers-to-scrape", "0"], "must be a whole number, 1 or more (got '0')"),
    (["--offers-to-scrape", "-5"], "must be a whole number, 1 or more (got '-5')"),
    (["--offers-to-scrape", "2.5"], "must be a whole number, 1 or more (got '2.5')"),
    (["--max-pages-per-board"], "argument --max-pages-per-board: expected one argument"),
    (["--analysis-model", " "], "argument --analysis-model: must not be empty"),
    (["--websites", "justjoin.it,"], "must be website addresses separated by commas"),
    (["--websites", "monster.pl"], "with --websites: no website called monster.pl in websites.toml (there are: bulldogjob.pl, justjoin.it)"),
    (["--websites", "bulldogjob"], "no website called bulldogjob in websites.toml"),
])
def test_a_wrong_value_says_what_it_should_be(pipeline, capsys, args, message):
    assert message in error_of(capsys, *args)
    assert pipeline == []


@pytest.mark.parametrize("args, message", [
    (["--offers-in-report", "50", "--offers-to-scrape", "20"],
     "with --offers-to-scrape, --offers-in-report: offers_in_report (50) can't be more than offers_to_scrape (20)"),
    (["--min-offers-for-report", "12"],
     "min_offers_for_report (12) can't be more than offers_in_report (10): no report would ever be written"),
    (["--offers-to-scrape", "3"], "offers_in_report (10) can't be more than offers_to_scrape (3)"),   # with the file's value
])
def test_limits_that_cannot_work_together_are_refused(pipeline, capsys, args, message):
    assert message in error_of(capsys, *args)
    assert pipeline == [] and configuration.OFFERS_MAX_COUNT == 1000         # nothing was changed either


def test_a_failed_run_says_what_failed_without_a_traceback(monkeypatch, capsys):
    def fail():
        raise RuntimeError("'intelligent-web-scraper' not found. Run install.ps1 (Windows) or install.sh (macOS / Linux) first.")
    monkeypatch.setattr(main, "full_pipeline", fail)
    assert cli.main([]) == 1
    err = capsys.readouterr().err
    assert "job-finder: error: 'intelligent-web-scraper' not found" in err and "Traceback" not in err


def test_a_bug_names_the_step_and_shows_the_traceback(monkeypatch, capsys):
    def broken():
        main.step(4, "Reading the kept offers' full descriptions")
        raise KeyError("opis")
    monkeypatch.setattr(main, "full_pipeline", broken)
    assert cli.main([]) == 1
    err = capsys.readouterr().err
    assert "job-finder: bug in step 4/6 (Reading the kept offers' full descriptions), please report it" in err
    assert "Traceback" in err and "KeyError: 'opis'" in err


def test_ctrl_c_stops_quietly(monkeypatch, capsys):
    def interrupted():
        raise KeyboardInterrupt
    monkeypatch.setattr(main, "full_pipeline", interrupted)
    assert cli.main([]) == 130
    assert "Stopped." in capsys.readouterr().err


# ------------------------------------------------------------------ in its own process (as the real command)
def test_help_works_without_your_data(data_root):
    """--help must not need settings.toml: it is how you find out what to put there."""
    result = run_cli("--help", data_root=data_root)
    assert result.returncode == 0, result.stderr
    for option in ("--websites", "--offers-to-scrape", "--offers-in-report", "--min-offers-for-report",
                   "--max-pages-per-board", "--preselection-model", "--analysis-model"):
        assert option in result.stdout
    assert "websites.toml" in result.stdout


def test_missing_your_data_is_explained(data_root):
    result = run_cli(data_root=data_root)
    assert result.returncode == 1
    assert "settings.toml not found. Run install.ps1 / install.sh, or copy it from YourData.example/" in result.stderr
    assert "Traceback" not in result.stderr
