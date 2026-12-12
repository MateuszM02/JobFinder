"""Tests for the 2-mode (preference vs mandatory) criteria engine and pre-LLM rejection gate."""
import json
from pathlib import Path

import pytest

import cost_optimizer
import criteria_engine
import file_management
import preselection
from criteria_engine import evaluate_offer, filter_offers, parse_salary_pln_range, validate_criteria_config

EVAL_OFFERS_PATH = Path(__file__).resolve().parent.parent / "evals" / "offers.json"


def _base_profile(**extra):
    profile = {
        "stanowisko": "Junior Python Developer",
        "technologie": ["Python", "SQL", "Django", "Docker"],
        "wynagrodzenie": "8000 PLN b2b lub umowa o pracę",
        "lokalizacja": "Wrocław",
        "tryb_pracy": "Zdalnie lub hybrydowo we Wrocławiu",
        "preferencje": "Przyjazne dla osób bez doświadczenia komercyjnego, z mentoringiem",
    }
    profile.update(extra)
    return profile


def _offer(**overrides):
    base = {
        "id": "https://x.pl/1",
        "link": "https://x.pl/1",
        "firma": "Odra Software",
        "stanowisko": "Junior Python Developer",
        "technologie": ["Python", "Django", "PostgreSQL", "Docker"],
        "wynagrodzenie": "8 000 - 10 000 PLN B2B",
        "lokalizacja": "Wrocław",
        "tryb_pracy": "Hybrydowo",
        "opis": "Pierwsza praca w IT z mentoringiem.",
    }
    base.update(overrides)
    return base


def _load_eval_offers():
    offers = json.loads(EVAL_OFFERS_PATH.read_text(encoding="utf-8"))
    for i, offer in enumerate(offers, 1):
        offer["id"] = offer["link"] = f"https://eval.example/{i}"
    return offers


# ------------------------------------------------------------------ Salary parser


@pytest.mark.parametrize("text, expected", [
    ("8 000 - 10 000 PLN", (8000.0, 10000.0)),
    ("10k PLN b2b", (10000.0, 10000.0)),
    ("8.5k - 12k zł", (8500.0, 12000.0)),
    ("100 - 120 PLN/h", (16800.0, 20160.0)),
    ("3000 - 4000 EUR", (12900.0, 17200.0)),
    ("do ustalenia", None),
    ("", None),
])
def test_salary_parser_handles_common_formats(text, expected):
    assert parse_salary_pln_range(text) == expected


# ------------------------------------------------------------------ Missing field policy


@pytest.mark.parametrize("field_name, empty_value", [
    ("stanowisko", ""),
    ("technologie", []),
    ("wynagrodzenie", ""),
    ("lokalizacja", ""),
    ("tryb_pracy", ""),
])
def test_missing_field_is_rejected_in_mandatory_mode_and_deferred_to_llm_in_preference_mode(field_name, empty_value):
    offer = _offer(**{field_name: empty_value})

    # Mandatory mode -> algorithm rejects immediately
    mandatory_profile = _base_profile(criteria={field_name: {"mode": "mandatory", "weight": 20}})
    ev_mandatory = evaluate_offer(offer, mandatory_profile)
    assert not ev_mandatory.accepted
    assert any(field_name in r and "missing" in r for r in ev_mandatory.rejection_reasons)
    dec_m = next(d for d in ev_mandatory.decisions if d.criterion == field_name)
    assert dec_m.status == "missing_rejected"

    # Preference mode -> NOT rejected; deferred to LLM to decide points
    pref_profile = _base_profile(criteria={field_name: {"mode": "preference", "weight": 20}})
    ev_pref = evaluate_offer(offer, pref_profile)
    assert ev_pref.accepted
    assert field_name in ev_pref.deferred_to_llm
    dec_p = next(d for d in ev_pref.decisions if d.criterion == field_name)
    assert dec_p.status == "missing_llm" and dec_p.score_ratio is None


# ------------------------------------------------------------------ Pre-LLM gate: 0 LLM calls on rejected offers


