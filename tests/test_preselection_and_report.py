"""Preselection (batches and rounds; Claude replaced by a fake), Claude's replies, and the report file."""
import json

import pytest

import file_management
import preselection
from llm import describe_usage, extract_json


def offers(count):
    return [{"stanowisko": f"Job {n}", "firma": "", "technologie": [], "wynagrodzenie": "", "lokalizacja": "", "tryb_pracy": "",
             "link": f"https://x.pl/{n}"} for n in range(count)]


@pytest.fixture
def claude(monkeypatch):
    """A fake Claude that picks the first `pick` offers of every batch; records each batch's size."""
    batches = []

    class Fake:
        pick = 10
        reply = None

        def __call__(self, model, text):
            numbered = [line for line in text.split("OFFERS:\n", 1)[1].splitlines() if line]
            batches.append(len(numbered))
            reply = self.reply if self.reply is not None else json.dumps(list(range(1, min(self.pick, len(numbered)) + 1)))
            return reply, {"input_tokens": 100, "output_tokens": 5}

    fake = Fake()
    fake.batches = batches
    monkeypatch.setattr(preselection, "run_llm", fake)
    return fake


def test_preselection_keeps_offers_in_list_best_first_and_the_rest_go_to_a_list_file(claude, monkeypatch, tmp_path):
    monkeypatch.setattr(preselection, "LIST_MAX_COUNT", 30)
    claude.pick = 30
    kept = preselection.preselect_offers(offers(150), {})
    assert len(kept) == 30 and kept[0]["stanowisko"] == "Job 0"
    monkeypatch.setattr(file_management, "OFFERS_DIR", tmp_path)
    monkeypatch.setattr(file_management, "PROFILE_NAME", "ai")
    path = file_management.save_list(kept[10:], 11, stamp="20261212_120000")
    assert path.name.endswith("_20261212_120000_ai_ranks11-30.txt")
    text = path.read_text(encoding="utf-8")
    assert text.startswith("Oferty 11-30: dane z ogłoszeń, bez streszczenia")
    assert "[11]\n- Firma: \n- Stanowisko: Job 10\n" in text and "- Link: https://x.pl/29" in text and "[31]" not in text


def test_few_offers_take_one_call(claude):
    kept = preselection.preselect_offers(offers(150), {"stanowisko": "Dev"})
    assert claude.batches == [150] and [o["stanowisko"] for o in kept] == [f"Job {n}" for n in range(10)]


def test_many_offers_go_through_batches_then_a_final_round(claude, capsys):
    kept = preselection.preselect_offers(offers(799), {})
    assert claude.batches[:4] == [200, 200, 200, 199] and claude.batches[4:] == [40]
    assert len(kept) == 10
    out = capsys.readouterr().out
    assert "Preselection round 1: 799 offers in 4 batches of up to 200" in out
    assert "Preselection round 1, batch 4/4: giving fast 199 offers to pick the best 10..." in out
    assert "Preselection round 1, batch 4/4: fast finished analysing 199 offers, kept 10 of 199 offers" in out
    assert "Preselection round 1 done: 40 offers go on to the next round" in out
    assert "Preselection final round: fast finished analysing 40 offers, kept 10 of 40 offers" in out


def test_a_second_round_of_batches_when_the_survivors_are_too_many(claude):
    preselection.preselect_offers(offers(4100), {})        # 21 batches -> 210 survivors -> 2 batches -> 20 -> final
    assert len(claude.batches) == 21 + 2 + 1 and claude.batches[-1] == 20


