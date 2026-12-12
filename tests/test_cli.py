"""The job-finder command: options, their checks, and what a mistake prints. The pipeline itself is
replaced, so nothing is scraped and Claude is never called."""
import pytest

import cli
import configuration
import main
import web_ui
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


@pytest.fixture
def web_server(monkeypatch):
    """Replaces web_ui.serve; records the (host, port, open_browser) arguments."""
    calls = []
    monkeypatch.setattr(web_ui, "serve", lambda host, port, open_browser: (calls.append((host, port, open_browser)), 0)[1])
    return calls


def error_of(capsys, *args):
    """job-finder ARGS must stop with exit code 2 before running; returns what it printed."""
    with pytest.raises(SystemExit) as stop:
        cli.main(list(args))
    assert stop.value.code == 2
    return capsys.readouterr().err


# ------------------------------------------------------------------ runs
def test_bare_command_opens_web_ui_and_does_not_run_pipeline(pipeline, web_server):
    assert cli.main([]) == 0
    assert pipeline == []
    assert web_server == [("127.0.0.1", 8765, True)]


def test_cli_flag_runs_pipeline_with_the_settings_file(pipeline, web_server):
    assert cli.main(["--cli"]) == 0
    assert web_server == []
    assert pipeline == [{"offers": 1000, "report": 10, "minimum": 5, "pages": 20, "preselection": "fast",
                         "analysis": "strong", "websites": ["bulldogjob.pl", "justjoin.it"]}]


def test_options_override_the_settings_file_for_this_run(pipeline, capsys):
    assert cli.main(["--cli", "--offers-to-scrape", "200", "--offers-in-report", "6", "--min-offers-for-report=2",
                     "--max-pages-per-board", "3", "--preselection-model", "sonnet", "--analysis-model", " opus "]) == 0
    assert pipeline[0] == {"offers": 200, "report": 6, "minimum": 2, "pages": 3, "preselection": "sonnet",
                           "analysis": "opus", "websites": ["bulldogjob.pl", "justjoin.it"]}
    assert "For this run: offers_to_scrape = 200, offers_in_report = 6" in capsys.readouterr().out
    assert configuration.SETTINGS_FILE.read_text(encoding="utf-8").count("offers_to_scrape = 1000") == 1   # file unchanged


def test_conflicting_web_and_cli_flags_are_refused(pipeline, web_server, capsys):
    assert "--cli and --web cannot be used together" in error_of(capsys, "--cli", "--web")
    assert "cannot be used with --cli" in error_of(capsys, "--cli", "--port", "9000")
    assert "cannot be combined with CLI search options" in error_of(capsys, "--web", "--offers-to-scrape", "50")
    assert "cannot be combined with CLI search options" in error_of(capsys, "--port", "9000", "--offers-to-scrape", "50")
    assert "--dry-run and --force can only be used with 'job-finder update'" in error_of(capsys, "--dry-run")
    assert "--dry-run and --force can only be used with 'job-finder update'" in error_of(capsys, "--force")
    assert "update cannot be combined" in error_of(capsys, "update", "--cli")
    assert "update cannot be combined" in error_of(capsys, "update", "--port", "9000")
    assert pipeline == [] and web_server == []


def test_update_command_dispatches_to_updater(monkeypatch, pipeline, web_server):
    import updater

    calls = []
    monkeypatch.setattr(updater, "run_update", lambda repo_root, dry_run=False, force=False: (calls.append((repo_root, dry_run, force)), 0)[1])
    assert cli.main(["update"]) == 0
    assert cli.main(["update", "--dry-run", "--force"]) == 0
    assert len(calls) == 2
    assert calls[0][1:] == (False, False)
    assert calls[1][1:] == (True, True)
    assert pipeline == [] and web_server == []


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
    assert "job-finder takes commands (help, version, update, doctor, config, web) or --options with their values, e.g. --offers-to-scrape 200" in err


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
    assert cli.main(["--cli"]) == 1
    err = capsys.readouterr().err
    assert "job-finder: error: 'intelligent-web-scraper' not found" in err and "Traceback" not in err


def test_a_bug_names_the_step_and_shows_the_traceback(monkeypatch, capsys):
    def broken():
        main.step(4, "Reading the kept offers' full descriptions")
        raise KeyError("opis")
    monkeypatch.setattr(main, "full_pipeline", broken)
    assert cli.main(["--cli"]) == 1
    err = capsys.readouterr().err
    assert "job-finder: bug in step 4/6 (Reading the kept offers' full descriptions), please report it" in err
    assert "Traceback" in err and "KeyError: 'opis'" in err