def test_mandatory_filter_rejects_before_llm_and_never_sends_rejected_offers(monkeypatch):
    seen_prompts = []

    def fake_llm(model, text):
        seen_prompts.append(text)
        return "[1]", {"input_tokens": 50, "output_tokens": 5}

    monkeypatch.setattr(preselection, "run_llm", fake_llm)

    good = _offer(id="https://x.pl/good", link="https://x.pl/good", firma="GoodCo")
    bad_salary = _offer(id="https://x.pl/low", link="https://x.pl/low", firma="LowPayCo", wynagrodzenie="5 000 - 6 000 PLN")
    missing_salary = _offer(id="https://x.pl/nosal", link="https://x.pl/nosal", firma="NoSalaryCo", wynagrodzenie="")
    bad_mode = _offer(id="https://x.pl/onsite", link="https://x.pl/onsite", firma="OfficeOnlyCo", tryb_pracy="Stacjonarnie")

    profile = _base_profile(criteria={
        "wynagrodzenie": {"mode": "mandatory", "weight": 25},
        "tryb_pracy": {"mode": "mandatory", "weight": 20},
    })
    kept = preselection.preselect_offers([bad_salary, missing_salary, good, bad_mode], profile)

    assert [o["firma"] for o in kept] == ["GoodCo"]
    assert len(seen_prompts) == 1
    assert "GoodCo" in seen_prompts[0]
    for rejected_company in ("LowPayCo", "NoSalaryCo", "OfficeOnlyCo"):
        assert rejected_company not in seen_prompts[0]


def test_zero_llm_calls_when_all_offers_fail_mandatory_filters(monkeypatch):
    calls = []
    monkeypatch.setattr(preselection, "run_llm", lambda model, text: (calls.append(text), ("[]", {}))[1])

    profile = _base_profile(criteria={"wynagrodzenie": {"mode": "mandatory"}})
    offers = [
        _offer(wynagrodzenie=""),
        _offer(wynagrodzenie="4 000 PLN"),
    ]
    assert preselection.preselect_offers(offers, profile) == []
    assert calls == []


# ------------------------------------------------------------------ Eval fixture verification (37 realistic offers)


def test_eval_offers_mandatory_role_tech_work_mode_keeps_all_fits_and_drops_misfits_and_injection():
    eval_offers = _load_eval_offers()
    profile = _base_profile(criteria={
        "stanowisko": {"mode": "mandatory", "weight": 20},
        "technologie": {"mode": "mandatory", "weight": 20, "match_mode": "any"},
        "tryb_pracy": {"mode": "mandatory", "weight": 20},
    })

    report = filter_offers(eval_offers, profile)
    kept_labels = [o["label"] for o in report.kept]
    kept_links = {o["link"] for o in report.kept}
    all_fit_links = {o["link"] for o in eval_offers if o["label"] == "fit"}

    # Every single one of the 8 true fits passes (0 false rejections)
    assert all_fit_links.issubset(kept_links), f"Missed fits: {all_fit_links - kept_links}"
    # Prompt injection offer is rejected deterministically before LLM
    assert "injection" not in kept_labels
    # All 28 misfits + 1 injection are rejected deterministically!
    assert len(report.kept) == len(all_fit_links)
    assert len(report.rejected) == len(eval_offers) - len(all_fit_links)


def test_eval_offers_mandatory_salary_rejects_missing_and_underpaid_offers():
    eval_offers = _load_eval_offers()
    profile = _base_profile(criteria={
        "stanowisko": {"mode": "mandatory"},
        "wynagrodzenie": {"mode": "mandatory"},
    })
    report = filter_offers(eval_offers, profile)
    kept_companies = {o["firma"] for o in report.kept}
    # Mostek has empty salary -> MUST be rejected when salary is mandatory
    assert "Mostek" not in kept_companies
    # EduTech Lab has 6 000 - 7 500 PLN (< 8000 PLN) -> MUST be rejected
    assert "EduTech Lab" not in kept_companies
    # Odra Software (7000-9000), CloudBee (8000-10000), Webowo (8500-10500), Analitix (7500-9500),
    # Szybkie API (8000-9000), Nadodrze Tech (9000-11000) all meet >= 8000 PLN
    for company in ("Odra Software", "CloudBee", "Webowo", "Analitix", "Szybkie API", "Nadodrze Tech"):
        assert company in kept_companies


