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