def test_a_failed_batch_is_skipped_with_a_warning_but_all_failing_stops(monkeypatch, capsys):
    calls = []

    def flaky(model, text):
        calls.append(text)
        if len(calls) == 2:
            raise preselection.LLMError("Claude CLI gave no answer in 600 s")
        return "[1, 2]", {}
    monkeypatch.setattr(preselection, "run_llm", flaky)
    kept = preselection.preselect_offers(offers(450), {})          # 3 batches, the 2nd fails, then a final round
    assert len(kept) == 2 and "batch 2/3 failed, its 200 offers are skipped" in capsys.readouterr().out

    def down(model, text):
        raise preselection.LLMError("Claude CLI failed (exit code 1): not logged in")
    monkeypatch.setattr(preselection, "run_llm", down)
    with pytest.raises(preselection.LLMError, match="all 3 batches failed"):
        preselection.preselect_offers(offers(450), {})


@pytest.mark.parametrize("reply, kept", [
    ("[3, 1, 3, 999, 0, -1, \"2\"]", ["Job 2", "Job 0"]),    # repeats, numbers out of range and text are ignored
    ("Here you go: [2]", ["Job 1"]),
    ("I can't decide.", []),
    ("[]", []),
    (json.dumps(list(range(1, 51))), [f"Job {n}" for n in range(10)]),   # never more than offers_in_report
])
def test_only_real_offer_numbers_are_kept(claude, reply, kept):
    claude.reply = reply
    assert [o["stanowisko"] for o in preselection.pick(offers(60), {}, "test")] == kept


def test_claude_only_sees_the_offers_fields_and_is_told_they_are_untrusted(monkeypatch):
    seen = []
    monkeypatch.setattr(preselection, "run_llm", lambda model, text: (seen.append(text), ("[]", {}))[1])
    offer = offers(1)[0] | {"opis": "secret long description"}
    preselection.pick([offer], {"stanowisko": "Dev"}, "test")
    assert "untrusted DATA" in seen[0] and "never guess" in seen[0]
    assert "secret long description" not in seen[0] and "https://x.pl/0" not in seen[0]


# ------------------------------------------------------------------ Claude's replies
@pytest.mark.parametrize("text, value", [
    ('{"a": 1}', {"a": 1}),
    ('```json\n[1, 2]\n```', [1, 2]),
    ('Sure! {"raport": []} Hope it helps.', {"raport": []}),
    ("{broken {\"ok\": true}", {"ok": True}),
    ("no json here", None),
])
def test_extract_json(text, value):
    assert extract_json(text) == value


def test_describe_usage_counts_cached_input_too():
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 5}
    assert describe_usage(usage) == "1115 tokens (input: 1110, output: 5)"
    assert describe_usage({}) == "0 tokens (input: 0, output: 0)"


# ------------------------------------------------------------------ the report
REPORT = {"raport": [{"miejsce": 1, "firma": "ACME", "stanowisko": "Dev", "szczegoly": {"technologie": ["Python"], "link": "u"},
                      "zalety": ["a"], "wady_ryzyka": ["b"]}],
          "informacja_o_mniejszej_liczbie_ofert": "Only one offer fits."}


def test_a_missing_match_percentage_is_left_out_not_made_zero():
    text = file_management.json_to_human_report(REPORT)
    assert "Dopasowanie do preferencji:" in text and "%" not in text
    assert "- Wynagrodzenie: \n" in text                       # not shown by the offer: empty
    assert text.endswith("Only one offer fits.")


def test_the_report_is_saved_in_found_jobs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(file_management, "OFFERS_DIR", tmp_path / "FoundJobs")
    file_management.save_output(json.dumps(REPORT))
    saved = list((tmp_path / "FoundJobs").glob("best_offers_*.txt"))
    assert len(saved) == 1 and "[1]\n- Firma: ACME" in saved[0].read_text(encoding="utf-8")
    file_management.save_output("not JSON: the answer as it is")      # still saved, never lost
    texts = [path.read_text(encoding="utf-8") for path in (tmp_path / "FoundJobs").glob("*.txt")]
    assert "not JSON: the answer as it is" in texts