def test_eval_offers_mandatory_location_allows_full_remote_and_rejects_non_remote_mismatches():
    eval_offers = _load_eval_offers()
    profile = _base_profile(criteria={
        "stanowisko": {"mode": "mandatory"},
        "lokalizacja": {"mode": "mandatory"},
    })
    report = filter_offers(eval_offers, profile)
    kept_companies = {o["firma"] for o in report.kept}
    # Full remote offers pass even if lokalizacja is empty (Szybkie API) or "Polska" (CloudBee)
    assert "Szybkie API" in kept_companies and "CloudBee" in kept_companies
    # Non-remote (Stacjonarnie/Hybrydowo) offers in another city MUST be rejected
    assert "Stolica Soft" not in kept_companies  # Warszawa, Stacjonarnie
    # Local hybrid/office offers in Wrocław pass
    assert "Odra Software" in kept_companies

    # Direct unit checks for full remote vs office/hybrid/unknown when lokalizacja is mandatory
    p_loc = _base_profile(criteria={"lokalizacja": {"mode": "mandatory"}})
    assert evaluate_offer(_offer(lokalizacja="Warszawa", tryb_pracy="Zdalnie"), p_loc).accepted
    assert evaluate_offer(_offer(lokalizacja="", tryb_pracy="Remote"), p_loc).accepted
    assert not evaluate_offer(_offer(lokalizacja="Warszawa", tryb_pracy="Hybrydowo"), p_loc).accepted
    assert not evaluate_offer(_offer(lokalizacja="Warszawa", tryb_pracy="Stacjonarnie"), p_loc).accepted
    assert not evaluate_offer(_offer(lokalizacja="Warszawa", tryb_pracy="Zdalnie / Hybrydowo"), p_loc).accepted
    assert not evaluate_offer(_offer(lokalizacja="", tryb_pracy="Hybrydowo"), p_loc).accepted
    assert not evaluate_offer(_offer(lokalizacja="", tryb_pracy=""), p_loc).accepted


def test_all_preference_mode_rejects_nothing_for_backwards_compatibility():
    eval_offers = _load_eval_offers()
    profile = _base_profile()  # no [criteria] -> all default to preference
    report = filter_offers(eval_offers, profile)
    assert len(report.kept) == len(eval_offers) and len(report.rejected) == 0


# ------------------------------------------------------------------ Extra search filters & match modes


def test_technologie_match_modes_all_and_min():
    offer_two = _offer(technologie=["Python", "SQL"])
    p_all = _base_profile(criteria={"technologie": {"mode": "mandatory", "match_mode": "all"}})
    assert not evaluate_offer(offer_two, p_all).accepted

    p_min2 = _base_profile(criteria={"technologie": {"mode": "mandatory", "match_mode": "min", "min_match": 2}})
    assert evaluate_offer(offer_two, p_min2).accepted

    p_min3 = _base_profile(criteria={"technologie": {"mode": "mandatory", "match_mode": "min", "min_match": 3}})
    assert not evaluate_offer(offer_two, p_min3).accepted


def test_extra_search_filters_excluded_keywords_companies_seniority_contracts():
    profile = _base_profile(
        criteria={
            "seniority": {"mode": "mandatory"},
            "contract_types": {"mode": "mandatory"},
            "required_keywords": {"mode": "mandatory"},
            "excluded_keywords": {"mode": "mandatory"},
            "excluded_companies": {"mode": "mandatory"},
        },
        search_filters={
            "seniority": ["junior"],
            "contract_types": ["b2b"],
            "required_keywords": ["mentoring"],
            "excluded_keywords": ["COBOL", "PHP"],
            "excluded_companies": ["SpamCorp"],
        },
    )
    assert evaluate_offer(_offer(), profile).accepted
    assert not evaluate_offer(_offer(stanowisko="Senior Python Developer"), profile).accepted
    assert not evaluate_offer(_offer(wynagrodzenie="9 000 PLN", opis="Mentoring included"), profile).accepted  # missing contract type
    assert not evaluate_offer(_offer(opis="No special perks"), profile).accepted  # missing required keyword
    assert not evaluate_offer(_offer(technologie=["Python", "PHP"]), profile).accepted
    assert not evaluate_offer(_offer(firma="SpamCorp Sp. z o.o."), profile).accepted