def test_ctrl_c_stops_quietly(monkeypatch, capsys):
    def interrupted():
        raise KeyboardInterrupt
    monkeypatch.setattr(main, "full_pipeline", interrupted)
    assert cli.main(["--cli"]) == 130
    assert "Stopped." in capsys.readouterr().err


# ------------------------------------------------------------------ in its own process (as the real command)
def test_help_works_without_your_data_and_lists_every_flag(data_root):
    """help / --help / -h must not need settings.toml, follow backup321 layout, and list every flag."""
    outputs = {}
    for flag in ("help", "--help", "-h"):
        result = run_cli(flag, data_root=data_root)
        assert result.returncode == 0, result.stderr
        outputs[flag] = result.stdout
        assert "Usage: job-finder <command> [options]" in result.stdout
        assert "job-finder v" in result.stdout
        for entry in (
            "  help", "  version", "update [--force] [--dry-run]", "  doctor",
            "config [list|get|set|reset]", "  web",
            "-h, --help", "--version", "--cli", "--web", "--host", "--port", "--no-browser",
            "--dry-run", "--force", "--profile", "--websites", "--offers-to-scrape", "--offers-in-report",
            "--min-offers-for-report", "--max-pages-per-board", "--preselection-model", "--analysis-model",
        ):
            assert entry in result.stdout, f"missing {entry!r} in {flag} output"
        assert "websites.toml" in result.stdout
    assert outputs["help"] == outputs["--help"] == outputs["-h"]


def test_missing_your_data_is_explained(data_root):
    result = run_cli("--cli", data_root=data_root)
    assert result.returncode == 1
    assert "settings.toml not found. Run install.ps1 / install.sh, or copy it from YourData.example/" in result.stderr
    assert "Traceback" not in result.stderr


# ------------------------------------------------------------------ --profile
@pytest.fixture
def cpp_profile(monkeypatch):
    """YourData/user_profile_cpp.toml next to user_profile.toml; the chosen profile is reset afterwards."""
    monkeypatch.setattr(configuration, "USER_PROFILE", configuration.USER_PROFILE)
    monkeypatch.setattr(configuration, "PROFILE_NAME", "")
    path = configuration.YOUR_DATA_DIR / "user_profile_cpp.toml"
    path.write_bytes(configuration.USER_PROFILE.read_bytes())
    yield path
    path.unlink()


def test_profile_name_picks_user_profile_name_toml(pipeline, cpp_profile, capsys):
    assert configuration.USER_PROFILE.name == "user_profile.toml" and configuration.PROFILE_NAME == ""  # default
    assert cli.main(["--profile", "cpp"]) == 0
    assert len(pipeline) == 1
    assert configuration.USER_PROFILE == cpp_profile.resolve() and configuration.PROFILE_NAME == "cpp"
    assert f"profile = {cpp_profile.resolve()}" in capsys.readouterr().out


def test_profile_path_is_used_as_given(pipeline, cpp_profile, tmp_path):
    other = tmp_path / "ml search.toml"
    other.write_bytes(cpp_profile.read_bytes())
    assert cli.main(["--cli", "--profile", str(other)]) == 0
    assert configuration.USER_PROFILE == other.resolve() and configuration.PROFILE_NAME == "ml-search"


def test_a_missing_profile_lists_the_ones_there_are(pipeline, cpp_profile, capsys):
    err = error_of(capsys, "--profile", "ai")
    assert "with --profile:" in err and "user_profile_ai.toml not found (profiles in YourData/: cpp)" in err
    assert pipeline == []
    assert "cannot be combined with CLI search options" in error_of(capsys, "--web", "--profile", "cpp")


def test_the_report_name_ends_in_the_profile_name(monkeypatch, tmp_path):
    import file_management

    monkeypatch.setattr(file_management, "OFFERS_DIR", tmp_path)
    assert file_management.generate_report_filename().stem[-6:].isdigit()   # default: ..._YYYYMMDD_HHMMSS
    monkeypatch.setattr(file_management, "PROFILE_NAME", "cpp")
    assert file_management.generate_report_filename().stem.endswith("_cpp")