# ------------------------------------------------------------------ the whole run (every step replaced)
@pytest.fixture
def run(monkeypatch, tmp_path):
    """main.full_pipeline with fake steps: records what each step got. 25 preselected offers, report 10, list 25."""
    import analyzer, configuration, llm, main  # noqa: E401
    from WebScrappers import web_scrapper
    seen = {}
    monkeypatch.setattr(llm, "ensure_ai_ready", lambda: None)
    monkeypatch.setattr(web_scrapper, "fetch_jobs", lambda profile: (seen.setdefault("fetched", True), offers(40))[1])
    monkeypatch.setattr(preselection, "preselect_offers", lambda found, profile: found[:25])
    monkeypatch.setattr(web_scrapper, "add_descriptions", lambda kept: [o.setdefault("opis", "x") for o in kept])
    monkeypatch.setattr(analyzer, "analyze_offers", lambda kept, profile: (seen.setdefault("report", kept), (None, "{}"))[1])
    monkeypatch.setattr(file_management, "OFFERS_DIR", tmp_path)
    monkeypatch.setattr(configuration, "LIST_MAX_COUNT", 25)
    seen["main"], seen["dir"] = main, tmp_path
    return seen


def test_the_report_gets_the_first_offers_and_a_list_file_the_rest(run):
    run["main"].full_pipeline()
    assert [o["stanowisko"] for o in run["report"]] == [f"Job {n}" for n in range(10)]
    names = sorted(p.name for p in run["dir"].iterdir())
    assert len(names) == 2 and names[1].endswith("_ranks11-25.txt") and names[0][:-4] in names[1]   # one run, one stamp
    assert "[25]\n- Firma: \n- Stanowisko: Job 24" in (run["dir"] / names[1]).read_text(encoding="utf-8")


def test_an_ai_that_is_not_logged_in_stops_the_run_before_scraping(run, monkeypatch):
    import llm
    monkeypatch.setattr(llm, "ensure_ai_ready", lambda: "Claude: Claude CLI is not logged in. Run: claude auth login")
    with pytest.raises(RuntimeError, match="nothing was searched: Claude: Claude CLI is not logged in"):
        run["main"].full_pipeline()
    assert "fetched" not in run


# ------------------------------------------------------------------ logging in to the AI before a search
LOGGED_OUT = "Claude: Claude CLI is not logged in. Run: claude auth login"


@pytest.fixture
def login(monkeypatch):
    """ai_problem answers from a queue; subprocess.run (the login window) is recorded, never started."""
    import llm
    state = {"answers": [], "runs": []}
    monkeypatch.setattr(llm, "ai_problem", lambda: state["answers"].pop(0))
    monkeypatch.setattr(llm.shutil, "which", lambda name: f"C:/bin/{name}.cmd")
    monkeypatch.setattr(llm.subprocess, "run", lambda args, **kw: state["runs"].append((args, kw)))
    return state


def test_a_logged_out_cli_gets_its_login_in_a_new_window_then_the_search_goes_on(login, capsys):
    import llm
    login["answers"] = [LOGGED_OUT, None]
    assert llm.ensure_ai_ready() is None
    (args, kw), = login["runs"]
    assert args == ["C:/bin/claude.cmd", "auth", "login"] and kw["timeout"] == llm.LOGIN_TIMEOUT
    if llm.os.name == "nt":
        assert kw["creationflags"] == llm.subprocess.CREATE_NEW_CONSOLE
    out = capsys.readouterr().out
    assert "Opening its login (claude auth login) in a new window" in out and "[INFO] AI: logged in" in out


def test_a_login_that_did_not_work_is_reported(login):
    import llm
    login["answers"] = [LOGGED_OUT, LOGGED_OUT]
    assert llm.ensure_ai_ready() == LOGGED_OUT


@pytest.mark.parametrize("problem", [None, "No AI chosen yet. Run: intelligent-web-scraper provider",
                                     "Gemini: no API key. Run: rm -rf /"])
def test_only_the_known_login_commands_are_ever_started(login, problem):
    import llm
    login["answers"] = [problem]
    assert llm.ensure_ai_ready() == problem and login["runs"] == []