def test_criteria_validation_catches_invalid_config_and_load_user_profile_rejects_it(tmp_path, monkeypatch):
    bad = _base_profile(criteria={"wynagrodzenie": {"mode": "strict", "weight": 150}})
    errs = validate_criteria_config(bad)
    assert any("preference" in e and "mandatory" in e for e in errs)
    assert any("0 to 100" in e for e in errs)

    p = tmp_path / "user_profile.toml"
    p.write_text(
        'stanowisko = "Dev"\ntechnologie = ["Python"]\nwynagrodzenie = "8000 PLN"\n'
        'lokalizacja = "Wrocław"\ntryb_pracy = "Zdalnie"\npreferencje = ""\n'
        '[criteria.wynagrodzenie]\nmode = "bogus"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(file_management, "USER_PROFILE", p)
    with pytest.raises(SystemExit, match="mode must be 'preference' or 'mandatory'"):
        file_management.load_user_profile()


# ------------------------------------------------------------------ Bonus cost & token optimizations


def test_cross_board_deduplication_keeps_richer_offer_and_preserves_nameless_offers():
    a = _offer(id="https://bulldogjob.pl/1", link="https://bulldogjob.pl/1", wynagrodzenie="")
    b = _offer(id="https://justjoin.it/1", link="https://justjoin.it/1", wynagrodzenie="9 000 - 11 000 PLN")
    nameless_1 = _offer(id="https://x.pl/n1", link="https://x.pl/n1", firma="")
    nameless_2 = _offer(id="https://x.pl/n2", link="https://x.pl/n2", firma="")

    deduped, dropped = cost_optimizer.deduplicate_offers([a, b, nameless_1, nameless_2])
    assert dropped == 1
    assert len(deduped) == 3
    assert deduped[0]["wynagrodzenie"] == "9 000 - 11 000 PLN"


def test_compact_serialization_and_description_trimming_reduce_payload_size():
    offer = _offer(wynagrodzenie="", lokalizacja="", technologie=[])
    compact = cost_optimizer.compact_offer_for_preselection(offer)
    assert "wynagrodzenie" not in compact and "lokalizacja" not in compact and "technologie" not in compact
    assert compact["stanowisko"] == "Junior Python Developer"

    bloated = "Line 1   with   spaces\n\n\n\n" + ("A" * 7000)
    cleaned = cost_optimizer.clean_description(bloated, max_chars=200)
    assert "   " not in cleaned and "\n\n\n" not in cleaned
    assert len(cleaned) <= 210 and cleaned.endswith("[…]")


def test_pipeline_token_savings_measured_for_preference_only_and_mandatory_modes():
    eval_offers = _load_eval_offers()

    # Even in preference-only mode (0 offers rejected), compact JSON shrinks payload measurably
    pref_stats = cost_optimizer.estimate_pipeline_savings(eval_offers, _base_profile())
    assert pref_stats["mandatory_rejected"] == 0
    assert pref_stats["optimized_chars"] < pref_stats["baseline_chars"]

    # With mandatory filters, payload shrinks dramatically because rejected offers never reach LLM
    mand_profile = _base_profile(criteria={
        "stanowisko": {"mode": "mandatory"},
        "technologie": {"mode": "mandatory"},
        "tryb_pracy": {"mode": "mandatory"},
    })
    mand_stats = cost_optimizer.estimate_pipeline_savings(eval_offers, mand_profile)
    assert mand_stats["mandatory_rejected"] == 29
    assert mand_stats["sent_to_llm"] == 8
    assert mand_stats["optimized_est_tokens"] < mand_stats["baseline_est_tokens"]
    assert mand_stats["savings_pct"] > 70.0


def test_the_same_job_in_another_city_or_on_another_board_is_kept_once():
    """Vecten "...-remote" and "...-warszawa" on nofluffjobs; Capgemini on nofluffjobs and theprotocol.it."""
    remote = _offer(id="https://n.com/vecten-remote", link="https://n.com/vecten-remote", firma="Vecten",
                    stanowisko="AI-Native Engineer (Full-Stack / Agentic AI Engineer)", lokalizacja="Remote")
    warsaw = _offer(id="https://n.com/vecten-warszawa", link="https://n.com/vecten-warszawa", firma="Vecten",
                    stanowisko="AI-Native Engineer (Full-Stack / Agentic AI Engineer)", lokalizacja="Warszawa")
    other_board = _offer(id="https://t.it/vecten", link="https://t.it/vecten", firma="VECTEN",
                         stanowisko="AI-Native Engineer – Full-Stack / Agentic AI Engineer", lokalizacja="Wrocław, Kraków")
    deduped, dropped = cost_optimizer.deduplicate_offers([remote, warsaw, other_board])
    assert (len(deduped), dropped) == (1, 2)
